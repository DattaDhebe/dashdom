//! Locale identifiers and date patterns use baked CLDR data, independent of the
//! machine's language settings and without filesystem or network lookups.
use icu_locale::{
    extensions::unicode::{Key, Value as Keyword},
    Locale, LocaleCanonicalizer, LocaleExpander,
};
use serde_json::{json, Value};
use std::collections::BTreeMap;

const INVALID: &str = "invalid locale identifier or option";
const LIMIT: usize = 255;

fn parse(tag: &str) -> Option<Locale> {
    // ICU accepts some non-BCP 47 separators. ECMAScript requires hyphens
    // and a language subtag, even on input containing a script subtag.
    if tag.len() > LIMIT || !tag.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-') {
        return None;
    }
    let mut subtags = tag.split('-');
    let language = subtags.next()?;
    if !matches!(language.len(), 2..=3) || !language.bytes().all(|b| b.is_ascii_alphabetic()) {
        return None;
    }
    let mut extensions = 0u64;
    for subtag in subtags {
        if subtag.len() == 1 {
            if subtag.eq_ignore_ascii_case("x") {
                break; // Private-use subtags may themselves be singletons.
            }
            let bit = 1u64 << subtag.chars().next()?.to_digit(36)?;
            if extensions & bit != 0 {
                return None;
            }
            extensions |= bit;
        }
    }
    Locale::try_from_str(tag).ok()
}

fn apply(locale: &mut Locale, options: &str) -> Option<()> {
    if options.is_empty() {
        return Some(());
    }
    let values: BTreeMap<&str, &str> = serde_json::from_str(options).ok()?;
    for (key, value) in values {
        match key {
            "language" => locale.id.language = value.parse().ok()?,
            "script" => locale.id.script = Some(value.parse().ok()?),
            "region" => locale.id.region = Some(value.parse().ok()?),
            "ca" | "co" | "hc" | "kf" | "kn" | "nu" => {
                let key: Key = key.parse().ok()?;
                let value: Keyword = value.parse().ok()?;
                locale.extensions.unicode.keywords.set(key, value);
            }
            _ => return None,
        }
    }
    Some(())
}

pub(super) fn access(mode: i32, tag: &str, options: &str) -> Result<Value, String> {
    if options.len() > 2048 {
        return Err(INVALID.into());
    }
    let mut locale = parse(tag).ok_or(INVALID)?;
    apply(&mut locale, options).ok_or(INVALID)?;
    LocaleCanonicalizer::new_common().canonicalize(&mut locale);
    match mode {
        0 | 1 => {}
        2 => {
            LocaleExpander::new_common().maximize(&mut locale.id);
        }
        3 => {
            LocaleExpander::new_common().minimize(&mut locale.id);
        }
        _ => return Err(INVALID.into()),
    }
    let tag = locale.to_string();
    if tag.len() > LIMIT {
        return Err(INVALID.into());
    }
    if mode == 0 {
        return Ok(Value::String(tag));
    }
    let mut result = json!({
        "tag": tag,
        "baseName": locale.id.to_string(),
        "language": locale.id.language.to_string(),
        "script": locale.id.script.map(|value| value.to_string()),
        "region": locale.id.region.map(|value| value.to_string()),
    });
    for (key, value) in locale.extensions.unicode.keywords.iter() {
        result[key.as_str()] = Value::String(value.to_string());
    }
    Ok(result)
}

/// Look up one bundled CLDR record. The first row per language is its
/// regional default. Never treat a language tag as a resource path.
pub(super) fn date_pattern(tag: &str) -> Value {
    if tag.is_empty() || tag.len() > LIMIT {
        return Value::Null;
    }
    for row in include_str!("date_patterns.tsv").lines() {
        if let Some((name, data)) = row.split_once('\t') {
            if name == tag || name.split_once('-').is_some_and(|(lang, _)| lang == tag) {
                return Value::String(data.to_owned());
            }
        }
    }
    Value::Null
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{
        document::Dom,
        network::Network,
        script::{Kind, Script, Source, State},
        security::NetworkPolicy,
    };
    use std::sync::Arc;

    #[tokio::test]
    async fn locale_lists_and_objects_are_bounded_and_local_to_a_page() {
        let code = r#"
            if (Intl.Locale.prototype.old || Object.keys(Intl).length)
                throw new Error("shared or enumerable properties");
            Intl.Locale.prototype.old = true;
            const error = (f, expected) => {
                try { f(); } catch (e) { if (e.name === expected) return; }
                throw new Error("expected " + expected);
            };
            const canonical = Intl.getCanonicalLocales;
            error(() => canonical({length:257}), "RangeError");
            error(() => canonical({length:Infinity}), "RangeError");
            error(() => canonical("en-x" + "-abc".repeat(64)), "RangeError");
            error(() => canonical([Symbol()]), "TypeError");
            error(() => new Intl.Locale("en", null), "TypeError");
            error(() => new Intl.Locale("en_US", null), "TypeError");
            if (String(new Intl.Locale("sh", {language:"en"})) !== "en-Latn")
                throw new Error("lost script from language alias");
            error(() => new Intl.Locale("en_", {get language() {throw new Error();}}), "RangeError");
            error(() => new Intl.Locale("en", {calendar:"a"}), "RangeError");
            const base = new Intl.Locale("en-gb");
            base.toString = () => "de";
            const inputs = Object.create({0:"FR"});
            inputs.length = 256;
            inputs[255] = base;
            document.title = canonical(inputs).join(",");
        "#;
        for generation in 1..=2 {
            let url = "https://example.invalid/".parse().unwrap();
            let state = State::new(Dom::new(url, 200, "<body>", generation).unwrap());
            let source = Source {
                kind: Kind::Classic,
                element: None,
                src: None,
                code: code.into(),
            };
            let network = Arc::new(Network::new(NetworkPolicy::new(false)));
            let _script = Script::start(
                state.clone(),
                vec![source],
                network,
                Default::default(),
                true,
            )
            .await
            .unwrap();
            assert_eq!(state.read(|dom| dom.snapshot().title).unwrap(), "fr,en-GB");
        }
    }

    #[test]
    fn canonical_and_likely_subtags_preserve_extensions() {
        assert_eq!(access(0, "iw-il", "").unwrap(), "he-IL");
        assert_eq!(access(0, "de-x-a-a", "").unwrap(), "de-x-a-a");
        let expanded = access(2, "zh-TW-u-kn", "").unwrap();
        assert_eq!(expanded["tag"], "zh-Hant-TW-u-kn");
        assert_eq!(expanded["kn"], "");
        let result = access(3, "en-Latn-GB-u-nu-latn", "").unwrap();
        assert_eq!(result["tag"], "en-GB-u-nu-latn");
        let result = access(
            1,
            "en-US-u-kn",
            r#"{"region":"in","kn":"false","ca":"indian"}"#,
        )
        .unwrap();
        assert_eq!(result["tag"], "en-IN-u-ca-indian-kn-false");
    }

    #[test]
    fn malformed_or_unbounded_inputs_are_rejected() {
        for tag in [
            "",
            "en_US",
            "und-",
            "Latn",
            "en-u-ca-gregory-U-kn",
            "en-x",
            "en-1901-1901",
        ] {
            assert!(access(0, tag, "").is_err(), "{tag}");
        }
        assert!(access(0, &format!("en-x{}", "-abcd".repeat(64)), "").is_err());
        let expanded = format!("sh-x{}-a", "-ab".repeat(83));
        assert_eq!(expanded.len(), LIMIT);
        assert!(access(0, &expanded, "").is_err());
        assert!(access(1, "en", r#"{"region":"USA"}"#).is_err());
        assert!(access(1, "en", &" ".repeat(2049)).is_err());
    }
}
