//! Stateless encoders for the crawl's committed pages. The caller owns the
//! byte budget, checkpoint order, buffering and durability of each record.
use super::CrawledPage;
use serde::{Deserialize, Serialize};
use std::io::{self, Write};

/// Wire names used in checkpoint metadata.
#[derive(Clone, Copy, Debug, Serialize, Deserialize, Eq, PartialEq)]
#[serde(rename_all = "lowercase")]
pub enum ExportFormat {
    Jsonl,
    Csv,
    Markdown,
}

impl ExportFormat {
    pub fn extension(self) -> &'static str {
        match self {
            Self::Jsonl => "jsonl",
            Self::Csv => "csv",
            Self::Markdown => "md",
        }
    }
}

/// Start a new stream. A resumed stream with a committed header skips this call.
pub fn write_header(
    writer: &mut impl Write,
    format: ExportFormat,
    fingerprints: bool,
    structured: bool,
) -> io::Result<()> {
    match format {
        ExportFormat::Jsonl => Ok(()),
        ExportFormat::Csv => {
            writer.write_all(
                b"url,depth,attempt,status,title,text,overview,texts,control,script_issues",
            )?;
            if structured {
                writer.write_all(b",structured")?;
            }
            writer.write_all(b",error")?;
            if fingerprints {
                writer.write_all(b",sha256,change,duplicate_of")?;
            }
            writer.write_all(b"\r\n")
        }
        ExportFormat::Markdown => writer.write_all(b"# Crawl report\n\n"),
    }
}

/// Emit one final page, including a terminal failure. Only pass the public
/// crawl projection, never the original URL, request or pending queue entry.
/// Discard any partial bytes on error before committing the output prefix.
pub fn write_page(
    writer: &mut impl Write,
    format: ExportFormat,
    page: &CrawledPage,
    fingerprints: bool,
    structured: bool,
) -> io::Result<()> {
    match format {
        ExportFormat::Jsonl => {
            serde_json::to_writer(&mut *writer, page)?;
            writer.write_all(b"\n")
        }
        ExportFormat::Csv => csv_page(writer, page, fingerprints, structured),
        ExportFormat::Markdown => markdown_page(writer, page),
    }
}

// Format controls can obscure a leading formula or change the apparent
// order of a heading. Preserve exact strings in the machine-readable JSON.
fn invisible(c: char) -> bool {
    matches!(c, '\u{061c}' | '\u{200b}'..='\u{200f}' | '\u{202a}'..='\u{202e}'
        | '\u{2060}'..='\u{206f}' | '\u{feff}')
}

fn needs_text_prefix(value: &str) -> bool {
    for c in value.chars() {
        if c.is_control()
            || invisible(c)
            || matches!(c, '=' | '+' | '-' | '@' | '＝' | '＋' | '－' | '＠' | '−')
        {
            return true;
        }
        if !c.is_whitespace() {
            return false;
        }
    }
    false
}

// Quote a JSON object or array as it is serialized, without a second buffer.
// The same writer handles plain text cells. Retain tabs and embedded line
// endings inside quotes, and replace bare C0 controls and DEL in plain text.
struct CsvContent<'a, W>(&'a mut W);

impl<W: Write> Write for CsvContent<'_, W> {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        let first = bytes
            .iter()
            .position(|&b| matches!(b, b'"' | 0..=8 | 11 | 12 | 14..=31 | 127));
        match first {
            Some(0) => {
                let replacement: &[u8] = if bytes[0] == b'"' {
                    b"\"\""
                } else {
                    "�".as_bytes()
                };
                self.0.write_all(replacement)?;
                Ok(1)
            }
            Some(n) => self.0.write(&bytes[..n]),
            None => self.0.write(bytes),
        }
    }

    fn flush(&mut self) -> io::Result<()> {
        self.0.flush()
    }
}

fn csv_text(out: &mut impl Write, value: &str) -> io::Result<()> {
    out.write_all(b"\"")?;
    if needs_text_prefix(value) {
        out.write_all(b"'")?;
    }
    CsvContent(&mut *out).write_all(value.as_bytes())?;
    out.write_all(b"\"")
}

// These nested values start with an opening bracket or brace. An empty
// cell denotes an absent value, distinct from a present empty JSON array.
fn csv_json<T: Serialize>(out: &mut impl Write, value: Option<&T>) -> io::Result<()> {
    out.write_all(b",")?;
    if let Some(data) = value {
        out.write_all(b"\"")?;
        serde_json::to_writer(CsvContent(&mut *out), data)?;
        out.write_all(b"\"")?;
    }
    Ok(())
}

fn csv_page(
    out: &mut impl Write,
    page: &CrawledPage,
    fingerprints: bool,
    structured: bool,
) -> io::Result<()> {
    csv_text(out, &page.url)?;
    write!(out, ",{},{},", page.depth, page.attempt)?;
    if let Some(status) = page.status {
        write!(out, "{status}")?;
    }
    out.write_all(b",")?;
    csv_text(out, &page.title)?;
    out.write_all(b",")?;
    csv_text(out, &page.text)?;
    csv_json(out, page.overview.as_ref())?;
    csv_json(out, page.texts.as_ref())?;
    csv_json(out, page.control.as_ref())?;
    csv_json(out, page.script_issues.as_ref())?;
    if structured {
        csv_json(out, page.structured.as_ref())?;
    }
    out.write_all(b",")?;
    if let Some(error) = page.error {
        csv_text(out, error)?;
    }
    if fingerprints {
        if let Some(id) = &page.fingerprint {
            write!(out, ",{},{},", id.sha256, id.change.label())?;
            if let Some(url) = &id.duplicate_of {
                csv_text(out, url)?;
            }
        } else {
            out.write_all(b",,,")?;
        }
    }
    out.write_all(b"\r\n")
}

// Put untrusted strings within a single labeled line. Escape punctuation
// and entities so a page cannot supply Markdown headings, images or HTML.
fn inline(out: &mut impl Write, value: &str) -> io::Result<()> {
    let mut start = 0;
    for (index, c) in value.char_indices() {
        let replacement = match c {
            '\r' | '\n' | '\t' | '\u{2028}' | '\u{2029}' => " ",
            '<' => "&lt;",
            '>' => "&gt;",
            '&' => "&amp;",
            c if c.is_control() || invisible(c) => "�",
            '\\' | '*' | '_' | '[' | ']' | '(' | ')' | '!' | '|' | '#' | '~' | '$' | '\u{60}' => {
                out.write_all(&value.as_bytes()[start..index])?;
                out.write_all(b"\\")?;
                start = index;
                continue;
            }
            _ => continue,
        };
        out.write_all(&value.as_bytes()[start..index])?;
        out.write_all(replacement.as_bytes())?;
        start = index + c.len_utf8();
    }
    out.write_all(&value.as_bytes()[start..])
}

fn field(out: &mut impl Write, label: &str, value: &str) -> io::Result<()> {
    write!(out, "**{label}** ")?;
    inline(out, value)?;
    out.write_all(b"\n\n")
}

fn matches_list(out: &mut impl Write, label: &str, values: &[String]) -> io::Result<()> {
    writeln!(out, "### {label} ({})\n", values.len())?;
    for (i, value) in values.iter().enumerate() {
        write!(out, "{}. ", i + 1)?;
        let mut value = value.trim_start();
        if value.is_empty() {
            out.write_all(b"_(empty)_")?;
        } else {
            // A list marker or horizontal rule here would create a nested block.
            let suffix = value.trim_start_matches(|c: char| c.is_ascii_digit());
            let digits = value.len() - suffix.len();
            if value.starts_with(['+', '-']) {
                out.write_all(b"\\")?;
            } else if (1..=9).contains(&digits) && suffix.starts_with('.') {
                out.write_all(&value.as_bytes()[..digits])?;
                out.write_all(b"\\")?;
                value = suffix;
            }
            inline(out, value)?;
        }
        writeln!(out)?;
    }
    if !values.is_empty() {
        writeln!(out)?;
    }
    Ok(())
}

fn markdown_page(out: &mut impl Write, page: &CrawledPage) -> io::Result<()> {
    out.write_all(b"## ")?;
    if page.title.trim().is_empty() {
        out.write_all(b"Untitled page")?;
    } else {
        inline(out, &page.title)?;
    }
    out.write_all(b"\n\n")?;
    field(out, "URL", &page.url)?;
    match page.status {
        Some(status) => write!(out, "**HTTP {status}**")?,
        None => out.write_all(b"**No HTTP response**")?,
    }
    writeln!(out, " · Depth {} · Attempt {}\n", page.depth, page.attempt)?;
    if let Some(error) = page.error {
        field(out, "Error", error)?;
    }
    if let Some(id) = &page.fingerprint {
        field(out, "Change", id.change.label())?;
        field(out, "SHA-256", &id.sha256)?;
        if let Some(url) = &id.duplicate_of {
            field(out, "Duplicate of", url)?;
        }
    }
    if !page.text.is_empty() {
        field(out, "Preview", &page.text)?;
    }
    if let Some(issues) = &page.script_issues {
        writeln!(
            out,
            "**Script issues** Blocked sources {} · Failed sources {} · Exceptions {}\n",
            issues.blocked_sources, issues.failed_sources, issues.exceptions
        )?;
    }
    if let Some(values) = &page.texts {
        matches_list(out, "Extracted text", values)?;
    }
    if let Some(control) = &page.control {
        matches_list(out, "Before scripts", &control.texts)?;
        let state = if control.initialized {
            "initialized"
        } else {
            "initialization incomplete"
        };
        writeln!(
            out,
            "**Script candidates** {} · {state}\n",
            control.script_candidates
        )?;
    }
    if let Some(data) = &page.structured {
        out.write_all(b"### Structured data\n\n")?;
        writeln!(
            out,
            "Invalid JSON {} / Invalid tables {} / Truncated {}\n",
            data.invalid_json, data.invalid_tables, data.truncated
        )?;
        if let Some(valid) = data.schema_valid {
            field(out, "Schema", if valid { "Valid" } else { "Invalid" })?;
        }
        if let Some(article) = &data.article {
            for block in &article.blocks {
                field(out, "Article", &block.text)?;
                for link in &block.links {
                    field(out, "Link", &link.href)?;
                }
            }
        }
        for table in &data.tables {
            writeln!(out, "#### Table {}\n", table.index + 1)?;
            if !table.caption.is_empty() {
                field(out, "Caption", &table.caption)?;
            }
            field(out, "Columns", &table.columns.join(" | "))?;
            for row in &table.rows {
                field(out, "Row", &row.join(" | "))?;
            }
        }
        for item in &data.schema_org {
            field(out, "Schema.org", &item.types.join(", "))?;
        }
        for block in &data.data {
            let label = match block.format {
                super::DataFormat::Json => "JSON",
                super::DataFormat::JsonLd => "JSON-LD",
            };
            field(out, label, &block.value.to_string())?;
        }
    }
    if let Some(overview) = &page.overview {
        out.write_all(b"### Overview\n\n")?;
        for (label, value) in [
            ("Author", &overview.author),
            ("Description", &overview.description),
            ("Canonical URL", &overview.canonical),
        ] {
            if let Some(text) = value {
                field(out, label, text)?;
            }
        }
        writeln!(
            out,
            "Article blocks in preview {} · Forms {} · Controls {} · Products in preview {}\n",
            overview.blocks.len(),
            overview.forms,
            overview.control_total,
            overview.products.len()
        )?;
        if let Some(table) = &overview.table {
            writeln!(
                out,
                "**Table** Rows {} · Columns {}\n",
                table.total,
                table.columns.len()
            )?;
        }
        for product in &overview.products {
            field(out, "Product", &product.name)?;
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::crawl::{ScriptIssues, StaticControl};
    use crate::document::Dom;
    use url::Url;

    const FORMATS: [ExportFormat; 3] = [
        ExportFormat::Jsonl,
        ExportFormat::Csv,
        ExportFormat::Markdown,
    ];

    fn page() -> CrawledPage {
        CrawledPage {
            fingerprint: None,
            url: "https://example.org/stops".into(),
            depth: 2,
            attempt: 1,
            status: Some(200),
            title: "Kyoto".into(),
            text: "Track 6".into(),
            overview: None,
            structured: None,
            texts: None,
            control: None,
            script_issues: None,
            error: None,
        }
    }

    fn extracted() -> CrawledPage {
        let mut item = page();
        item.texts = Some(vec!["中央, \"west\"".into(), String::new()]);
        item.control = Some(StaticControl {
            texts: vec!["Loading".into()],
            script_candidates: 2,
            initialized: true,
        });
        item.script_issues = Some(ScriptIssues {
            failed_sources: 1,
            ..ScriptIssues::default()
        });
        let dom = Dom::new(
            Url::parse(&item.url).unwrap(),
            200,
            r#"<head><meta name="author" content="A &amp; B"></head><body><p>Tracks</p></body>"#,
            0,
        )
        .unwrap();
        item.overview = Some(dom.overview().unwrap());
        item
    }

    fn record(format: ExportFormat, page: &CrawledPage) -> String {
        let mut out = Vec::new();
        write_page(&mut out, format, page, false, false).unwrap();
        String::from_utf8(out).unwrap()
    }

    #[test]
    fn stable_formats_extensions_and_headers() {
        for (format, name, ext, expected) in [
            (ExportFormat::Jsonl, "jsonl", "jsonl", ""),
            (ExportFormat::Csv, "csv", "csv",
             "url,depth,attempt,status,title,text,overview,texts,control,script_issues,error\r\n"),
            (ExportFormat::Markdown, "markdown", "md", "# Crawl report\n\n"),
        ] {
            assert_eq!(format.extension(), ext);
            let encoded = serde_json::to_string(&format).unwrap();
            assert_eq!(encoded, format!("\"{name}\""));
            assert_eq!(serde_json::from_str::<ExportFormat>(&encoded).unwrap(), format);
            let mut header = Vec::new();
            write_header(&mut header, format, false, false).unwrap();
            assert_eq!(header, expected.as_bytes());
        }
        assert!(serde_json::from_str::<ExportFormat>("\"xml\"").is_err());
    }

    #[test]
    fn jsonl_retains_exact_public_fields_and_one_line_per_page() {
        let mut first = extracted();
        first.text = "line 1\r\nline 2\u{0} 🔔".into();
        let last = CrawledPage {
            status: None,
            error: Some("timeout"),
            attempt: 3,
            ..page()
        };
        let mut bytes = Vec::new();
        write_header(&mut bytes, ExportFormat::Jsonl, false, false).unwrap();
        write_page(&mut bytes, ExportFormat::Jsonl, &first, false, false).unwrap();
        write_page(&mut bytes, ExportFormat::Jsonl, &last, false, false).unwrap();
        assert_eq!(bytes.last(), Some(&b'\n'));
        let parsed: Vec<serde_json::Value> = bytes
            .split(|b| *b == b'\n')
            .take(2)
            .map(|row| serde_json::from_slice(row).unwrap())
            .collect();
        assert_eq!(bytes.iter().filter(|b| **b == b'\n').count(), 2);
        assert_eq!(
            parsed,
            [
                serde_json::to_value(&first).unwrap(),
                serde_json::to_value(&last).unwrap()
            ]
        );
        assert!(parsed[0].get("attempt").is_none());
        assert_eq!(parsed[1]["attempt"], 3);
        assert!(parsed[1]["status"].is_null());
    }

    #[test]
    fn csv_handles_quotes_line_breaks_and_terminal_errors() {
        let first = CrawledPage {
            title: "=1+1".into(),
            text: "京都, \"west\"\r\nOsaka".into(),
            ..page()
        };
        assert_eq!(record(ExportFormat::Csv, &first),
            "\"https://example.org/stops\",2,1,200,\"'=1+1\",\"京都, \"\"west\"\"\r\nOsaka\",,,,,\r\n");
        let last = CrawledPage {
            title: String::new(),
            text: String::new(),
            status: None,
            attempt: 4,
            error: Some("timeout"),
            ..page()
        };
        assert_eq!(
            record(ExportFormat::Csv, &last),
            "\"https://example.org/stops\",2,4,,\"\",\"\",,,,,\"timeout\"\r\n"
        );
    }

    #[test]
    fn csv_preserves_nested_json_and_distinguishes_no_extraction_from_no_matches() {
        fn quote(value: &impl Serialize) -> String {
            let json = serde_json::to_string(value).unwrap().replace('"', "\"\"");
            format!("\"{json}\"")
        }
        let mut item = extracted();
        let fields = [
            quote(&item.overview),
            quote(&item.texts),
            quote(&item.control),
            quote(&item.script_issues),
        ];
        assert!(record(ExportFormat::Csv, &item).ends_with(&format!(",{},\r\n", fields.join(","))));
        item = page();
        item.texts = Some(vec![]);
        assert!(record(ExportFormat::Csv, &item).ends_with(",,\"[]\",,,\r\n"));
    }

    #[test]
    fn csv_treats_formula_starters_as_text_even_after_whitespace() {
        for value in [
            "=1",
            "  +1",
            "-1",
            "@a",
            "\t1",
            "\r1",
            "\n1",
            "\u{feff}=1",
            "\u{200b}+1",
            "\u{a0}＠a",
            "＝1",
            "＋1",
            "－1",
        ] {
            let mut out = Vec::new();
            csv_text(&mut out, value).unwrap();
            assert_eq!(String::from_utf8(out).unwrap(), format!("\"'{value}\""));
        }
        let mut out = Vec::new();
        csv_text(&mut out, "North\u{0} + East").unwrap();
        assert_eq!(String::from_utf8(out).unwrap(), "\"North� + East\"");
    }

    #[test]
    fn markdown_preserves_report_structure_around_untrusted_text() {
        let mut item = extracted();
        item.title = "Board *today*\r\n## New heading".into();
        item.text = "<img src=x> ![map](track) \u{60}run\u{60}\u{202e}".into();
        let md = record(ExportFormat::Markdown, &item);
        assert!(md.starts_with("## Board \\*today\\*  \\#\\# New heading\n\n"));
        assert!(!md.contains("<img") && !md.contains("![map]") && !md.contains('\u{202e}'));
        assert!(md.contains("&lt;img src=x&gt;"));
        assert!(md.contains("### Extracted text (2)\n\n1. 中央, \"west\"\n2. _(empty)_"));
        assert!(md.contains("### Before scripts (1)"));
        assert!(md.contains("Failed sources 1"));
        assert!(md.contains("**Author** A &amp; B"));
        assert!(md.ends_with("\n\n"));
        item.texts = Some(vec!["  ---".into(), "1. Indigo".into(), "+ Red".into()]);
        assert!(record(ExportFormat::Markdown, &item)
            .contains("1. \\---\n2. 1\\. Indigo\n3. \\+ Red\n"));
        item.title.clear();
        item.status = None;
        item.error = Some("request_failed");
        let md = record(ExportFormat::Markdown, &item);
        assert!(md.starts_with("## Untitled page\n"));
        assert!(md.contains("**No HTTP response**"));
        assert!(md.contains("**Error** request\\_failed"));
    }

    #[test]
    fn bounded_sink_errors_propagate_for_every_format() {
        let page = extracted();
        for format in FORMATS {
            let mut storage = [0; 24];
            let mut sink = &mut storage[..];
            assert!(write_page(&mut sink, format, &page, false, false).is_err());
            if format != ExportFormat::Jsonl {
                assert!(write_header(&mut &mut storage[..2], format, false, false).is_err());
            }
        }
    }

    #[test]
    fn short_writes_and_resumed_pages_produce_the_same_bytes() {
        #[derive(Default)]
        struct Short(Vec<u8>);
        impl Write for Short {
            fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
                let n = bytes.len().min(2);
                self.0.extend_from_slice(&bytes[..n]);
                Ok(n)
            }

            fn flush(&mut self) -> io::Result<()> {
                panic!("The caller owns durability")
            }
        }
        let first = extracted();
        let last = CrawledPage {
            text: "A \"late\" train\r\nat 京都".into(),
            attempt: 2,
            ..page()
        };
        for format in FORMATS {
            let mut expected = Vec::new();
            write_header(&mut expected, format, false, false).unwrap();
            write_page(&mut expected, format, &first, false, false).unwrap();
            write_page(&mut expected, format, &last, false, false).unwrap();
            let mut start = Short::default();
            write_header(&mut start, format, false, false).unwrap();
            write_page(&mut start, format, &first, false, false).unwrap();
            let mut tail = Short::default();
            write_page(&mut tail, format, &last, false, false).unwrap();
            start.0.extend_from_slice(&tail.0);
            assert_eq!(start.0, expected);
        }
    }

    #[test]
    fn long_extractions_stream_as_individual_values() {
        #[derive(Default)]
        struct Counts {
            total: usize,
            largest: usize,
        }
        impl Write for Counts {
            fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
                self.total += bytes.len();
                self.largest = self.largest.max(bytes.len());
                Ok(bytes.len())
            }

            fn flush(&mut self) -> io::Result<()> {
                panic!("The caller owns durability")
            }
        }
        let mut item = page();
        item.texts = Some(vec!["x".repeat(1000); 100]);
        for format in FORMATS {
            let mut sink = Counts::default();
            write_page(&mut sink, format, &item, false, false).unwrap();
            assert!(sink.total >= 100_000);
            assert!(sink.largest <= 1_000);
        }
    }
}
