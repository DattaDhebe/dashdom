//! A fixed-vocabulary preview of the connected document's light tree.
use super::{json, Dom, ElementRef, Serialize, Value};

const MAX_ELEMENTS: usize = 128;
const MAX_DEPTH: usize = 32;
const MAX_CHILDREN_SCANNED: usize = 4096;

// Return the static spelling, never the name from the page. In particular,
// custom element names can contain identifiers or other private strings.
const TAGS: &[&str] = &[
    "html", "head", "title", "body", "header", "nav", "main", "article", "section", "aside",
    "footer", "div", "span", "p", "h1", "h2", "h3", "h4", "h5", "h6", "a", "img", "ul", "ol", "li",
    "table", "thead", "tbody", "tr", "th", "td", "form", "label", "input", "button", "textarea",
    "select", "iframe",
];

#[derive(Serialize)]
struct Element {
    parent: Option<usize>,
    tag: &'static str,
}

impl Dom {
    /// Return a preorder prefix with indexes local to this snapshot.
    pub(crate) fn structure(&self) -> Value {
        let root = self.html.root_element();
        let mut nodes = vec![Element {
            parent: None,
            tag: "html",
        }];
        // Keep one iterator per ancestor, even for very wide documents.
        // Count raw children too, so skipped nodes cannot cause a long scan.
        let mut stack = vec![(0, root.children())];
        let mut scanned = 0;
        let mut truncated = false;
        while let Some((parent, children)) = stack.last_mut() {
            let Some(child) = children.next() else {
                stack.pop();
                continue;
            };
            if scanned == MAX_CHILDREN_SCANNED {
                truncated = true;
                break;
            }
            scanned += 1;
            let Some(el) = ElementRef::wrap(child) else {
                continue;
            };
            let name = el.value().name();
            if matches!(name, "script" | "style" | "noscript" | "template") {
                continue;
            }
            let parent = Some(*parent);
            if nodes.len() == MAX_ELEMENTS || stack.len() == MAX_DEPTH {
                truncated = true;
                break;
            }
            let tag = if el.value().name.ns == html5ever::ns!(html) {
                TAGS.iter().copied().find(|&s| s == name).unwrap_or("other")
            } else {
                "other"
            };
            let index = nodes.len();
            nodes.push(Element { parent, tag });
            // Keep field internals and child documents outside this preview.
            if !matches!(tag, "input" | "textarea" | "select" | "iframe") {
                stack.push((index, el.children()));
            }
        }
        json!({"nodes": nodes, "truncated": truncated})
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use url::Url;

    fn page(html: &str) -> Dom {
        let url = Url::parse("https://example.org/private-url").unwrap();
        Dom::new(url, 200, html, 7).unwrap()
    }

    fn index(dom: &mut Dom, css: &str) -> i32 {
        dom.call("query", -1, css, "").unwrap().as_i64().unwrap() as i32
    }

    #[test]
    fn structure_uses_only_parent_indexes_and_fixed_tags() {
        let dom = page(
            r#"<title>private title</title><style>.private {}</style>
            <script>private()</script><body><!-- private comment -->
            <MAIN id="private-id" data-private-key="private-value">
              <private-card><h1>private text</h1></private-card>
              <template><p>private</p></template><noscript><span>private</span></noscript>
              <form><input type=password value=private><textarea>private</textarea>
              <select name=token><option>private</option></select></form>
              <iframe src="/private"></iframe><svg><a href="/private"></a></svg>
            </MAIN>"#,
        );
        assert_eq!(
            dom.structure(),
            json!({"truncated": false, "nodes": [
                {"parent": null, "tag": "html"},
                {"parent": 0, "tag": "head"},
                {"parent": 1, "tag": "title"},
                {"parent": 0, "tag": "body"},
                {"parent": 3, "tag": "main"},
                {"parent": 4, "tag": "other"},
                {"parent": 5, "tag": "h1"},
                {"parent": 4, "tag": "form"},
                {"parent": 7, "tag": "input"},
                {"parent": 7, "tag": "textarea"},
                {"parent": 7, "tag": "select"},
                {"parent": 4, "tag": "iframe"},
                {"parent": 4, "tag": "other"},
                {"parent": 12, "tag": "other"}
            ]})
        );
    }

    #[test]
    fn structure_tracks_moves_and_removals_but_excludes_shadow_content() {
        let mut dom = page("<main><button>Move</button></main><aside><p>Old</p></aside>");
        let main = index(&mut dom, "main");
        let aside = index(&mut dom, "aside");
        let moved = index(&mut dom, "button");
        let old = index(&mut dom, "p");
        let first = dom.structure();
        assert_eq!(first["nodes"][4], json!({"parent": 3, "tag": "button"}));
        dom.call("append", aside, &moved.to_string(), "").unwrap();
        dom.call("remove", old, "", "").unwrap();
        let shadow = dom.call("attachShadow", main, "", "").unwrap();
        let shadow = shadow.as_i64().unwrap() as i32;
        dom.call("setHtml", shadow, "<h2>private</h2>", "").unwrap();
        let revision = dom.revision;
        let second = dom.structure();
        assert_eq!(dom.revision, revision);
        assert_eq!(second["nodes"].as_array().unwrap().len(), 6);
        assert_eq!(second["nodes"][4], json!({"parent": 2, "tag": "aside"}));
        assert_eq!(second["nodes"][5], json!({"parent": 4, "tag": "button"}));
    }

    #[test]
    fn structure_stops_at_depth_width_and_scan_limits() {
        for extra in [0, 1] {
            let wide = page(&"<span></span>".repeat(125 + extra)).structure();
            assert_eq!(wide["nodes"].as_array().unwrap().len(), MAX_ELEMENTS);
            assert_eq!(wide["truncated"], extra == 1);
            let deep = page(&"<div>".repeat(30 + extra)).structure();
            assert_eq!(deep["nodes"].as_array().unwrap().len(), MAX_DEPTH + 1);
            assert_eq!(deep["truncated"], extra == 1);
        }
        let html = format!("<body>{}<p>", "<!--skip-->".repeat(MAX_CHILDREN_SCANNED));
        let sparse = page(&html).structure();
        assert_eq!(sparse["truncated"], true);
        assert_eq!(sparse["nodes"].as_array().unwrap().len(), 3);
    }
}
