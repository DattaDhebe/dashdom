//! Compact, revision-bound records consumed by the Playwright bridge.
use super::{flag, role_of, scan_state, Budget, Dom, ElementRef, Labels};
use crate::{
    document::{select, selector, truncate},
    security::{is_sensitive, redact_url},
};
use ego_tree::iter::Edge;
use serde_json::{json, Value};

mod markup;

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
fn text_content(
    el: ElementRef<'_>,
    budget: &mut Budget,
) -> Result<(String, bool, Option<String>), String> {
    let mut text = String::new();
    let mut visible = String::new();
    let mut skip = None;
    let mut hidden = None;
    for edge in el.traverse() {
        budget.charge(0)?;
        match edge {
            Edge::Open(n) if skip.is_none() => {
                if ElementRef::wrap(n).is_some_and(exclude) {
                    skip = Some(n.id());
                } else if let Some(child) = ElementRef::wrap(n) {
                    if n.id() != el.id()
                        && hidden.is_none()
                        && (child.attr("hidden").is_some() || crate::document::closed_dialog(child))
                    {
                        hidden = Some(n.id());
                    }
                } else if let Some(t) = n.value().as_text() {
                    if text.len() + t.len() > 16384 {
                        text.extend(t.chars().take(4001));
                        return Ok((truncate(&text, 4000), true, None));
                    }
                    text.push_str(t);
                    if hidden.is_none() {
                        visible.push_str(t);
                    }
                }
            }
            Edge::Close(n) if skip == Some(n.id()) => skip = None,
            Edge::Close(n) if hidden == Some(n.id()) => hidden = None,
            _ => {}
        }
    }
    let too_long = text.chars().count() > 4000;
    let distinct = (!too_long && visible != text).then_some(visible);
    Ok((truncate(&text, 4000), too_long, distinct))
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
    // Keep frame discovery separate from normal metadata. Never hand an
    // adapter a redacted URL to navigate or expose an unapproved origin.
    pub(crate) fn frame_sources(&self) -> Result<Value, String> {
        use crate::content_policy::Destination;
        let mut frames = Vec::new();
        let mut budget = Budget::default();
        for el in self
            .html
            .root_element()
            .select(&selector("iframe")?)
            .take(32)
        {
            budget.charge(0)?;
            if el.value().name.ns != html5ever::ns!(html)
                || ["srcdoc", "sandbox", "credentialless", "csp"]
                    .iter()
                    .any(|attr| el.attr(attr).is_some())
            {
                continue;
            }
            let mut masked = false;
            for parent in el.ancestors().filter_map(ElementRef::wrap) {
                budget.charge(0)?;
                masked |= exclude(parent);
            }
            let Some(src) = el
                .attr("src")
                .map(str::trim)
                .filter(|s| !s.is_empty() && s.len() <= 2048)
            else {
                continue;
            };
            let Ok(url) = self.resolve_url(src) else {
                continue;
            };
            let name = el
                .attr("name")
                .filter(|name| !name.is_empty())
                .or_else(|| el.attr("id"))
                .unwrap_or("");
            if masked
                || name.len() > 256
                || url.as_str().len() > 2048
                || !matches!(url.scheme(), "http" | "https")
                || url.query().is_some()
                || url.origin() != self.url.origin()
                || url.as_str() != redact_url(&url)
                || !self.content.request(Destination::Frame, &self.url, &url)
            {
                continue;
            }
            frames.push(json!({"reference":self.id(el), "name":name, "url":url.as_str()}));
            if frames.len() == 4 {
                break;
            }
        }
        Ok(json!({"revision":self.revision, "frames":frames}))
    }

    pub(crate) fn locators(
        &self,
        css: &str,
        offset: usize,
        limit: usize,
        attribute: Option<&str>,
        markup: bool,
    ) -> Result<Value, String> {
        if !(1..=100).contains(&limit) || offset > 100_000 {
            return Err("invalid locator page".into());
        }
        if let Some(key) = attribute {
            let marker = key.strip_prefix("data-").is_some_and(|suffix| {
                !suffix.is_empty()
                    && suffix.bytes().all(|b| {
                        b.is_ascii_lowercase() || b.is_ascii_digit() || matches!(b, b'-' | b'_')
                    })
            });
            if key.len() > 64 || (key != "value" && !marker) || is_sensitive(key) {
                return Err("unsupported locator attribute".into());
            }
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
            let disabled = !self.in_modal_scope(el)
                || scan_state(el, &mut budget, true)?.is_none_or(|s| s.disabled);
            let visible = scan_state(el, &mut budget, false)?.is_some()
                && !(tag == "input"
                    && el
                        .attr("type")
                        .is_some_and(|s| s.eq_ignore_ascii_case("hidden")));
            let (text, text_truncated, visible_text) = if masked {
                (String::new(), false, None)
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
                "aria-describedby",
                "aria-description",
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
            let mut resolved_href = None;
            if tag == "a" {
                if let Some(href) = self.href(el) {
                    if let Some(raw) = el.attr("href").filter(|raw| {
                        raw.len() <= 256
                            && raw.starts_with('#')
                            && raw[1..].bytes().all(|c| {
                                c.is_ascii_alphanumeric() || matches!(c, b'-' | b'_' | b'.' | b':')
                            })
                    }) {
                        attrs["href"] = json!(raw);
                        resolved_href = Some(href);
                    } else {
                        attrs["href"] = json!(href);
                    }
                }
            }
            if let Some(key) = attribute.filter(|_| !masked && !exclude(el)) {
                // Status words are opt-in. Never forward free-form data-* payloads.
                if let Some(raw) = el.attr(key).filter(|s| {
                    if key == "value" {
                        tag == "input"
                    } else if key == "data-state"
                        && !matches!(tag, "input" | "textarea" | "select" | "option")
                    {
                        matches!(
                            *s,
                            "" | "pending"
                                | "loading"
                                | "ready"
                                | "error"
                                | "idle"
                                | "open"
                                | "closed"
                                | "active"
                                | "inactive"
                                | "disabled"
                                | "enabled"
                        )
                    } else {
                        s.is_empty()
                    }
                }) {
                    if raw.len() > 4096 {
                        return Err("locator attribute limit exceeded".into());
                    }
                    attrs[key] = json!(raw);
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
            if let Some(value) = resolved_href {
                row["resolved_href"] = json!(value);
            }
            if let Some(value) = visible_text {
                row["inner_text"] = json!(value);
            }
            if markup {
                row["inner_html"] = json!(if masked {
                    String::new()
                } else {
                    markup::fragment(el, &mut budget)?
                });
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
                        let value = self.field_value(el).unwrap_or(fallback);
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
    fn frame_sources_require_ordinary_same_origin_http_documents() {
        let dom = page(
            r#"<iframe src="https://other.example/foreign"></iframe>
               <iframe src="blob:https://example.org/object"></iframe>
               <iframe src="/query?name=someone"></iframe>
               <iframe src="/fragment#token=value"></iframe>
               <iframe src="/restricted" csp="script-src 'none'"></iframe>
               <iframe src="/other" credentialless></iframe>
               <iframe src="/child#anchor" id="other" name="child"></iframe>
               <iframe src="/secondary" id="receipt"></iframe>"#,
        );
        let result = dom.frame_sources().unwrap();
        let children = result["frames"].as_array().unwrap();
        assert_eq!(children.len(), 2);
        assert_eq!(children[0]["url"], "https://example.org/child#anchor");
        assert_eq!(children[0]["name"], "child");
        assert_eq!(children[1]["name"], "receipt");
        assert!(children[0]["reference"].is_string());
        assert_eq!(result["revision"], dom.revision);
    }

    #[test]
    fn locator_pages_keep_tree_order_and_control_state() {
        let dom = page("<main><h2>Our <b>orders</b></h2><label for=c>Paid</label><input id=c type=checkbox checked><select multiple><option>A<option value=b selected>B</select></main>");
        let css = "main,h2,input,select";
        let first = dom.locators(css, 0, 2, None, false).unwrap();
        let second = dom.locators(css, 2, 2, None, false).unwrap();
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
        assert!(dom.locators("*", 0, 101, None, false).is_err());
        assert!(dom.locators("*", 0, 0, None, false).is_err());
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
        let buttons = dom.locators("button", 0, 10, None, false).unwrap();
        assert_eq!(buttons["elements"].as_array().unwrap().len(), 1);
        dom.call("prepend", main, &fragment.to_string(), "")
            .unwrap();
        assert_eq!(
            dom.locators("button", 0, 1, None, false).unwrap()["elements"][0]["text"],
            "First"
        );
        assert_eq!(
            dom.locators("button", 1, 1, None, false).unwrap()["elements"][0]["text"],
            "Last"
        );
        dom.call("setHtml", main, "<p>new</p>", "").unwrap();
        assert!(dom.locators("*", 0, 100, None, false).is_ok());
        assert_eq!(
            dom.locators("button", 0, 10, None, false).unwrap()["elements"],
            json!([])
        );
    }

    #[test]
    fn locator_direct_text_preserves_boundaries_and_limits() {
        let dom = page("<main><p>A <b>B</b> C</p><span>plain</span></main>");
        let rows = dom.locators("main,p,span", 0, 100, None, false).unwrap();
        assert_eq!(rows["elements"][0]["text_runs"], json!([]));
        assert_eq!(rows["elements"][1]["text_runs"], json!(["A ", " C"]));
        assert_eq!(rows["elements"][1]["text"], "A B C");
        assert!(rows["elements"][2].get("text_runs").is_none());
        let dom = page(&format!("<main>{}</main>", "x<br>".repeat(65)));
        let rows = dom.locators("main", 0, 100, None, false).unwrap();
        assert_eq!(rows["elements"][0].get("text_runs"), Some(&Value::Null));
    }

    #[test]
    fn locator_values_and_ancestor_text_omit_private_controls_and_scripts() {
        let dom = page("<main><script>omit1</script><textarea name=token>omit2</textarea><input type=password value=omit3><input type=hidden value=omit4><a href='/?token=omit5'>OK</a><input type=submit name=secret value=omit6><select id=password><option>omit7</option></select></main>");
        for attribute in [None, Some("value")] {
            let rows = dom
                .locators("*", 0, 100, attribute, false)
                .unwrap()
                .to_string();
            assert!(!rows.contains("omit"));
            assert!(rows.contains("OK"));
        }
    }

    #[test]
    fn locator_fragments_are_bounded_filtered_and_opt_in() {
        let dom = page(
            r##"<main><li id="station"> <strong>Kyoto &amp; Uji</strong><span hidden> staff</span> </li><script>private-script</script><input type=password value="private-secret"><textarea name=token>private-token</textarea><button id="a&quot;b" data-other="private-data" onclick="private-handler">OK</button><a href="?code=private-query">Exit</a></main>"##,
        );
        let row = &dom.locators("li", 0, 1, None, false).unwrap()["elements"][0];
        assert!(row.get("inner_html").is_none());
        assert_eq!(row["text"], " Kyoto & Uji staff ");
        assert_eq!(row["inner_text"], " Kyoto & Uji ");
        let markup = dom.locators("main", 0, 1, None, true).unwrap();
        let fragment = markup["elements"][0]["inner_html"].as_str().unwrap();
        assert_eq!(
            fragment,
            r#"<li id="station"> <strong>Kyoto &amp; Uji</strong><span hidden=""> staff</span> </li><button id="a&quot;b">OK</button><a>Exit</a>"#
        );
        let too_big = page(&format!("<section>{}</section>", "&amp;".repeat(7000)));
        assert!(too_big.locators("section", 0, 1, None, true).is_err());
        assert!(too_big.locators("section", 0, 1, None, false).is_ok());
    }

    #[test]
    fn only_known_status_words_and_simple_fragment_links_are_public() {
        let dom = page(
            r##"<output data-state="ready"></output><p data-state="some-other-data"></p><input data-state="open"><a href="#station">A</a><a href="#key=private">B</a>"##,
        );
        let selector = "output,p,input,a";
        let rows = dom
            .locators(selector, 0, 10, Some("data-state"), false)
            .unwrap();
        let rows = &rows["elements"];
        assert_eq!(rows[0]["attributes"]["data-state"], "ready");
        assert!(rows[1]["attributes"].get("data-state").is_none());
        assert!(rows[2]["attributes"].get("data-state").is_none());
        assert_eq!(rows[3]["attributes"]["href"], "#station");
        assert_eq!(rows[3]["resolved_href"], "https://example.org/#station");
        assert!(!rows[4].to_string().contains("private"));
        assert!(dom
            .locators(selector, 0, 10, Some("data-code"), false)
            .is_err());
    }

    #[test]
    fn locator_attributes_are_opt_in_bounded_and_private() {
        let dom = page(
            r#"<input value="" data-flag data-test="public">
          <input value="default" data-flag="private-payload">
          <input data-flag type="password" value="private-password">
          <input data-flag type="file" value="private-file">
          <input data-flag name="api_key" value="private-key">
          <select name="password"><option data-flag>private-option</option></select>"#,
        );
        let get = |attribute| {
            dom.locators("input,option", 0, 100, attribute, false)
                .unwrap()["elements"]
                .clone()
        };
        let plain = get(None);
        assert_eq!(plain[0]["attributes"], json!({"data-test":"public"}));
        let markers = get(Some("data-flag"));
        assert_eq!(markers[0]["attributes"]["data-flag"], "");
        let defaults = get(Some("value"));
        assert_eq!(defaults[0]["attributes"]["value"], "");
        assert_eq!(defaults[1]["attributes"]["value"], "default");
        for i in 1..=5 {
            assert!(markers[i]["attributes"].get("data-flag").is_none());
            if i > 1 {
                assert!(defaults[i]["attributes"].get("value").is_none());
            }
        }
        for rows in [plain, markers, defaults] {
            assert!(!rows.to_string().contains("private-"));
        }
        for key in [
            "data-",
            "data-password",
            "data-session",
            "data-*",
            "data-a,b",
            "style",
            "value ",
        ] {
            assert!(dom.locators("input", 0, 1, Some(key), false).is_err());
        }
        let long = format!("data-{}", "a".repeat(60));
        assert!(dom.locators("input", 0, 1, Some(&long), false).is_err());
        let dom = page(&format!("<input value='{}'>", "x".repeat(4097)));
        assert!(dom.locators("input", 0, 1, None, false).is_ok());
        assert!(dom.locators("input", 0, 1, Some("value"), false).is_err());
        let dom = page(&format!("<input value='{}'>", "x".repeat(16385)));
        assert!(dom.locators("input", 0, 1, None, false).is_err());
    }
}
