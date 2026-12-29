//! Bounded UTF-8 sitemap reader. Discovery is separate from URL admission.
//! The caller must enforce the response cap while downloading and apply URL,
//! origin, robots, depth, pacing and deduplication checks to every location.
//! This is a small XML 1.0 subset with ASCII qualified names. It never resolves
//! a namespace URI, follows a reference or accepts a DTD or arbitrary PI.

use std::borrow::Cow;

pub(crate) const MAX_BYTES: usize = 512 * 1024;
const MAX_LOCATIONS: usize = 256;
const MAX_LOCATION_BYTES: usize = 4096;
const MAX_DEPTH: usize = 16;
const MAX_ELEMENTS: usize = 8192;
const MAX_ATTRIBUTES: usize = 32;
const MAX_ATTRIBUTE_BYTES: usize = 4096;
const MAX_NAME_BYTES: usize = 128;
const SITEMAP: &str = "http://www.sitemaps.org/schemas/sitemap/0.9";
const XML: &str = "http://www.w3.org/XML/1998/namespace";
const XMLNS: &str = "http://www.w3.org/2000/xmlns/";

#[derive(Debug, PartialEq, Eq, Clone, Copy)]
pub(crate) enum Kind {
    UrlSet,
    Index,
}

#[derive(Debug, PartialEq, Eq)]
pub(crate) struct Sitemap {
    pub(crate) kind: Kind,
    /// Document order, duplicates retained. No URL normalization or redaction.
    pub(crate) locations: Vec<String>,
}

#[derive(Debug, PartialEq, Eq, Clone, Copy)]
pub(crate) enum Error {
    InvalidXml,
    UnsupportedXml,
    InvalidSitemap,
    LimitExceeded,
}

use self::Error::*;
type Result<T> = std::result::Result<T, Error>;

fn space(c: char) -> bool {
    matches!(c, ' ' | '\t' | '\r' | '\n')
}

fn xml_char(c: char) -> bool {
    matches!(c, '\t' | '\n' | '\r' | '\u{20}'..='\u{D7FF}' | '\u{E000}'..='\u{FFFD}' | '\u{10000}'..='\u{10FFFF}')
}

fn unescape(mut raw: &str) -> Result<Cow<'_, str>> {
    if !raw.contains('&') {
        return Ok(Cow::Borrowed(raw));
    }
    let mut out = String::with_capacity(raw.len());
    while let Some((before, reference)) = raw.split_once('&') {
        out.push_str(before);
        let (entity, rest) = reference.split_once(';').ok_or(InvalidXml)?;
        let c = match entity {
            "amp" => '&',
            "lt" => '<',
            "gt" => '>',
            "quot" => '"',
            "apos" => '\'',
            _ => {
                let number = entity.strip_prefix('#').ok_or(UnsupportedXml)?;
                let (digits, radix) = match number.strip_prefix('x') {
                    Some(hex) => (hex, 16),
                    None => (number, 10),
                };
                if !digits.bytes().all(|b| b.is_ascii_hexdigit()) {
                    return Err(InvalidXml);
                }
                u32::from_str_radix(digits, radix)
                    .ok()
                    .and_then(char::from_u32)
                    .filter(|c| xml_char(*c))
                    .ok_or(InvalidXml)?
            }
        };
        out.push(c);
        raw = rest;
    }
    out.push_str(raw);
    Ok(Cow::Owned(out))
}

// Keep the lexical rules independent of the sitemap vocabulary.
struct Input<'a>(&'a str);

impl<'a> Input<'a> {
    fn take(&mut self, s: &str) -> bool {
        if let Some(rest) = self.0.strip_prefix(s) {
            self.0 = rest;
            return true;
        }
        false
    }

    fn until(&mut self, end: &str) -> Result<&'a str> {
        let (text, rest) = self.0.split_once(end).ok_or(InvalidXml)?;
        self.0 = rest;
        Ok(text)
    }

    fn spaces(&mut self) -> bool {
        let size = self.0.len();
        self.0 = self.0.trim_start_matches(space);
        self.0.len() < size
    }

    fn name(&mut self) -> Result<&'a str> {
        let size = self
            .0
            .bytes()
            .take_while(|c| c.is_ascii_alphanumeric() || matches!(*c, b'-' | b'.' | b'_' | b':'))
            .count();
        if size > MAX_NAME_BYTES {
            return Err(LimitExceeded);
        }
        let (name, rest) = self.0.split_at(size);
        for part in name.split(':') {
            if !part.starts_with(|c: char| c.is_ascii_alphabetic() || c == '_') {
                return Err(InvalidXml);
            }
        }
        if name.matches(':').count() > 1 {
            return Err(InvalidXml);
        }
        self.0 = rest;
        Ok(name)
    }

    fn attribute(&mut self) -> Result<(&'a str, &'a str)> {
        let name = self.name()?;
        self.spaces();
        if !self.take("=") {
            return Err(InvalidXml);
        }
        self.spaces();
        let quote = if self.take("\"") {
            "\""
        } else if self.take("'") {
            "'"
        } else {
            return Err(InvalidXml);
        };
        let value = self.until(quote)?;
        if value.len() > MAX_ATTRIBUTE_BYTES {
            return Err(LimitExceeded);
        }
        if value.contains('<') {
            return Err(InvalidXml);
        }
        Ok((name, value))
    }

    fn declaration(&mut self) -> Result<()> {
        if !self.take("<?xml") {
            return Ok(());
        }
        let mut step = 0;
        loop {
            let separated = self.spaces();
            if step != 0 && self.take("?>") {
                return Ok(());
            }
            if !separated {
                return Err(InvalidXml);
            }
            step = match (step, self.attribute()?) {
                (0, ("version", "1.0")) => 1,
                (1, ("encoding", s)) if s.eq_ignore_ascii_case("UTF-8") => 2,
                (1 | 2, ("standalone", "yes" | "no")) => 3,
                _ => return Err(UnsupportedXml),
            };
        }
    }
}

enum Role {
    Root,
    Entry(Option<String>),
    Location(String),
    Metadata,
}

struct Frame<'a> {
    name: &'a str,
    role: Role,
    bindings: usize,
}

type Bindings<'a> = Vec<(&'a str, Cow<'a, str>)>;

fn namespace<'a>(bindings: &'a Bindings<'_>, prefix: &str) -> Result<&'a str> {
    if prefix == "xml" {
        return Ok(XML);
    }
    for (key, uri) in bindings.iter().rev() {
        if *key == prefix {
            return Ok(uri);
        }
    }
    if prefix.is_empty() {
        Ok("")
    } else {
        Err(InvalidXml)
    }
}

// Resolve declarations before ordinary attributes on the same start tag.
fn start_tag<'a>(input: &mut Input<'a>, bindings: &mut Bindings<'a>) -> Result<bool> {
    let first = bindings.len();
    let mut attrs = Vec::new();
    let empty = loop {
        let separated = input.spaces();
        if input.take("/>") {
            break true;
        }
        if input.take(">") {
            break false;
        }
        if !separated {
            return Err(InvalidXml);
        }
        if attrs.len() + bindings.len() - first >= MAX_ATTRIBUTES {
            return Err(LimitExceeded);
        }
        let (name, raw) = input.attribute()?;
        let value = unescape(raw)?;
        let prefix = if name == "xmlns" {
            ""
        } else if let Some(prefix) = name.strip_prefix("xmlns:") {
            prefix
        } else {
            attrs.push(name);
            continue;
        };
        if prefix == "xmlns"
            || value == XMLNS
            || (prefix == "xml") != (value == XML)
            || (!prefix.is_empty() && value.is_empty())
            || value.contains(space)
            || bindings[first..].iter().any(|(key, _)| *key == prefix)
        {
            return Err(InvalidXml);
        }
        bindings.push((prefix, value));
    };
    let mut expanded = Vec::new();
    for name in attrs {
        let key = match name.split_once(':') {
            Some((prefix, local)) => (namespace(bindings, prefix)?, local),
            None => ("", name),
        };
        if expanded.contains(&key) {
            return Err(InvalidXml);
        }
        expanded.push(key);
    }
    Ok(empty)
}

#[derive(Default)]
struct Reader<'a> {
    map: Option<Sitemap>,
    namespaced: bool,
    stack: Vec<Frame<'a>>,
    bindings: Bindings<'a>,
    elements: usize,
}

impl<'a> Reader<'a> {
    fn open(&mut self, input: &mut Input<'a>) -> Result<()> {
        self.elements += 1;
        if self.elements > MAX_ELEMENTS || self.stack.len() >= MAX_DEPTH {
            return Err(LimitExceeded);
        }
        let name = input.name()?;
        let bindings = self.bindings.len();
        let empty = start_tag(input, &mut self.bindings)?;
        let (prefix, local) = name.split_once(':').unwrap_or(("", name));
        let ns = namespace(&self.bindings, prefix)?;
        let own = ns == if self.namespaced { SITEMAP } else { "" };
        let role = match self.stack.last().map(|f| &f.role) {
            None if self.map.is_none() && matches!(ns, "" | SITEMAP) => {
                let kind = match local {
                    "urlset" => Kind::UrlSet,
                    "sitemapindex" => Kind::Index,
                    _ => return Err(InvalidSitemap),
                };
                self.map = Some(Sitemap {
                    kind,
                    locations: Vec::new(),
                });
                self.namespaced = ns == SITEMAP;
                Role::Root
            }
            Some(Role::Root) if own => {
                let map = self.map.as_ref().ok_or(InvalidSitemap)?;
                if !matches!(
                    (map.kind, local),
                    (Kind::UrlSet, "url") | (Kind::Index, "sitemap")
                ) {
                    return Err(InvalidSitemap);
                }
                if map.locations.len() >= MAX_LOCATIONS {
                    return Err(LimitExceeded);
                }
                Role::Entry(None)
            }
            Some(Role::Entry(None)) if own && local == "loc" => Role::Location(String::new()),
            Some(Role::Entry(_))
                if own && matches!(local, "lastmod" | "priority" | "changefreq") =>
            {
                Role::Metadata
            }
            Some(Role::Entry(_)) if !matches!(ns, "" | SITEMAP) => Role::Metadata,
            Some(Role::Metadata) => Role::Metadata,
            _ => return Err(InvalidSitemap),
        };
        self.stack.push(Frame {
            name,
            role,
            bindings,
        });
        if empty {
            self.close()?;
        }
        Ok(())
    }

    fn close(&mut self) -> Result<()> {
        let frame = self.stack.pop().ok_or(InvalidXml)?;
        self.bindings.truncate(frame.bindings);
        match frame.role {
            Role::Location(mut text) => {
                let trimmed = text.trim_matches(space);
                if trimmed.is_empty() || trimmed.contains(space) {
                    return Err(InvalidSitemap);
                }
                if text.len() != trimmed.len() {
                    text = trimmed.to_owned();
                }
                let Some(Role::Entry(location)) = self.stack.last_mut().map(|f| &mut f.role) else {
                    return Err(InvalidSitemap);
                };
                *location = Some(text);
            }
            Role::Entry(value) => self
                .map
                .as_mut()
                .ok_or(InvalidSitemap)?
                .locations
                .push(value.ok_or(InvalidSitemap)?),
            _ => {}
        }
        Ok(())
    }

    fn text(&mut self, raw: &str, cdata: bool) -> Result<()> {
        if self.stack.is_empty() {
            return if !cdata && raw.trim_matches(space).is_empty() {
                Ok(())
            } else {
                Err(InvalidXml)
            };
        }
        if !cdata && raw.contains("]]>") {
            return Err(InvalidXml);
        }
        let value = if cdata {
            Cow::Borrowed(raw)
        } else {
            unescape(raw)?
        };
        match self.stack.last_mut().map(|f| &mut f.role) {
            Some(Role::Location(text)) => {
                if value.len() > MAX_LOCATION_BYTES - text.len() {
                    return Err(LimitExceeded);
                }
                text.push_str(&value);
            }
            Some(Role::Metadata) => {}
            _ if !value.trim_matches(space).is_empty() => return Err(InvalidSitemap),
            _ => {}
        }
        Ok(())
    }
}

pub(crate) fn parse(xml: &str) -> Result<Sitemap> {
    if xml.len() > MAX_BYTES {
        return Err(LimitExceeded);
    }
    if !xml.chars().all(xml_char) {
        return Err(InvalidXml);
    }
    let mut input = Input(xml.strip_prefix('\u{feff}').unwrap_or(xml));
    input.declaration()?;
    let mut reader = Reader::default();
    while !input.0.is_empty() {
        if input.take("<!--") {
            let comment = input.until("-->")?;
            if comment.contains("--") || comment.ends_with('-') {
                return Err(InvalidXml);
            }
        } else if input.take("<![CDATA[") {
            reader.text(input.until("]]>")?, true)?;
        } else if input.take("</") {
            let name = input.name()?;
            input.spaces();
            if !input.take(">") || reader.stack.last().map(|f| f.name) != Some(name) {
                return Err(InvalidXml);
            }
            reader.close()?;
        } else if input.0.starts_with("<!") || input.0.starts_with("<?") {
            return Err(UnsupportedXml);
        } else if input.take("<") {
            reader.open(&mut input)?;
        } else {
            let (text, rest) = input.0.split_at(input.0.find('<').unwrap_or(input.0.len()));
            input.0 = rest;
            reader.text(text, false)?;
        }
    }
    if !reader.stack.is_empty() {
        return Err(InvalidXml);
    }
    reader.map.ok_or(InvalidSitemap)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn set(text: &str) -> String {
        format!("<urlset><url><loc>{text}</loc></url></urlset>")
    }

    #[test]
    fn order_duplicates_and_entities_survive() {
        let xml = "\u{feff}<?xml version='1.0' encoding=\"utf-8\" standalone='yes'?>
        <!-- header --><urlset xmlns='http://www.sitemaps.org/schemas/sitemap/0.9'>
          <url><loc> https://example.org/&#x8336;?x=&#49;&amp;y=&#x32; </loc><lastmod>2025-12-01</lastmod></url>
          <url><loc><![CDATA[https://e.test/?a=1&b=2]]></loc></url>
          <url><loc>https://e.test/<!-- split -->?a=1&amp;b=2</loc></url>
        </urlset><!-- end -->";
        let map = parse(xml).unwrap();
        assert_eq!(map.kind, Kind::UrlSet);
        assert_eq!(
            map.locations,
            [
                "https://example.org/茶?x=1&y=2",
                "https://e.test/?a=1&b=2",
                "https://e.test/?a=1&b=2",
            ]
        );
        // Decode exactly once. URL validity belongs to the downstream policy.
        assert_eq!(
            parse(&set("&quot;&apos;&lt;&gt;&amp;amp;"))
                .unwrap()
                .locations,
            ["\"'<>&amp;"]
        );
    }

    #[test]
    fn index_aliases_resolve_by_uri_not_prefix() {
        let xml = format!(
            r#"<s:sitemapindex xmlns:s="{SITEMAP}" xmlns:t="{SITEMAP}">
            <t:sitemap><s:loc>https://example.org/1.xml</s:loc></t:sitemap>
            <s:sitemap xmlns="{SITEMAP}"><loc>https://example.org/2.xml</loc></s:sitemap>
        </s:sitemapindex>"#
        );
        let map = parse(&xml).unwrap();
        assert_eq!(map.kind, Kind::Index);
        assert_eq!(
            map.locations,
            ["https://example.org/1.xml", "https://example.org/2.xml"]
        );
        assert_eq!(parse("<sitemapindex/>").unwrap().locations.len(), 0);
    }

    #[test]
    fn extension_locations_do_not_replace_or_inject_urls() {
        let xml = format!(
            r#"<urlset xmlns="{SITEMAP}" xmlns:i='urn:image' xmlns:s='{SITEMAP}'>
          <url>
            <i:image><i:loc>ignore</i:loc><loc>also-ignored</loc></i:image>
            <s:loc xmlns:s='urn:extension'>foreign</s:loc>
            <s:loc>https://example.org/main</s:loc>
            <x:link xml:lang='fr' href='https://other.example/' xmlns:x='urn:html'/>
          </url></urlset>"#
        );
        assert_eq!(parse(&xml).unwrap().locations, ["https://example.org/main"]);
        assert!(parse("<urlset xmlns='urn:other'><url><loc>a</loc></url></urlset>").is_err());
        assert!(
            parse("<urlset><url><x:loc xmlns:x='urn:foreign'>a</x:loc></url></urlset>").is_err()
        );
    }

    #[test]
    fn unsupported_declarations_and_untrusted_references_fail_closed() {
        for prefix in [
            "<?xml version='1.1'?>",
            "<?xml version='1.0' encoding='ISO-8859-1'?>",
            "<?xml-stylesheet href='https://e.test/style'?>",
            "<!DOCTYPE urlset>",
            "<!DOCTYPE urlset SYSTEM 'https://e.test/file'>",
            "<!DOCTYPE urlset [<!ENTITY e SYSTEM 'file:///not-used'>]>",
            "<!ENTITY amp 'text'>",
            "<?other?>",
        ] {
            assert!(parse(&format!("{prefix}<urlset/>")).is_err(), "{prefix}");
        }
        for text in [
            "&unknown;",
            "&",
            "&amp",
            "&#;",
            "&#x;",
            "&#+65;",
            "&#x110000;",
            "&#0;",
            "&#xD800;",
            "&#xfffe;",
            "&#999999999999999999;",
            "&#0x22;",
            "\u{1}",
        ] {
            assert!(parse(&set(text)).is_err(), "{text:?}");
        }
        assert!(parse("<urlset ignored='&undefined;'/>").is_err());
        assert!(parse("<urlset><url><loc>a</loc><lastmod>&e;</lastmod></url></urlset>").is_err());
    }

    #[test]
    fn malformed_xml_and_non_sitemap_elements_are_rejected() {
        for xml in [
            "",
            " \n",
            "not xml",
            "<html/>",
            "<URLSET/>",
            "<urlset>",
            "<urlset></sitemapindex>",
            "<urlset/><urlset/>",
            "<urlset/>tail",
            "<urlset/> <!-- unclosed",
            "<!--a--b--><urlset/>",
            "<urlset><!--x---></urlset>",
            "<urlset><![CDATA[",
            "<urlset a='1'a='2'/>",
            "<urlset x='<bad'/>",
            "<urlset a=b/>",
            "<urlset a='1' a='2'/>",
            "<s:urlset/>",
            "<urlset s:x='1'/>",
            "<urlset xmlns:a='urn:one' xmlns:a='urn:two'/>",
            "<urlset xmlns:a='urn:same' xmlns:b='urn:same' a:x='1' b:x='2'/>",
            "<urlset xmlns:xml='urn:fake'/>",
            "<urlset xmlns:xmlns='urn:fake'/>",
            "<urlset xmlns:p=''/>",
            "<urlset a::b='1'/>",
            "<urlset 0bad='1'/>",
            "<urlset><url/></urlset>",
            "<urlset><loc>wrong</loc></urlset>",
            "<urlset><url><loc>a</loc><loc>b</loc></url></urlset>",
            "<sitemapindex><url><loc>wrong</loc></url></sitemapindex>",
            "<urlset><sitemap><loc>wrong</loc></sitemap></urlset>",
        ] {
            assert!(parse(xml).is_err(), "{xml:?}");
        }
        for loc in ["", " \t", "a b", "<a/>", "a]]>b", "a<![CDATA[", "a<?xml?>"] {
            assert!(parse(&set(loc)).is_err(), "{loc:?}");
        }
    }

    #[test]
    fn byte_and_location_limits_are_strict_and_never_return_a_prefix() {
        let xml = "<urlset/>";
        let at_limit = format!("{}{}", xml, " ".repeat(MAX_BYTES - xml.len()));
        assert!(parse(&at_limit).is_ok());
        assert_eq!(parse(&(at_limit + " ")), Err(LimitExceeded));
        let entry = "<url><loc>a</loc></url>";
        let entries = |n| format!("<urlset>{}</urlset>", entry.repeat(n));
        assert_eq!(
            parse(&entries(MAX_LOCATIONS)).unwrap().locations.len(),
            MAX_LOCATIONS
        );
        assert_eq!(parse(&entries(MAX_LOCATIONS + 1)), Err(LimitExceeded));
        let decoded = "&#xE9;".repeat(MAX_LOCATION_BYTES / 2);
        assert!(parse(&set(&decoded)).is_ok());
        assert_eq!(
            parse(&set(&(decoded + "<![CDATA[x]]>"))),
            Err(LimitExceeded)
        );
    }

    #[test]
    fn structure_and_attribute_caps_are_enforced_even_for_ignored_metadata() {
        let metadata = |body: &str| {
            format!("<urlset><url><loc>a</loc><lastmod>{body}</lastmod></url></urlset>")
        };
        let nested = |n| format!("{}{}", "<x>".repeat(n), "</x>".repeat(n));
        assert!(parse(&metadata(&nested(MAX_DEPTH - 3))).is_ok());
        assert_eq!(parse(&metadata(&nested(MAX_DEPTH - 2))), Err(LimitExceeded));
        assert_eq!(
            parse(&metadata(&"<x/>".repeat(MAX_ELEMENTS))),
            Err(LimitExceeded)
        );
        let attributes = (0..=MAX_ATTRIBUTES)
            .map(|n| format!(" a{n}='x'"))
            .collect::<String>();
        assert_eq!(parse(&format!("<urlset{attributes}/>")), Err(LimitExceeded));
        assert_eq!(
            parse(&format!(
                "<urlset a='{}'/>",
                "x".repeat(MAX_ATTRIBUTE_BYTES + 1)
            )),
            Err(LimitExceeded)
        );
        assert_eq!(
            parse(&format!("<urlset {}='x'/>", "n".repeat(MAX_NAME_BYTES + 1))),
            Err(LimitExceeded)
        );
    }
}
