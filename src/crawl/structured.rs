//! Inert JSON metadata and existing document readers, all from one revision.
//! Never pass metadata to script execution, link discovery or HTTP.
mod schema;
#[cfg(test)]
mod tests;

use super::{invalid, BrowserError, Dom};
use crate::{
    document::{ArticlePage, TablePage},
    security::{is_sensitive, redact_url},
};
use ring::digest::{Context, SHA256};
use serde::Serialize;
use serde_json::Value;
use std::{fs::File, io::Read, path::Path};
use url::Url;

const MAX_SCHEMA: usize = 8 * 1024;
const MAX_SOURCE: usize = 64 * 1024;
const MAX_BLOCKS: usize = 16;
const MAX_VALUES: usize = 1024;
const MAX_DEPTH: usize = 16;
const MAX_METADATA: usize = 32;
const MAX_TABLES: usize = 3;

/// Enable structured reads, optionally checking each projected result.
#[derive(Clone, Debug, Default)]
pub struct StructuredOptions {
    schema: Option<(schema::Rule, [u8; 32])>,
}

impl StructuredOptions {
    /// Read one trusted local schema before making requests or creating files.
    pub fn with_schema(path: &Path) -> Result<Self, BrowserError> {
        let error = || invalid("expected a supported local crawl schema of at most 8192 bytes");
        if !path
            .symlink_metadata()
            .is_ok_and(|m| m.is_file() && m.len() <= MAX_SCHEMA as u64)
        {
            return Err(error());
        }
        let mut bytes = Vec::new();
        File::open(path)
            .map_err(|_| error())?
            .take(MAX_SCHEMA as u64 + 1)
            .read_to_end(&mut bytes)
            .map_err(|_| error())?;
        if bytes.len() > MAX_SCHEMA {
            return Err(error());
        }
        let schema = schema::Rule::parse(&bytes).ok_or_else(error)?;
        Ok(Self {
            schema: Some((schema, fingerprint(&bytes))),
        })
    }

    pub(super) fn fingerprint(&self) -> [u8; 32] {
        self.schema
            .as_ref()
            .map_or_else(|| fingerprint(&[]), |(_, digest)| *digest)
    }

    fn finish(&self, mut page: StructuredPage) -> StructuredPage {
        if let Some((rule, _)) = &self.schema {
            // The verdict itself is absent from the object being checked.
            page.schema_valid = Some(serde_json::to_value(&page).is_ok_and(|v| rule.matches(&v)));
        }
        page
    }

    pub(super) fn document(&self, format: DataFormat, body: &[u8]) -> StructuredPage {
        let mut page = StructuredPage::default();
        if body.len() > MAX_SOURCE {
            page.truncated = true;
        } else if let Ok(text) = std::str::from_utf8(body) {
            let mut values = MAX_VALUES;
            page.push(
                format,
                text.strip_prefix('\u{feff}').unwrap_or(text),
                &mut values,
            );
        } else {
            // A replacement character could turn bad wire bytes into a valid document.
            page.invalid_json = 1;
        }
        self.finish(page)
    }

    pub(super) fn html(&self, dom: &Dom) -> StructuredPage {
        let mut page = StructuredPage::default();
        if let Ok(article) = dom.article(0, 12) {
            page.truncated |=
                article.next_offset.is_some() || article.blocks.iter().any(|b| b.truncated);
            page.article = Some(article);
        }
        for i in 0..MAX_TABLES {
            match dom.table(i, 0, 6) {
                Ok(table) => {
                    page.truncated |= table.table_count > MAX_TABLES
                        || table.next_offset.is_some()
                        || table.truncated;
                    let last = i + 1 == table.table_count;
                    page.tables.push(table);
                    if last {
                        break;
                    }
                }
                Err(error) if error == "no matching table" => break,
                Err(_) => {
                    page.invalid_tables += 1;
                    page.truncated = true;
                }
            }
        }
        let scripts = dom
            .crawl_data_scripts()
            .filter_map(|el| Some((DataFormat::parse(el.attr("type")?)?, el)));
        let mut bytes = MAX_SOURCE;
        let mut values = MAX_VALUES;
        'scripts: for (index, (format, script)) in scripts.enumerate() {
            if index == MAX_BLOCKS || values == 0 {
                page.truncated = true;
                break;
            }
            let mut source = String::new();
            for text in script.text() {
                if text.len() > bytes {
                    page.truncated = true;
                    break 'scripts;
                }
                bytes -= text.len();
                source.push_str(text);
            }
            page.push(format, &source, &mut values);
        }
        self.finish(page)
    }
}

fn fingerprint(bytes: &[u8]) -> [u8; 32] {
    let mut digest = Context::new(&SHA256);
    digest.update(b"structured-v1\0");
    digest.update(bytes);
    digest
        .finish()
        .as_ref()
        .try_into()
        .expect("SHA-256 is 32 bytes")
}

#[derive(Debug, Default, Serialize)]
pub struct StructuredPage {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub article: Option<ArticlePage>,
    pub tables: Vec<TablePage>,
    pub data: Vec<DataBlock>,
    pub schema_org: Vec<SchemaOrg>,
    pub invalid_json: usize,
    pub invalid_tables: usize,
    pub truncated: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub schema_valid: Option<bool>,
}

#[derive(Debug, Serialize)]
pub struct DataBlock {
    pub format: DataFormat,
    pub value: Value,
}

#[derive(Clone, Copy, Debug, Serialize, PartialEq)]
pub enum DataFormat {
    #[serde(rename = "json")]
    Json,
    #[serde(rename = "json-ld")]
    JsonLd,
}

impl DataFormat {
    pub(super) fn parse(mime: &str) -> Option<Self> {
        let mime = mime.split(';').next()?.trim();
        if mime.eq_ignore_ascii_case("application/json") {
            Some(Self::Json)
        } else if mime.eq_ignore_ascii_case("application/ld+json") {
            Some(Self::JsonLd)
        } else {
            None
        }
    }
}

/// A local index of explicitly declared Schema.org types, without context resolution.
#[derive(Debug, Serialize)]
pub struct SchemaOrg {
    pub data_index: usize,
    pub types: Vec<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub name: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub headline: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub description: Option<String>,
}

impl StructuredPage {
    fn push(&mut self, format: DataFormat, source: &str, remaining: &mut usize) {
        if !bounded_json(source.as_bytes()) {
            self.truncated = true;
            return;
        }
        let Ok(mut value) = serde_json::from_str(source) else {
            self.invalid_json += 1;
            return;
        };
        // Omit an oversized block as a unit. Never change a number or
        // return an incomplete array that might pass a declared schema.
        if !sanitize(&mut value, remaining) {
            self.truncated = true;
            return;
        }
        if format == DataFormat::JsonLd {
            self.index(&value, false);
        }
        self.data.push(DataBlock { format, value });
    }

    fn index(&mut self, value: &Value, inherited: bool) {
        if let Some(items) = value.as_array() {
            for item in items {
                self.index(item, inherited);
            }
            return;
        }
        let Some(object) = value.as_object() else {
            return;
        };
        let context = object.get("@context").map_or(inherited, schema_context);
        if let Some(kind) = object.get("@type") {
            let kinds = kind
                .as_array()
                .map_or_else(|| std::slice::from_ref(kind), Vec::as_slice);
            let mut types = Vec::new();
            for raw in kinds.iter().filter_map(Value::as_str) {
                let Some(name) = raw
                    .strip_prefix("https://schema.org/")
                    .or_else(|| raw.strip_prefix("http://schema.org/"))
                    .or_else(|| context.then_some(raw))
                else {
                    continue;
                };
                if name.len() > 64
                    || !name.starts_with(|c: char| c.is_ascii_alphabetic())
                    || !name.bytes().all(|b| b.is_ascii_alphanumeric())
                {
                    continue;
                }
                if types.len() == 8 {
                    self.truncated = true;
                    break;
                }
                types.push(name.to_owned());
            }
            if !types.is_empty() {
                if self.schema_org.len() == MAX_METADATA {
                    self.truncated = true;
                    return;
                }
                let text = |name: &str| object.get(name)?.as_str().map(str::to_owned);
                self.schema_org.push(SchemaOrg {
                    data_index: self.data.len(),
                    types,
                    name: text("name"),
                    headline: text("headline"),
                    description: text("description"),
                });
            }
        }
        if let Some(graph) = object.get("@graph") {
            self.index(graph, context);
        }
    }
}

fn schema_context(value: &Value) -> bool {
    let vocab = value.get("@vocab").unwrap_or(value);
    matches!(
        vocab.as_str(),
        Some(
            "https://schema.org"
                | "https://schema.org/"
                | "http://schema.org"
                | "http://schema.org/"
        )
    )
}

// Compare decimal values without expanding exponents or rounding through
// another float. Only called on valid JSON numbers from the same input cap.
fn decimal_key(token: &str) -> Option<(String, i64)> {
    let (mantissa, exponent) = match token.split_once(['e', 'E']) {
        Some((m, e)) => (m, e.parse::<i32>().ok()? as i64),
        None => (token, 0),
    };
    let scale = mantissa.split_once('.').map_or(0, |(_, f)| f.len());
    let digits = mantissa.trim_start_matches('-').replace('.', "");
    let trimmed = digits.trim_end_matches('0');
    if trimmed.is_empty() {
        return Some((String::new(), 0));
    }
    let mut significant = trimmed.trim_start_matches('0').to_owned();
    if token.starts_with('-') {
        significant.insert(0, '-');
    }
    Some((
        significant,
        exponent - scale as i64 + (digits.len() - trimmed.len()) as i64,
    ))
}

fn preserved_number(raw: &[u8]) -> bool {
    // Leave malformed input to the ordinary JSON parser. Small integers
    // never need a float or a second parse.
    if raw.len() < 19 && raw.iter().all(u8::is_ascii_digit) {
        return true;
    }
    let Ok(number) = serde_json::from_slice::<serde_json::Number>(raw) else {
        return true;
    };
    if !number.is_f64() {
        return true;
    }
    let token = std::str::from_utf8(raw).expect("ASCII number");
    decimal_key(token).is_some_and(|key| Some(key) == decimal_key(&number.to_string()))
}

// Bound recursion before entering serde. Omit a whole block if JSON
// serialization would silently change a number used in a fingerprint.
// Syntax validation (including matching delimiters) stays with serde_json.
fn bounded_json(bytes: &[u8]) -> bool {
    let (mut depth, mut quoted, mut escape) = (0usize, false, false);
    let mut number = None;
    // A sentinel terminates a top-level number at end of input.
    for (i, byte) in bytes
        .iter()
        .copied()
        .chain(std::iter::once(b' '))
        .enumerate()
    {
        if let Some(start) = number {
            if matches!(byte, b'0'..=b'9' | b'.' | b'+' | b'-' | b'e' | b'E') {
                continue;
            }
            if !preserved_number(&bytes[start..i]) {
                return false;
            }
            number = None;
        }
        match byte {
            _ if escape => escape = false,
            b'\\' if quoted => escape = true,
            b'"' => quoted = !quoted,
            b'-' | b'0'..=b'9' if !quoted => number = Some(i),
            b'[' | b'{' if !quoted => {
                depth += 1;
                if depth > MAX_DEPTH {
                    return false;
                }
            }
            b']' | b'}' if !quoted => depth = depth.saturating_sub(1),
            _ => {}
        }
    }
    true
}

fn sensitive(key: &str) -> bool {
    let key = key.trim();
    if is_sensitive(key) || key.contains(['?', '#', '=', ':']) {
        return true;
    }
    let compact = key
        .chars()
        .filter(char::is_ascii_alphanumeric)
        .collect::<String>()
        .to_ascii_lowercase();
    [
        "password",
        "passwd",
        "secret",
        "token",
        "session",
        "cookie",
        "csrf",
        "xsrf",
        "credential",
        "authorization",
        "privatekey",
        "apikey",
        "accesskey",
        "signature",
    ]
    .iter()
    .any(|word| compact.contains(word))
}

fn scrub_url(raw: &str) -> Option<String> {
    let raw = raw.trim();
    if !raw.contains(['@', '?', '#']) {
        return None;
    }
    // Preserve prose, relative references and IDs that need no redaction.
    // A synthetic base lets us inspect a query without using the page URL.
    let base = Url::parse("https://dashdom.invalid/").unwrap();
    let Ok(url) = base.join(raw) else {
        return Some("[REDACTED]".into());
    };
    let query_secret = url.query_pairs().any(|(key, _)| sensitive(&key));
    if !query_secret
        && url.username().is_empty()
        && url.password().is_none()
        && !url.fragment().is_some_and(|s| s.contains('='))
    {
        return None;
    }
    if !matches!(url.scheme(), "http" | "https") {
        return Some("[REDACTED]".into());
    }
    let mut clean = url.clone();
    if query_secret {
        clean.set_query(None);
        let mut pairs = clean.query_pairs_mut();
        for (key, value) in url.query_pairs() {
            pairs.append_pair(
                &key,
                if sensitive(&key) {
                    "[REDACTED]"
                } else {
                    &value
                },
            );
        }
    }
    let safe = redact_url(&clean);
    Some(
        if url.origin() == base.origin() && !raw.contains("://") && !raw.starts_with("//") {
            safe.trim_start_matches("https://dashdom.invalid")
                .to_owned()
        } else {
            safe
        },
    )
}

fn sanitize(value: &mut Value, remaining: &mut usize) -> bool {
    let Some(left) = remaining.checked_sub(1) else {
        return false;
    };
    *remaining = left;
    match value {
        Value::Object(map) => {
            if map.keys().any(|key| key.len() > 128) {
                return false;
            }
            map.retain(|key, _| !sensitive(key));
            map.values_mut().all(|v| sanitize(v, remaining))
        }
        Value::Array(items) => items.iter_mut().all(|v| sanitize(v, remaining)),
        Value::String(text) => {
            if text.len() > 2048 {
                return false;
            }
            if let Some(safe) = scrub_url(text) {
                *text = safe;
            }
            text.len() <= 2048
        }
        _ => true,
    }
}
