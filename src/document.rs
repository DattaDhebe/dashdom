//! A page owns a single mutable html5ever tree. References point to nodes,
//! never to offsets in the latest query results.
mod article;
mod auxiliary;
mod forms;
mod history;
mod incremental;
mod overview;
pub(crate) use history::{location_fields, History};
mod select;
mod semantics;
mod shadow_actions;
mod slots;
mod structure;
mod styles;
mod table;
mod text;
mod tree;
mod web_url;

pub use article::{ArticleBlock, ArticleLink, ArticlePage};
pub use overview::{Overview, Product};
pub use semantics::{Control, ControlPage};
pub use table::TablePage;
pub use text::TextPage;

use ego_tree::NodeId;
use html5ever::{Attribute, LocalName, QualName};
use scraper::{
    node::{Comment, Element, Text},
    ElementRef, Html, Node, Selector,
};
use serde::Serialize;
use serde_json::{json, Value};
use std::{collections::HashMap, sync::LazyLock};
use url::Url;

use crate::security::{is_sensitive, redact_url};

pub(crate) struct CrawlRelation<'a> {
    pub href: &'a str,
    pub next: bool,
    pub canonical: bool,
}

// Only fixed browser queries are cached globally.
static INTERACTIVE: LazyLock<Selector> = LazyLock::new(|| {
    Selector::parse("a[href],button,input:not([type=hidden]),textarea,select,[role=button]")
        .unwrap()
});
static SCRIPT: LazyLock<Selector> = LazyLock::new(|| Selector::parse("script").unwrap());
static OPTION: LazyLock<Selector> =
    LazyLock::new(|| Selector::parse("option:not([disabled])").unwrap());
static TITLE: LazyLock<Selector> = LazyLock::new(|| Selector::parse("title").unwrap());
static BODY: LazyLock<Selector> = LazyLock::new(|| Selector::parse("body").unwrap());
const MAX_NODES: usize = 100_000;
const MAX_WRITES: usize = 4 * 1024 * 1024;
const MAX_INTERACTIVE_ELEMENTS: usize = 100;
const MAX_EXTRACTED_ELEMENTS: usize = 100;
const MAX_URL_BYTES: usize = 16 * 1024;

#[derive(Debug, Serialize, Clone)]
pub struct PageSnapshot {
    pub url: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub lang: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub dir: Option<String>,
    pub status: u16,
    pub revision: u64,
    pub title: String,
    pub text: String,
    pub elements: Vec<InteractiveElement>,
}

#[derive(Debug, Serialize, Clone, PartialEq)]
pub struct InteractiveElement {
    pub reference: String,
    pub tag: String,
    pub text: String,
    pub href: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub name: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub value: Option<String>,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub options: Vec<SelectOption>,
}

#[derive(Debug, Serialize, Clone, PartialEq)]
pub struct SelectOption {
    pub label: String,
    pub value: String,
}

#[derive(Debug, Serialize)]
pub struct ExtractedElement {
    pub tag: String,
    pub text: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub reference: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub href: Option<String>,
}

pub(crate) struct Dom {
    pub(crate) history: History,
    // Sticky per document so a route change followed by a return to the
    // initial URL cannot look like an in-place observation.
    pub(crate) history_changed: bool,
    pub(crate) content: crate::content_policy::Policy,
    html: Html,
    // A relative base stays resolved across same-document history changes.
    base: Option<(NodeId, Url)>,
    // Skip subtree scans on moves in documents that have never had a base.
    has_base_elements: bool,
    // The script installer can skip the initial frame walk on ordinary pages.
    pub(crate) has_inline_frames: bool,
    nodes: Vec<NodeId>,
    templates: tree::HostFragments,
    shadows: tree::HostFragments,
    shadow_references: shadow_actions::References,
    documents: auxiliary::Documents,
    indices: HashMap<NodeId, usize>,
    pub(crate) generation: u64,
    pub revision: u64,
    budget: usize,
    forms: std::sync::OnceLock<forms::Forms>,
    root_styles: std::sync::OnceLock<Box<styles::Properties>>,
    // User edits and script property writes leave the HTML default intact.
    dirty_values: HashMap<NodeId, String>,
    checked: HashMap<usize, bool>,
    selected: HashMap<usize, bool>,
    focused: Option<usize>,
    modal_dialogs: Vec<NodeId>,
    pub url: Url,
    pub status: u16,
}

pub(crate) fn selector(input: &str) -> Result<Selector, String> {
    if input.len() > 1024 || input.matches('(').count() > 16 {
        return Err("selector complexity limit exceeded".into());
    }
    Selector::parse(input).map_err(|_| "invalid CSS selector".to_owned())
}

impl Dom {
    pub fn new(
        url: Url,
        status: u16,
        source: impl AsRef<str>,
        generation: u64,
    ) -> Result<Self, String> {
        // Release owned response buffers before indexing elements and controls.
        let html = incremental::parse(source)?;
        Ok(Self::from_tree(url, status, html, generation))
    }

    fn from_tree(url: Url, status: u16, html: Html, generation: u64) -> Self {
        // Size both handle tables from the parsed arena. Text and comments
        // acquire handles lazily. Most documents have no template fragments
        // and can skip the separate walk to detach them.
        let mut elements = 0;
        let mut has_fragments = false;
        for node in html.tree.nodes() {
            match node.value() {
                Node::Element(_) => elements += 1,
                Node::Fragment => has_fragments = true,
                _ => {}
            }
        }
        let mut dom = Self {
            history: History::default(),
            history_changed: false,
            content: Default::default(),
            html,
            base: None,
            has_base_elements: false,
            has_inline_frames: false,
            nodes: Vec::with_capacity(elements),
            templates: Default::default(),
            shadows: Default::default(),
            shadow_references: Default::default(),
            documents: Default::default(),
            indices: HashMap::with_capacity(elements),
            generation,
            revision: generation.saturating_mul(1_000_000),
            budget: MAX_WRITES,
            forms: Default::default(),
            root_styles: Default::default(),
            dirty_values: HashMap::new(),
            checked: HashMap::new(),
            selected: HashMap::new(),
            focused: None,
            modal_dialogs: Vec::new(),
            url,
            status,
        };
        // Number controls first, but choose the first base in tree order.
        let mut index = |el: ElementRef<'_>| {
            dom.indices.entry(el.id()).or_insert_with(|| {
                dom.nodes.push(el.id());
                dom.nodes.len() - 1
            });
        };
        dom.html.select(&INTERACTIVE).for_each(&mut index);
        for el in dom.html.root_element().descendent_elements() {
            index(el);
            dom.has_inline_frames |= Self::is_inline_frame(el);
            if el.value().name() == "base" {
                dom.has_base_elements = true;
                if dom.base.is_none() && Self::is_base(&el) {
                    dom.base = Some(Self::resolve_base(&dom.url, el));
                }
            }
        }
        if has_fragments {
            dom.detach_initial_templates();
        }
        dom
    }

    fn element(&self, index: usize) -> Result<ElementRef<'_>, String> {
        self.nodes
            .get(index)
            .and_then(|id| self.html.tree.get(*id))
            .and_then(ElementRef::wrap)
            .ok_or_else(|| "unknown node".to_owned())
    }

    // Parsed text and comment nodes get handles only when JS traverses them.
    // Element-only queries retain their compact handles and original numbering.
    fn node_handle(&mut self, id: NodeId) -> (usize, u8) {
        let kind = match self.html.tree.get(id).unwrap().value() {
            Node::Document => 9,
            Node::Doctype(_) => 10,
            Node::Text(_) => 3,
            Node::Fragment => 11,
            Node::Comment(_) => 8,
            _ => 1,
        };
        let index = self.indices.entry(id).or_insert_with(|| {
            self.nodes.push(id);
            self.nodes.len() - 1
        });
        (*index, kind)
    }

    pub fn reference(&self, reference: &str) -> Result<usize, String> {
        self.resolve_reference(reference, false, false)
    }

    pub(crate) fn click_reference(&self, reference: &str) -> Result<usize, String> {
        self.resolve_reference(reference, false, true)
    }

    pub fn focusable_reference(&self, reference: &str) -> Result<usize, String> {
        self.resolve_reference(reference, true, false)
    }

    pub fn focus_reference(&self) -> Option<String> {
        self.active()
            // MCP references belong to the document's own tree.
            .filter(|&index| self.element(index).is_ok_and(|el| self.in_active_tree(el)))
            .map(|index| format!("g{}-e{}", self.generation, index))
    }

    fn resolve_reference(
        &self,
        reference: &str,
        focus: bool,
        click: bool,
    ) -> Result<usize, String> {
        let stale = "element reference is stale or invalid";
        let ordinary = reference.strip_prefix(&format!("g{}-e", self.generation));
        let index = match ordinary {
            Some(suffix) => suffix.parse().map_err(|_| stale)?,
            None => self.shadow_reference_index(reference).ok_or(stale)?,
        };
        let element = self.element(index).map_err(|_| stale)?;
        if (ordinary.is_some() && !self.in_active_tree(element))
            || !self.in_modal_scope(element)
            || !(INTERACTIVE.matches(&element)
                || (focus && self.can_focus(element))
                || (click
                    && element.value().name() == "label"
                    && element.value().name.ns == html5ever::ns!(html)))
        {
            return Err(stale.into());
        }
        Ok(index)
    }

    pub fn link(&self, index: usize) -> Result<String, String> {
        let el = self.element(index)?;
        if el.value().name() != "a" {
            return Err("expected a link".into());
        }
        el.attr("href")
            .map(str::to_owned)
            .ok_or_else(|| "missing destination".into())
    }

    pub fn has_click_handler(&self, index: usize) -> bool {
        self.element(index).is_ok_and(|el| {
            std::iter::once(el)
                .chain(el.ancestors().filter_map(ElementRef::wrap))
                .any(|node| node.attr("onclick").is_some())
        })
    }

    pub(crate) fn apply_policy(&mut self, mut policy: crate::content_policy::Policy) {
        // Parse before scheduling scripts. Meta restrictions apply to the whole document.
        for el in self.html.root_element().descendent_elements() {
            if el.value().name() == "meta"
                && el
                    .attr("http-equiv")
                    .is_some_and(|s| s.eq_ignore_ascii_case("content-security-policy"))
                && el
                    .parent()
                    .and_then(ElementRef::wrap)
                    .is_some_and(|e| e.value().name() == "head")
            {
                if let Some(value) = el.attr("content") {
                    policy.add(value);
                }
            }
        }
        self.content = policy;
        self.root_styles.take();
    }

    pub(crate) fn scripts(&self, limit: usize) -> Option<Vec<crate::script::Source>> {
        let mut sources = Vec::new();
        let mut blocked = false;
        for (kind, el) in self.eligible_scripts(&mut blocked) {
            if sources.len() == limit {
                return None;
            }
            let src = el.attr("src").map(str::to_owned);
            let code = if src.is_none() {
                el.text().collect()
            } else {
                String::new()
            };
            let element =
                (kind == crate::script::Kind::Classic).then(|| crate::script::ClassicElement {
                    index: self.indices[&el.id()],
                    parser_blocking: src.is_none()
                        || (el.attr("async").is_none() && el.attr("defer").is_none()),
                });
            sources.push(crate::script::Source {
                kind,
                src,
                code,
                element,
            });
        }
        Some(sources)
    }

    /// Count the same candidates as the loader without copying their source
    /// text into the static control. One extra candidate signals overflow.
    pub(crate) fn script_candidates(&self, limit: usize) -> (usize, bool) {
        let mut blocked = false;
        let count = self.eligible_scripts(&mut blocked).take(limit + 1).count();
        (count, blocked)
    }

    fn eligible_scripts<'a>(
        &'a self,
        blocked: &'a mut bool,
    ) -> impl Iterator<Item = (crate::script::Kind, ElementRef<'a>)> + 'a {
        use crate::script::Kind;
        let mut seen_module = false;
        self.html
            .root_element()
            .select(&SCRIPT)
            .filter_map(move |el| {
                let kind = el.attr("type").unwrap_or("").trim().to_ascii_lowercase();
                let kind = match kind.as_str() {
                    "module" => Kind::Module,
                    "importmap" if !seen_module && el.attr("src").is_none() => Kind::ImportMap,
                    "" | "text/javascript" | "application/javascript" => Kind::Classic,
                    _ => return None,
                };
                if kind == Kind::Classic && el.attr("nomodule").is_some() {
                    return None;
                }
                if el
                    .ancestors()
                    .filter_map(ElementRef::wrap)
                    .any(|e| e.value().name() == "template")
                {
                    return None;
                }
                if let Some(path) = el.attr("src") {
                    if self.resolve_url(path).is_ok_and(|url| {
                        !self.content.request(
                            crate::content_policy::Destination::Script,
                            &self.url,
                            &url,
                        )
                    }) {
                        *blocked = true;
                        return None;
                    }
                } else if !self.content.inline(el.attr("nonce"), false) {
                    *blocked = true;
                    return None;
                }
                seen_module |= kind == Kind::Module;
                Some((kind, el))
            })
    }

    fn is_base(el: &ElementRef<'_>) -> bool {
        el.value().name() == "base"
            && el.value().name.ns == html5ever::ns!(html)
            && el.attr("href").is_some()
            && !el
                .ancestors()
                .filter_map(ElementRef::wrap)
                .any(|a| a.value().name() == "template")
    }

    fn resolve_base(document: &Url, el: ElementRef<'_>) -> (NodeId, Url) {
        // Even an invalid first href prevents later bases from taking effect.
        let url = el
            .attr("href")
            .filter(|href| href.len() <= MAX_URL_BYTES)
            .and_then(|href| document.join(href).ok())
            .filter(|url| {
                matches!(url.scheme(), "http" | "https") && url.as_str().len() <= MAX_URL_BYTES
            })
            .unwrap_or_else(|| document.clone());
        (el.id(), url)
    }

    fn contains_base(&self, root: NodeId) -> bool {
        self.base.as_ref().is_some_and(|(id, _)| {
            *id == root
                || self
                    .html
                    .tree
                    .get(*id)
                    .unwrap()
                    .ancestors()
                    .any(|a| a.id() == root)
        })
    }

    fn refresh_base(&mut self, edited: Option<NodeId>) {
        let first = self
            .html
            .root_element()
            .descendent_elements()
            .find(Self::is_base);
        if let Some(el) = first {
            if edited != Some(el.id()) && self.base.as_ref().is_some_and(|(id, _)| *id == el.id()) {
                return;
            }
        }
        self.base = first.map(|el| Self::resolve_base(&self.url, el));
    }

    pub(crate) fn base_url(&self) -> &Url {
        self.base
            .as_ref()
            .filter(|(_, url)| {
                self.content
                    .request(crate::content_policy::Destination::Base, &self.url, url)
            })
            .map_or(&self.url, |(_, url)| url)
    }

    // Never follow a display URL, which may have been clipped or redacted.
    pub(crate) fn crawl_links(&self) -> impl Iterator<Item = &str> {
        self.crawl_elements(false).filter_map(|el| el.attr("href"))
    }

    pub(crate) fn crawl_relations(
        &self,
        pagination: bool,
        canonical: bool,
    ) -> impl Iterator<Item = CrawlRelation<'_>> {
        self.crawl_elements(true).filter_map(move |el| {
            if el.value().name.ns != html5ever::ns!(html) {
                return None;
            }
            let rel = el.attr("rel")?;
            let has = |name: &str| {
                rel.split_ascii_whitespace()
                    .any(|s| s.eq_ignore_ascii_case(name))
            };
            let next = pagination && has("next");
            let canonical = canonical && el.value().name() == "link" && has("canonical");
            (next || canonical).then(|| CrawlRelation {
                // An incomplete canonical declaration makes a second one ambiguous.
                href: el.attr("href").unwrap_or_default(),
                next,
                canonical,
            })
        })
    }

    pub(crate) fn crawl_data_scripts(&self) -> impl Iterator<Item = ElementRef<'_>> {
        self.crawl_nodes().filter(|el| {
            el.value().name() == "script"
                && el.value().name.ns == html5ever::ns!(html)
                && el.attr("src").is_none()
        })
    }

    fn crawl_nodes(&self) -> impl Iterator<Item = ElementRef<'_>> {
        use ego_tree::iter::Edge;
        let mut template = None;
        self.html.root_element().traverse().filter_map(move |edge| {
            let node = match edge {
                Edge::Close(node) => {
                    if template == Some(node.id()) {
                        template = None;
                    }
                    return None;
                }
                Edge::Open(node) if template.is_none() => node,
                _ => return None,
            };
            let el = ElementRef::wrap(node)?;
            if el.value().name() == "template" {
                template = Some(node.id());
            }
            Some(el)
        })
    }

    fn crawl_elements(&self, include_links: bool) -> impl Iterator<Item = ElementRef<'_>> {
        self.crawl_nodes().filter(move |el| {
            (el.value().name() == "a" || (include_links && el.value().name() == "link"))
                && !el.attr("rel").is_some_and(|rel| {
                    rel.split_ascii_whitespace()
                        .any(|s| s.eq_ignore_ascii_case("nofollow"))
                })
        })
    }

    pub(crate) fn resolve_url(&self, input: &str) -> Result<Url, &'static str> {
        Self::resolve_at(self.base_url(), input)
    }

    fn resolve_at(base: &Url, input: &str) -> Result<Url, &'static str> {
        if input.len() > MAX_URL_BYTES {
            return Err("URL too long");
        }
        let url = base.join(input).map_err(|_| "invalid URL")?;
        if url.as_str().len() > MAX_URL_BYTES {
            return Err("URL too long");
        }
        Ok(url)
    }

    fn href_base(&self, el: ElementRef<'_>) -> &Url {
        if el.value().name() == "base" {
            &self.url
        } else {
            self.base_url()
        }
    }

    fn href(&self, el: ElementRef<'_>) -> Option<String> {
        Self::resolve_href(self.href_base(el), el)
    }

    fn resolve_href(base: &Url, el: ElementRef<'_>) -> Option<String> {
        el.attr("href")
            .and_then(|h| base.join(h).ok())
            .filter(|u| {
                matches!(u.scheme(), "http" | "https")
                    && u.username().is_empty()
                    && u.password().is_none()
            })
            .map(|u| truncate(&redact_url(&u), 2048))
    }

    fn id(&self, el: ElementRef<'_>) -> String {
        format!("g{}-e{}", self.generation, self.indices[&el.id()])
    }

    pub fn snapshot(&self) -> PageSnapshot {
        let first = |s: &Selector, limit| {
            self.html
                .root_element()
                .select(s)
                .next()
                .map(|e| visible_text(e, limit))
                .unwrap_or_default()
        };
        let elements = self
            .html
            .root_element()
            .select(&INTERACTIVE)
            .filter(|el| {
                self.in_modal_scope(*el)
                    && !el
                        .ancestors()
                        .filter_map(ElementRef::wrap)
                        .any(closed_dialog)
            })
            .take(MAX_INTERACTIVE_ELEMENTS)
            .map(|el| {
                let tag = el.value().name();
                let sensitive = el
                    .attr("type")
                    .is_some_and(|t| t.eq_ignore_ascii_case("password"))
                    || ["name", "id", "autocomplete"]
                        .iter()
                        .any(|a| el.attr(a).is_some_and(is_sensitive));
                let editable = matches!(tag, "input" | "select" | "textarea");
                let value = if !editable || sensitive {
                    None
                } else if tag == "select" {
                    self.select_snapshot_value(el)
                } else {
                    self.field_value(el).map(|v| truncate(v, 256))
                };
                let options = if tag == "select" && !sensitive {
                    el.select(&OPTION)
                        .filter(|opt| !select::disabled(*opt))
                        .take(20)
                        .map(|opt| {
                            let label = visible_text(opt, 128);
                            let value = truncate(opt.attr("value").unwrap_or(&label), 128);
                            SelectOption { label, value }
                        })
                        .collect()
                } else {
                    Vec::new()
                };
                InteractiveElement {
                    reference: self.id(el),
                    tag: tag.into(),
                    text: visible_text(el, 1000),
                    href: self.href(el),
                    value,
                    options,
                    name: el
                        .attr("aria-label")
                        .or_else(|| el.attr("name"))
                        .or_else(|| el.attr("id"))
                        .map(|v| truncate(v, 256)),
                }
            })
            .collect();
        PageSnapshot {
            url: redact_url(&self.url),
            lang: self
                .html
                .root_element()
                .attr("lang")
                .map(|v| truncate(v, 64)),
            dir: self.html.root_element().attr("dir").map(|v| truncate(v, 8)),
            status: self.status,
            revision: self.revision,
            title: first(&TITLE, 512),
            text: first(&BODY, 4000),
            elements,
        }
    }

    pub fn matches(&self, selector: &Selector, text: Option<&str>) -> bool {
        self.html
            .root_element()
            .descendent_elements()
            .filter(|el| selector.matches(el))
            .any(|el| text.is_none_or(|t| visible_text(el, 4000).contains(t)))
    }

    pub(crate) fn matches_exact_text(&self, selector: &Selector, text: &str) -> bool {
        let mut matches = self
            .html
            .root_element()
            .descendent_elements()
            .filter(|el| selector.matches(el));
        // Keep one character beyond the longest accepted expectation. A
        // truncated prefix must never count as a complete answer.
        matches
            .next()
            .is_some_and(|el| matches.next().is_none() && visible_text(el, 4001) == text)
    }

    fn extract_with<T>(
        &self,
        selector: &Selector,
        limit: usize,
        project: impl Fn(ElementRef<'_>) -> T,
    ) -> Vec<T> {
        self.html
            .root_element()
            .descendent_elements()
            .filter(|el| selector.matches(el))
            .take(limit.clamp(1, MAX_EXTRACTED_ELEMENTS))
            .map(project)
            .collect()
    }

    pub(crate) fn extract_texts(&self, selector: &Selector, limit: usize) -> Vec<String> {
        self.extract_with(selector, limit, |el| visible_text(el, 1000))
    }

    pub fn extract(&self, css: &str, limit: usize) -> Result<Vec<ExtractedElement>, String> {
        let selector = selector(css)?;
        Ok(self.extract_with(&selector, limit, |el| ExtractedElement {
            tag: el.value().name().into(),
            text: visible_text(el, 1000),
            reference: INTERACTIVE.matches(&el).then(|| self.id(el)),
            href: self.href(el),
        }))
    }

    // Match the reader's body text exclusions even for an ancestor of a field.
    pub(crate) fn reader_extract(
        &self,
        css: &str,
        limit: usize,
    ) -> Result<Vec<ExtractedElement>, String> {
        Ok(
            self.extract_with(&selector(css)?, limit, |el| ExtractedElement {
                tag: el.value().name().into(),
                text: filtered_text(el, 1000, |e| {
                    matches!(e.value().name(), "textarea" | "input")
                        || semantics::hidden_by_markup(e)
                }),
                reference: None,
                href: self.href(el),
            }),
        )
    }

    fn charge(&mut self, cost: usize) -> Result<(), String> {
        self.budget = self
            .budget
            .checked_sub(cost + 128)
            .ok_or("document mutation limit exceeded")?;
        self.revision = self.revision.saturating_add(1);
        self.forms.take();
        self.root_styles.take();
        Ok(())
    }

    // Operations are deliberately limited to this tree. A JS handle can
    // never select a different page or read the network/session registry.
    pub fn call(&mut self, op: &str, index: i32, key: &str, value: &str) -> Result<Value, String> {
        match op {
            "rootStyle" => return Ok(self.root_style(index, key)),
            "historyState" => return Ok(json!(self.history.state())),
            "historyLength" => return Ok(json!(self.history.len())),
            "scrollRestoration" => return self.scroll_restoration(key),
            "pushState" | "replaceState" => {
                return self.change_state(key, value, op == "replaceState")
            }
            "traverse" => return self.traverse_history(index as isize),
            "fragment" | "replaceFragment" => return self.fragment(key, op == "replaceFragment"),
            "baseURI" if index == -1 => return Ok(json!(self.base_url().as_str())),
            "parseHTML" => return self.create_document(key, value == "blank"),
            "contextFragment" => return self.context_fragment(index, key),
            "documentChildren" => return self.document_children(index),
            "compatMode" => {
                let quirks = self.html.quirks_mode == html5ever::tree_builder::Quirks;
                return Ok(json!(if quirks { "BackCompat" } else { "CSS1Compat" }));
            }
            "parseURL" | "setURL" => return web_url::operation(op, key, value),
            "resolveURL" => return Ok(json!(self.resolve_url(key)?.as_str())),
            "active" => return Ok(json!(self.active())),
            "topModal" => return Ok(json!(self.modal_dialogs.last().map(|id| self.indices[id]))),
            "compareDocumentPosition" => {
                let other = key.parse().map_err(|_| "invalid node handle")?;
                return Ok(json!(self.document_position(index, other)?));
            }
            "customCandidates" => return self.element_candidates(index, key == "children", value),
            "frameCandidates" => return self.element_candidates(index, false, "iframe"),
            "query" | "all" | "byId" | "byTag" | "byClass" => {
                return self.query_nodes(index, op, key);
            }
            "createFragment" | "createComment" => {
                self.charge(key.len())?;
                let node = if op == "createFragment" {
                    Node::Fragment
                } else {
                    Node::Comment(Comment {
                        comment: key.into(),
                    })
                };
                let id = self.html.tree.orphan(node).id();
                self.set_owner(id, index)?;
                return Ok(json!(self.node_handle(id)));
            }
            "createText" => {
                self.charge(key.len())?;
                let id = self
                    .html
                    .tree
                    .orphan(Node::Text(Text { text: key.into() }))
                    .id();
                self.set_owner(id, index)?;
                return Ok(json!(self.node_handle(id)));
            }
            "create" | "createNS" => {
                let html = op == "create";
                let namespace = match (html, value) {
                    (true, _) => html5ever::ns!(html),
                    (false, "http://www.w3.org/2000/svg") => html5ever::ns!(svg),
                    (false, "http://www.w3.org/1998/Math/MathML") => html5ever::ns!(mathml),
                    _ => return Err("unsupported element namespace".into()),
                };
                if !valid_name(key)
                    || (!html
                        && (key.contains(':')
                            || !matches!(key.as_bytes()[0], b'a'..=b'z' | b'A'..=b'Z' | b'_')))
                {
                    return Err("invalid tag".into());
                }
                let extra = if html && key.eq_ignore_ascii_case("template") {
                    128
                } else {
                    0
                };
                self.charge(key.len() + extra)?;
                let name = QualName::new(
                    None,
                    namespace,
                    if html {
                        LocalName::from(key.to_ascii_lowercase())
                    } else {
                        LocalName::from(key)
                    },
                );
                self.has_base_elements |= html && name.local.as_ref() == "base";
                let id = self
                    .html
                    .tree
                    .orphan(Node::Element(Element::new(name, vec![])))
                    .id();
                self.set_owner(id, index)?;
                if extra > 0 {
                    self.template_content(id)?;
                }
                return Ok(json!(self.node_handle(id).0));
            }
            _ => {}
        }
        let id = *self.nodes.get(index as usize).ok_or("unknown node")?;
        let current = self.html.tree.get(id).unwrap();
        match op {
            "frameDocument" => return self.frame_document(id),
            "frameWrite" => return self.frame_write(id, key, value),
            "owner" => {
                return Ok(json!(self
                    .auxiliary_owner(id)
                    .map(|root| self.indices[&root])))
            }
            "setOwner" => {
                self.set_owner(id, key.parse().map_err(|_| "invalid owner")?)?;
                return Ok(Value::Null);
            }
            "baseURI" => return Ok(json!(self.node_base(id, false).as_str())),
            "doctype" => {
                let kind = current.value().as_doctype().ok_or("expected doctype")?;
                return Ok(json!([kind.name(), kind.public_id(), kind.system_id()]));
            }
            // Observation follows the actual tree. Do not cross a shadow root
            // or template fragment into its host. Document uses handle -1.
            "mutationPath" => {
                let mut path = vec![index];
                for (depth, ancestor) in current.ancestors().enumerate() {
                    if depth >= 1024 {
                        return Err("mutation observation depth limit exceeded".into());
                    }
                    if ancestor.id() == self.html.tree.root().id() {
                        path.push(-1);
                    } else if let Some(handle) = self.indices.get(&ancestor.id()) {
                        path.push(*handle as i32);
                    }
                }
                return Ok(json!(path));
            }
            "mutationOld" => {
                let old = match current.value() {
                    Node::Text(text) => Some(text.text.as_ref()),
                    Node::Comment(comment) => Some(comment.comment.as_ref()),
                    Node::Element(element) => element.attr(key),
                    _ => return Err("invalid observation target".into()),
                };
                if value == "exists" {
                    return Ok(json!(old.is_some()));
                }
                if old.is_some_and(|s| s.len() > 64 * 1024) {
                    return Err("mutation old value limit exceeded".into());
                }
                return Ok(json!(old));
            }
            "parent" => {
                let parent = current
                    .parent()
                    .filter(|n| n.id() != self.html.tree.root().id())
                    .map(|n| n.id());
                return Ok(json!(parent.map(|id| self.node_handle(id))));
            }
            "attachShadow" => {
                let root = self.attach_shadow(id, key)?;
                return Ok(json!(root.map(|root| self.node_handle(root).0)));
            }
            "shadowHost" => {
                return Ok(json!(self.shadows.host(id).map(|host| self.indices[&host])));
            }
            "html" if current.value().is_fragment() => {
                return self.serialize_shadow(id).map(Value::String);
            }
            "clone" => {
                let copy = self.clone_node(id, key == "true")?;
                let owner = self.auxiliary_owner(id);
                self.remember_owner(copy, owner);
                return Ok(json!(self.node_handle(copy)));
            }
            "content" => {
                let fragment = self.template_content(id)?;
                return Ok(json!(self.node_handle(fragment)));
            }
            "editChildren" | "append" | "prepend" | "before" | "replaceChild" => {
                self.edit_children(id, op, key, value)?;
                return Ok(Value::Null);
            }
            "children" => {
                let ids: Vec<_> = current
                    .children()
                    .filter(|n| n.value().is_element())
                    .map(|n| self.indices[&n.id()])
                    .collect();
                return Ok(json!(ids));
            }
            "text" if current.value().is_fragment() => {
                return Ok(json!(current
                    .descendants()
                    .filter_map(|n| n.value().as_text())
                    .map(|t| t.text.as_ref())
                    .collect::<String>()));
            }
            "setText" | "setHtml" => {
                self.set_contents(id, op, key)?;
                return Ok(Value::Null);
            }
            "connected" => return Ok(json!(self.connected_to_document(id, key == "any"))),
            // The parser's insertion point can precede a text or comment node.
            // Sibling fragments use their parent as the parsing context.
            "adjacent" => {
                let context = match key {
                    "beforeend" | "afterbegin" => Some(current),
                    "beforebegin" | "afterend" => current.parent(),
                    _ => None,
                }
                .ok_or("invalid insertion position")?;
                let fragment = self.prepare_fragment(Some(context.id()), value, true)?;
                self.insert_fragment(id, key, fragment);
                return Ok(Value::Null);
            }
            "firstChild"
            | "lastChild"
            | "previousSibling"
            | "nextSibling"
            | "previousElementSibling"
            | "nextElementSibling" => {
                let target = match op {
                    "firstChild" => current.first_child(),
                    "lastChild" => current.last_child(),
                    "previousSibling" => current.prev_sibling(),
                    "previousElementSibling" => {
                        current.prev_siblings().find(|n| n.value().is_element())
                    }
                    "nextElementSibling" => {
                        current.next_siblings().find(|n| n.value().is_element())
                    }
                    _ => current.next_sibling(),
                };
                let child = target.map(|n| n.id());
                return Ok(json!(child.map(|id| self.node_handle(id))));
            }
            "childNodes" | "mutationChildren" => {
                let limit = if op == "mutationChildren" {
                    4096
                } else {
                    usize::MAX
                };
                let children: Vec<_> = current
                    .children()
                    .take(limit.saturating_add(1))
                    .map(|n| n.id())
                    .collect();
                if children.len() > limit {
                    return Err("mutation child list limit exceeded".into());
                }
                return Ok(json!(children
                    .into_iter()
                    .map(|id| self.node_handle(id))
                    .collect::<Vec<_>>()));
            }
            "data" => {
                return match current.value() {
                    Node::Text(text) => Ok(json!(text.text.as_ref())),
                    Node::Comment(comment) => Ok(json!(comment.comment.as_ref())),
                    _ => Err("expected character data".into()),
                }
            }
            "setData" => {
                let replacement = match current.value() {
                    Node::Text(_) => Node::Text(Text { text: key.into() }),
                    Node::Comment(_) => Node::Comment(Comment {
                        comment: key.into(),
                    }),
                    _ => return Err("expected character data".into()),
                };
                self.charge(key.len())?;
                *self.html.tree.get_mut(id).unwrap().value() = replacement;
                return Ok(Value::Null);
            }
            "remove" => {
                if id == self.html.root_element().id() {
                    return Err("cannot remove document root".into());
                }
                self.charge(0)?;
                self.clear_removed_state(|node| node == id, None);
                let removed_base = self.contains_base(id);
                let owner = self.auxiliary_owner(id);
                self.remember_owner(id, owner);
                self.html.tree.get_mut(id).unwrap().detach();
                if removed_base {
                    self.refresh_base(None);
                }
                return Ok(Value::Null);
            }
            _ => {}
        }
        let el = ElementRef::wrap(current).ok_or("expected element")?;
        match op {
            "form" => return Ok(json!(self.forms().owner(index as usize))),
            "fields" => return Ok(json!(self.forms().fields(index as usize)?)),
            "resetForm" => return Ok(json!(self.reset_form(index as usize)?)),
            "fieldValue" => return Ok(json!(self.field_value(el))),
            "reflectsValue" => {
                return Ok(json!(
                    el.value().name() == "input"
                        && forms::reflects_value(el.attr("type").unwrap_or(""))
                ))
            }
            "setFieldValue" => {
                if el.value().name() == "input"
                    && forms::reflects_value(el.attr("type").unwrap_or(""))
                {
                    return self.call("set", index, "value", key);
                }
                if !matches!(el.value().name(), "input" | "textarea") {
                    return Err("expected a form field".into());
                }
                self.charge(key.len() + "value".len())?;
                self.dirty_values.insert(id, key.to_owned());
            }
            "checked" => return Ok(json!(self.is_checked(el))),
            "setChecked" => self.set_checked(index as usize, key == "true")?,
            "checkedPeer" => return Ok(json!(self.forms().selected(index as usize))),
            "radioMissing" => return Ok(json!(self.radio_missing(el))),
            "selectMissing" => return Ok(json!(self.select_missing(el)?)),
            "optionValue" => return Ok(json!(select::value(el))),
            "selected" => return Ok(json!(self.option_selected(el)?)),
            "setSelected" => self.set_option_selected(index as usize, key == "true")?,
            "options" => return self.option_list(el, key),
            "selectIndex" | "selectValue" => self.set_select(index as usize, op, key)?,
            "canSelect" => {
                return Ok(json!(self
                    .validate_selection(index as usize, &[key.to_owned()])
                    .is_ok()))
            }
            "select" => {
                let values: Vec<String> =
                    serde_json::from_str(key).map_err(|_| "invalid selection")?;
                return Ok(json!(self.select_values(index as usize, &values)?));
            }
            "focusable" => return Ok(json!(self.can_focus(el))),
            "isModal" => return Ok(json!(self.modal_dialogs.contains(&id))),
            "setModal" => {
                let show = key == "true";
                if el.value().name() != "dialog"
                    || (show && (el.attr("open").is_none() || !self.is_connected(id)))
                {
                    return Err("invalid modal dialog".into());
                }
                if show != self.modal_dialogs.contains(&id) {
                    self.charge(0)?;
                    if show {
                        self.modal_dialogs.push(id);
                    } else {
                        self.modal_dialogs.retain(|dialog| *dialog != id);
                    }
                }
            }
            "selectionChanged" => self.charge(0)?,
            "customValidity" => self.charge(key.len())?,
            "fieldDisabled" => return Ok(json!(self.field_disabled(el)?)),
            "focus" => {
                let next = (key == "true").then_some(index as usize);
                if next.is_some() && !self.can_focus(el) {
                    return Err("control cannot be focused".into());
                }
                if self.focused != next {
                    self.charge(0)?;
                    self.focused = next;
                }
            }
            "step" => return Ok(json!(self.focus_step(el, key)?)),
            "tag" => return Ok(json!(el.value().name())),
            "text" => return Ok(json!(el.text().collect::<String>())),
            "html" | "outerHtml" => {
                return Ok(json!(self.serialize_element(el, op == "outerHtml")))
            }
            "attr" => return Ok(json!(el.attr(key))),
            "src" | "action" => {
                let raw = el.attr(op);
                if op == "action" && el.value().name() == "form" && raw.is_none_or(str::is_empty) {
                    return Ok(json!(self.node_base(id, true).as_str()));
                }
                let Some(raw) = raw else { return Ok(json!("")) };
                return Ok(match Self::resolve_at(&self.node_base(id, false), raw) {
                    Ok(url) => json!(url.as_str()),
                    Err(_) => json!(raw),
                });
            }
            "href"
                if matches!(el.value().name(), "a" | "area")
                    && el.value().name.ns == html5ever::ns!(html) =>
            {
                // Resolve against the current base on every access. This is a
                // script-visible URL record, never an approved fetch target.
                let raw = el.attr("href");
                let fields = raw.and_then(|input| {
                    web_url::operation("parseURL", input, self.node_base(id, false).as_str()).ok()
                });
                if key == "fields" {
                    return Ok(fields.unwrap_or(Value::Null));
                }
                return Ok(match fields {
                    Some(mut fields) => fields["href"].take(),
                    None => json!(raw.unwrap_or_default()),
                });
            }
            "href" => {
                let raw = match (el.value().name(), el.attr("href")) {
                    ("base", href) => href.unwrap_or_default(),
                    ("a" | "area" | "link", Some(href)) => href,
                    (_, href) => return Ok(json!(href.unwrap_or_default())),
                };
                return Ok(
                    match self.node_base(id, el.value().name() == "base").join(raw) {
                        Ok(url) => json!(url.as_str()),
                        Err(_) => json!(raw),
                    },
                );
            }
            "tagInfo" => {
                let name = &el.value().name;
                return Ok(if let Some((root, mode)) = self.shadows.parsed_shadow(id) {
                    json!([name.local.as_ref(), self.indices[&root], mode])
                } else if name.ns == html5ever::ns!(html) {
                    json!(name.local.as_ref())
                } else {
                    json!([name.local.as_ref(), name.ns.as_ref()])
                });
            }
            "namespace" => return Ok(json!(el.value().name.ns.as_ref())),
            "attributes" => return Ok(json!(el.value().attrs().collect::<Vec<_>>())),
            "hasAttributes" => return Ok(json!(!el.value().attrs.is_empty())),
            "attributeNames" => {
                let names: Vec<_> = el
                    .value()
                    .attrs
                    .keys()
                    .map(|name| match &name.prefix {
                        Some(prefix) => format!("{prefix}:{}", name.local),
                        None => name.local.to_string(),
                    })
                    .collect();
                return Ok(json!(names));
            }
            "matches" => return Ok(json!(selector(key)?.matches(&el))),
            "set" | "unset" => {
                // Parsed HTML can include framework marker names such as
                // @click. Removing those does not create a new attribute.
                if op == "set" && !valid_name(key) {
                    return Err("invalid attribute".into());
                }
                // Rebuild the element to invalidate scraper's cached id/classes.
                let name = el.value().name.clone();
                let edits_base =
                    key == "href" && name.local.as_ref() == "base" && self.in_active_tree(el);
                let mut attrs = Vec::with_capacity(el.value().attrs.len());
                let mut found = false;
                for (n, v) in &el.value().attrs {
                    let matches = match &n.prefix {
                        None => n.local.as_ref() == key,
                        Some(prefix) => {
                            key.split_once(':') == Some((prefix.as_ref(), n.local.as_ref()))
                        }
                    };
                    if matches {
                        found = true;
                        if op == "unset" {
                            continue;
                        }
                    }
                    attrs.push(Attribute {
                        name: n.clone(),
                        value: if matches { value } else { v.as_ref() }.into(),
                    });
                }
                if op == "unset" && !found {
                    return Ok(Value::Null);
                }
                if op == "set" && !found {
                    attrs.push(Attribute {
                        name: QualName::new(None, html5ever::ns!(), LocalName::from(key)),
                        value: value.into(),
                    });
                }
                self.charge(key.len() + value.len())?;
                if op == "unset" && key == "open" {
                    self.modal_dialogs.retain(|dialog| *dialog != id);
                }
                if op == "set"
                    && key == "type"
                    && forms::reflects_value(value)
                    && name.local.as_ref() == "input"
                {
                    self.dirty_values.remove(&id);
                }
                *self.html.tree.get_mut(id).unwrap().value() =
                    Node::Element(Element::new(name, attrs));
                if edits_base {
                    self.refresh_base(Some(id));
                }
            }
            _ => return Err("unknown operation".into()),
        }
        Ok(Value::Null)
    }

    // A modal makes other controls inert without changing their attributes.
    fn in_modal_scope(&self, el: ElementRef<'_>) -> bool {
        let Some(&top) = self.modal_dialogs.last() else {
            return true;
        };
        let mut id = el.id();
        while id != top {
            let Some(parent) = self
                .html
                .tree
                .get(id)
                .unwrap()
                .parent()
                .map(|n| n.id())
                .or_else(|| self.shadows.host(id))
            else {
                return false;
            };
            id = parent;
        }
        true
    }

    // Ordinary insertion removes the old subtree before reattaching it.
    // Dropping focus here prevents reconnecting a node from restoring it.
    // Replacing a focused element's children leaves that element in place.
    fn clear_removed_state(&mut self, moved: impl Fn(NodeId) -> bool, replacing: Option<NodeId>) {
        let removed = |mut current: NodeId| loop {
            let parent = self
                .html
                .tree
                .get(current)
                .unwrap()
                .parent()
                .map(|n| n.id());
            // Replacing a host's light children leaves its shadow tree intact.
            if moved(current) || (parent.is_some() && parent == replacing) {
                return true;
            }
            let Some(next) = parent.or_else(|| self.shadows.host(current)) else {
                return false;
            };
            current = next;
        };
        if self.focused.is_some_and(|index| removed(self.nodes[index])) {
            self.focused = None;
        }
        self.modal_dialogs.retain(|id| !removed(*id));
    }

    // Range.createContextualFragment passes the start container. A text or
    // comment node inherits its parent's parsing context. An HTML html
    // element or a missing context instead uses a synthetic body.
    fn context_fragment(&mut self, index: i32, source: &str) -> Result<Value, String> {
        let id = if index == -1 {
            self.html.tree.root().id()
        } else {
            *self.nodes.get(index as usize).ok_or("unknown node")?
        };
        let start = self.html.tree.get(id).unwrap();
        let context = match start.value() {
            Node::Element(_) => Some(start),
            Node::Text(_) | Node::Comment(_) => start.parent(),
            _ => None,
        }
        .and_then(ElementRef::wrap)
        .filter(|el| el.value().name() != "html" || el.value().name.ns != html5ever::ns!(html))
        .map(|el| el.id());
        let owner = self.auxiliary_owner(id);
        let (root, _) = self.prepare_fragment(context, source, false)?;
        self.remember_owner(root, owner);
        Ok(json!(self.node_handle(root)))
    }

    // Complete all fallible parsing and budget checks before detaching a
    // single live child. A detached fragment has no effect on the active
    // document's revision, controls, script queue or base URL.
    fn prepare_fragment(
        &mut self,
        context: Option<NodeId>,
        source: &str,
        inserting: bool,
    ) -> Result<(NodeId, bool), String> {
        // Preserve element parsing contexts such as tables and textareas.
        // Direct children of a DocumentFragment use a body context for
        // sibling markup, but the actual insertion stays in the fragment.
        let name = match context.map(|id| self.html.tree.get(id).unwrap().value()) {
            Some(Node::Element(el)) => el.name.clone(),
            Some(Node::Fragment) | None => {
                QualName::new(None, html5ever::ns!(html), LocalName::from("body"))
            }
            _ => return Err("invalid insertion position".into()),
        };
        let overhead = if inserting { 256 } else { 128 };
        let available = self
            .budget
            .checked_sub(source.len() + overhead)
            .ok_or("document mutation limit exceeded")?;
        let parsed = incremental::fragment(name, source, available / 128)
            .map_err(|_| "document mutation limit exceeded")?;
        if parsed.tree.root().first_child().is_none() {
            return Err("empty fragment".into());
        }
        let cost = parsed.tree.nodes().len() * 128;
        if inserting {
            // Keep the existing separate markup and insertion charges.
            self.charge(source.len())?;
            self.charge(cost)?;
        } else {
            self.budget = available - cost;
        }
        let mut root = self.html.tree.extend_tree(parsed.tree);
        // Reuse the synthetic html wrapper as the fragment so its children
        // keep their order and no wrapper appears in queries or ancestry.
        let mut wrapper = root.first_child().unwrap();
        wrapper.detach();
        *wrapper.value() = Node::Fragment;
        let wrapper = wrapper.id();
        let fragment = self.html.tree.get(wrapper).unwrap();
        let mut adds_base = false;
        for node in fragment
            .descendants()
            .skip(1)
            .filter(|n| n.value().is_element())
        {
            adds_base |= ElementRef::wrap(node).is_some_and(|el| el.value().name() == "base");
            self.indices.insert(node.id(), self.nodes.len());
            self.nodes.push(node.id());
        }
        self.detach_template_contents(wrapper);
        self.has_base_elements |= adds_base;
        Ok((wrapper, adds_base))
    }

    fn insert_fragment(
        &mut self,
        destination: NodeId,
        position: &str,
        (fragment, adds_base): (NodeId, bool),
    ) {
        let mut children: Vec<_> = self
            .html
            .tree
            .get(fragment)
            .unwrap()
            .children()
            .map(|node| node.id())
            .collect();
        if matches!(position, "afterbegin" | "afterend") {
            children.reverse()
        }
        let mut target = self.html.tree.get_mut(destination).unwrap();
        for child in children {
            match position {
                "beforebegin" => target.insert_id_before(child),
                "afterend" => target.insert_id_after(child),
                "afterbegin" => target.prepend_id(child),
                _ => target.append_id(child),
            };
        }
        if adds_base {
            self.refresh_base(None);
        }
    }
}

fn valid_name(name: &str) -> bool {
    !name.is_empty()
        && name.len() <= 128
        && name
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || b"-_:.".contains(&c))
}

fn closed_dialog(el: ElementRef<'_>) -> bool {
    el.value().name() == "dialog" && el.attr("open").is_none()
}

fn visible_text(el: ElementRef<'_>, limit: usize) -> String {
    filtered_text(el, limit, |e| {
        matches!(
            e.value().name(),
            "script" | "style" | "template" | "noscript"
        ) || closed_dialog(e)
            || e.attr("hidden").is_some()
    })
}

fn filtered_text(
    el: ElementRef<'_>,
    limit: usize,
    exclude: impl Fn(ElementRef<'_>) -> bool,
) -> String {
    let mut text = String::new();
    for node in el.descendants() {
        let Some(t) = node.value().as_text() else {
            continue;
        };
        if node.ancestors().filter_map(ElementRef::wrap).any(&exclude) {
            continue;
        }
        for part in t.split_whitespace() {
            if !text.is_empty() {
                text.push(' ')
            }
            text.extend(part.chars().take(limit + 1));
            if text.len() > limit * 4 {
                return truncate(&text, limit);
            }
        }
    }
    truncate(&text, limit)
}

pub fn snapshot(url: &Url, status: u16, html: &str, generation: u64) -> PageSnapshot {
    Dom::from_tree(url.clone(), status, Html::parse_document(html), generation).snapshot()
}

pub fn extract(html: &str, selector: &str, limit: usize) -> Result<Vec<ExtractedElement>, String> {
    Dom::new(
        Url::parse("https://example.invalid/").unwrap(),
        200,
        html,
        0,
    )?
    .extract(selector, limit)
}

pub fn link_for_reference(html: &str, generation: u64, reference: &str) -> Result<String, String> {
    let dom = Dom::new(
        Url::parse("https://example.invalid/").unwrap(),
        200,
        html,
        generation,
    )?;
    dom.link(dom.reference(reference)?)
}

fn truncate(text: &str, max_chars: usize) -> String {
    let mut chars = text.chars();
    let truncated: String = chars.by_ref().take(max_chars).collect();
    if chars.next().is_some() {
        format!("{truncated}…")
    } else {
        truncated
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn initial_handles_preserve_control_order_and_lazy_text_with_or_without_templates() {
        for template in ["", "<template><button>Hidden</button></template>"] {
            let mut dom = Dom::new(
                Url::parse("https://example.org").unwrap(),
                200,
                format!(
                    "<main>{}<a href='/next'>Next</a>{template}<button>Save</button></main>",
                    "<span>text<!--note--></span>".repeat(1000)
                ),
                7,
            )
            .unwrap();
            let count = dom
                .html
                .tree
                .nodes()
                .filter(|n| n.value().is_element())
                .count();
            assert_eq!(dom.nodes.len(), count);
            assert_eq!(dom.indices.len(), count);
            let page = dom.snapshot();
            assert_eq!(page.elements.len(), 2);
            assert_eq!(page.elements[0].reference, "g7-e0");
            assert_eq!(page.elements[1].text, "Save");
            let text = dom
                .html
                .tree
                .nodes()
                .find(|n| n.value().is_text())
                .unwrap()
                .id();
            assert_eq!(dom.node_handle(text), (count, 3));
            assert_eq!(dom.node_handle(text), (count, 3));
            assert_eq!(dom.snapshot().elements, page.elements);
        }
    }

    #[test]
    fn parsed_shadow_content_stays_out_of_document_reads_and_resource_selection() {
        for mode in ["open", "closed"] {
            let url = Url::parse("https://example.org/folder/").unwrap();
            let dom = Dom::new(
                url.clone(),
                200,
                format!(
                    r#"<main><h1>Station</h1><x-card><template shadowrootmode="{mode}">
                    <base href="/other/"><script src="/other.js"></script>
                    <h2>Shadow</h2><button id="inside">Shadow</button>
                    </template><p>Light</p></x-card><button>Book</button></main>"#
                ),
                7,
            )
            .unwrap();
            let page = dom.snapshot();
            assert!(page.text.contains("Light"));
            assert!(!page.text.contains("Shadow"));
            assert_eq!(page.elements.len(), 1);
            assert_eq!(page.elements[0].text, "Book");
            assert_eq!(dom.base_url(), &url);
            assert_eq!(dom.script_candidates(32), (0, false));
            assert!(dom.extract("#inside, template, h2", 10).unwrap().is_empty());
            assert!(!dom.markdown().unwrap().contains("Shadow"));
            let inner = dom
                .html
                .tree
                .nodes()
                .filter_map(ElementRef::wrap)
                .find(|el| el.attr("id") == Some("inside"))
                .unwrap();
            assert!(dom.is_connected(inner.id()));
            assert!(dom.click_reference(&dom.id(inner)).is_err());
            assert!(dom.focusable_reference(&dom.id(inner)).is_err());
        }
    }

    #[test]
    fn shadow_cycle_preflight_preserves_earlier_children_and_revision() {
        let mut dom = Dom::new(
            Url::parse("https://example.org").unwrap(),
            200,
            "<div><input></div>",
            7,
        )
        .unwrap();
        let host = dom.call("query", -1, "div", "").unwrap().as_i64().unwrap() as i32;
        let field = dom.call("query", -1, "input", "").unwrap();
        let root = dom
            .call("attachShadow", host, "", "")
            .unwrap()
            .as_i64()
            .unwrap() as i32;
        let revision = dom.revision;
        let args = json!([field, host]).to_string();
        assert_eq!(
            dom.call("editChildren", root, "append", &args).unwrap_err(),
            "invalid hierarchy"
        );
        assert_eq!(dom.revision, revision);
        assert_eq!(dom.call("children", host, "", "").unwrap(), json!([field]));
        assert_eq!(dom.call("children", root, "", "").unwrap(), json!([]));
        assert_eq!(dom.call("connected", root, "", "").unwrap(), true);
    }

    #[test]
    fn mixed_child_handles_survive_text_updates_removal_and_reinsertion() {
        let mut dom = Dom::new(
            Url::parse("https://example.org").unwrap(),
            200,
            "<button>old<!--slot--><b>!</b></button>",
            7,
        )
        .unwrap();
        let parsed = dom.call("childNodes", 0, "", "").unwrap();
        assert_eq!(parsed[0][1], 3);
        assert_eq!(parsed[1][1], 8);
        assert_eq!(parsed[2][1], 1);
        assert_eq!(dom.call("firstChild", 0, "", "").unwrap(), parsed[0]);
        assert_eq!(dom.call("lastChild", 0, "", "").unwrap(), parsed[2]);
        let last = parsed[2][0].as_i64().unwrap() as i32;
        assert_eq!(
            dom.call("previousSibling", last, "", "").unwrap(),
            parsed[1]
        );
        let first = parsed[0][0].as_i64().unwrap() as i32;
        assert_eq!(dom.call("nextSibling", first, "", "").unwrap(), parsed[1]);
        assert!(dom.reference(&format!("g7-e{first}")).is_err());
        dom.call("setData", first, "駅", "").unwrap();
        let added = dom.call("createText", -1, "To ", "").unwrap();
        let prefix = added[0].as_i64().unwrap() as i32;
        dom.call("before", 0, &prefix.to_string(), &first.to_string())
            .unwrap();
        assert_eq!(dom.call("text", 0, "", "").unwrap(), "To 駅!");
        assert_eq!(
            dom.call("children", 0, "", "").unwrap(),
            json!([parsed[2][0]])
        );
        dom.call("remove", first, "", "").unwrap();
        assert_eq!(dom.call("connected", first, "", "").unwrap(), false);
        assert_eq!(dom.call("data", first, "", "").unwrap(), "駅");
        dom.call("append", 0, &first.to_string(), "").unwrap();
        assert_eq!(dom.call("text", 0, "", "").unwrap(), "To !駅");
        assert_eq!(dom.reference("g7-e0").unwrap(), 0);
    }

    #[test]
    fn character_data_mutations_are_budgeted_and_cannot_replace_elements() {
        let mut dom = Dom::new(
            Url::parse("https://example.org").unwrap(),
            200,
            "<button>old</button>",
            7,
        )
        .unwrap();
        let first = dom.call("firstChild", 0, "", "").unwrap()[0]
            .as_i64()
            .unwrap() as i32;
        assert!(dom.call("setData", 0, "bad", "").is_err());
        assert!(dom.call("append", first, "0", "").is_err());
        dom.budget = 0;
        assert!(dom.call("setData", first, "new", "").is_err());
        assert!(dom.call("createText", -1, "", "").is_err());
        assert_eq!(dom.call("text", 0, "", "").unwrap(), "old");
    }

    #[test]
    fn form_metadata_handles_right_to_left_labels_and_omits_sensitive_values() {
        let page = snapshot(
            &Url::parse("https://example.org").unwrap(),
            200,
            r#"<html dir="rtl" lang="ar"><input name="api_key" value="private1">
            <input type="PASSWORD" value="private2">
            <select aria-label="النظام"><option value="linux">لينكس</option></select>"#,
            9,
        );
        let output = serde_json::to_string(&page).unwrap();
        assert!(!output.contains("private"));
        assert_eq!(page.lang.as_deref(), Some("ar"));
        assert_eq!(page.dir.as_deref(), Some("rtl"));
        let select = &page.elements[2];
        assert_eq!(select.options[0].value, "linux");
        assert_eq!(select.options[0].label, "لينكس");
    }

    #[test]
    fn html_fragments_preserve_rows_and_adjacent_cells_in_table_context() {
        let mut dom = Dom::new(
            Url::parse("https://example.org").unwrap(),
            200,
            "<table><tfoot></tfoot></table>",
            1,
        )
        .unwrap();
        let foot = dom
            .call("query", -1, "tfoot", "")
            .unwrap()
            .as_i64()
            .unwrap() as i32;
        dom.call("setHtml", foot, "<tr><td>39</td></tr>", "")
            .unwrap();
        let cell = dom.call("query", -1, "td", "").unwrap().as_i64().unwrap() as i32;
        dom.call("adjacent", cell, "beforebegin", "<th>Total</th>")
            .unwrap();
        dom.call("adjacent", cell, "afterend", "<td>EUR</td>")
            .unwrap();
        let row = dom.extract("tfoot > tr", 1).unwrap();
        assert_eq!(row[0].text, "Total 39 EUR");
        assert_eq!(dom.extract("tr > th + td + td", 1).unwrap()[0].text, "EUR");
    }

    #[test]
    fn rejected_html_replacement_preserves_children_focus_base_and_budget() {
        let mut dom = Dom::new(
            Url::parse("https://example.org/").unwrap(),
            200,
            "<main><base href='/first/'><button id=old>Keep</button></main>",
            1,
        )
        .unwrap();
        let main = dom.call("query", -1, "main", "").unwrap().as_i64().unwrap() as i32;
        let old = dom.call("byId", -1, "old", "").unwrap().as_i64().unwrap() as i32;
        dom.call("focus", old, "true", "").unwrap();
        let source = "<base href='/next/'><p>Replacement</p>".repeat(10);
        // Enough to pay for the markup and two nodes but not the entire tree.
        dom.budget = source.len() + 512;
        let before = (
            dom.revision,
            dom.budget,
            dom.html.tree.nodes().len(),
            dom.nodes.len(),
        );
        for (op, key, value) in [
            ("setHtml", source.as_str(), ""),
            ("adjacent", "afterbegin", source.as_str()),
            ("contextFragment", source.as_str(), ""),
        ] {
            assert_eq!(
                dom.call(op, main, key, value).unwrap_err(),
                "document mutation limit exceeded"
            );
            assert_eq!(
                before,
                (
                    dom.revision,
                    dom.budget,
                    dom.html.tree.nodes().len(),
                    dom.nodes.len()
                )
            );
            assert_eq!(dom.call("byId", -1, "old", "").unwrap(), old);
            assert_eq!(dom.call("active", -1, "", "").unwrap(), old);
            assert_eq!(dom.base_url().path(), "/first/");
        }
    }

    #[test]
    fn contextual_table_fragments_respect_the_start_container_and_drain_on_insert() {
        let mut dom = Dom::new(
            Url::parse("https://example.org/").unwrap(),
            200,
            "<table><tbody></tbody></table>",
            1,
        )
        .unwrap();
        let body = dom
            .call("query", -1, "tbody", "")
            .unwrap()
            .as_i64()
            .unwrap() as i32;
        let rows = dom
            .call(
                "contextFragment",
                body,
                "<tr><!--here--><td>39</td></tr>",
                "",
            )
            .unwrap();
        assert_eq!(rows[1], 11);
        let rows = rows[0].as_i64().unwrap() as i32;
        let row = dom.call("query", rows, "tr", "").unwrap().as_i64().unwrap() as i32;
        assert_eq!(dom.call("parent", row, "", "").unwrap(), json!([rows, 11]));
        let comment = dom.call("firstChild", row, "", "").unwrap()[0]
            .as_i64()
            .unwrap() as i32;
        let cells = dom
            .call("contextFragment", comment, "<th>EUR</th>", "")
            .unwrap();
        dom.call("append", row, &cells[0].to_string(), "").unwrap();
        assert!(dom.extract("td, th", 10).unwrap().is_empty());
        dom.call("append", body, &rows.to_string(), "").unwrap();
        assert_eq!(dom.call("childNodes", rows, "", "").unwrap(), json!([]));
        assert_eq!(
            dom.extract("tbody > tr > td + th", 1).unwrap()[0].text,
            "EUR"
        );
    }

    #[test]
    fn contextual_fragments_keep_inert_scripts_templates_and_the_originating_document() {
        let mut dom = Dom::new(
            Url::parse("https://example.org/page").unwrap(),
            200,
            "<main>Active</main>",
            1,
        )
        .unwrap();
        let doc = dom
            .create_document("<base href='/inner/'><p>Text</p>", false)
            .unwrap()[0]
            .as_i64()
            .unwrap() as i32;
        let parent = dom.call("query", doc, "p", "").unwrap().as_i64().unwrap() as i32;
        let text = dom.call("firstChild", parent, "", "").unwrap()[0]
            .as_i64()
            .unwrap() as i32;
        let source = "<base href='/ignored/'><script src='never.js'></script><template><input></template><a href='file'>File</a>";
        let revision = dom.revision;
        let budget = dom.budget;
        let fragment = dom.call("contextFragment", text, source, "").unwrap()[0]
            .as_i64()
            .unwrap() as i32;
        assert_eq!(dom.revision, revision);
        assert!(dom.budget < budget - source.len());
        let link = dom
            .call("query", fragment, "a", "")
            .unwrap()
            .as_i64()
            .unwrap() as i32;
        assert_eq!(dom.call("owner", fragment, "", "").unwrap(), doc);
        assert_eq!(dom.call("owner", link, "", "").unwrap(), doc);
        assert_eq!(
            dom.call("href", link, "", "").unwrap(),
            "https://example.org/inner/file"
        );
        assert_eq!(dom.call("connected", link, "any", "").unwrap(), false);
        assert!(dom.call("query", fragment, "input", "").unwrap().is_null());
        assert!(dom
            .call("query", -1, "a, base, script, template", "")
            .unwrap()
            .is_null());
        assert_eq!(dom.base_url().path(), "/page");
        assert!(dom.scripts(1).unwrap().is_empty());
        let empty = dom.call("contextFragment", -1, "", "").unwrap();
        assert_eq!(empty[1], 11);
        let empty = empty[0].as_i64().unwrap() as i32;
        assert_eq!(dom.call("childNodes", empty, "", "").unwrap(), json!([]));
        assert!(dom.call("owner", empty, "", "").unwrap().is_null());
    }

    #[test]
    fn html_fragments_in_textareas_treat_markup_as_text() {
        let mut dom = Dom::new(
            Url::parse("https://example.org").unwrap(),
            200,
            "<textarea></textarea>",
            1,
        )
        .unwrap();
        let field = dom
            .call("query", -1, "textarea", "")
            .unwrap()
            .as_i64()
            .unwrap() as i32;
        dom.call("setHtml", field, "<button>Text &amp; more</button>", "")
            .unwrap();
        assert!(dom.extract("button", 1).unwrap().is_empty());
        assert_eq!(
            dom.extract("textarea", 1).unwrap()[0].text,
            "<button>Text & more</button>"
        );
    }

    #[test]
    fn changing_dom_order_never_retargets_a_reference() {
        let mut dom = Dom::new(
            Url::parse("https://example.org").unwrap(),
            200,
            "<main><a href='/a'>A</a></main><button>B</button>",
            9,
        )
        .unwrap();
        let before = dom.snapshot();
        let container = dom.call("query", -1, "main", "").unwrap().as_i64().unwrap() as i32;
        dom.call("setHtml", container, "<a href='/b'>new</a>", "")
            .unwrap();
        let after = dom.snapshot();
        assert!(dom.reference(&before.elements[0].reference).is_err());
        assert_eq!(after.elements[1], before.elements[1]);
        assert_ne!(after.elements[0].reference, before.elements[0].reference);
        assert_eq!(after.elements[0].text, "new");
    }

    #[test]
    fn snapshot_extracts_multilingual_text_and_stable_element_references() {
        let url = Url::parse("https://example.com/catalog").expect("valid URL");
        let page = snapshot(
            &url,
            200,
            "<html><head><title>Catalog</title></head><body><h1>商品一覧</h1><a href='/item/1'>詳細</a></body></html>",
            7,
        );
        assert_eq!(page.title, "Catalog");
        assert!(page.text.contains("商品一覧"));
        assert_eq!(page.elements[0].reference, "g7-e0");
        assert_eq!(
            page.elements[0].href.as_deref(),
            Some("https://example.com/item/1")
        );
    }

    #[test]
    fn first_base_controls_links_without_changing_the_source_or_exposing_secrets() {
        let url = Url::parse("https://example.org/docs/page").unwrap();
        let dom = Dom::new(
            url.clone(),
            200,
            "<template><base href='/unused/'></template><base target='_blank'>
             <base href='guides/'><base href='/ignored/'>
             <a href='intro?token=secret'>Intro</a><a href='https://user@example.com/'>Hidden</a>",
            7,
        )
        .unwrap();
        let page = dom.snapshot();
        let links = dom.extract("a", 10).unwrap();
        assert_eq!(page.url, url.as_str());
        assert_eq!(page.elements[0].href, links[0].href);
        let first = links[0].href.as_deref().unwrap();
        assert!(first.starts_with("https://example.org/docs/guides/intro?token="));
        assert!(!first.contains("secret"));
        assert!(links[1].href.is_none());
        assert_eq!(dom.link(0).unwrap(), "intro?token=secret");
        let base = dom.extract("base[href='guides/']", 1).unwrap();
        assert_eq!(
            base[0].href.as_deref(),
            Some("https://example.org/docs/guides/")
        );

        let too_long = "x".repeat(MAX_URL_BYTES + 1);
        let encoded_too_long = "é".repeat(MAX_URL_BYTES / 4);
        for invalid in [
            "http://[",
            "javascript:ignored",
            "data:text/plain,ignored",
            &too_long,
            &encoded_too_long,
        ] {
            let html =
                format!("<base href='{invalid}'><base role='button' href='/wrong/'><a href='intro'>Read</a>");
            assert_eq!(
                snapshot(&url, 200, &html, 7).elements[1].href.as_deref(),
                Some("https://example.org/docs/intro")
            );
        }
    }

    #[test]
    fn inserting_moving_and_removing_bases_uses_live_tree_order() {
        let mut dom = Dom::new(
            Url::parse("https://example.org/start").unwrap(),
            200,
            "<head><base href='/first/'></head><body><a href='page'>Link</a></body>",
            1,
        )
        .unwrap();
        let head = dom.call("query", -1, "head", "").unwrap().as_i64().unwrap() as i32;
        let first = dom.call("query", -1, "base", "").unwrap().as_i64().unwrap() as i32;
        let other = dom
            .call("create", -1, "base", "")
            .unwrap()
            .as_i64()
            .unwrap() as i32;
        dom.call("set", other, "href", "/second/").unwrap();
        assert_eq!(dom.base_url().path(), "/first/");
        dom.call("before", head, &other.to_string(), &first.to_string())
            .unwrap();
        assert_eq!(dom.base_url().path(), "/second/");
        dom.call("append", head, &other.to_string(), "").unwrap();
        assert_eq!(dom.base_url().path(), "/first/");
        dom.call("unset", first, "href", "").unwrap();
        assert_eq!(dom.base_url().path(), "/second/");
        assert_eq!(
            dom.call("href", first, "", "").unwrap(),
            "https://example.org/start"
        );
        dom.call("remove", other, "", "").unwrap();
        assert_eq!(dom.base_url(), &dom.url);
        dom.call("setHtml", head, "<base href='/third/'>", "")
            .unwrap();
        assert_eq!(dom.base_url().path(), "/third/");
        dom.call("setText", head, "", "").unwrap();
        assert_eq!(dom.base_url(), &dom.url);
    }

    #[test]
    fn selector_extraction_is_bounded_and_reports_invalid_selectors() {
        let html = "<ul><li>one</li><li>two</li><li>three</li></ul>";
        let items = extract(html, "li", 2).expect("valid selector");
        assert_eq!(items.len(), 2);
        assert_eq!(items[0].text, "one");
        assert!(extract(html, "[", 2).is_err());
    }

    #[test]
    fn page_changes_invalidate_element_references() {
        let html = "<a href='/next'>Next</a>";
        assert!(link_for_reference(html, 4, "g3-e0").is_err());
        assert_eq!(
            link_for_reference(html, 4, "g4-e0").expect("current link"),
            "/next"
        );
    }
}
