//! Incremental Unicode input for html5ever, after network decoding.
use html5ever::tendril::TendrilSink;
use scraper::{Html, HtmlTreeSink};

const INPUT_BYTES: usize = 32 * 1024;

pub(super) fn parse(input: impl AsRef<str>) -> Result<Html, String> {
    parse_chunks(input.as_ref(), INPUT_BYTES, super::MAX_NODES)
}

fn check(html: &Html, limit: usize) -> Result<(), String> {
    // The tree arena never shrinks and its nodes iterator has an exact size.
    if html.tree.nodes().len() > limit {
        return Err("document node limit exceeded".into());
    }
    Ok(())
}

fn parts(mut source: &str, chunk: usize) -> impl Iterator<Item = &str> {
    debug_assert!(chunk >= 4);
    std::iter::from_fn(move || {
        if source.is_empty() {
            return None;
        }
        let mut end = source.len().min(chunk);
        while !source.is_char_boundary(end) {
            end -= 1;
        }
        let (part, rest) = source.split_at(end);
        source = rest;
        Some(part)
    })
}

fn parse_chunks(source: &str, chunk: usize, limit: usize) -> Result<Html, String> {
    parse_with_options(source, chunk, limit, Default::default(), true)
}

pub(super) fn inert(source: &str, limit: usize, srcdoc: bool) -> Result<Html, String> {
    frame_input(source, limit, srcdoc, true)
}

pub(super) fn frame_input(
    source: &str,
    limit: usize,
    srcdoc: bool,
    finish: bool,
) -> Result<Html, String> {
    let mut options = html5ever::ParseOpts::default();
    options.tree_builder.scripting_enabled = false;
    options.tree_builder.iframe_srcdoc = srcdoc;
    parse_with_options(
        source,
        INPUT_BYTES,
        limit.min(super::MAX_NODES),
        options,
        finish,
    )
}

fn parse_with_options(
    source: &str,
    chunk: usize,
    limit: usize,
    options: html5ever::ParseOpts,
    finish: bool,
) -> Result<Html, String> {
    let sink = HtmlTreeSink::new(Html::new_document());
    feed(
        html5ever::parse_document(sink, options),
        source,
        chunk,
        limit,
        finish,
    )
}

pub(super) fn fragment(
    context: html5ever::QualName,
    source: &str,
    limit: usize,
) -> Result<Html, String> {
    let parser = html5ever::parse_fragment(
        HtmlTreeSink::new(Html::new_fragment()),
        Default::default(),
        context,
        Vec::new(),
        false,
    );
    feed(parser, source, INPUT_BYTES, limit, true)
}

fn feed(
    mut parser: html5ever::Parser<HtmlTreeSink>,
    source: &str,
    chunk: usize,
    limit: usize,
    finish: bool,
) -> Result<Html, String> {
    // html5ever 0.39 checks for a BOM on every feed, including restarts
    // after scripts. Only new feed boundaries could drop an extra U+FEFF.
    if source.len() <= chunk
        || parts(source, chunk)
            .skip(1)
            .any(|part| part.starts_with('\u{feff}'))
    {
        parser.process(source.into());
    } else {
        for part in parts(source, chunk) {
            parser.process(part.into());
            check(&parser.tokenizer.sink.sink.0.borrow(), limit)?;
        }
    }
    // A write can end inside a tag or character reference. Only close()
    // should flush that token or synthesize a missing body at EOF.
    let html = if finish {
        parser.finish()
    } else {
        parser.tokenizer.sink.sink.0.into_inner()
    };
    // EOF can flush text and insert implied elements.
    check(&html, limit)?;
    Ok(html)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn check_splits(markup: &str) {
        let expected = Html::parse_document(markup);
        for chunk in 4..markup.len() {
            let actual = parse_chunks(markup, chunk, 100).unwrap();
            assert_eq!(actual.tree, expected.tree, "chunk {chunk} for {markup}");
            assert_eq!(actual.quirks_mode, expected.quirks_mode);
        }
    }

    #[test]
    fn incremental_tree_matches_tags_scripts_entities_and_legacy_newlines() {
        for markup in [
            "<!doctype html>\r\n<title>Tom &amp; Zoë</title><base href='/x/'>\r\n<p>🍉 &lt;&#x1f34d;",
            "<html><head><script>if (1<2) { window.a = '</scrip>' }</script><body><button id=go>Go",
            "<table> before<tr><td>cell<br>o<tr><td>z</table>after<!-- broken",
            "<template><input checked><textarea>\r\nmany &copy; lines</textarea></template><p>tail",
            "<svg viewBox='0 0 3 3'><foreignObject><p>β 日本語</p></foreignObject></svg>",
            "<style>body { color:red }</style><i>ab<b>c</i> d</b><pre>\r\nline\rend\nlast",
            "test\u{feff}content<script>a()</script>\u{feff}tail",
        ] {
            check_splits(markup);
        }
    }

    #[test]
    fn incremental_byte_order_marks_match_one_feed_at_every_boundary() {
        for markup in [
            "\u{feff}<title>lead</title><p>middle\u{feff}text",
            "\u{feff}\u{feff}<p>💡\u{feff}字\u{feff}\u{feff}more",
            "<div title='x\u{feff}y'>body\u{feff}</div>",
            "<script>run()</script>\u{feff}after",
            "<meta charset=utf-8>\u{feff}end",
        ] {
            check_splits(markup);
        }
    }

    #[test]
    fn incremental_parser_applies_node_limit_to_partial_and_finished_trees() {
        for markup in ["", "abc", "<b>start</b><hr><i>end", "<textarea>text"] {
            let size = Html::parse_document(markup).tree.nodes().len();
            for chunk in [4, INPUT_BYTES] {
                assert!(parse_chunks(markup, chunk, size).is_ok());
                assert_eq!(
                    parse_chunks(markup, chunk, size - 1).unwrap_err(),
                    "document node limit exceeded"
                );
            }
        }
    }

    #[test]
    fn incremental_large_document_preserves_multibyte_text_and_attributes() {
        let markup = format!(
            "<p>{}🍎</p><a href='{}'>go</a><script>let n = 2;</script>",
            "x".repeat(INPUT_BYTES - 5),
            "π".repeat(INPUT_BYTES)
        );
        let expected = Html::parse_document(&markup);
        assert_eq!(parse(markup).unwrap().tree, expected.tree);
    }
}
