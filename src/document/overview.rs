//! A bounded first read. No extra requests and no editable field values.
use super::{
    redact_url, truncate, ArticleBlock, Control, Dom, ElementRef, Serialize, TablePage, Value,
    TITLE,
};
use std::fmt::Write;

#[derive(Debug, Serialize)]
pub struct Overview {
    pub url: String,
    pub revision: u64,
    pub title: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub canonical: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub description: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub author: Option<String>,
    pub blocks: Vec<ArticleBlock>,
    pub next_block: Option<usize>,
    pub forms: usize,
    pub controls: Vec<Control>,
    pub control_total: usize,
    pub products: Vec<Product>,
    pub products_truncated: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub table: Option<TablePage>,
}

#[derive(Debug, Serialize)]
pub struct Product {
    pub name: String,
    pub price: Option<String>,
    pub currency: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub brand: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub sku: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub availability: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub low_price: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub high_price: Option<String>,
}

fn scalar(value: &Value) -> Option<String> {
    match value {
        Value::String(s) if !s.trim().is_empty() => Some(truncate(s.trim(), 160)),
        Value::Number(n) => Some(n.to_string()),
        _ => None,
    }
}

fn products(json: &Value, out: &mut Vec<Product>) -> bool {
    if let Some(items) = json.as_array() {
        return items.iter().any(|item| products(item, out));
    }
    let Some(obj) = json.as_object() else {
        return false;
    };
    let kind = &json["@type"];
    if kind == "Product"
        || kind
            .as_array()
            .is_some_and(|a| a.iter().any(|t| t == "Product"))
    {
        if let Some(name) = scalar(&json["name"]) {
            if out.len() == 5 {
                return true;
            }
            let offer = &json["offers"];
            let offer = offer.get(0).unwrap_or(offer);
            out.push(Product {
                name,
                price: scalar(&offer["price"]),
                currency: scalar(&offer["priceCurrency"]),
                brand: scalar(&json["brand"]["name"]).or_else(|| scalar(&json["brand"])),
                sku: scalar(&json["sku"]),
                availability: scalar(&offer["availability"]),
                low_price: scalar(&offer["lowPrice"]),
                high_price: scalar(&offer["highPrice"]),
            });
        }
    }
    obj.get("@graph").is_some_and(|graph| products(graph, out))
}

impl Dom {
    pub(crate) fn overview(&self) -> Result<Overview, String> {
        let root = self.html.root_element();
        let article = self.article(0, 8)?;
        let controls = self.controls(None, None, 0, 16)?;
        let table = match self.table(0, 0, 3) {
            Ok(t) => Some(t),
            Err(e) if e == "no matching table" => None,
            Err(e) => return Err(e),
        };
        let mut items = Vec::new();
        let mut truncated = false;
        let mut budget = 64 * 1024;
        let mut forms = 0;
        let (mut author, mut description, mut canonical) = (None, None, None);
        for el in root.descendent_elements() {
            let tag = el.value().name();
            if !matches!(tag, "form" | "meta" | "link")
                && (truncated
                    || tag != "script"
                    || !el
                        .attr("type")
                        .is_some_and(|t| t.trim().eq_ignore_ascii_case("application/ld+json")))
            {
                continue;
            }
            if el
                .ancestors()
                .filter_map(ElementRef::wrap)
                .any(|a| a.value().name() == "template")
            {
                continue;
            }
            if tag == "link" {
                if canonical.is_none()
                    && el.attr("rel").is_some_and(|r| {
                        r.split_ascii_whitespace()
                            .any(|s| s.eq_ignore_ascii_case("canonical"))
                    })
                {
                    canonical = self.href(el);
                }
                continue;
            }
            if tag == "meta" {
                let name = el.attr("name").unwrap_or("");
                if let Some(content) = el.attr("content").map(str::trim).filter(|s| !s.is_empty()) {
                    if author.is_none() && name.eq_ignore_ascii_case("author") {
                        author = Some(truncate(content, 160));
                    }
                    if description.is_none() && name.eq_ignore_ascii_case("description") {
                        description = Some(truncate(content, 512));
                    }
                }
                continue;
            }
            if tag == "form" {
                forms += 1;
                continue;
            }
            let mut source = String::new();
            for text in el.text() {
                if text.len() > budget {
                    truncated = true;
                    break;
                }
                source.push_str(text);
                budget -= text.len();
            }
            if !truncated && !source.is_empty() {
                if let Ok(json) = serde_json::from_str(&source) {
                    truncated = products(&json, &mut items);
                }
            }
        }
        Ok(Overview {
            canonical,
            description,
            author,
            url: redact_url(&self.url),
            revision: self.revision,
            title: root
                .select(&TITLE)
                .next()
                .map(|el| super::visible_text(el, 512))
                .unwrap_or_default(),
            blocks: article.blocks,
            next_block: article.next_offset,
            forms,
            controls: controls.controls,
            control_total: controls.total,
            products: items,
            products_truncated: truncated,
            table,
        })
    }
}

// Keep scraped text out of raw HTML, embedded images and Markdown link syntax.
fn escape(input: &str) -> String {
    let mut out = String::new();
    for c in input.chars() {
        match c {
            '\r' | '\n' => out.push(' '),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            '&' => out.push_str("&amp;"),
            c => {
                if "\\*_[]()!|#~".contains(c) || c == char::from(96) {
                    out.push('\\');
                }
                out.push(c);
            }
        }
    }
    out
}

impl Overview {
    /// Render a readable preview. Use typed fields for exact data and paging.
    pub fn markdown(&self) -> String {
        let mut out = String::new();
        if !self.title.is_empty() {
            writeln!(out, "# {}\n", escape(&self.title)).unwrap();
        }
        for block in &self.blocks {
            let prefix = match block.tag.as_str() {
                "h1" | "h2" => "## ",
                "h3" | "h4" | "h5" | "h6" => "### ",
                "li" => "- ",
                "blockquote" => "> ",
                _ => "",
            };
            writeln!(out, "{prefix}{}\n", escape(&block.text)).unwrap();
            for link in &block.links {
                writeln!(out, "- [{}](<{}>)", escape(&link.text), link.href).unwrap();
            }
        }
        if self.next_block.is_some() {
            out.push_str("\n…\n");
        }
        for item in &self.products {
            writeln!(
                out,
                "\n- {} {} {}",
                escape(&item.name),
                escape(item.price.as_deref().unwrap_or("")),
                escape(item.currency.as_deref().unwrap_or(""))
            )
            .unwrap();
        }
        if let Some(t) = &self.table {
            let row = |cells: &[String]| {
                cells
                    .iter()
                    .map(|s| escape(s))
                    .collect::<Vec<_>>()
                    .join(" | ")
            };
            writeln!(
                out,
                "\n| {} |\n|{}",
                row(&t.columns),
                " --- |".repeat(t.columns.len())
            )
            .unwrap();
            for cells in &t.rows {
                writeln!(out, "| {} |", row(cells)).unwrap();
            }
        }
        if !self.controls.is_empty() {
            out.push_str("\n## Controls\n\n");
            for c in &self.controls {
                writeln!(out, "- {} — {} ({})", c.role, escape(&c.name), c.reference).unwrap();
            }
        }
        out
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn inspect(html: &str) -> Overview {
        Dom::new("https://example.org/catalog".parse().unwrap(), 200, html, 1)
            .unwrap()
            .overview()
            .unwrap()
    }

    #[test]
    fn metadata_and_aggregate_offers_are_structured_and_bounded() {
        let page = inspect(
            r#"<base href="/goods/"><link rel="canonical" href="green?token=private">
          <meta name="author" content="Tea Desk"><meta name="DESCRIPTION" content="Spring list">
          <script type="application/ld+json">{"@type":"Product","name":"Tea","sku":"G",
             "brand":{"name":"Tea Farm"},"offers":{"lowPrice":3,"highPrice":"7.99","priceCurrency":"INR"}}</script>"#,
        );
        let canonical = page.canonical.unwrap();
        assert!(
            canonical.starts_with("https://example.org/goods/green?")
                && !canonical.contains("private")
        );
        assert_eq!(page.author.as_deref(), Some("Tea Desk"));
        assert_eq!(page.description.as_deref(), Some("Spring list"));
        assert_eq!(page.products[0].brand.as_deref(), Some("Tea Farm"));
        assert_eq!(page.products[0].low_price.as_deref(), Some("3"));
        assert_eq!(page.products[0].high_price.as_deref(), Some("7.99"));
    }

    #[test]
    fn preview_limits_json_ld_and_escapes_markup() {
        let product = r#"{"@type":["Thing","Product"],"name":"Tea","offers":[{"price":4.99,"priceCurrency":"EUR"}]}"#;
        let graph = [product; 6].join(",");
        let page = inspect(&format!(
            r#"<script type="application/ld+json">malformed</script>
          <script type="application/ld+json">[{graph}]</script>
          <article><p>![tracker](bad) &lt;iframe&gt; <a href="item?token=hidden">details</a></p></article>"#
        ));
        assert_eq!(page.products.len(), 5);
        assert!(page.products_truncated);
        assert_eq!(page.products[0].price.as_deref(), Some("4.99"));
        let md = page.markdown();
        assert!(md.contains(r"\!\[tracker\]") && md.contains("&lt;iframe&gt;"));
        assert!(!md.contains("hidden"));
        let huge = inspect(&format!(
            r#"<script type="application/ld+json">{}{product}</script>"#,
            " ".repeat(65537)
        ));
        assert!(huge.products_truncated && huge.products.is_empty());
    }
}
