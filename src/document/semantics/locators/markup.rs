//! Bounded locator fragments. Only public markup is serialized. Scripts,
//! navigation URLs, comments and stored form values stay in the document.
use super::{exclude, Budget, Edge, ElementRef};

const LIMIT: usize = 32 * 1024;
const ERROR: &str = "locator markup exceeds 32 KiB";

fn blocked(el: ElementRef<'_>) -> bool {
    let tag = el.value().name();
    exclude(el)
        || el.value().name.ns != html5ever::ns!(html)
        || matches!(
            tag,
            "base"
                | "meta"
                | "link"
                | "iframe"
                | "frame"
                | "object"
                | "embed"
                | "textarea"
                | "xmp"
                | "plaintext"
                | "noembed"
                | "noframes"
        )
        || tag.len() > 64
        || !tag.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'-')
}

fn escape(out: &mut String, value: &str, attr: bool) -> Result<(), String> {
    if value.len() > LIMIT.saturating_sub(out.len()) {
        return Err(ERROR.into());
    }
    for c in value.chars() {
        match c {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            '"' if attr => out.push_str("&quot;"),
            '\u{a0}' => out.push_str("&nbsp;"),
            _ => out.push(c),
        }
        if out.len() > LIMIT {
            return Err(ERROR.into());
        }
    }
    Ok(())
}

pub(super) fn fragment(root: ElementRef<'_>, budget: &mut Budget) -> Result<String, String> {
    if root.ancestors().filter_map(ElementRef::wrap).any(blocked) || blocked(root) {
        return Ok(String::new());
    }
    let mut out = String::new();
    let mut skip = None;
    for edge in root.traverse() {
        budget.charge(0)?;
        match edge {
            Edge::Open(node) if skip.is_none() && node.id() != root.id() => {
                if let Some(el) = ElementRef::wrap(node) {
                    if blocked(el) {
                        skip = Some(node.id());
                        continue;
                    }
                    out.push('<');
                    out.push_str(el.value().name());
                    for key in [
                        "id",
                        "class",
                        "role",
                        "lang",
                        "dir",
                        "hidden",
                        "disabled",
                        "checked",
                        "selected",
                        "multiple",
                        "required",
                        "readonly",
                        "data-testid",
                    ] {
                        if let Some(value) = el.attr(key) {
                            budget.charge(value.len())?;
                            if value.len() > 4096 {
                                return Err("locator attribute limit exceeded".into());
                            }
                            out.push(' ');
                            out.push_str(key);
                            out.push_str("=\"");
                            escape(&mut out, value, true)?;
                            out.push('"');
                        }
                    }
                    out.push('>');
                } else if let Some(text) = node.value().as_text() {
                    escape(&mut out, text, false)?;
                }
            }
            Edge::Close(node) if skip == Some(node.id()) => skip = None,
            Edge::Close(node) if skip.is_none() && node.id() != root.id() => {
                if let Some(el) = ElementRef::wrap(node) {
                    let tag = el.value().name();
                    if !matches!(
                        tag,
                        "area"
                            | "br"
                            | "col"
                            | "hr"
                            | "img"
                            | "input"
                            | "param"
                            | "source"
                            | "track"
                            | "wbr"
                    ) {
                        out.push_str("</");
                        out.push_str(tag);
                        out.push('>');
                    }
                }
            }
            _ => {}
        }
        if out.len() > LIMIT {
            return Err(ERROR.into());
        }
    }
    Ok(out)
}
