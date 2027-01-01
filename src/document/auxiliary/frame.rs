//! Only parent-authored inline frames have a native child tree. No frame
//! navigation, script execution or network scheduling occurs on this path.
use super::*;
use crate::content_policy::Destination;
use ego_tree::Tree;

pub(super) struct Frame {
    srcdoc: bool,
    parser: Option<Box<Written>>,
}

// Retain parser output separately from the nodes seen and modified by page
// scripts. This lets ordinary writes append without erasing listener targets,
// property edits or nodes inserted between calls. Drop it on close or open.
struct Written {
    tree: Tree<Node>,
    live: HashMap<NodeId, NodeId>,
}

impl Dom {
    pub(in crate::document) fn is_inline_frame(el: ElementRef<'_>) -> bool {
        el.value().name() == "iframe"
            && el.value().name.ns == html5ever::ns!(html)
            && !["sandbox", "credentialless", "csp"]
                .iter()
                .any(|attr| el.attr(attr).is_some())
            && (el.attr("srcdoc").is_some()
                || el.attr("src").is_none_or(|src| {
                    let value = src.trim_ascii();
                    value.is_empty() || value.eq_ignore_ascii_case("about:blank")
                }))
    }

    pub(in crate::document) fn frame_document(&mut self, id: NodeId) -> Result<Value, String> {
        let Some(el) = self.html.tree.get(id).and_then(ElementRef::wrap) else {
            return Ok(Value::Null);
        };
        if !Self::is_inline_frame(el) || !self.is_connected(id) {
            return Ok(Value::Null);
        }
        let markup = el.attr("srcdoc");
        let srcdoc = markup.is_some();
        // Missing src and the literal about:blank both keep the initial
        // empty document. There is no frame request or resource to load.
        // Check srcdoc against its inherited origin, never the parent's base.
        if srcdoc
            && !self
                .content
                .request(Destination::Frame, &self.url, &self.url)
        {
            return Ok(Value::Null);
        }
        let source = markup.unwrap_or("");
        let url = if srcdoc {
            "about:srcdoc"
        } else {
            "about:blank"
        };
        let fallback = self.base_url().clone();
        let bytes = source.len() + fallback.as_str().len();
        let parsed = self.parse_auxiliary(source, bytes, srcdoc)?;
        let mode = compat_mode(&parsed);
        let root = self.install_auxiliary(parsed, bytes)?;
        self.documents.roots.insert(
            root,
            Root {
                fallback,
                frame: Some(Frame {
                    srcdoc,
                    parser: None,
                }),
            },
        );
        Ok(json!([self.indices[&root], url, mode]))
    }

    pub(in crate::document) fn frame_write(
        &mut self,
        id: NodeId,
        source: &str,
        action: &str,
    ) -> Result<Value, String> {
        let frame = self
            .documents
            .roots
            .get_mut(&id)
            .and_then(|root| root.frame.as_mut())
            .ok_or("expected an inline frame document")?;
        let srcdoc = frame.srcdoc;
        let opening = match action {
            "open" if source.is_empty() => true,
            "replace" => true,
            "write" | "writeObserved" | "finish" | "finishObserved" => false,
            "close" if source.is_empty() => {
                frame.parser = None;
                return Ok(Value::Null);
            }
            _ => return Err("invalid document write".into()),
        };
        let url = if opening {
            let mut url = self.url.clone();
            url.set_fragment(None);
            url
        } else {
            self.documents.roots[&id].fallback.clone()
        };
        let finishing = matches!(action, "finish" | "finishObserved");
        let observed = matches!(action, "writeObserved" | "finishObserved");
        let bytes = source.len() + if opening { url.as_str().len() } else { 0 };
        // A failed parse or over-budget implicit open must leave both the
        // prior tree and its document URL intact.
        let (mode, parser, changes) = if action == "open" {
            self.charge(bytes)?;
            self.clear_frame(id);
            ("CSS1Compat", None, None)
        } else {
            // Only close delivers EOF. Its input bytes were already charged on
            // the last successful write. Reuse unchanged parser output so that
            // close never undoes a script's subsequent live DOM modifications.
            let parsed = if finishing {
                if bytes > MAX_WRITES {
                    return Err("document mutation limit exceeded".into());
                }
                incremental::inert(source, MAX_WRITES / 128, srcdoc)?
            } else {
                let available = self
                    .budget
                    .checked_sub(bytes + 128)
                    .ok_or("document mutation limit exceeded")?;
                incremental::frame_input(source, available / 128, srcdoc, false)?
            };
            let mode = compat_mode(&parsed);
            let prior = self.documents.roots[&id]
                .frame
                .as_ref()
                .and_then(|f| f.parser.as_ref());
            if finishing && prior.is_some_and(|p| p.tree == parsed.tree) {
                (mode, None, None)
            } else {
                let (state, changes) = self.write_frame_tree(
                    id,
                    parsed.tree,
                    if finishing { 0 } else { bytes },
                    opening,
                    observed,
                )?;
                (mode, (!finishing).then(|| Box::new(state)), changes)
            }
        };
        let mut result = json!([mode, url.as_str()]);
        if let Some(changes) = changes {
            result.as_array_mut().unwrap().push(Value::Array(changes));
        }
        self.documents.roots.insert(
            id,
            Root {
                fallback: url,
                frame: Some(Frame { srcdoc, parser }),
            },
        );
        Ok(result)
    }

    fn clear_frame(&mut self, id: NodeId) {
        self.remember_children(id);
        let mut doc = self.html.tree.get_mut(id).unwrap();
        while let Some(mut child) = doc.first_child() {
            child.detach();
        }
    }

    fn write_frame_tree(
        &mut self,
        id: NodeId,
        tree: Tree<Node>,
        bytes: usize,
        opening: bool,
        observed: bool,
    ) -> Result<(Written, Option<Vec<Value>>), String> {
        let prefix = self.documents.roots[&id]
            .frame
            .as_ref()
            .filter(|_| !opening)
            .and_then(|frame| frame.parser.as_deref())
            .and_then(|prior| prior.reusable(self, &tree));
        let changes = observed
            .then(|| FrameChange::plan(self, id, &tree, prefix.as_ref()))
            .transpose()?;
        self.charge(bytes + tree.nodes().len() * 128)?;
        let (mut live, extensions) = prefix.unwrap_or_else(|| {
            self.clear_frame(id);
            (HashMap::from([(tree.root().id(), id)]), Vec::new())
        });
        // An intervening script may have replaced a text node, or appended
        // an element after it. Resume at the current end of its parent.
        for (node, suffix) in extensions {
            let parent = live[&tree.get(node).unwrap().parent().unwrap().id()];
            let mut target = self.html.tree.get_mut(parent).unwrap();
            if let Some(mut tail) = target.last_child() {
                if let Node::Text(text) = tail.value() {
                    text.text.push_slice(suffix);
                    live.insert(node, tail.id());
                    continue;
                }
            }
            let actual = target
                .append(Node::Text(Text {
                    text: suffix.into(),
                }))
                .id();
            live.insert(node, actual);
        }
        for child in tree.root().descendants().skip(1) {
            if live.contains_key(&child.id()) {
                continue;
            }
            let parent = live[&child.parent().unwrap().id()];
            let actual = if child.value().is_fragment() {
                // The HTML tree sink creates fragments only under templates.
                self.template_content(parent).unwrap()
            } else {
                self.html
                    .tree
                    .get_mut(parent)
                    .unwrap()
                    .append(child.value().clone())
                    .id()
            };
            if let Some(element) = child.value().as_element() {
                self.node_handle(actual);
                self.has_base_elements |= element.name() == "base";
            }
            live.insert(child.id(), actual);
        }
        let changes = changes.map(|events| {
            events
                .into_iter()
                .map(|event| event.record(self, &live))
                .collect()
        });
        Ok((Written { tree, live }, changes))
    }
}

type Prefix<'a> = (HashMap<NodeId, NodeId>, Vec<(NodeId, &'a str)>);

// The JS observer already compares direct document children. For a retained
// subtree, capture changed text before the write and only the first new node
// at each insertion boundary. New descendants arrive as part of that node.
enum FrameChange {
    Text(NodeId, String),
    Added { parent: NodeId, parsed: NodeId },
}

impl FrameChange {
    fn plan(
        dom: &Dom,
        document: NodeId,
        tree: &Tree<Node>,
        prefix: Option<&Prefix<'_>>,
    ) -> Result<Vec<Self>, String> {
        let Some((live, extensions)) = prefix else {
            return Ok(Vec::new());
        };
        let mut events = Vec::new();
        let mut old_bytes = 0;
        for &(node, _) in extensions {
            let parent = live[&tree.get(node).unwrap().parent().unwrap().id()];
            let tail = dom.html.tree.get(parent).unwrap().last_child();
            if let Some(tail) = tail.filter(|n| n.value().is_text()) {
                let old = &tail.value().as_text().unwrap().text;
                old_bytes += old.len();
                if old_bytes > 64 * 1024 {
                    return Err("mutation old value limit exceeded".into());
                }
                events.push(Self::Text(tail.id(), old.to_string()));
            } else if parent != document {
                events.push(Self::Added {
                    parent,
                    parsed: node,
                });
            }
            if events.len() > 1024 {
                return Err("mutation queue limit exceeded".into());
            }
        }
        for child in tree.root().descendants().skip(1) {
            if live.contains_key(&child.id()) || child.value().is_fragment() {
                continue;
            }
            if let Some(&parent) = live.get(&child.parent().unwrap().id()) {
                if parent != document {
                    events.push(Self::Added {
                        parent,
                        parsed: child.id(),
                    });
                    if events.len() > 1024 {
                        return Err("mutation queue limit exceeded".into());
                    }
                }
            }
        }
        Ok(events)
    }

    fn record(self, dom: &mut Dom, live: &HashMap<NodeId, NodeId>) -> Value {
        match self {
            Self::Text(node, old) => json!([dom.node_handle(node).0, "text", old]),
            Self::Added { parent, parsed } => json!([
                dom.node_handle(parent).0,
                "add",
                dom.node_handle(live[&parsed])
            ]),
        }
    }
}

impl Written {
    // Validate the whole prefix before any edits. A split token may change
    // previously implied nodes or move content through HTML table rules.
    // In these cases use the complete fresh parse. Never append into a node
    // that a script has moved outside of the original frame tree.
    fn reusable<'a>(&self, dom: &Dom, tree: &'a Tree<Node>) -> Option<Prefix<'a>> {
        let mut pending = vec![(self.tree.root(), tree.root(), true)];
        let mut live = HashMap::new();
        let mut extensions = Vec::new();
        while let Some((old, new, parent_linked)) = pending.pop() {
            let actual = self.live[&old.id()];
            let linked = if let Some(parent) = old.parent() {
                let host = dom
                    .html
                    .tree
                    .get(actual)?
                    .parent()
                    .map(|p| p.id())
                    .or_else(|| dom.templates.host(actual));
                parent_linked && host == Some(self.live[&parent.id()])
            } else {
                true
            };
            if old.value() != new.value() {
                if !parent_linked {
                    return None;
                }
                let before = old.value().as_text()?.text.as_ref();
                let after = new.value().as_text()?.text.as_ref();
                extensions.push((new.id(), after.strip_prefix(before)?));
            }
            live.insert(new.id(), actual);
            let mut children = new.children();
            for child in old.children() {
                pending.push((child, children.next()?, linked));
            }
            if !linked && children.next().is_some() {
                return None;
            }
        }
        Some((live, extensions))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const PAGE: &str = "https://example.org/routes/day?view=one";

    fn page(source: &str) -> Dom {
        Dom::new(
            Url::parse(&format!("{PAGE}#platform")).unwrap(),
            200,
            source,
            1,
        )
        .unwrap()
    }

    fn find(dom: &mut Dom, root: i32, selector: &str) -> i32 {
        dom.call("query", root, selector, "")
            .unwrap()
            .as_i64()
            .unwrap() as i32
    }

    fn frame(dom: &mut Dom) -> i32 {
        let host = find(dom, -1, "iframe");
        dom.call("frameDocument", host, "", "").unwrap()[0]
            .as_i64()
            .unwrap() as i32
    }

    #[test]
    fn frame_gate_precedes_allocation_and_only_accepts_live_inline_documents() {
        let mut dom = page("<iframe></iframe>");
        let host = find(&mut dom, -1, "iframe");
        for src in [
            "https://other.example/",
            "/relative",
            "data:text/html,value",
            "about:srcdoc",
            "about:blank?query",
            "javascript:void(0)",
        ] {
            dom.call("set", host, "src", src).unwrap();
            let before = dom.budget;
            assert_eq!(
                dom.call("frameDocument", host, "", "").unwrap(),
                Value::Null
            );
            assert_eq!(dom.budget, before);
        }
        dom.call("set", host, "srcdoc", "<p>Local").unwrap();
        for key in ["sandbox", "credentialless", "csp"] {
            dom.call("set", host, key, "").unwrap();
            assert_eq!(
                dom.call("frameDocument", host, "", "").unwrap(),
                Value::Null
            );
            dom.call("unset", host, key, "").unwrap();
        }
        dom.content.add("frame-src 'none'");
        assert_eq!(
            dom.call("frameDocument", host, "", "").unwrap(),
            Value::Null
        );
        assert_eq!(dom.auxiliary_roots().count(), 0);
        dom.call("unset", host, "src", "").unwrap();
        dom.call("unset", host, "srcdoc", "").unwrap();
        let blank = dom.call("frameDocument", host, "", "").unwrap();
        assert_eq!(blank[1], "about:blank");
        assert_eq!(blank[2], "BackCompat");
        dom.call("set", host, "src", "about:blank").unwrap();
        let explicit = dom.call("frameDocument", host, "", "").unwrap();
        assert_eq!(explicit[1], "about:blank");
        dom.call("remove", host, "", "").unwrap();
        assert_eq!(
            dom.call("frameDocument", host, "", "").unwrap(),
            Value::Null
        );
    }

    #[test]
    fn srcdoc_uses_a_frozen_fallback_and_does_not_contribute_to_parent_reads() {
        let mut dom = page(
            r#"<!doctype html><base href="/before/"><main>Board</main>
            <iframe src="https://other.example/" srcdoc="<a href='link'>Local</a>
            <button>Pick</button><script src='external.js'></script>"></iframe>"#,
        );
        dom.content.add("frame-src 'self'; base-uri 'self'");
        let host = find(&mut dom, -1, "iframe");
        let info = dom.call("frameDocument", host, "", "").unwrap();
        let doc = info[0].as_i64().unwrap() as i32;
        assert_eq!(info[1], "about:srcdoc");
        assert_eq!(info[2], "CSS1Compat");
        let parent_base = find(&mut dom, -1, "base");
        dom.call("set", parent_base, "href", "/after/").unwrap();
        let link = find(&mut dom, doc, "a");
        assert_eq!(
            dom.call("href", link, "", "").unwrap(),
            "https://example.org/before/link"
        );
        assert_eq!(dom.snapshot().text, "Board");
        assert!(dom.snapshot().elements.is_empty());
        assert_eq!(dom.crawl_links().count(), 0);
        assert_eq!(dom.script_candidates(8), (0, false));
        assert_eq!(
            dom.call("frameWrite", doc, "", "open").unwrap(),
            json!(["CSS1Compat", PAGE])
        );
        assert_eq!(dom.call("baseURI", doc, "", "").unwrap(), PAGE);
        assert_eq!(
            dom.call("documentChildren", doc, "", "").unwrap(),
            json!([])
        );
        assert_eq!(dom.call("owner", link, "", "").unwrap(), doc);
        assert_eq!(dom.call("connected", link, "any", "").unwrap(), false);
        assert_eq!(
            dom.call("frameWrite", doc, "", "finish").unwrap(),
            json!(["CSS1Compat", PAGE])
        );
        find(&mut dom, doc, "body");
        assert_eq!(dom.base_url().as_str(), "https://example.org/after/");
    }

    #[test]
    fn repeated_writes_retain_elements_script_edits_and_text_handles() {
        let mut dom = page("<iframe src='about:blank'></iframe>");
        let doc = frame(&mut dom);
        let start = "<!doctype html><p>North";
        dom.call("frameWrite", doc, start, "replace").unwrap();
        let p = find(&mut dom, doc, "p");
        let text = dom.call("firstChild", p, "", "").unwrap();
        dom.call("set", p, "class", "edited").unwrap();
        let body = find(&mut dom, doc, "body");
        dom.call("adjacent", body, "beforeend", "<mark>Page edit</mark>")
            .unwrap();
        let mark = find(&mut dom, doc, "mark");
        let next = format!("{start} side</p><template><i>Hidden</i></template><p>South");
        dom.call("frameWrite", doc, &next, "write").unwrap();
        assert_eq!(find(&mut dom, doc, "p.edited"), p);
        assert_eq!(find(&mut dom, doc, "mark"), mark);
        assert_eq!(dom.call("firstChild", p, "", "").unwrap(), text);
        assert_eq!(dom.call("text", p, "", "").unwrap(), "North side");
        assert_eq!(dom.call("query", doc, "i", "").unwrap(), Value::Null);
        let last = find(&mut dom, doc, "p:last-child");
        dom.call("frameWrite", doc, &format!("{next} side"), "write")
            .unwrap();
        dom.call("frameWrite", doc, "", "close").unwrap();
        assert_eq!(dom.call("text", last, "", "").unwrap(), "South side");
        assert_eq!(dom.call("owner", last, "", "").unwrap(), doc);
    }

    #[test]
    fn text_continues_at_the_live_insertion_point_after_script_edits() {
        let mut dom = page("<iframe></iframe>");
        let doc = frame(&mut dom);
        dom.call("frameWrite", doc, "<p>North", "replace").unwrap();
        let line = find(&mut dom, doc, "p");
        dom.call("setText", line, "Updated", "").unwrap();
        dom.call("frameWrite", doc, "<p>North side", "write")
            .unwrap();
        assert_eq!(dom.call("text", line, "", "").unwrap(), "Updated side");
        dom.call("adjacent", line, "beforeend", "<b>new</b>")
            .unwrap();
        dom.call("frameWrite", doc, "<p>North side!", "write")
            .unwrap();
        assert_eq!(
            dom.call("html", line, "", "").unwrap(),
            "Updated side<b>new</b>!"
        );
    }

    #[test]
    fn observed_writes_return_live_text_and_new_subtree_roots_once() {
        let mut dom = page("<iframe></iframe>");
        let doc = frame(&mut dom);
        dom.call("frameWrite", doc, "", "open").unwrap();
        let initial = dom
            .call("frameWrite", doc, "<p>Start", "writeObserved")
            .unwrap();
        assert_eq!(initial, json!(["BackCompat", PAGE, []]));
        let line = find(&mut dom, doc, "p");
        let body = find(&mut dom, doc, "body");
        dom.call("setText", line, "Edited", "").unwrap();
        let answer = dom
            .call(
                "frameWrite",
                doc,
                "<p>Start now</p><b><i>End</i></b><!--done-->",
                "writeObserved",
            )
            .unwrap();
        let text = dom.call("firstChild", line, "", "").unwrap()[0]
            .as_i64()
            .unwrap() as i32;
        let added = find(&mut dom, doc, "b");
        let comment = dom.call("lastChild", body, "", "").unwrap();
        assert_eq!(
            answer[2],
            json!([
                [text, "text", "Edited"],
                [body, "add", [added, 1]],
                [body, "add", comment],
            ])
        );
        assert_eq!(dom.call("data", text, "", "").unwrap(), "Edited now");
        assert_eq!(dom.call("text", added, "", "").unwrap(), "End");
        assert_eq!(
            dom.call("frameWrite", doc, "<p>", "replace").unwrap(),
            json!(["BackCompat", PAGE])
        );
        let line = find(&mut dom, doc, "p");
        let answer = dom
            .call("frameWrite", doc, "<p>North", "writeObserved")
            .unwrap();
        let text = dom.call("firstChild", line, "", "").unwrap();
        assert_eq!(answer[2], json!([[line, "add", text]]));
    }

    #[test]
    fn observer_limits_reject_before_mutating_and_do_not_affect_ordinary_writes() {
        let mut dom = page("<iframe></iframe>");
        let doc = frame(&mut dom);
        dom.call("frameWrite", doc, "<p>", "replace").unwrap();
        let line = find(&mut dom, doc, "p");
        let source = format!("<p>{}", "<br>".repeat(1025));
        let before = (dom.revision, dom.budget, dom.nodes.len());
        assert!(dom
            .call("frameWrite", doc, &source, "writeObserved")
            .is_err());
        assert_eq!(before, (dom.revision, dom.budget, dom.nodes.len()));
        assert_eq!(dom.call("firstChild", line, "", "").unwrap(), Value::Null);
        dom.call("frameWrite", doc, &source, "write").unwrap();
        assert_eq!(
            dom.call("all", line, "br", "")
                .unwrap()
                .as_array()
                .unwrap()
                .len(),
            1025
        );

        let source = format!("<p>{}", "a".repeat(65537));
        dom.call("frameWrite", doc, &source, "replace").unwrap();
        let line = find(&mut dom, doc, "p");
        let next = format!("{source}!");
        let before = (dom.revision, dom.budget, dom.nodes.len());
        assert!(dom.call("frameWrite", doc, &next, "writeObserved").is_err());
        assert_eq!(before, (dom.revision, dom.budget, dom.nodes.len()));
        dom.call("frameWrite", doc, &next, "write").unwrap();
        assert_eq!(
            dom.call("text", line, "", "")
                .unwrap()
                .as_str()
                .unwrap()
                .len(),
            65538
        );
    }

    #[test]
    fn parser_resumption_does_not_write_to_a_node_moved_into_the_parent() {
        let mut dom = page("<main></main><iframe></iframe>");
        let doc = frame(&mut dom);
        dom.call("frameWrite", doc, "<p>North", "replace").unwrap();
        let line = find(&mut dom, doc, "p");
        let main = find(&mut dom, -1, "main");
        dom.call("append", main, &line.to_string(), "").unwrap();
        dom.call("frameWrite", doc, "<p>North side", "write")
            .unwrap();
        assert_eq!(dom.call("text", line, "", "").unwrap(), "North");
        assert_eq!(dom.snapshot().text, "North");
    }

    #[test]
    fn rejected_replacements_keep_the_frame_tree_and_write_budget_unchanged() {
        let mut dom = page("<base href='/station/'><iframe srcdoc='<b>Old</b>'></iframe>");
        let doc = frame(&mut dom);
        let detached = dom.create_document("", true).unwrap()[0].as_i64().unwrap() as i32;
        for target in [detached, find(&mut dom, -1, "iframe"), -1] {
            assert!(dom.call("frameWrite", target, "", "open").is_err());
        }
        let old = find(&mut dom, doc, "b");
        dom.budget = 1024;
        let before = (dom.revision, dom.nodes.len(), dom.html.tree.nodes().len());
        for source in ["a".repeat(1025), "<div>x</div>".repeat(12)] {
            assert!(dom.call("frameWrite", doc, &source, "replace").is_err());
        }
        assert_eq!(
            before,
            (dom.revision, dom.nodes.len(), dom.html.tree.nodes().len())
        );
        assert_eq!(dom.budget, 1024);
        assert_eq!(
            dom.call("baseURI", doc, "", "").unwrap(),
            "https://example.org/station/"
        );
        assert_eq!(find(&mut dom, doc, "b"), old);
    }
}
