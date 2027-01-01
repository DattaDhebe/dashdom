//! Literal custom properties on the document root, without fetching CSS
//! or constructing a layout tree. Unsupported selectors never match.
use super::*;
use cssparser::{
    parse_important, AtRuleParser, CowRcStr, DeclarationParser, ParseError, Parser, ParserInput,
    ParserState, QualifiedRuleParser, RuleBodyItemParser, RuleBodyParser, StyleSheetParser, Token,
};

const MAX_CSS: usize = 256 * 1024;
const MAX_PROPERTIES: usize = 256;
const MAX_VALUE: usize = 4096;
const MAX_NAME: usize = 256;

#[derive(Default)]
pub(super) struct Properties {
    specificity: u8,
    values: HashMap<String, (bool, u8, String)>,
}

impl Dom {
    pub(super) fn root_style(&self, index: i32, name: &str) -> Value {
        if name.len() > MAX_NAME || !name.starts_with("--") {
            return Value::Null;
        }
        let Ok(root) = self.element(index as usize) else {
            return Value::Null;
        };
        if root.value().name() != "html"
            || root.value().name.ns != html5ever::ns!(html)
            || root
                .parent()
                .is_none_or(|p| p.id() != self.html.tree.root().id())
        {
            return Value::Null;
        }
        let styles = self
            .root_styles
            .get_or_init(|| Box::new(Properties::collect(self, root).unwrap_or_default()));
        match styles.values.get(name) {
            Some((important, _, value)) => json!([value, important]),
            None => Value::Null,
        }
    }
}

impl Properties {
    fn collect(dom: &Dom, root: ElementRef<'_>) -> Option<Self> {
        let mut result = Self::default();
        let mut remaining = MAX_CSS;
        let mut sheets = 0;
        for el in root.descendent_elements() {
            if el.value().name() != "style"
                || el.value().name.ns != html5ever::ns!(html)
                || el.attr("type").is_some_and(|t| {
                    !t.trim().is_empty() && !t.trim().eq_ignore_ascii_case("text/css")
                })
                || el.attr("media").is_some_and(|m| {
                    !["", "all", "screen"]
                        .iter()
                        .any(|s| m.trim().eq_ignore_ascii_case(s))
                })
                || !dom.content.inline_style(el.attr("nonce"))
            {
                continue;
            }
            sheets += 1;
            if sheets > 128 {
                return None;
            }
            let mut css = String::new();
            for text in el.children().filter_map(|n| n.value().as_text()) {
                remaining = remaining.checked_sub(text.len())?;
                css.push_str(text);
            }
            let mut input = ParserInput::new(&css);
            for _ in StyleSheetParser::new(&mut Parser::new(&mut input), &mut result) {}
            if result.values.len() > MAX_PROPERTIES {
                return None;
            }
        }
        Some(result)
    }
}

// Ignore at-rules including imports and conditional or layered rules.
impl<'i> AtRuleParser<'i> for Properties {
    type Prelude = ();
    type AtRule = ();
    type Error = ();
}

impl<'i> QualifiedRuleParser<'i> for Properties {
    type Prelude = u8;
    type QualifiedRule = ();
    type Error = ();

    fn parse_prelude<'t>(&mut self, input: &mut Parser<'i, 't>) -> Result<u8, ParseError<'i, ()>> {
        // Only accept complete simple selectors. The tokenizer keeps braces
        // inside strings, comments, and nested blocks out of the cascade.
        let mut weight = 0;
        loop {
            if input.try_parse(Parser::expect_colon).is_ok() {
                if !matches!(input.next_including_whitespace()?,
                    Token::Ident(name) if name.eq_ignore_ascii_case("root"))
                {
                    return Err(input.new_custom_error(()));
                }
                weight = 2;
            } else {
                input.expect_ident_matching("html")?;
                weight = weight.max(1);
            }
            if input.is_exhausted() {
                return Ok(weight);
            }
            input.expect_comma()?;
        }
    }

    fn parse_block<'t>(
        &mut self,
        weight: u8,
        _: &ParserState,
        input: &mut Parser<'i, 't>,
    ) -> Result<(), ParseError<'i, ()>> {
        self.specificity = weight;
        for _ in RuleBodyParser::new(input, self) {}
        Ok(())
    }
}

impl<'i> RuleBodyItemParser<'i, (), ()> for Properties {
    fn parse_declarations(&self) -> bool {
        true
    }
    fn parse_qualified(&self) -> bool {
        false
    }
}

impl<'i> DeclarationParser<'i> for Properties {
    type Declaration = ();
    type Error = ();

    fn parse_value<'t>(
        &mut self,
        name: CowRcStr<'i>,
        input: &mut Parser<'i, 't>,
        _: &ParserState,
    ) -> Result<(), ParseError<'i, ()>> {
        if !name.starts_with("--")
            || name.len() <= 2
            || name.len() > MAX_NAME
            || self.values.len() > MAX_PROPERTIES
        {
            return Err(input.new_custom_error(()));
        }
        input.skip_whitespace();
        let start = input.position();
        let mut end = start;
        let mut important = false;
        while !input.is_exhausted() {
            if input.try_parse(parse_important).is_ok() {
                important = true;
                input.expect_exhausted()?;
                break;
            }
            match input.next()? {
                Token::Ident(_)
                | Token::Hash(_)
                | Token::IDHash(_)
                | Token::Number { .. }
                | Token::Dimension { .. }
                | Token::Percentage { .. }
                | Token::QuotedString(_)
                | Token::Comma => {}
                _ => return Err(input.new_custom_error(())),
            }
            end = input.position();
        }
        let value = input.slice(start..end);
        if value.len() > MAX_VALUE {
            return Err(input.new_custom_error(()));
        }
        let rank = (important, self.specificity);
        if self
            .values
            .get(&*name)
            .is_none_or(|(priority, weight, _)| rank >= (*priority, *weight))
        {
            self.values.insert(
                name.to_string(),
                (important, self.specificity, value.to_owned()),
            );
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn document(source: &str) -> Dom {
        Dom::new(Url::parse("https://example.org/").unwrap(), 200, source, 7).unwrap()
    }

    fn read(dom: &Dom, key: &str) -> Value {
        let index = dom.indices[&dom.html.root_element().id()];
        dom.root_style(index as i32, key)
    }

    #[test]
    fn only_document_rules_contribute_to_the_root() {
        let dom = document(
            r#"
            <style>
            @charset "UTF-8";
            @import "never.css";
            /* :root{--fake:comment} */
            @media print { :root {--fake:print} }
            @supports (display: grid) { :root {--fake:nested} }
            body { content: ":root{--fake:string}"; }
            .other :root {--fake:selector}
            :root:hover {--fake:pseudo}
            : root {--fake:whitespace}
            html {--Mode:light; --low:html !important}
            :root {--Mode:dark; --low:root; --font:"a;b"; --button:#2af}
            html {--Mode:later}
            </style>
            <template><style>:root {--fake:template}</style></template>
            <style media="print">:root{--fake:print}</style>
            <style type="text/plain">:root{--fake:type}</style>
            <style media="screen">html, :root {--screen: 40.0625rem }</style>
            <style>:root{--Mode:coffee; --low:later}</style>
        "#,
        );
        assert!(dom.root_styles.get().is_none());
        assert_eq!(read(&dom, "--fake"), Value::Null);
        assert_eq!(read(&dom, "--mode"), Value::Null);
        assert_eq!(read(&dom, "--Mode"), json!(["coffee", false]));
        assert_eq!(read(&dom, "--low"), json!(["html", true]));
        assert_eq!(read(&dom, "--font"), json!(["\"a;b\"", false]));
        assert_eq!(read(&dom, "--button"), json!(["#2af", false]));
        assert_eq!(read(&dom, "--screen"), json!(["40.0625rem", false]));
    }

    #[test]
    fn policy_changes_invalidate_cached_styles_and_intersect_with_meta() {
        let mut dom = document(
            r#"<head>
            <meta http-equiv="Content-Security-Policy" content="style-src 'nonce-AbC'">
            <style nonce="AbC">:root{--mode:approved}</style>
            <style>:root{--mode:blocked}</style>
            </head>"#,
        );
        assert_eq!(read(&dom, "--mode"), json!(["blocked", false]));
        dom.apply_policy(Default::default());
        assert_eq!(read(&dom, "--mode"), json!(["approved", false]));
        let mut header = crate::content_policy::Policy::default();
        header.add("style-src-elem 'none'");
        dom.apply_policy(header);
        assert_eq!(read(&dom, "--mode"), Value::Null);
    }

    #[test]
    fn incomplete_oversized_sheets_never_supply_a_partial_cascade() {
        let first = "<style>:root{--mode:early}</style>";
        let rules = (0..MAX_PROPERTIES)
            .map(|i| format!("--v{i}:blue;"))
            .collect::<String>();
        for extra in [
            "<style></style>".repeat(128),
            format!("<style>{}</style>", " ".repeat(MAX_CSS)),
            format!("<style>:root{{{rules}}}</style>"),
        ] {
            assert_eq!(
                read(&document(&format!("{first}{extra}")), "--mode"),
                Value::Null
            );
        }
    }
}
