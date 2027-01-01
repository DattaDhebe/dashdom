//! Live native controls, without layout or a platform accessibility tree.
//! Discovery and action resolution deliberately share the same full scan.

mod locators;
use super::{redact_url, Dom, ElementRef, HashMap, NodeId, Serialize};
use ego_tree::iter::Edge;

const ROLES: [&str; 7] = [
    "button", "link", "textbox", "combobox", "listbox", "checkbox", "radio",
];
const NAME_BYTES: usize = 1024;
const SCAN_BUDGET: usize = 32 * 1024 * 1024;

#[derive(Clone, Debug, Serialize, PartialEq)]
pub struct ControlPage {
    pub url: String,
    pub revision: u64,
    pub controls: Vec<Control>,
    pub total: usize,
    pub next_offset: Option<usize>,
}

#[derive(Clone, Debug, Serialize, PartialEq)]
pub struct Control {
    pub reference: String,
    pub role: String,
    pub name: String,
    pub disabled: bool,
    pub readonly: bool,
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub focused: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub checked: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub lang: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub dir: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub option_count: Option<usize>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub selected_index: Option<usize>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub multiple: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub selected_count: Option<usize>,
    /// The first 100 selected positions, in document order, for listboxes.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub selected_indices: Option<Vec<usize>>,
}

// Shared across the entire query, including repeated ancestor walks and
// references to the same label. Exhaustion fails the query, since a partial
// scan could incorrectly make an ambiguous action appear unique.
pub(super) struct Budget(usize);

impl Default for Budget {
    fn default() -> Self {
        Self(SCAN_BUDGET)
    }
}

impl Budget {
    pub(super) fn charge(&mut self, bytes: usize) -> Result<(), String> {
        self.0 = self
            .0
            .checked_sub(64 + bytes)
            .ok_or("control scan limit exceeded")?;
        Ok(())
    }
}

fn role_of(el: ElementRef<'_>) -> Option<&'static str> {
    if el.value().name.ns != html5ever::ns!(html) {
        return None;
    }
    match el.value().name() {
        "button" => Some("button"),
        "a" if el.attr("href").is_some() => Some("link"),
        "textarea" => Some("textbox"),
        "select" if super::select::listbox(el) => Some("listbox"),
        "select" => Some("combobox"),
        "input" => {
            let kind = el.attr("type").unwrap_or("");
            if kind.eq_ignore_ascii_case("checkbox") {
                Some("checkbox")
            } else if kind.eq_ignore_ascii_case("radio") {
                Some("radio")
            } else if ["submit", "button", "reset"]
                .iter()
                .any(|s| kind.eq_ignore_ascii_case(s))
            {
                Some("button")
            } else if ["", "text", "email", "tel", "url", "password", "search"]
                .iter()
                .any(|s| kind.eq_ignore_ascii_case(s))
            {
                Some("textbox")
            } else {
                None
            }
        }
        _ => None,
    }
}

fn flag(el: ElementRef<'_>, attr: &str) -> bool {
    el.attr(attr)
        .is_some_and(|s| s.eq_ignore_ascii_case("true"))
}

fn hidden(el: ElementRef<'_>, budget: &mut Budget) -> Result<bool, String> {
    budget.charge(el.attr("style").unwrap_or("").len())?;
    Ok(hidden_by_markup(el))
}

pub(super) fn hidden_by_markup(el: ElementRef<'_>) -> bool {
    matches!(
        el.value().name(),
        "template" | "script" | "style" | "noscript" | "head"
    ) || super::closed_dialog(el)
        || el.attr("hidden").is_some()
        || el.attr("inert").is_some()
        || flag(el, "aria-hidden")
        || el
            .attr("style")
            .unwrap_or("")
            .split(';')
            .filter_map(|s| s.split_once(':'))
            .any(|(property, value)| {
                let value = value.split('!').next().unwrap_or("").trim();
                (property.trim().eq_ignore_ascii_case("display")
                    && value.eq_ignore_ascii_case("none"))
                    || (property.trim().eq_ignore_ascii_case("visibility")
                        && value.eq_ignore_ascii_case("hidden"))
            })
}

#[derive(Default)]
struct State<'a> {
    disabled: bool,
    lang: Option<&'a str>,
    dir: Option<&'a str>,
}

fn state<'a>(el: ElementRef<'a>, budget: &mut Budget) -> Result<Option<State<'a>>, String> {
    scan_state(el, budget, false)
}

fn scan_state<'a>(
    el: ElementRef<'a>,
    budget: &mut Budget,
    include_hidden: bool,
) -> Result<Option<State<'a>>, String> {
    let mut state = State {
        disabled: el.attr("disabled").is_some(),
        ..State::default()
    };
    let mut child = el;
    for node in std::iter::once(el).chain(el.ancestors().filter_map(ElementRef::wrap)) {
        if hidden(node, budget)? && !include_hidden {
            return Ok(None);
        }
        state.lang = state.lang.or_else(|| node.attr("lang"));
        state.dir = state.dir.or_else(|| {
            node.attr("dir").filter(|d| {
                ["rtl", "ltr", "auto"]
                    .iter()
                    .any(|s| d.eq_ignore_ascii_case(s))
            })
        });
        state.disabled |= flag(node, "aria-disabled");
        if node.value().name() == "fieldset"
            && node.attr("disabled").is_some()
            && el.value().name() != "a"
        {
            // Only descendants of the first legend escape a disabled fieldset.
            if child.value().name() != "legend" {
                state.disabled = true;
            } else {
                for sibling in child.prev_siblings() {
                    budget.charge(0)?;
                    if ElementRef::wrap(sibling).is_some_and(|s| s.value().name() == "legend") {
                        state.disabled = true;
                        break;
                    }
                }
            }
        }
        child = node;
    }
    Ok(Some(state))
}

fn append_text(out: &mut String, text: &str) -> Result<(), String> {
    for part in text.split_whitespace() {
        if !out.is_empty() {
            out.push(' ');
        }
        if out.len() + part.len() > NAME_BYTES {
            return Err("control name limit exceeded".into());
        }
        out.push_str(part);
    }
    Ok(())
}

// Direct references may name a hidden subtree. Never use field values,
// textarea contents, or option contents as a control's name.
fn content(el: ElementRef<'_>, out: &mut String, budget: &mut Budget) -> Result<(), String> {
    let include_hidden = hidden(el, budget)?;
    let mut skip = None;
    for edge in el.traverse() {
        let node = match edge {
            Edge::Close(n) => {
                if skip == Some(n.id()) {
                    skip = None;
                }
                continue;
            }
            Edge::Open(n) => n,
        };
        budget.charge(0)?;
        if skip.is_some() {
            continue;
        }
        if let Some(part) = ElementRef::wrap(node) {
            if matches!(
                part.value().name(),
                "script"
                    | "style"
                    | "template"
                    | "noscript"
                    | "select"
                    | "textarea"
                    | "input"
                    | "option"
            ) || (!include_hidden && hidden(part, budget)?)
            {
                skip = Some(node.id());
            } else if let Some(alt) = part.attr("aria-label").or_else(|| {
                (part.value().name() == "img")
                    .then(|| part.attr("alt"))
                    .flatten()
            }) {
                budget.charge(alt.len())?;
                if !alt.trim().is_empty() {
                    append_text(out, alt)?;
                    skip = Some(node.id());
                }
            }
        } else if let Some(text) = node.value().as_text() {
            budget.charge(text.len())?;
            append_text(out, text)?;
        }
    }
    Ok(())
}

fn labelable(el: ElementRef<'_>) -> bool {
    match el.value().name() {
        "input" => !el
            .attr("type")
            .is_some_and(|t| t.eq_ignore_ascii_case("hidden")),
        "button" | "meter" | "output" | "progress" | "select" | "textarea" => true,
        _ => false,
    }
}

#[derive(Default)]
struct Labels<'a> {
    ids: HashMap<&'a str, ElementRef<'a>>,
    native: HashMap<NodeId, Vec<ElementRef<'a>>>,
}

impl<'a> Labels<'a> {
    fn collect(root: ElementRef<'a>, budget: &mut Budget) -> Result<Self, String> {
        Self::collect_tree(*root, budget)
    }

    // IDs and native label associations never leave the physical tree.
    fn collect_tree(
        root: ego_tree::NodeRef<'a, scraper::Node>,
        budget: &mut Budget,
    ) -> Result<Self, String> {
        let mut index = Self::default();
        let mut labels = Vec::new();
        let mut template_depth = 0;
        for edge in root.traverse() {
            let el = match edge {
                Edge::Open(n) => ElementRef::wrap(n),
                Edge::Close(n) => {
                    if ElementRef::wrap(n).is_some_and(|e| e.value().name() == "template") {
                        template_depth -= 1;
                    }
                    continue;
                }
            };
            let Some(el) = el else { continue };
            if el.value().name() == "template" {
                template_depth += 1;
            }
            if template_depth != 0 {
                continue;
            }
            if let Some(id) = el.attr("id").filter(|s| !s.is_empty()) {
                index.ids.entry(id).or_insert(el);
            }
            if el.value().name() == "label" {
                labels.push(el);
            }
        }
        for label in labels {
            let mut target = None;
            if let Some(id) = label.attr("for") {
                target = index.ids.get(id).copied().filter(|e| labelable(*e));
            } else {
                for node in label.descendants().skip(1) {
                    budget.charge(0)?;
                    if let Some(el) = ElementRef::wrap(node).filter(|e| labelable(*e)) {
                        target = Some(el);
                        break;
                    }
                }
            }
            if let Some(target) = target {
                index.native.entry(target.id()).or_default().push(label);
            }
        }
        Ok(index)
    }

    fn name(&self, el: ElementRef<'_>, budget: &mut Budget) -> Result<String, String> {
        let mut name = String::new();
        if let Some(ids) = el.attr("aria-labelledby") {
            let mut seen = Vec::new();
            for (i, id) in ids.split_ascii_whitespace().enumerate() {
                if i >= 32 {
                    return Err("control label reference limit exceeded".into());
                }
                if let Some(&label) = self.ids.get(id) {
                    if !seen.contains(&label.id()) {
                        seen.push(label.id());
                        content(label, &mut name, budget)?;
                    }
                }
            }
        }
        if name.is_empty() {
            append_text(&mut name, el.attr("aria-label").unwrap_or(""))?;
        }
        if name.is_empty() {
            if let Some(labels) = self.native.get(&el.id()) {
                for &label in labels {
                    content(label, &mut name, budget)?;
                }
            }
        }
        if name.is_empty() && matches!(el.value().name(), "a" | "button") {
            content(el, &mut name, budget)?;
        }
        Ok(name)
    }
}

impl Dom {
    pub(super) fn field_disabled(&self, el: ElementRef<'_>) -> Result<bool, String> {
        Ok(scan_state(el, &mut Budget(SCAN_BUDGET), true)?.is_none_or(|s| s.disabled))
    }

    pub(super) fn can_focus(&self, el: ElementRef<'_>) -> bool {
        (role_of(el).is_some()
            || (el.value().name() == "dialog" && el.attr("open").is_some())
            || el.attr("tabindex").is_some()
            || matches!(el.value().name(), "input" | "select"))
            && !el
                .attr("type")
                .is_some_and(|s| s.eq_ignore_ascii_case("hidden"))
            && self.is_connected(el.id())
            && self
                .check_control_state(self.indices[&el.id()], false)
                .is_ok()
    }

    pub(super) fn active(&self) -> Option<usize> {
        self.focused
            .filter(|&i| self.element(i).is_ok_and(|el| self.can_focus(el)))
    }

    /// Cycle through native tab stops in the current tree. A radio group has
    /// one stop, preferring its checked member. Arrows stay within a group.
    pub(super) fn focus_step(
        &self,
        current: ElementRef<'_>,
        key: &str,
    ) -> Result<Option<usize>, String> {
        let index = self.indices[&current.id()];
        let forms = self.forms();
        let group = forms.group(index);
        let tab = matches!(key, "Tab" | "Shift+Tab");
        if !tab && group.is_none() {
            return Ok(None);
        }
        let mut reverse = matches!(key, "Shift+Tab" | "ArrowLeft" | "ArrowUp");
        let mut budget = Budget(SCAN_BUDGET);
        if matches!(key, "ArrowLeft" | "ArrowRight")
            && state(current, &mut budget)?
                .and_then(|s| s.dir)
                .is_some_and(|d| d.eq_ignore_ascii_case("rtl"))
        {
            reverse = !reverse;
        }
        let mut order = Vec::new();
        // A shadow control is absent from the document's own tab order.
        // Keep a gesture inside the tree where its target was resolved.
        let root = current.ancestors().last().unwrap_or(*current);
        for el in root.descendants().filter_map(ElementRef::wrap) {
            if role_of(el).is_none() || !self.in_modal_scope(el) {
                continue;
            }
            let i = self.indices[&el.id()];
            if !tab && forms.group(i) != group {
                continue;
            }
            let priority = el
                .attr("tabindex")
                .and_then(|s| s.trim().parse::<i32>().ok())
                .unwrap_or(0);
            if tab && priority < 0 && i != index {
                continue;
            }
            if state(el, &mut budget)?.is_none_or(|s| s.disabled) {
                continue;
            }
            order.push((if priority > 0 { priority } else { i32::MAX }, i));
        }
        if tab {
            order.sort_by_key(|&(priority, _)| priority);
        }
        if reverse {
            order.reverse();
        }
        let Some(start) = order.iter().position(|&(_, i)| i == index) else {
            return Ok(None);
        };
        let available: std::collections::HashSet<_> = order.iter().map(|&(_, i)| i).collect();
        for &(_, i) in order.iter().cycle().skip(start + 1).take(order.len()) {
            if tab
                && forms.group(i).is_some()
                && (forms.group(i) == group
                    || forms
                        .selected(i)
                        .is_some_and(|s| s != i && available.contains(&s)))
            {
                continue;
            }
            return Ok(Some(i));
        }
        Ok(None)
    }

    // A reference may come from the legacy snapshot, or from before an
    // ancestor became hidden or disabled. Recheck the live node at dispatch.
    pub(crate) fn check_control_state(&self, index: usize, fill: bool) -> Result<(), String> {
        let el = self.element(index)?;
        if !self.in_modal_scope(el) {
            return Err("control is outside the active modal dialog".into());
        }
        Self::check_enabled(el, &mut Budget::default())?;
        if fill && (el.attr("readonly").is_some() || flag(el, "aria-readonly")) {
            return Err("control is read-only".into());
        }
        Ok(())
    }

    pub(super) fn check_enabled(el: ElementRef<'_>, budget: &mut Budget) -> Result<(), String> {
        if state(el, budget)?
            .ok_or("control is hidden or inert")?
            .disabled
        {
            return Err("control is disabled".into());
        }
        Ok(())
    }

    pub(crate) fn controls(
        &self,
        role: Option<&str>,
        name: Option<&str>,
        offset: usize,
        limit: usize,
    ) -> Result<ControlPage, String> {
        if !(1..=100).contains(&limit) {
            return Err("control limit must be between 1 and 100".into());
        }
        let end = offset.checked_add(limit).ok_or("control offset overflow")?;
        let role = role.map(str::trim);
        if role.is_some_and(|r| !ROLES.contains(&r)) {
            return Err("unsupported control role".into());
        }
        let mut filter = String::new();
        if let Some(name) = name {
            append_text(&mut filter, name)?;
        }
        let root = self.html.root_element();
        let mut budget = Budget(SCAN_BUDGET);
        let labels = Labels::collect(root, &mut budget)?;
        let mut controls = Vec::new();
        let mut total = 0;
        for el in root.descendent_elements() {
            let Some(kind) = role_of(el) else { continue };
            if role.is_some_and(|r| r != kind) {
                continue;
            }
            if !self.in_modal_scope(el) {
                continue;
            }
            let Some(state) = state(el, &mut budget)? else {
                continue;
            };
            let label = labels.name(el, &mut budget)?;
            if name.is_some() && filter != label {
                continue;
            }
            total += 1;
            if total <= offset || total > end {
                continue;
            }
            let options = (el.value().name() == "select")
                .then(|| self.options(el, &mut budget))
                .transpose()?;
            let list = options.as_ref().filter(|_| kind == "listbox");
            if state.lang.is_some_and(|tag| tag.len() > 128) {
                return Err("control language limit exceeded".into());
            }
            controls.push(Control {
                reference: self.id(el),
                role: kind.into(),
                name: label,
                disabled: state.disabled,
                readonly: el.attr("readonly").is_some() || flag(el, "aria-readonly"),
                focused: self.focused == Some(self.indices[&el.id()]) && !state.disabled,
                checked: matches!(kind, "checkbox" | "radio").then(|| self.is_checked(el)),
                lang: state.lang.map(str::to_owned),
                dir: state.dir.map(str::to_ascii_lowercase),
                option_count: options.as_ref().map(|o| o.nodes.len()),
                selected_index: options.as_ref().and_then(|o| o.selected.first().copied()),
                multiple: list.map(|_| el.attr("multiple").is_some()),
                selected_count: list.map(|o| o.selected.len()),
                selected_indices: list.map(|o| o.selected.iter().take(100).copied().collect()),
            });
        }
        Ok(ControlPage {
            url: redact_url(&self.url),
            revision: self.revision,
            controls,
            total,
            next_offset: (end < total).then_some(end),
        })
    }

    pub(crate) fn named_control(&self, role: &str, name: &str) -> Result<Option<Control>, String> {
        if name.trim().is_empty() {
            return Err("control name must not be empty".into());
        }
        let mut page = self.controls(Some(role), Some(name), 0, 1)?;
        if page.total > 1 {
            return Err("ambiguous control".into());
        }
        Ok(page.controls.pop())
    }

    /// Resolve a reviewed, in-document observation. Count all visible matches,
    /// including disabled and non-native alternatives, before accepting one.
    /// Neither the snapshot nor the locator text preview is a complete scan.
    pub(crate) fn observation_button(&self, name: &str) -> Result<usize, String> {
        if name.len() > NAME_BYTES || name.trim().is_empty() {
            return Err("invalid observation button name".into());
        }
        let root = self.html.root_element();
        let mut budget = Budget::default();
        let labels = Labels::collect(root, &mut budget)?;
        let mut found = None;
        for el in root.descendent_elements() {
            let tag = el.value().name();
            let role = el
                .attr("role")
                .and_then(|s| s.split_ascii_whitespace().next());
            let native = role_of(el) == Some("button");
            let image = tag == "input"
                && el
                    .attr("type")
                    .is_some_and(|s| s.eq_ignore_ascii_case("image"));
            if !image && !native && !role.is_some_and(|s| s.eq_ignore_ascii_case("button")) {
                continue;
            }
            if !self.in_modal_scope(el) {
                continue;
            }
            let Some(state) = state(el, &mut budget)? else {
                continue;
            };
            let mut label = labels.name(el, &mut budget)?;
            // These alternatives can make a name ambiguous but can never
            // become the selected node. Do not return any field contents.
            if label.is_empty() && tag == "input" && (image || native) {
                let attr = if image { "alt" } else { "value" };
                append_text(&mut label, el.attr(attr).unwrap_or(""))?;
            } else if label.is_empty() && tag != "button" {
                content(el, &mut label, &mut budget)?;
            }
            if label.is_empty() {
                if let Some(title) = el.attr("title") {
                    budget.charge(title.len())?;
                    append_text(&mut label, title)?;
                }
            }
            if label != name {
                continue;
            }
            if found.is_some() {
                return Err("ambiguous observation button".into());
            }
            if state.disabled
                || tag != "button"
                || el.value().name.ns != html5ever::ns!(html)
                || role.is_some_and(|s| !s.eq_ignore_ascii_case("button"))
                || !el
                    .attr("type")
                    .is_some_and(|s| s.eq_ignore_ascii_case("button"))
                || [
                    "form",
                    "formaction",
                    "formenctype",
                    "formmethod",
                    "formnovalidate",
                    "formtarget",
                    "popovertarget",
                    "popovertargetaction",
                    "command",
                    "commandfor",
                ]
                .iter()
                .any(|key| el.attr(key).is_some())
                || std::iter::once(el)
                    .chain(el.ancestors().filter_map(ElementRef::wrap))
                    .any(|node| {
                        matches!(node.value().name(), "form" | "a" | "area")
                            || node.attr("role").is_some_and(|roles| {
                                roles
                                    .split_ascii_whitespace()
                                    .any(|r| r.eq_ignore_ascii_case("link"))
                            })
                    })
            {
                return Err("expected an enabled standalone button".into());
            }
            found = Some(self.indices[&el.id()]);
        }
        found.ok_or_else(|| "no matching observation button".into())
    }

    pub(crate) fn resolve_control(
        &self,
        role: &str,
        name: &str,
        fill: bool,
    ) -> Result<usize, String> {
        let control = self
            .named_control(role, name)?
            .ok_or("no matching control")?;
        let index = self.reference(&control.reference)?;
        self.check_control_state(index, fill)?;
        if fill && !matches!(control.role.as_str(), "textbox" | "combobox" | "listbox") {
            return Err("expected an editable field".into());
        }
        Ok(index)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use url::Url;

    fn document(html: &str) -> Dom {
        Dom::new(
            Url::parse("https://example.org/?token=private").unwrap(),
            200,
            html,
            7,
        )
        .unwrap()
    }

    #[test]
    fn observation_button_requires_an_exact_complete_name_and_scan() {
        let html = r#"
            <span id=label hidden>Open   results</span>
            <button type=button hidden>Open results</button>
            <button type=BUTTON id=chosen aria-labelledby=label>Ignored</button>
        "#;
        let dom = document(html);
        let index = dom.observation_button("Open results").unwrap();
        assert_eq!(dom.element(index).unwrap().attr("id"), Some("chosen"));
        for name in ["", "open results", "Open", " Open results", "Ignored"] {
            assert!(dom.observation_button(name).is_err(), "{name}");
        }
        for extra in [
            "<button type=button disabled>Open results</button>",
            "<button type=submit aria-label='Open results'></button>",
            "<input type=button value='Open results'>",
            "<div role=button>Open results</div>",
        ] {
            let padding = "<button type=button>Other</button>".repeat(150);
            let dom = document(&format!("{html}{padding}{extra}"));
            assert!(dom.observation_button("Open results").is_err(), "{extra}");
        }
        let prefix = "x".repeat(NAME_BYTES);
        let dom = document(&format!("<button type=button>{prefix}y</button>"));
        assert!(dom.observation_button(&prefix).is_err());
    }

    #[test]
    fn observation_button_uses_title_only_as_a_final_name_fallback() {
        let title = "<button id=chosen type=button title='Show'></button>";
        let dom = document(&format!(
            "{title}<button type=button title='Show'>Hide</button>\
             <input type=button value='Update' title='Show'>\
             <input type=image alt='Send' title='Show'>"
        ));
        let index = dom.observation_button("Show").unwrap();
        assert_eq!(dom.element(index).unwrap().attr("id"), Some("chosen"));
        let duplicate = document(&format!("<button type=button>Show</button>{title}"));
        assert_eq!(
            duplicate.observation_button("Show").unwrap_err(),
            "ambiguous observation button"
        );
    }

    #[test]
    fn observation_button_requires_visible_enabled_standalone_html() {
        for html in [
            "<button>Show</button>",
            "<button type=submit>Show</button>",
            "<button type=reset>Show</button>",
            "<button type=button role=link>Show</button>",
            "<input type=button aria-label=Show>",
            "<div role=button>Show</div>",
            "<form><button type=button>Show</button></form>",
            "<a href='/next'><button type=button>Show</button></a>",
            "<div role=link><button type=button>Show</button></div>",
            "<button type=button role='button link'>Show</button>",
            "<div role='group LINK'><button type=button>Show</button></div>",
            "<div inert><button type=button>Show</button></div>",
            "<section style='display:none'><button type=button>Show</button></section>",
            "<fieldset disabled><button type=button>Show</button></fieldset>",
            "<div aria-disabled=true><button type=button>Show</button></div>",
        ] {
            assert!(document(html).observation_button("Show").is_err(), "{html}");
        }
        for attr in [
            "form",
            "formaction",
            "formenctype",
            "formmethod",
            "formnovalidate",
            "formtarget",
            "command",
            "commandfor",
            "popovertarget",
            "popovertargetaction",
        ] {
            let dom = document(&format!("<button type=button {attr}>Show</button>"));
            assert!(dom.observation_button("Show").is_err(), "{attr}");
        }
    }

    #[test]
    fn names_come_from_labels_and_content_in_document_order() {
        let dom = document(
            r#"
            <html lang="en" dir="ltr"><main lang="ar-EG" dir="RTL">
            <label for="q">بحث</label><label><input name="unrelated" id="q"> هنا </label>
            <label lang="ja-JP" dir="ltr">選択 <input type="checkbox" checked></label>
            <label for="u">unused</label><textarea id="u" aria-label="  A    B  ">private</textarea>
            <span id="second" hidden>移動</span><span id="first"> 次 <i hidden>no</i></span>
            <button aria-labelledby="first missing second first" aria-label="ignore">ignored</button>
            <a href="/next"><img alt="Continue"> now <script>ignored</script></a>
        "#,
        );
        let page = dom.controls(None, None, 0, 100).unwrap();
        let names: Vec<_> = page.controls.iter().map(|c| c.name.as_str()).collect();
        assert_eq!(names, ["بحث هنا", "選択", "A B", "次 移動", "Continue now"]);
        assert_eq!(page.controls[0].lang.as_deref(), Some("ar-EG"));
        assert_eq!(page.controls[0].dir.as_deref(), Some("rtl"));
        assert_eq!(page.controls[1].lang.as_deref(), Some("ja-JP"));
        assert_eq!(page.controls[1].dir.as_deref(), Some("ltr"));
        assert_eq!(page.controls[1].checked, Some(true));
        assert_eq!(
            dom.resolve_control("textbox", " A\n B ", true).unwrap(),
            dom.reference(&page.controls[2].reference).unwrap()
        );
        assert!(dom.resolve_control("textbox", "a b", true).is_err());
        assert!(!serde_json::to_string(&page).unwrap().contains("private"));
    }

    #[test]
    fn discovery_uses_connected_controls_and_keeps_disabled_duplicates() {
        let mut dom = document(
            r#"
            <template><button>Send</button></template><div inert><button>Send</button></div>
            <button hidden>Send</button><section aria-hidden="true"><button>Send</button></section>
            <button style="display: none">Send</button><div role="button">Send</div>
            <button id="original">Send</button><button id="other" disabled>Send</button>
            <input aria-label="Text" readonly><input type="hidden" aria-label="Text">
            <fieldset disabled><legend><button>Allowed</button></legend>
              <legend><button>Blocked</button></legend></fieldset>
        "#,
        );
        let buttons = dom.controls(Some("button"), Some("Send"), 0, 1).unwrap();
        assert_eq!(buttons.total, 2);
        assert_eq!(
            dom.resolve_control("button", "Send", false).unwrap_err(),
            "ambiguous control"
        );
        assert_eq!(
            dom.resolve_control("textbox", "Text", true).unwrap_err(),
            "control is read-only"
        );
        assert!(dom.resolve_control("button", "Allowed", false).is_ok());
        assert!(dom.resolve_control("button", "Allowed", true).is_err());
        assert_eq!(
            dom.resolve_control("button", "Blocked", false).unwrap_err(),
            "control is disabled"
        );
        let original = &buttons.controls[0].reference;
        let index = dom.reference(original).unwrap();
        dom.call("remove", index as i32, "", "").unwrap();
        assert!(dom.reference(original).is_err());
        assert_eq!(
            dom.resolve_control("button", "Send", false).unwrap_err(),
            "control is disabled"
        );
        let other = dom.call("byId", -1, "other", "").unwrap().as_i64().unwrap() as i32;
        dom.call("unset", other, "disabled", "").unwrap();
        assert_eq!(
            dom.resolve_control("button", "Send", false).unwrap(),
            other as usize
        );
        let now = dom.controls(Some("button"), Some("Send"), 0, 1).unwrap();
        assert!(now.revision > buttons.revision);
        assert_ne!(&now.controls[0].reference, original);
    }

    #[test]
    fn pagination_counts_all_filtered_controls_and_detects_late_ambiguity() {
        let mut html = String::from("<button>Duplicate</button>");
        for i in 0..133 {
            html.push_str(&format!("<button>{i}</button><a href='/'>x</a>"));
        }
        html.push_str("<button disabled>Duplicate</button>");
        let dom = document(&html);
        let first = dom.controls(Some("button"), None, 0, 100).unwrap();
        assert_eq!(
            (first.controls.len(), first.total, first.next_offset),
            (100, 135, Some(100))
        );
        let rest = dom.controls(Some("button"), None, 100, 100).unwrap();
        assert_eq!(
            (rest.controls.len(), rest.total, rest.next_offset),
            (35, 135, None)
        );
        let index = dom.resolve_control("button", "132", false).unwrap();
        assert_eq!(dom.reference(&rest.controls[33].reference).unwrap(), index);
        assert_eq!(
            dom.resolve_control("button", "Duplicate", false)
                .unwrap_err(),
            "ambiguous control"
        );
        assert!(dom.controls(None, None, usize::MAX, 1).is_err());
        assert!(dom.controls(None, None, 0, 0).is_err());
        assert!(dom.controls(None, None, 0, 101).is_err());
        assert!(dom.controls(Some("unsupported"), None, 0, 1).is_err());
    }

    #[test]
    fn option_state_tracks_fill_without_returning_form_values() {
        let mut dom = document(
            r#"
            <input id="pass" type="password" aria-label="Password" value="private-password">
            <label>Message<textarea>private-text</textarea></label>
            <input name="private-name" value="private-input">
            <input type="submit" value="private-submit">
            <label>Pick <select><option value="private-value">A</option>
            <option selected>private-option</option></select></label>
            <button aria-labelledby="pass">Confirm</button>
        "#,
        );
        let page = dom.controls(None, None, 0, 100).unwrap();
        let json = serde_json::to_string(&page).unwrap();
        assert!(!json.contains("private"));
        assert_eq!(page.controls[4].option_count, Some(2));
        assert_eq!(page.controls[4].selected_index, Some(1));
        let index = dom.resolve_control("combobox", "Pick", true).unwrap();
        dom.call("set", index as i32, "value", "private-value")
            .unwrap();
        let after = dom.controls(Some("combobox"), None, 0, 1).unwrap();
        assert_eq!(after.controls[0].selected_index, Some(0));
        assert!(dom.resolve_control("textbox", "", true).is_err());
    }

    #[test]
    fn overflows_fail_closed_instead_of_aliasing_a_name() {
        let prefix = "a".repeat(NAME_BYTES);
        let dom = document(&format!(
            "<button>{prefix}</button><button>{prefix}x</button>"
        ));
        assert_eq!(
            dom.resolve_control("button", &prefix, false).unwrap_err(),
            "control name limit exceeded"
        );
        let dom = document(&format!(
            "<button aria-labelledby='{}'>Reject</button>",
            "missing ".repeat(33)
        ));
        assert!(dom.controls(None, None, 0, 1).is_err());
        let dom = document(&format!(
            "<span id='x'>{}</span>{}",
            " ".repeat(512 * 1024),
            "<button aria-labelledby=x>Look</button>".repeat(70)
        ));
        assert_eq!(
            dom.controls(None, None, 0, 1).unwrap_err(),
            "control scan limit exceeded"
        );
    }
}
