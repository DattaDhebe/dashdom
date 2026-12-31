//! Ordered article blocks from the live DOM, without a layout engine.

use super::{
    redact_url, semantics::hidden_by_markup, Dom, ElementRef, Node, NodeId, Serialize, Url,
};
use ego_tree::iter::Edge;

#[derive(Clone, Debug, Serialize, PartialEq)]
pub struct ArticlePage {
    pub url: String,
    pub revision: u64,
    pub root: String,
    pub offset: usize,
    pub total: usize,
    pub next_offset: Option<usize>,
    pub blocks: Vec<ArticleBlock>,
}

#[derive(Clone, Debug, Serialize, PartialEq)]
pub struct ArticleBlock {
    pub tag: String,
    pub text: String,
    pub links: Vec<ArticleLink>,
    pub truncated: bool,
}

#[derive(Clone, Debug, Serialize, PartialEq)]
pub struct ArticleLink {
    pub text: String,
    pub href: String,
}

// The article and the Markdown supplement both exclude field contents and
// non-text fallback markup, even inside an otherwise readable container.
pub(super) fn omit_text(el: ElementRef<'_>) -> bool {
    hidden_by_markup(el)
        || matches!(
            el.value().name(),
            "button"
                | "input"
                | "textarea"
                | "select"
                | "option"
                | "datalist"
                | "iframe"
                | "object"
                | "embed"
                | "canvas"
                | "audio"
                | "video"
                | "svg"
        )
        || el
            .attr("contenteditable")
            .is_some_and(|s| !s.eq_ignore_ascii_case("false"))
}

fn excluded(el: ElementRef<'_>, in_content: bool) -> bool {
    let name = el.value().name();
    omit_text(el)
        || (name == "header" && !in_content)
        || matches!(
            name,
            "nav"
                | "aside"
                | "footer"
                | "table"
                | "form"
                | "fieldset"
                | "label"
                | "output"
                | "dialog"
        )
        || el.attr("role").is_some_and(|role| {
            [
                "banner",
                "navigation",
                "contentinfo",
                "complementary",
                "button",
                "textbox",
                "combobox",
                "checkbox",
                "search",
                "table",
                "grid",
            ]
            .iter()
            .any(|r| role.trim().eq_ignore_ascii_case(r))
        })
}

// Both passes use the same subtree exclusions. An article's own header often
// contains the title, whereas an outer header belongs to the site.
fn readable(root: ElementRef<'_>) -> impl Iterator<Item = Edge<'_, Node>> {
    let mut skip = None;
    let mut depth = 0;
    root.traverse().filter(move |edge| {
        let (node, opening) = match *edge {
            Edge::Open(node) => (node, true),
            Edge::Close(node) => (node, false),
        };
        if skip.is_some() {
            if !opening && skip == Some(node.id()) {
                skip = None;
            }
            return false;
        }
        if let Some(el) = ElementRef::wrap(node) {
            if opening && excluded(el, depth != 0) {
                skip = Some(node.id());
                return false;
            }
            if matches!(el.value().name(), "main" | "article") {
                depth += if opening { 1 } else { -1 };
            }
        }
        true
    })
}

// Track the outermost live candidate of each kind. Testing each candidate's
// descendants separately would rescan nested articles for every ancestor.
fn choose_root(html: ElementRef<'_>) -> Option<ElementRef<'_>> {
    let mut body = None;
    let mut main = None;
    let mut first_main = None;
    let mut article = None;
    for edge in readable(html) {
        match edge {
            Edge::Open(node) => {
                if let Some(el) = ElementRef::wrap(node) {
                    match el.value().name() {
                        "body" => body = Some(el),
                        "main" if main.is_none() => main = Some(el),
                        "article" if article.is_none() => article = Some(el),
                        _ => {}
                    }
                } else if node.value().as_text().is_some_and(|s| !s.trim().is_empty()) {
                    if article.is_some() {
                        return article;
                    }
                    if first_main.is_none() {
                        first_main = main;
                    }
                }
            }
            Edge::Close(node) => {
                if article.is_some_and(|el| el.id() == node.id()) {
                    article = None;
                }
                if main.is_some_and(|el| el.id() == node.id()) {
                    main = None;
                }
            }
        }
    }
    first_main.or(body)
}

// Collapse whitespace across inline nodes without adding spaces before
// punctuation. Preformatted blocks preserve their original indentation.
#[derive(Default)]
pub(super) struct Text {
    value: String,
    len: usize,
    space: bool,
    clipped: bool,
}

impl Text {
    pub(super) fn append(&mut self, input: &str, pre: bool, limit: usize) {
        for ch in input.chars() {
            if !pre && ch.is_whitespace() {
                self.space = self.len > 0;
                continue;
            }
            if self.space && self.len < limit {
                self.space = false;
                self.value.push(' ');
                self.len += 1;
            }
            if self.len == limit {
                self.clipped = true;
                break;
            }
            self.value.push(ch);
            self.len += 1;
        }
    }

    pub(super) fn into_preview(mut self) -> String {
        if self.clipped {
            self.value.push('…');
        }
        self.value
    }
}

#[derive(Default)]
struct Block {
    content: Text,
    links: Vec<(String, Text)>,
    anchor: Option<NodeId>,
    label: Option<usize>,
    nonempty: bool,
    clipped: bool,
}

impl Block {
    fn append(&mut self, base: &Url, text: &str, pre: bool, link: Option<ElementRef<'_>>) {
        self.content.append(text, pre, 1000);
        let Some(el) = link else { return };
        if self.anchor != Some(el.id()) {
            if text.trim().is_empty() {
                return;
            }
            self.anchor = Some(el.id());
            self.label = None;
            if self.links.len() == 4 {
                self.clipped = true;
                return;
            }
            if let Some(href) = Dom::resolve_href(base, el) {
                // The shared URL helper appends an ellipsis beyond 2048
                // characters. Never offer a clipped destination as a link.
                if href.chars().count() > 2048 {
                    self.clipped = true;
                    return;
                }
                self.label = Some(self.links.len());
                self.links.push((href, Text::default()));
            }
        }
        if let Some(index) = self.label {
            self.links[index].1.append(text, false, 256);
        }
    }

    fn finish(self, tag: &str) -> ArticleBlock {
        ArticleBlock {
            tag: tag.to_owned(),
            text: self.content.value,
            truncated: self.clipped
                || self.content.clipped
                || self.links.iter().any(|(_, s)| s.clipped),
            links: self
                .links
                .into_iter()
                .map(|(href, label)| ArticleLink {
                    text: label.value,
                    href,
                })
                .collect(),
        }
    }
}

pub(super) fn is_block(name: &str) -> bool {
    block_tag(name, "body", false).is_some()
}

fn block_tag<'a>(name: &'a str, parent: &'a str, empty: bool) -> Option<&'a str> {
    if matches!(parent, "pre" | "code") {
        return None;
    }
    match name {
        "p" | "div" | "section" if matches!(parent, "li" | "blockquote" | "dd") => Some(parent),
        "code" if empty && matches!(parent, "body" | "article" | "main" | "section" | "div") => {
            Some(name)
        }
        "h1" | "h2" | "h3" | "h4" | "h5" | "h6" | "p" | "li" | "dt" | "dd" | "pre"
        | "blockquote" | "figcaption" | "div" | "section" | "article" | "main" | "body"
        | "header" | "ul" | "ol" | "dl" | "figure" | "hr" => Some(name),
        _ => None,
    }
}

impl Dom {
    pub(crate) fn article(&self, offset: usize, limit: usize) -> Result<ArticlePage, String> {
        self.article_with_text(offset, limit, |_| {})
    }

    pub(super) fn article_with_text(
        &self,
        offset: usize,
        limit: usize,
        rendered: impl FnMut(NodeId),
    ) -> Result<ArticlePage, String> {
        if !(1..=20).contains(&limit) {
            return Err("article limit must be between 1 and 20".into());
        }
        let root = choose_root(self.html.root_element());
        let mut page = ArticlePage {
            url: redact_url(&self.url),
            revision: self.revision,
            root: root.map_or("body", |el| el.value().name()).to_owned(),
            offset,
            total: 0,
            next_offset: None,
            blocks: Vec::new(),
        };
        if let Some(root) = root {
            page.collect(self.base_url(), root, limit, rendered);
        }
        if offset > page.total {
            return Err("article offset exceeds total".into());
        }
        let end = offset + page.blocks.len();
        page.next_offset = (end < page.total).then_some(end);
        Ok(page)
    }
}

impl ArticlePage {
    fn flush(&mut self, block: &mut Block, tag: &str, limit: usize) {
        let block = std::mem::take(block);
        if block.nonempty {
            if self.total >= self.offset && self.blocks.len() < limit {
                self.blocks.push(block.finish(tag));
            }
            self.total += 1;
        }
    }

    fn collect(
        &mut self,
        base: &Url,
        root: ElementRef<'_>,
        limit: usize,
        mut rendered: impl FnMut(NodeId),
    ) {
        // Only the active ancestor tags and anchors are stacked. A single
        // block buffer is flushed on both sides of nested blocks, so parent
        // text stays in order and never repeats descendants.
        let mut stack: Vec<(NodeId, &str)> = Vec::new();
        let mut anchors = Vec::new();
        let mut block = Block::default();
        for edge in readable(root) {
            let tag = stack.last().map_or("body", |&(_, tag)| tag);
            let node = match edge {
                Edge::Close(node) => {
                    if stack.last().is_some_and(|&(id, _)| id == node.id()) {
                        self.flush(&mut block, tag, limit);
                        stack.pop();
                    }
                    if node.value().as_element().is_some_and(|el| el.name() == "a") {
                        anchors.pop();
                    }
                    continue;
                }
                Edge::Open(node) => node,
            };
            let text = if let Some(el) = ElementRef::wrap(node) {
                let name = el.value().name();
                if name == "a" {
                    anchors.push(el);
                }
                if let Some(kind) = block_tag(name, tag, !block.nonempty) {
                    self.flush(&mut block, tag, limit);
                    stack.push((node.id(), kind));
                }
                if name != "br" {
                    continue;
                }
                "\n"
            } else if let Some(text) = node.value().as_text() {
                &**text
            } else {
                continue;
            };
            let nonempty = !text.trim().is_empty();
            block.nonempty |= nonempty;
            if self.total >= self.offset && self.blocks.len() < limit {
                let before = block.content.len;
                block.append(
                    base,
                    text,
                    matches!(tag, "pre" | "code"),
                    anchors.last().copied(),
                );
                if nonempty && block.content.len > before {
                    rendered(node.id());
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn article_links_use_the_first_base_and_keep_url_filters() {
        let dom = document(
            "<base href='/guides/'><base href='https://ignored.example/'>
             <article><p><a href='setup'>Install</a> <a href='?token=secret'>Notes</a>
             <a href='https://user@example.org'>Account</a></p></article>",
        );
        let page = dom.article(0, 1).unwrap();
        let links = &page.blocks[0].links;
        assert_eq!(links.len(), 2);
        assert_eq!(links[0].href, "https://example.org/guides/setup");
        assert!(!links[1].href.contains("secret"));
    }

    fn document(html: &str) -> Dom {
        Dom::new(
            Url::parse("https://example.org/docs/page?token=secret").unwrap(),
            200,
            html,
            7,
        )
        .unwrap()
    }

    fn blocks(page: &ArticlePage) -> Vec<(&str, &str)> {
        page.blocks
            .iter()
            .map(|b| (b.tag.as_str(), b.text.as_str()))
            .collect()
    }

    #[test]
    fn chooses_first_nonempty_root_after_excluding_hidden_and_unreadable_subtrees() {
        let dom = document(
            r#"
          <nav><article>menu</article></nav><main>Other story</main>
          <div hidden><article>hidden</article></div>
          <section style="visibility: hidden"><article>invisible</article></section>
          <aside><article>sidebar</article></aside>
          <article><input value="secret"><button>Go</button><textarea>secret</textarea>
            <form>private</form><table><tr><td>skip</td></tr></table></article>
          <article><header><h1>Actual story</h1></header>
            <div aria-hidden="true">hidden</div><div inert>inert</div>
            <script>secret</script><template>hidden</template><noscript>hidden</noscript>
            <div role="button">Subscribe</div><p>Read <em>this</em>.</p>
            <footer>credits</footer></article><article>Later story</article>"#,
        );
        let page = dom.article(0, 20).unwrap();
        assert_eq!(page.root, "article");
        assert_eq!(page.revision, dom.revision);
        assert_eq!(blocks(&page), [("h1", "Actual story"), ("p", "Read this.")]);
        assert!(!serde_json::to_string(&page).unwrap().contains("secret"));
        let main = document("<main> </main><main>Second</main><main>Third</main>")
            .article(0, 1)
            .unwrap();
        assert_eq!(main.root, "main");
        assert_eq!(blocks(&main), [("main", "Second")]);
        let fallback = document("<header>Home</header><div>First</div>Second")
            .article(0, 20)
            .unwrap();
        assert_eq!(fallback.root, "body");
        assert_eq!(blocks(&fallback), [("div", "First"), ("body", "Second")]);
        assert_eq!(
            document("<html hidden><article>secret</article>")
                .article(0, 1)
                .unwrap()
                .total,
            0
        );
    }

    #[test]
    fn nested_blocks_resume_parent_text_in_order_and_preserve_preformatted_code() {
        let page = document(
            "<main>Intro<div>Before<h6>章</h6>After</div>\
            <ul><li><p>One</p><ul><li>Two</li></ul>Three</li></ul>\
            <blockquote><p>First</p><p>Second</p></blockquote>\
            <pre><code>  if <b>x</b>:\n    run()</code></pre>\
            <p>Use <code>run()</code> now</p><code>a  b</code>End</main>",
        )
        .article(0, 20)
        .unwrap();
        assert_eq!(
            blocks(&page),
            [
                ("main", "Intro"),
                ("div", "Before"),
                ("h6", "章"),
                ("div", "After"),
                ("li", "One"),
                ("li", "Two"),
                ("li", "Three"),
                ("blockquote", "First"),
                ("blockquote", "Second"),
                ("pre", "  if x:\n    run()"),
                ("p", "Use run() now"),
                ("code", "a  b"),
                ("main", "End")
            ]
        );
        assert!(page.blocks.iter().all(|b| !b.truncated));
    }

    #[test]
    fn links_are_local_to_their_block_resolved_and_redacted() {
        let page = document(
            r#"
          <article><a href="../next?api_key=secret#token=secret">
            <h2>More <b>news</b></h2><p>Read here</p></a>
            <p><a href="javascript:secret()">Script</a> <a href="data:,secret">Data</a>
              <a href="https://user:secret@example.org/">Credentials</a>
              <a href="https://example.com/path">Safe</a></p></article>
        "#,
        )
        .article(0, 20)
        .unwrap();
        assert_eq!(page.total, 3);
        for (block, expected) in page.blocks.iter().zip(["More news", "Read here"]) {
            assert_eq!(block.links.len(), 1);
            assert_eq!(block.links[0].text, expected);
            assert_eq!(
                block.links[0].href,
                "https://example.org/next?api_key=%5BREDACTED%5D"
            );
        }
        assert_eq!(page.blocks[2].links.len(), 1);
        assert_eq!(page.blocks[2].links[0].href, "https://example.com/path");
        assert!(!serde_json::to_string(&page).unwrap().contains("secret"));
    }

    #[test]
    fn clipping_is_per_block_and_counts_unicode_scalars() {
        let full = "🐚".repeat(1000);
        let label = "न".repeat(257);
        let html = format!(
            "<p>{full}</p><p>{full}x</p><p><a href='/x'>{label}</a></p><p>{}</p>",
            "<a href='/x'>x</a>".repeat(5)
        );
        let page = document(&html).article(0, 20).unwrap();
        assert!(!page.blocks[0].truncated);
        assert!(page.blocks[1..].iter().all(|b| b.truncated));
        assert_eq!(page.blocks[1].text, full);
        assert_eq!(page.blocks[2].links[0].text.chars().count(), 256);
        assert_eq!(page.blocks[2].text, label);
        assert_eq!(page.blocks[3].links.len(), 4);
    }

    #[test]
    fn pagination_counts_only_nonempty_blocks_and_rejects_invalid_ranges() {
        let dom = document(&format!("{}<p>Last</p>", "<p> </p><p>Copy</p>".repeat(20)));
        let page = dom.article(0, 20).unwrap();
        assert_eq!(
            (page.total, page.blocks.len(), page.next_offset),
            (21, 20, Some(20))
        );
        let last = dom.article(20, 20).unwrap();
        assert_eq!((last.offset, last.next_offset), (20, None));
        assert_eq!(blocks(&last), [("p", "Last")]);
        assert!(dom.article(21, 20).unwrap().blocks.is_empty());
        assert!(dom.article(usize::MAX, 20).is_err());
        assert!(dom.article(0, 0).is_err());
        assert!(dom.article(0, 21).is_err());
    }
}
