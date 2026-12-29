//! Read normalized body text without building a second copy of a large page.

use super::{redact_url, semantics::hidden_by_markup, Dom, ElementRef, Serialize, BODY};
use ego_tree::iter::Edge;
use std::{collections::VecDeque, iter};

/// All positions and lengths count Unicode scalar values in the normalized text.
#[derive(Clone, Debug, Serialize, PartialEq)]
pub struct TextPage {
    pub url: String,
    pub revision: u64,
    pub text: String,
    pub offset: usize,
    pub total: usize,
    pub next_offset: Option<usize>,
    pub match_offset: Option<usize>,
}

// As in snapshots, separate words across text nodes with one space.
fn normalized<'a>(parts: impl Iterator<Item = &'a str> + 'a) -> impl Iterator<Item = char> + 'a {
    parts
        .flat_map(str::split_whitespace)
        .flat_map(|word| iter::once(' ').chain(word.chars()))
        .skip(1)
}

impl Dom {
    pub(crate) fn body_chars(&self) -> impl Iterator<Item = char> + '_ {
        let mut skip = None;
        let body = self
            .html
            .root_element()
            .select(&BODY)
            .next()
            .filter(|body| {
                !body
                    .ancestors()
                    .filter_map(ElementRef::wrap)
                    .any(hidden_by_markup)
            });
        let parts = body
            .into_iter()
            .flat_map(|body| body.traverse())
            .filter_map(move |edge| {
                let node = match edge {
                    Edge::Close(node) => {
                        if skip == Some(node.id()) {
                            skip = None;
                        }
                        return None;
                    }
                    Edge::Open(_) if skip.is_some() => return None,
                    Edge::Open(node) => node,
                };
                if let Some(el) = ElementRef::wrap(node) {
                    if matches!(el.value().name(), "textarea" | "input") || hidden_by_markup(el) {
                        skip = Some(node.id());
                    }
                }
                node.value().as_text().map(|t| &**t)
            });
        normalized(parts)
    }

    pub(crate) fn text_page(
        &self,
        query: Option<&str>,
        offset: usize,
        limit: usize,
    ) -> Result<TextPage, String> {
        if !(1..=4000).contains(&limit) {
            return Err("text limit must be between 1 and 4000".into());
        }
        let mut page = TextPage {
            url: redact_url(&self.url),
            revision: self.revision,
            text: String::new(),
            offset,
            total: 0,
            next_offset: None,
            match_offset: None,
        };
        if let Some(query) = query {
            if query.len() > 1024 {
                return Err("query exceeds 1024 bytes".into());
            }
            let needle: Vec<char> = normalized(iter::once(query)).collect();
            if needle.is_empty() {
                return Err("query must not be empty".into());
            }
            if needle.len() > limit {
                return Err("query is longer than the text limit".into());
            }
            page.find(self.body_chars(), &needle, limit);
        } else {
            let mut chars = self.body_chars();
            let skipped = chars.by_ref().take(offset).count();
            page.text.extend(chars.by_ref().take(limit));
            let end = skipped + page.text.chars().count();
            page.total = end + chars.count();
            page.next_offset = (end < page.total).then_some(end);
        }
        if offset > page.total {
            return Err("text offset exceeds total".into());
        }
        Ok(page)
    }
}

impl TextPage {
    fn find(&mut self, chars: impl Iterator<Item = char>, needle: &[char], limit: usize) {
        // Knuth-Morris-Pratt keeps work linear even for long repeated prefixes.
        let mut prefix = vec![0; needle.len()];
        for i in 1..needle.len() {
            prefix[i] = advance(needle, &prefix, prefix[i - 1], needle[i]);
        }

        // Retain the last window until the first hit has enough right context.
        // At EOF the window naturally shifts left to include more preceding text.
        let mut window = VecDeque::with_capacity(limit);
        let mut end = usize::MAX;
        let mut matched = 0;
        for (index, ch) in chars.enumerate() {
            self.total = index + 1;
            if index < end {
                if window.len() == limit {
                    window.pop_front();
                }
                window.push_back(ch);
            }
            if index < self.offset || self.next_offset.is_some() {
                continue;
            }
            matched = advance(needle, &prefix, matched, ch);
            if matched == needle.len() {
                let hit = self.total - matched;
                if self.match_offset.is_none() {
                    self.match_offset = Some(hit);
                    end = hit.saturating_sub((limit - matched) / 2) + limit;
                } else {
                    self.next_offset = Some(hit);
                }
                matched = 0; // Continue after this match, excluding overlaps.
            }
        }
        if self.match_offset.is_some() {
            self.offset = end.min(self.total) - window.len();
            self.text.extend(window);
        } else {
            self.offset = self.total;
        }
    }
}

fn advance(needle: &[char], prefix: &[usize], mut matched: usize, ch: char) -> usize {
    while matched > 0 && needle[matched] != ch {
        matched = prefix[matched - 1];
    }
    matched + usize::from(needle[matched] == ch)
}

#[cfg(test)]
mod tests {
    use super::*;
    use url::Url;

    fn document(html: &str) -> Dom {
        Dom::new(
            Url::parse("https://example.org/?token=private").unwrap(),
            200,
            html,
            7,
        )
        .unwrap()
    }

    #[test]
    fn scalar_pages_reassemble_exactly_including_spaces_and_combining_marks() {
        let dom = document(" \t 日本&nbsp;🐚e&#x301;<span>अ</span>\n ");
        let first = dom.text_page(None, 0, 4).unwrap();
        assert_eq!(first.text, "日本 🐚");
        assert_eq!(
            (first.offset, first.total, first.next_offset),
            (0, 8, Some(4))
        );
        assert_eq!(first.match_offset, None);
        assert_eq!(first.revision, dom.revision);
        assert!(!first.url.contains("private"));
        let second = dom.text_page(None, first.next_offset.unwrap(), 4).unwrap();
        assert_eq!(second.text, "e\u{301} अ");
        assert_eq!(
            (second.offset, second.total, second.next_offset),
            (4, 8, None)
        );
        assert!(dom
            .text_page(None, second.total, 4)
            .unwrap()
            .text
            .is_empty());
    }

    #[test]
    fn find_centers_a_normalized_literal_and_fills_context_at_both_ends() {
        let dom = document("猫<b>.*</b>abcd猫\n.*efgh猫 .*");
        let find = |offset| dom.text_page(Some("\t猫  \n.* "), offset, 8).unwrap();
        let first = find(0);
        assert_eq!(first.text, "猫 .* abc");
        assert_eq!(
            (first.offset, first.match_offset, first.next_offset),
            (0, Some(0), Some(9))
        );
        let middle = find(1);
        assert_eq!(middle.text, "cd猫 .*ef");
        assert_eq!(
            (middle.offset, middle.match_offset, middle.next_offset),
            (7, Some(9), Some(17))
        );
        let last = find(middle.next_offset.unwrap());
        assert_eq!(last.text, "efgh猫 .*");
        assert_eq!(
            (last.offset, last.match_offset, last.next_offset),
            (13, Some(17), None)
        );
        for miss in [find(18), dom.text_page(Some("ABCD"), 0, 4).unwrap()] {
            assert!(miss.text.is_empty());
            assert_eq!((miss.offset, miss.total), (21, 21));
            assert_eq!((miss.match_offset, miss.next_offset), (None, None));
        }
    }

    #[test]
    fn repeated_prefixes_and_non_overlapping_hits_beyond_the_first_page() {
        let dom = document(&format!("{}baaaaa", "a".repeat(60_000)));
        let query = format!("{}b", "a".repeat(1023));
        let hit = dom.text_page(Some(&query), 0, 1024).unwrap();
        assert_eq!(hit.text, query);
        assert_eq!(hit.match_offset, Some(60_000 - 1023));
        assert_eq!(hit.next_offset, None);
        let pair = dom.text_page(Some("aa"), 60_001, 2).unwrap();
        assert_eq!(
            (pair.match_offset, pair.next_offset),
            (Some(60_001), Some(60_003))
        );
        let last = dom
            .text_page(Some("aa"), pair.next_offset.unwrap(), 2)
            .unwrap();
        assert_eq!((last.match_offset, last.next_offset), (Some(60_003), None));
    }

    #[test]
    fn excluded_subtrees_and_values_are_neither_readable_nor_searchable() {
        let dom = document(
            r#"
            <title>private</title><body>Start
            <script>private</script><style>private</style><noscript>private</noscript>
            <template>private</template><div hidden><b>private</b> private</div>
            <div aria-hidden="TRUE">private</div><span inert>private</span>
            <aside style="display : NONE !important">private</aside>
            <p style="color:blue; Visibility: hidden">private</p>
            <textarea>private</textarea><input value="private">
            <span aria-hidden="false">End</span></body>"#,
        );
        assert_eq!(dom.text_page(None, 0, 4000).unwrap().text, "Start End");
        assert_eq!(
            dom.text_page(Some("private"), 0, 10).unwrap().match_offset,
            None
        );
        for html in ["<html hidden>private", "<body inert>private", ""] {
            assert_eq!(document(html).text_page(None, 0, 1).unwrap().total, 0);
        }
    }

    #[test]
    fn bounds_check_raw_bytes_but_compare_normalized_character_counts() {
        let dom = document("🐚");
        assert_eq!(dom.text_page(Some(" 🐚 "), 0, 1).unwrap().text, "🐚");
        assert!(dom.text_page(Some(&"🐚".repeat(257)), 0, 4000).is_err());
        assert!(dom
            .text_page(Some(&" ".repeat(1025)), 0, 4000)
            .unwrap_err()
            .contains("1024"));
        assert!(dom.text_page(Some("\t \n"), 0, 1).is_err());
        assert!(dom.text_page(Some("abc"), 0, 2).is_err());
        assert!(dom.text_page(None, 0, 0).is_err());
        assert!(dom.text_page(None, 0, 4001).is_err());
        for query in [None, Some("🐚")] {
            assert!(dom.text_page(query, usize::MAX, 1).is_err());
            assert!(dom.text_page(query, 1, 1).unwrap().text.is_empty());
        }
    }
}
