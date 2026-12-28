//! The script-facing URL record permits the URL Standard's non-strict
//! ASCII domains and file paths. Never pass this record to a network client.
use super::{bounded, location_fields, path, quirks, Url, Value};
use std::borrow::Cow;
use url::{ParseError, Position};

const INVALID: &str = "invalid URL";

#[derive(Clone)]
pub(super) struct Record {
    url: Url,
    // A plain ASCII domain can be valid under the URL Standard even when
    // strict IDNA processing of an ACE label would fail.
    ascii_domain: Option<String>,
    // rust-url collapses leading slashes in file paths. Preserve the path
    // separately for serialization, relative resolution, and later setters.
    file_path: Option<String>,
}

fn clean(input: &str) -> Cow<'_, str> {
    let input = input.trim_matches(|c| c <= ' ');
    if input.contains(['\t', '\r', '\n']) {
        Cow::Owned(input.replace(['\t', '\r', '\n'], ""))
    } else {
        Cow::Borrowed(input)
    }
}

fn scheme(input: &str) -> Option<(&str, &str)> {
    let (scheme, tail) = input.split_once(':')?;
    (scheme.as_bytes().first()?.is_ascii_alphabetic()
        && scheme
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'+' | b'-' | b'.')))
    .then_some((scheme, tail))
}

// https://url.spec.whatwg.org/#concept-domain-to-ascii
// The non-strict ASCII branch lowercases the percent-decoded domain without
// attempting to decode Punycode. Let rust-url still check forbidden host
// characters, numeric final labels, port syntax, credentials and IPv4.
fn ascii_domain(host: &str) -> Option<String> {
    let mut bytes = host.bytes();
    let mut result = String::new();
    while let Some(b) = bytes.next() {
        let b = if b == b'%' {
            let high = char::from(bytes.next()?).to_digit(16)?;
            let low = char::from(bytes.next()?).to_digit(16)?;
            (high * 16 + low) as u8
        } else {
            b
        };
        // Reject decoded delimiters before reconstructing the authority.
        // They must never be reinterpreted as userinfo, path or port syntax.
        if !b.is_ascii() || b.is_ascii_control() || b" #%/:<>?@[\\]^|".contains(&b) {
            return None;
        }
        result.push(char::from(b.to_ascii_lowercase()));
    }
    result
        .split('.')
        .any(|label| label.starts_with("xn--"))
        .then_some(result)
}

impl Record {
    fn new(url: Url) -> Self {
        Self {
            url,
            ascii_domain: None,
            file_path: None,
        }
    }

    fn absolute(input: &str) -> Result<Self, String> {
        match Url::parse(input) {
            Ok(url) => return Ok(Self::new(url)),
            Err(ParseError::IdnaError) => {}
            Err(_) => return Err(INVALID.into()),
        }
        let (_, tail) = scheme(input).ok_or(INVALID)?;
        let rest = tail.trim_start_matches(['/', '\\']);
        let authority = rest.split(['/', '\\', '?', '#']).next().unwrap();
        let server = authority.rsplit('@').next().unwrap();
        let host = server.split(':').next().unwrap();
        let domain = ascii_domain(host).ok_or(INVALID)?;
        let start = input.len() - rest.len() + authority.len() - server.len();
        // Parse only the structure using non-ACE labels. The original domain
        // is used in every script-visible field, including origin and href.
        let mut structure = input.to_owned();
        structure.replace_range(start..start + host.len(), &domain.replace("xn--", "xn00"));
        let url = Url::parse(&structure).map_err(|_| INVALID)?;
        if !url.is_special() || !matches!(url.host(), Some(url::Host::Domain(_))) {
            return Err(INVALID.into());
        }
        Ok(Self {
            url,
            ascii_domain: Some(domain),
            file_path: None,
        })
    }

    pub(super) fn parse(input: &str, base: Option<&Self>) -> Result<Self, String> {
        let input = clean(input);
        let (relative, base) = match (scheme(&input), base) {
            (Some((name, tail)), _) if name.eq_ignore_ascii_case("file") => {
                return Self::file(tail, base.filter(|b| b.url.scheme() == "file"));
            }
            (None, Some(base)) if base.url.scheme() == "file" => {
                return Self::file(&input, Some(base));
            }
            (Some((name, tail)), Some(base))
                if base.url.is_special() && name.eq_ignore_ascii_case(base.url.scheme()) =>
            {
                (tail, base)
            }
            (None, Some(base)) => (input.as_ref(), base),
            _ => return Self::absolute(&input),
        };
        if base.url.cannot_be_a_base() {
            return base
                .url
                .join(relative)
                .map(Self::new)
                .map_err(|_| INVALID.into());
        }
        // Special authority ignores extra slashes, including reverse solidi.
        if relative.starts_with("//")
            || (base.url.is_special()
                && relative
                    .bytes()
                    .take_while(|b| matches!(b, b'/' | b'\\'))
                    .take(2)
                    .count()
                    == 2)
        {
            return Self::absolute(&format!("{}:{relative}", base.url.scheme()));
        }
        if relative.is_empty() || relative.starts_with(['?', '#']) {
            let mut copy = base.clone();
            copy.url = base.url.join(relative).map_err(|_| INVALID)?;
            return Ok(copy);
        }
        let mut next = base.clone();
        let path = next.split_suffix(relative);
        let path = if base.url.is_special() {
            path.replace('\\', "/")
        } else {
            path.to_owned()
        };
        let path = path::resolve(Some(base.url.path()), &path, false);
        if base.url.has_authority() {
            next.url.set_path(&path);
        } else {
            // A // prefix on a hostless path must not become an authority.
            // Rebuild the disambiguating /. even when the base lacked it.
            let prefix = if path.starts_with("//") { "/." } else { "" };
            let suffix = &next.url[Position::AfterPath..];
            return Self::absolute(&format!("{}:{prefix}{path}{suffix}", base.url.scheme()));
        }
        Ok(next)
    }

    fn split_suffix<'a>(&mut self, input: &'a str) -> &'a str {
        let (input, hash) = input
            .split_once('#')
            .map_or((input, None), |(p, f)| (p, Some(f)));
        let (path, query) = input
            .split_once('?')
            .map_or((input, None), |(p, q)| (p, Some(q)));
        self.url.set_query(query);
        self.url.set_fragment(hash);
        path
    }

    fn file(input: &str, base: Option<&Self>) -> Result<Self, String> {
        let mut record = match base {
            Some(base) => base.clone(),
            None => Self::new(Url::parse("file:///").unwrap()),
        };
        if input.is_empty() || input.starts_with(['?', '#']) {
            record.url = record.url.join(input).map_err(|_| INVALID)?;
            return Ok(record);
        }
        // Only the authority and path treat '\' as a separator.
        let end = input.find(['?', '#']).unwrap_or(input.len());
        let path = input[..end].replace('\\', "/");
        let resolved = if let Some(rest) = path.strip_prefix("//") {
            let host_end = rest.find('/').unwrap_or(rest.len());
            let (host, suffix) = rest.split_at(host_end);
            // A drive in the authority position starts the path instead.
            let (host, path) = if path::drive(host) {
                ("", rest)
            } else {
                (host, suffix)
            };
            record = Self::absolute(&format!("file://{host}/"))?;
            path::resolve(None, path, true)
        } else {
            let previous = base.map(|base| base.file_path.as_deref().unwrap_or(base.url.path()));
            path::resolve(previous, &path, true)
        };
        record.split_suffix(&input[end..]);
        record.file_path = Some(resolved);
        Ok(record)
    }

    pub(super) fn set(&mut self, field: &str, text: &str) -> Result<(), String> {
        let url = &mut self.url;
        match field {
            "href" => *self = Self::parse(text, None)?,
            "pathname" if url.scheme() == "file" => {
                let raw = text.replace(['\r', '\n', '\t'], "").replace('\\', "/");
                self.file_path = Some(path::resolve(None, &raw, true));
            }
            "pathname" => quirks::set_pathname(url, text),
            "search" => quirks::set_search(url, text),
            "hash" => quirks::set_hash(url, text),
            "protocol" => {
                if quirks::set_protocol(url, text).is_ok() && url.scheme() != "file" {
                    if let Some(path) = self.file_path.take() {
                        url.set_path(&path);
                    }
                }
            }
            "username" => quirks::set_username(url, text).unwrap_or_default(),
            "password" => quirks::set_password(url, text).unwrap_or_default(),
            "host" | "hostname" => {
                let setter = if field == "host" {
                    quirks::set_host
                } else {
                    quirks::set_hostname
                };
                if setter(url, text).is_ok() {
                    self.ascii_domain = None;
                } else if url.is_special() {
                    let end = text.find([':', '/', '\\', '?', '#']).unwrap_or(text.len());
                    if let Some(domain) = ascii_domain(&text[..end]) {
                        let host = format!("{}{}", domain.replace("xn--", "xn00"), &text[end..]);
                        if setter(url, &host).is_ok() {
                            self.ascii_domain = Some(domain);
                        }
                    }
                }
            }
            "port" => quirks::set_port(url, text).unwrap_or_default(),
            _ => return Err("unknown URL property".into()),
        }
        Ok(())
    }

    pub(super) fn fields(mut self) -> Result<Value, String> {
        // Encode only the final opaque-path space before a query or hash.
        let url = &mut self.url;
        if url.cannot_be_a_base()
            && url.path().ends_with(' ')
            && (url.query().is_some() || url.fragment().is_some())
        {
            let mut serialized = url.as_str().to_owned();
            let end = url[..Position::AfterPath].len();
            serialized.replace_range(end - 1..end, "%20");
            *url = Url::parse(&serialized).map_err(|_| INVALID)?;
        }
        let mut fields = location_fields(url);
        if let Some(domain) = self.ascii_domain {
            let host = format!("{domain}{}", &url[Position::AfterHost..Position::AfterPort]);
            fields["hostname"] = domain.into();
            fields["href"] = format!(
                "{}{}{}",
                &url[..Position::BeforeHost],
                host,
                &url[Position::AfterPort..]
            )
            .into();
            if url.scheme() != "file" {
                fields["origin"] = format!("{}://{host}", url.scheme()).into();
            }
            fields["host"] = host.into();
        }
        if let Some(path) = self.file_path {
            fields["href"] = format!(
                "file://{}{}{}",
                fields["host"].as_str().unwrap(),
                path,
                &url[Position::AfterPath..]
            )
            .into();
            fields["pathname"] = path.into();
        }
        bounded(fields["href"].as_str().ok_or(INVALID)?)?;
        fields["username"] = quirks::username(url).into();
        fields["password"] = quirks::password(url).into();
        Ok(fields)
    }
}
