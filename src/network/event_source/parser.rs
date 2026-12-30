//! A parser belongs to one connection. Dropping it at EOF discards any
//! unterminated line or event. Empty input never acts as a record boundary.
use std::sync::Arc;

pub(super) const MAX_BYTES: usize = 64 * 1024;
const MAX_MESSAGES: usize = 32;

#[derive(Debug, PartialEq, Eq)]
pub(super) struct Message {
    pub(super) kind: String,
    pub(super) data: String,
    pub(super) last_event_id: Arc<str>,
}

#[derive(Default)]
pub(super) struct Parser {
    bytes: usize,
    messages: usize,
    failed: bool,
    after_cr: bool,
    saw_line: bool,
    line: Vec<u8>,
    kind: String,
    data: String,
    // A long sticky ID is shared across messages, never recopied by the parser.
    last_event_id: Arc<str>,
}

impl Parser {
    /// A limit violation is terminal. The caller must close the connection.
    pub(super) fn push(&mut self, bytes: &[u8]) -> Result<Vec<Message>, ()> {
        if self.failed || bytes.len() > MAX_BYTES - self.bytes {
            self.failed = true;
            return Err(());
        }
        self.bytes += bytes.len();
        let mut messages = Vec::new();
        for &byte in bytes {
            // A bare CR ends the line immediately, even on an open socket.
            // Its optional LF may arrive in a later chunk.
            let skip_lf = self.after_cr && byte == b'\n';
            self.after_cr = byte == b'\r';
            if skip_lf {
                continue;
            }
            if matches!(byte, b'\r' | b'\n') {
                self.end_line(&mut messages)?;
                self.line.clear();
            } else {
                self.line.push(byte);
            }
        }
        Ok(messages)
    }

    fn end_line(&mut self, messages: &mut Vec<Message>) -> Result<(), ()> {
        // CR and LF cannot split a UTF-8 scalar. Decode whole lines so even
        // a split BOM or a malformed subsequence spans chunks correctly.
        let mut bytes = self.line.as_slice();
        if !self.saw_line {
            self.saw_line = true;
            bytes = bytes.strip_prefix(b"\xef\xbb\xbf").unwrap_or(bytes);
        }
        if bytes.is_empty() {
            let kind = std::mem::take(&mut self.kind);
            // Each data field contributes one LF, including an empty field.
            // Only the last LF is removed before delivering the message.
            if self.data.pop().is_some() {
                if self.messages == MAX_MESSAGES {
                    self.failed = true;
                    return Err(());
                }
                self.messages += 1;
                messages.push(Message {
                    kind: if kind.is_empty() {
                        "message".into()
                    } else {
                        kind
                    },
                    data: std::mem::take(&mut self.data),
                    last_event_id: Arc::clone(&self.last_event_id),
                });
            }
        } else if bytes[0] != b':' {
            let line = String::from_utf8_lossy(bytes);
            let (field, value) = line.split_once(':').unwrap_or((&line, ""));
            let value = value.strip_prefix(' ').unwrap_or(value);
            match field {
                "data" => {
                    self.data.push_str(value);
                    self.data.push('\n');
                }
                "event" => self.kind = value.to_owned(),
                "id" if !value.contains('\0') => self.last_event_id = Arc::from(value),
                _ => {} // Includes retry. This reader never reconnects.
            }
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn message(kind: &str, data: &str, id: &str) -> Message {
        Message {
            kind: kind.into(),
            data: data.into(),
            last_event_id: id.into(),
        }
    }

    fn check_splits(bytes: &[u8], expected: &[Message]) {
        for split in 0..=bytes.len() {
            let mut parser = Parser::default();
            let mut actual = parser.push(&bytes[..split]).unwrap();
            assert!(parser.push(b"").unwrap().is_empty());
            actual.extend(parser.push(&bytes[split..]).unwrap());
            assert_eq!(actual, expected, "split at byte {split}");
        }
        let mut parser = Parser::default();
        let mut actual = Vec::new();
        for byte in bytes.chunks(1) {
            actual.extend(parser.push(byte).unwrap());
        }
        assert_eq!(actual, expected);
    }

    #[test]
    fn split_bom_mixed_line_endings_multiline_data_and_sticky_id() {
        let text = concat!(
            "\u{feff}id: 17\r\n: keep alive\rretry: 50\nunknown: field\n",
            "event: old\revent: update\r\ndata: café 🦀\ndata:  x:y\r\n\r\n",
            "id: bad\0id\ndata: next\r\r",
            "id\nevent: ignore-me\n\ndata\n\n"
        );
        check_splits(
            text.as_bytes(),
            &[
                message("update", "café 🦀\n x:y", "17"),
                message("message", "next", "17"),
                message("message", "", ""),
            ],
        );
    }

    #[test]
    fn split_utf8_replacement_and_only_one_initial_bom() {
        check_splits(
            b"\xef\xbb\xbfdata:\xef\xbb\xbf\xe1\x80x\xff\ndata:\xf0\x9f\n\n\xef\xbb\xbfdata: ignored\n\n",
            &[message("message", "\u{feff}\u{fffd}x\u{fffd}\n\u{fffd}", "")],
        );
    }

    #[test]
    fn bare_cr_dispatches_immediately_without_a_duplicate_on_later_lf() {
        let mut parser = Parser::default();
        assert_eq!(
            parser.push(b"data:1\r\r").unwrap(),
            [message("message", "1", "")]
        );
        assert!(parser.push(b"\nevent: update\r").unwrap().is_empty());
        assert_eq!(
            parser.push(b"\ndata:2\r\n\r").unwrap(),
            [message("update", "2", "")]
        );
    }

    #[test]
    fn empty_blocks_preserve_ids_and_unfinished_events_are_discarded() {
        check_splits(
            b"event: custom\nid: saved\n\n: ping\n\ndata: a\ndata:\n\ndata: lost\ndata: trailing",
            &[message("message", "a\n", "saved")],
        );
        check_splits(b"data: no blank line\r\n", &[]);
        check_splits(b"data: no terminator", &[]);
    }

    #[test]
    fn cumulative_wire_budget_counts_comments_and_partial_lines() {
        let mut parser = Parser::default();
        let tail = b"\ndata:ok\n\n";
        let mut comment = vec![b'x'; MAX_BYTES - tail.len()];
        comment[0] = b':';
        assert!(parser.push(&comment).unwrap().is_empty());
        assert_eq!(parser.push(tail).unwrap(), [message("message", "ok", "")]);
        assert!(parser.push(b":").is_err());
        assert!(parser.push(b"").is_err());
        assert!(Parser::default().push(&vec![b'x'; MAX_BYTES + 1]).is_err());
    }

    #[test]
    fn repeated_large_id_is_shared_across_the_batch() {
        let bytes = format!(
            "id:{}\n{}",
            "x".repeat(60_000),
            "data:1\n\n".repeat(MAX_MESSAGES)
        );
        let events = Parser::default().push(bytes.as_bytes()).unwrap();
        assert_eq!(events.len(), MAX_MESSAGES);
        assert_eq!(events[0].last_event_id.len(), 60_000);
        assert!(events
            .iter()
            .all(|event| Arc::ptr_eq(&events[0].last_event_id, &event.last_event_id)));
    }

    #[test]
    fn only_complete_data_events_count_toward_the_connection_limit() {
        let mut parser = Parser::default();
        let block = b"data\n\n";
        assert_eq!(
            parser.push(&block.repeat(MAX_MESSAGES - 1)).unwrap().len(),
            MAX_MESSAGES - 1
        );
        assert!(parser
            .push(b":ping\n\nid: last\n\ndata:\n")
            .unwrap()
            .is_empty());
        assert_eq!(
            parser.push(b"\n").unwrap(),
            [message("message", "", "last")]
        );
        assert!(parser.push(block).is_err());
        assert!(parser.push(b"").is_err());
        assert!(Parser::default()
            .push(&block.repeat(MAX_MESSAGES + 1))
            .is_err());
    }
}
