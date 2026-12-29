//! Compact, revision-bound records consumed by the Playwright bridge.
use super::{flag, role_of, scan_state, Budget, Dom, ElementRef, Labels};
use crate::{
    document::{select, selector, truncate},
    security::{is_sensitive, redact_url},
};
use ego_tree::iter::Edge;
use serde_json::{json, Value};

fn private(el: ElementRef<'_>) -> bool {
    matches!(el.value().name(), "textarea" | "input" | "select")
        && (matches!(
            el.attr("type").unwrap_or("").to_ascii_lowercase().as_str(),
            "password" | "hidden" | "file"
        ) || ["name", "id", "autocomplete"]
            .iter()
            .any(|a| el.attr(a).is_some_and(is_sensitive)))
}

fn role(el: ElementRef<'_>) -> Option<&str> {
    if let Some(role) = el
        .attr("role")
        .and_then(|s| s.split_ascii_whitespace().next())
    {
        return Some(role);
    }
    match el.value().name() {
        "h1" | "h2" | "h3" | "h4" | "h5" | "h6" => Some("heading"),
        "img" if el.attr("alt") != Some("") => Some("img"),
        "ul" | "ol" => Some("list"),
        "li" => Some("listitem"),
        "p" => Some("paragraph"),
        "nav" => Some("navigation"),
        "tr" => Some("row"),
        "td" => Some("cell"),
        "th" if el.attr("scope") == Some("row") => Some("rowheader"),
        "th" => Some("columnheader"),
        "main" | "article" | "dialog" | "table" | "option" | "form" => Some(el.value().name()),
        "input"
            if el
                .attr("type")
                .is_some_and(|s| s.eq_ignore_ascii_case("search")) =>
        {
            Some("searchbox")
        }
        "input"
            if el
                .attr("type")
                .is_some_and(|s| s.eq_ignore_ascii_case("number")) =>
        {
            Some("spinbutton")
        }
        "input"
            if el
                .attr("type")
                .is_some_and(|s| s.eq_ignore_ascii_case("password")) =>
        {
            None
        }
        _ => role_of(el),
    }
}

fn exclude(el: ElementRef<'_>) -> bool {
    matches!(
        el.value().name(),
        "script" | "style" | "noscript" | "template"
    ) || private(el)
}

// Preserve actual text-node boundaries for textContent. Avoid serializing
// script bodies and sensitive field contents even when selecting an ancestor.
fn text_content(el: ElementRef<'_>, budget: &mut Budget) -> Result<(String, bool), String> {
    let mut text = String::new();
    let mut skip = None;
    for edge in el.traverse() {
        budget.charge(0)?;
        match edge {
            Edge::Open(n) if skip.is_none() => {
                if ElementRef::wrap(n).is_some_and(exclude) {
                    skip = Some(n.id());
                } else if let Some(t) = n.value().as_text() {
                    if text.len() + t.len() > 16384 {
                        text.extend(t.chars().take(4001));
                        return Ok((truncate(&text, 4000), true));
                    }
                    text.push_str(t);
                }
            }
            Edge::Close(n) if skip == Some(n.id()) => skip = None,
            _ => {}
        }
    }
    let too_long = text.chars().count() > 4000;
    Ok((truncate(&text, 4000), too_long))
}

// Playwright's :text-is() tests each direct text run, not all descendant
// text joined together. Only collect runs for unmasked, complete records.
// Omit the common case where the single run is already in "text".
fn text_runs(el: ElementRef<'_>, text: &str, budget: &mut Budget) -> Result<Option<Value>, String> {
    let mut runs = Vec::<String>::new();
    let mut adjacent = false;
    for child in el.children() {
        budget.charge(0)?;
        if let Some(value) = child.value().as_text() {
            if !adjacent {
                if runs.len() >= 64 {
                    return Ok(Some(Value::Null));
                }
                runs.push(String::new());
            }
            runs.last_mut().unwrap().push_str(value);
            adjacent = true;
        } else {
            adjacent = false;
        }
    }
    if runs.len() == 1 && runs[0] == text {
        return Ok(None);
    }
    Ok(Some(json!(runs)))
}

impl Dom {
    pub(crate) fn locators(&self, css: &str, offset: usize, limit: usize) -> Result<Value, String> {
        if !(1..=100).contains(&limit) || offset > 100_000 {
            return Err("invalid locator page".into());
        }
        let selector = selector(css)?;
        let mut budget = Budget::default();
        let labels = Labels::collect(self.html.root_element(), &mut budget)?;
        let mut records = Vec::new();
        let mut remaining = 384 * 1024_usize;
        let mut truncated = false;
        // The parser arena also contains detached nodes and inert template
        // fragments. Pagination must follow the current document order.
        for el in self
            .html
            .root_element()
            .descendent_elements()
            .filter(|el| selector.matches(el))
            .skip(offset)
        {
            if records.len() == limit {
                truncated = true;
                break;
            }
            let mut ancestors = Vec::new();
            let mut masked = false;
            for node in el.ancestors().filter_map(ElementRef::wrap) {
                if ancestors.len() >= 128 {
                    return Err("locator ancestor limit exceeded".into());
                }
                budget.charge(0)?;
                masked |= exclude(node);
                ancestors.push(self.id(node));
            }
            let tag = el.value().name();
            let index = self.indices[&el.id()];
            let disabled = scan_state(el, &mut budget, true)?.is_none_or(|s| s.disabled);
            let visible = scan_state(el, &mut budget, false)?.is_some()
                && !(tag == "input"
                    && el
                        .attr("type")
                        .is_some_and(|s| s.eq_ignore_ascii_case("hidden")));
            let (text, text_truncated) = if masked {
                (String::new(), false)
            } else {
                text_content(el, &mut budget)?
            };
            let mut attrs = json!({});
            for key in [
                "id",
                "name",
                "class",
                "type",
                "alt",
                "title",
                "role",
                "placeholder",
                "for",
                "aria-label",
                "aria-labelledby",
                "aria-hidden",
                "aria-expanded",
                "aria-checked",
                "aria-selected",
                "aria-level",
                "aria-disabled",
                "aria-pressed",
                "data-testid",
                "data-test",
                "data-test-id",
                "disabled",
                "readonly",
                "checked",
                "selected",
                "multiple",
                "hidden",
                "required",
                "tabindex",
                "lang",
                "dir",
            ] {
                if let Some(v) = el.attr(key) {
                    if v.len() > 4096 {
                        return Err("locator attribute limit exceeded".into());
                    }
                    attrs[key] = json!(v);
                }
            }
            if tag == "a" {
                if let Some(href) = self.href(el) {
                    attrs["href"] = json!(href);
                }
            }
            let role = role(el);
            let mut name = labels.name(el, &mut budget)?;
            if name.is_empty() {
                let inferred = match (tag, role) {
                    ("img", _) => el.attr("alt"),
                    ("input", Some("button")) if !masked && !private(el) => el.attr("value"),
                    (
                        _,
                        Some(
                            "heading" | "link" | "button" | "cell" | "rowheader" | "columnheader"
                            | "option" | "tab" | "menuitem",
                        ),
                    ) => Some(text.as_str()),
                    _ => el.attr("title"),
                };
                if let Some(s) = inferred {
                    name = s.split_whitespace().collect::<Vec<_>>().join(" ");
                }
            }
            let mut row = json!({"reference":self.id(el),"tag":tag,"ancestors":ancestors,
                "attributes":attrs,"text":text,"text_truncated":text_truncated,"visible":visible,
                "disabled":disabled,"readonly":el.attr("readonly").is_some() || flag(el,"aria-readonly"),
                "checked":if tag=="input" {self.is_checked(el)} else {flag(el,"aria-checked")},
                "focused": self.focused==Some(index),"name":name});
            if let Some(role) = role {
                row["role"] = json!(role);
            }
            if !masked && !private(el) {
                if !text_truncated && !text.is_empty() {
                    if let Some(runs) = text_runs(el, &text, &mut budget)? {
                        row["text_runs"] = runs;
                    }
                }
                match tag {
                    "input" | "textarea" => {
                        let fallback = if tag == "textarea" {
                            text.as_str()
                        } else if matches!(role, Some("checkbox" | "radio")) {
                            "on"
                        } else {
                            ""
                        };
                        let value = el.attr("value").unwrap_or(fallback);
                        if value.len() > 16384 {
                            return Err("locator value limit exceeded".into());
                        }
                        row["value"] = json!(value);
                    }
                    "select" => {
                        let options = self.options(el, &mut budget)?;
                        if options.nodes.len() > 256 {
                            return Err("locator option limit exceeded".into());
                        }
                        let mut items = Vec::new();
                        row["value"] = json!("");
                        for (pos, id) in options.nodes.into_iter().enumerate() {
                            let opt = self.element(id)?;
                            let value = select::value(opt);
                            let label = opt.attr("label").map(str::to_owned).unwrap_or_else(|| {
                                opt.text()
                                    .collect::<String>()
                                    .split_whitespace()
                                    .collect::<Vec<_>>()
                                    .join(" ")
                            });
                            if label.len() + value.len() > 4096 {
                                return Err("locator option too long".into());
                            }
                            if options.selected.first() == Some(&pos) {
                                row["value"] = json!(value);
                            }
                            items.push(json!({"value":value, "label":label, "selected":options.selected.contains(&pos), "disabled":select::disabled(opt)}));
                        }
                        row["options"] = json!(items);
                    }
                    _ => {}
                }
            }
            let size = serde_json::to_vec(&row)
                .map_err(|_| "locator encoding failed")?
                .len();
            if size > remaining {
                if records.is_empty() {
                    return Err("locator record too large".into());
                }
                truncated = true;
                break;
            }
            remaining -= size;
            records.push(row);
        }
        let next = truncated.then_some(offset + records.len());
        Ok(json!({"url":redact_url(&self.url),"revision":self.revision,
            "elements":records,"truncated":truncated,"next_offset":next}))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn page(markup: &str) -> Dom {
        Dom::new("https://example.org/".parse().unwrap(), 200, markup, 2).unwrap()
    }

    #[test]
    fn locator_pages_keep_tree_order_and_control_state() {
        let dom = page("<main><h2>Our <b>orders</b></h2><label for=c>Paid</label><input id=c type=checkbox checked><select multiple><option>A<option value=b selected>B</select></main>");
        let css = "main,h2,input,select";
        let first = dom.locators(css, 0, 2).unwrap();
        let second = dom.locators(css, 2, 2).unwrap();
        assert_eq!(first["revision"], dom.revision);
        assert_eq!(first["next_offset"], 2);
        assert!(second["next_offset"].is_null());
        let heading = &first["elements"][1];
        assert_eq!(heading["role"], "heading");
        assert_eq!(heading["name"], "Our orders");
        let checkbox = &second["elements"][0];
        assert_eq!(checkbox["ancestors"][0], first["elements"][0]["reference"]);
        assert_eq!(checkbox["name"], "Paid");
        assert_eq!(checkbox["checked"], true);
        assert_eq!(second["elements"][1]["value"], "b");
        assert_eq!(second["elements"][1]["options"][1]["selected"], true);
        assert!(dom.locators("*", 0, 101).is_err());
        assert!(dom.locators("*", 0, 0).is_err());
    }

    #[test]
    fn locators_skip_inert_and_detached_controls_and_follow_insertion_order() {
        let mut dom =
            page("<main><button>Last</button></main><template><button>Hidden</button></template>");
        let main = dom.call("query", -1, "main", "").unwrap().as_i64().unwrap() as i32;
        let fragment = dom.call("createFragment", -1, "", "").unwrap()[0]
            .as_i64()
            .unwrap() as i32;
        let first = dom
            .call("create", -1, "button", "")
            .unwrap()
            .as_i64()
            .unwrap() as i32;
        dom.call("setText", first, "First", "").unwrap();
        dom.call("append", fragment, &first.to_string(), "")
            .unwrap();
        let buttons = dom.locators("button", 0, 10).unwrap();
        assert_eq!(buttons["elements"].as_array().unwrap().len(), 1);
        dom.call("prepend", main, &fragment.to_string(), "")
            .unwrap();
        assert_eq!(
            dom.locators("button", 0, 1).unwrap()["elements"][0]["text"],
            "First"
        );
        assert_eq!(
            dom.locators("button", 1, 1).unwrap()["elements"][0]["text"],
            "Last"
        );
        dom.call("setHtml", main, "<p>new</p>", "").unwrap();
        assert!(dom.locators("*", 0, 100).is_ok());
        assert_eq!(
            dom.locators("button", 0, 10).unwrap()["elements"],
            json!([])
        );
    }

    #[test]
    fn locator_direct_text_preserves_boundaries_and_limits() {
        let dom = page("<main><p>A <b>B</b> C</p><span>plain</span></main>");
        let rows = dom.locators("main,p,span", 0, 100).unwrap();
        assert_eq!(rows["elements"][0]["text_runs"], json!([]));
        assert_eq!(rows["elements"][1]["text_runs"], json!(["A ", " C"]));
        assert_eq!(rows["elements"][1]["text"], "A B C");
        assert!(rows["elements"][2].get("text_runs").is_none());
        let dom = page(&format!("<main>{}</main>", "x<br>".repeat(65)));
        let rows = dom.locators("main", 0, 100).unwrap();
        assert_eq!(rows["elements"][0].get("text_runs"), Some(&Value::Null));
    }

    #[test]
    fn locator_values_and_ancestor_text_omit_private_controls_and_scripts() {
        let dom = page("<main><script>omit1</script><textarea name=token>omit2</textarea><input type=password value=omit3><input type=hidden value=omit4><a href='/?token=omit5'>OK</a><input type=submit name=secret value=omit6><select id=password><option>omit7</option></select></main>");
        let rows = dom.locators("*", 0, 100).unwrap().to_string();
        assert!(!rows.contains("omit"));
        assert!(rows.contains("OK"));
    }
}
