use scraper::{Html, Selector};
use serde::Serialize;
use url::Url;

const MAX_SNAPSHOT_TEXT_CHARS: usize = 4_000;
const MAX_INTERACTIVE_ELEMENTS: usize = 100;
const MAX_EXTRACTED_ELEMENTS: usize = 100;
const MAX_ELEMENT_TEXT_CHARS: usize = 1_000;

#[derive(Debug, Serialize)]
pub struct PageSnapshot {
    pub url: String,
    pub status: u16,
    pub title: String,
    pub text: String,
    pub elements: Vec<InteractiveElement>,
}

#[derive(Debug, Serialize, Clone)]
pub struct InteractiveElement {
    pub reference: String,
    pub tag: String,
    pub text: String,
    pub href: Option<String>,
}

#[derive(Debug, Serialize)]
pub struct ExtractedElement {
    pub tag: String,
    pub text: String,
}

pub fn snapshot(url: &Url, status: u16, html: &str, generation: u64) -> PageSnapshot {
    let document = Html::parse_document(html);
    let title = first_text(&document, "title");
    let text = first_text(&document, "body");
    let elements = Selector::parse("a[href],button,input,textarea,select,[role=button]")
        .ok()
        .map(|selector| {
            document
                .select(&selector)
                .take(MAX_INTERACTIVE_ELEMENTS)
                .enumerate()
                .map(|(index, element)| {
                    let href = element
                        .value()
                        .attr("href")
                        .and_then(|href| url.join(href).ok())
                        .map(|href| crate::security::redact_url(&href));
                    InteractiveElement {
                        reference: format!("g{generation}-e{index}"),
                        tag: element.value().name().to_owned(),
                        text: truncate(
                            &normalize_text(element.text().collect::<String>().as_str()),
                            MAX_ELEMENT_TEXT_CHARS,
                        ),
                        href,
                    }
                })
                .collect()
        })
        .unwrap_or_default();

    PageSnapshot {
        url: crate::security::redact_url(url),
        status,
        title,
        text: truncate(&normalize_text(&text), MAX_SNAPSHOT_TEXT_CHARS),
        elements,
    }
}

pub fn extract(html: &str, selector: &str, limit: usize) -> Result<Vec<ExtractedElement>, String> {
    let selector =
        Selector::parse(selector).map_err(|error| format!("invalid CSS selector: {error}"))?;
    let document = Html::parse_document(html);
    Ok(document
        .select(&selector)
        .take(limit.clamp(1, MAX_EXTRACTED_ELEMENTS))
        .map(|element| ExtractedElement {
            tag: element.value().name().to_owned(),
            text: truncate(
                &normalize_text(element.text().collect::<String>().as_str()),
                MAX_ELEMENT_TEXT_CHARS,
            ),
        })
        .collect())
}

pub fn link_for_reference(html: &str, generation: u64, reference: &str) -> Result<String, String> {
    let expected_prefix = format!("g{generation}-e");
    let Some(index) = reference
        .strip_prefix(&expected_prefix)
        .and_then(|index| index.parse::<usize>().ok())
    else {
        return Err("element reference is stale or invalid".to_owned());
    };
    let selector = Selector::parse("a[href],button,input,textarea,select,[role=button]")
        .map_err(|error| format!("failed to construct element selector: {error}"))?;
    let document = Html::parse_document(html);
    let element = document
        .select(&selector)
        .nth(index)
        .ok_or_else(|| "element reference is stale or invalid".to_owned())?;
    if element.value().name() != "a" {
        return Err("only links can be activated in the current static-page runtime".to_owned());
    }
    element
        .value()
        .attr("href")
        .map(str::to_owned)
        .ok_or_else(|| "link has no destination".to_owned())
}

fn first_text(document: &Html, selector: &str) -> String {
    Selector::parse(selector)
        .ok()
        .and_then(|selector| document.select(&selector).next())
        .map(|element| element.text().collect::<String>())
        .unwrap_or_default()
}

fn normalize_text(text: &str) -> String {
    text.split_whitespace().collect::<Vec<_>>().join(" ")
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
