//! Inert HTML documents share the page's node arena, handles and write budget.
//! Each is a separate root. Only the original document can issue requests.
mod frame;

use super::*;
use std::borrow::Cow;

struct Root {
    // about:blank and about:srcdoc inherit a snapshot of the creator's base.
    fallback: Url,
    frame: Option<frame::Frame>,
}

#[derive(Default)]
pub(super) struct Documents {
    roots: HashMap<NodeId, Root>,
    // Only detached roots need a remembered owner. Once inserted, the tree
    // determines ownership for all descendants, including existing JS handles.
    detached: HashMap<NodeId, NodeId>,
}

impl Dom {
    pub(super) fn create_document(&mut self, source: &str, blank: bool) -> Result<Value, String> {
        let url = if blank {
            Url::parse("about:blank").unwrap()
        } else {
            self.url.clone()
        };
        let bytes = source.len() + url.as_str().len();
        let parsed = self.parse_auxiliary(source, bytes, false)?;
        let mode = compat_mode(&parsed);
        let id = self.install_auxiliary(parsed, bytes)?;
        let result = json!([self.indices[&id], url.as_str(), mode]);
        self.documents.roots.insert(
            id,
            Root {
                fallback: url,
                frame: None,
            },
        );
        Ok(result)
    }

    fn parse_auxiliary(&self, source: &str, bytes: usize, srcdoc: bool) -> Result<Html, String> {
        let available = self
            .budget
            .checked_sub(bytes + 128)
            .ok_or("document mutation limit exceeded")?;
        incremental::inert(source, available / 128, srcdoc)
    }

    fn install_auxiliary(&mut self, parsed: Html, bytes: usize) -> Result<NodeId, String> {
        self.charge(bytes + parsed.tree.nodes().len() * 128)?;
        // Keep a real document node for selectors such as :root. Access to
        // the active page compares root identities, not node types.
        let id = self.html.tree.extend_tree(parsed.tree).id();
        self.node_handle(id);
        for element in self
            .html
            .tree
            .get(id)
            .unwrap()
            .descendants()
            .filter_map(ElementRef::wrap)
        {
            self.indices.insert(element.id(), self.nodes.len());
            self.nodes.push(element.id());
            self.has_base_elements |= element.value().name() == "base";
        }
        self.detach_template_contents(id);
        Ok(id)
    }

    pub(super) fn is_auxiliary(&self, id: NodeId) -> bool {
        self.documents.roots.contains_key(&id)
    }

    pub(super) fn auxiliary_roots(&self) -> impl Iterator<Item = NodeId> + '_ {
        self.documents.roots.keys().copied()
    }

    pub(super) fn in_active_tree(&self, element: ElementRef<'_>) -> bool {
        element
            .ancestors()
            .any(|n| n.id() == self.html.tree.root().id())
    }

    pub(super) fn auxiliary_owner(&self, mut id: NodeId) -> Option<NodeId> {
        if self.documents.roots.is_empty() {
            return None;
        }
        loop {
            let node = self.html.tree.get(id).unwrap();
            let root = node.ancestors().last().unwrap_or(node).id();
            if self.is_auxiliary(root) {
                return Some(root);
            }
            if let Some(host) = self
                .shadows
                .host(root)
                .or_else(|| self.templates.host(root))
            {
                id = host;
            } else {
                return self.documents.detached.get(&root).copied();
            }
        }
    }

    pub(super) fn remember_owner(&mut self, id: NodeId, owner: Option<NodeId>) {
        if let Some(owner) = owner {
            self.documents.detached.insert(id, owner);
        } else {
            self.documents.detached.remove(&id);
        }
    }

    pub(super) fn remember_children(&mut self, id: NodeId) {
        if let Some(owner) = self.auxiliary_owner(id) {
            for child in self.html.tree.get(id).unwrap().children() {
                self.documents.detached.insert(child.id(), owner);
            }
        }
    }

    pub(super) fn set_owner(&mut self, id: NodeId, target: i32) -> Result<(), String> {
        if target == -1 && self.documents.roots.is_empty() {
            return Ok(());
        }
        let owner = if target == -1 {
            None
        } else {
            Some(
                *self
                    .nodes
                    .get(target as usize)
                    .filter(|&&n| self.is_auxiliary(n))
                    .ok_or("expected a document")?,
            )
        };
        if self.is_auxiliary(id)
            || self.html.tree.get(id).unwrap().parent().is_some()
            || self.shadows.host(id).is_some()
            || self.templates.host(id).is_some()
        {
            return Err("expected a detached node".into());
        }
        self.remember_owner(id, owner);
        Ok(())
    }

    // Base resolution is scoped to this tree and recalculated on demand.
    // No base in a detached document can change an active request's URL.
    pub(super) fn node_base(&self, id: NodeId, base_element: bool) -> Cow<'_, Url> {
        let Some(owner) = self.auxiliary_owner(id) else {
            return Cow::Borrowed(if base_element {
                &self.url
            } else {
                self.base_url()
            });
        };
        let url = &self.documents.roots[&owner].fallback;
        if !base_element && self.has_base_elements {
            if let Some(base) = self
                .html
                .tree
                .get(owner)
                .unwrap()
                .descendants()
                .filter_map(ElementRef::wrap)
                .find(Self::is_base)
            {
                let (_, resolved) = Self::resolve_base(url, base);
                if self.content.request(
                    crate::content_policy::Destination::Base,
                    &self.url,
                    &resolved,
                ) {
                    return Cow::Owned(resolved);
                }
            }
        }
        Cow::Borrowed(url)
    }

    pub(super) fn document_children(&mut self, index: i32) -> Result<Value, String> {
        let id = if index == -1 {
            self.html.tree.root().id()
        } else {
            *self
                .nodes
                .get(index as usize)
                .filter(|&&n| self.is_auxiliary(n))
                .ok_or("expected a document")?
        };
        let children: Vec<_> = self
            .html
            .tree
            .get(id)
            .unwrap()
            .children()
            .map(|n| n.id())
            .collect();
        Ok(json!(children
            .into_iter()
            .map(|child| self.node_handle(child))
            .collect::<Vec<_>>()))
    }
}

fn compat_mode(parsed: &Html) -> &'static str {
    if parsed.quirks_mode == html5ever::tree_builder::Quirks {
        "BackCompat"
    } else {
        "CSS1Compat"
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn page() -> Dom {
        Dom::new(
            Url::parse("https://example.org/").unwrap(),
            200,
            "<main>Live</main>",
            7,
        )
        .unwrap()
    }

    #[test]
    fn parsed_document_is_invisible_to_agent_references_until_inserted() {
        let mut dom = page();
        let doc = dom
            .create_document("<button id=b>Other</button>", false)
            .unwrap();
        let root = doc[0].as_i64().unwrap() as i32;
        let index = dom.call("byId", root, "b", "").unwrap().as_u64().unwrap();
        let reference = format!("g7-e{index}");
        assert!(dom.call("byId", -1, "b", "").unwrap().is_null());
        assert!(dom.click_reference(&reference).is_err());
        assert!(dom.focusable_reference(&reference).is_err());
        assert_eq!(dom.snapshot().text, "Live");
        let main = dom.call("query", -1, "main", "").unwrap().as_i64().unwrap() as i32;
        dom.call("append", main, &index.to_string(), "").unwrap();
        assert_eq!(dom.click_reference(&reference).unwrap() as u64, index);
        let body = dom
            .call("query", root, "body", "")
            .unwrap()
            .as_i64()
            .unwrap() as i32;
        dom.call("append", body, &index.to_string(), "").unwrap();
        assert!(dom.click_reference(&reference).is_err());
        assert_eq!(dom.snapshot().text, "Live");
    }

    #[test]
    fn auxiliary_documents_share_the_budget_and_failed_parses_leave_no_tree() {
        let mut dom = page();
        let initial = dom.budget;
        let source = "<div>x</div>".repeat(40);
        dom.create_document(&source, false).unwrap();
        let cost = initial - dom.budget;
        assert!(cost > source.len() + 80 * 128);
        dom.budget = cost - 1;
        let before = (dom.revision, dom.nodes.len(), dom.html.tree.nodes().len());
        assert!(dom.create_document(&source, false).is_err());
        assert_eq!(
            before,
            (dom.revision, dom.nodes.len(), dom.html.tree.nodes().len())
        );
        assert_eq!(dom.auxiliary_roots().count(), 1);
        assert!(dom.create_document(&"x".repeat(cost), false).is_err());
        assert_eq!(dom.snapshot().text, "Live");
    }
}
