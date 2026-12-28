//! URL Standard path state for hierarchical references. The platform the
//! engine runs on must not change the meaning of a Windows drive letter.
use std::fmt::Write;

pub(super) fn drive(segment: &str) -> bool {
    matches!(segment.as_bytes(), [b'a'..=b'z' | b'A'..=b'Z', b':' | b'|'])
}

fn shorten(parts: &mut Vec<&str>, file: bool) {
    if !(file && parts.len() == 1 && drive(parts[0])) {
        parts.pop();
    }
}

/// Preserve empty path segments, including leading ones. A double-dot
/// protects a drive root only for file URLs, never for e.g. app://x/C:/.
pub(super) fn resolve(base: Option<&str>, path: &str, file: bool) -> String {
    let mut parts = Vec::new();
    let from_root = path.starts_with('/');
    let mut input = path.strip_prefix('/').unwrap_or(path).split('/').peekable();
    let first_is_drive = file && input.peek().is_some_and(|s| drive(s));
    if let Some(old) = base.filter(|_| !first_is_drive) {
        let mut previous = old.split('/').skip(1);
        if from_root {
            if file {
                parts.extend(previous.next().filter(|s| drive(s)));
            }
        } else {
            parts.extend(previous);
            shorten(&mut parts, file);
        }
    }
    while let Some(segment) = input.next() {
        match segment {
            ".." | ".%2e" | ".%2E" | "%2e." | "%2E." | "%2e%2e" | "%2E%2e" | "%2e%2E"
            | "%2E%2E" => {
                shorten(&mut parts, file);
            }
            "." | "%2e" | "%2E" => {}
            _ => {
                parts.push(segment);
                continue;
            }
        }
        if input.peek().is_none() {
            parts.push("");
        }
    }
    let mut encoded = String::new();
    for (index, segment) in parts.into_iter().enumerate() {
        encoded.push('/');
        if file && index == 0 && drive(segment) {
            encoded.push(segment.as_bytes()[0] as char);
            encoded.push(':');
            continue;
        }
        // The path percent-encode set leaves existing escapes intact.
        for b in segment.bytes() {
            if matches!(b, 0..=32 | 127..=255 | b'"' | b'#' | b'<' | b'>' | b'?' | b'^' | b'`' | b'{' | b'}')
            {
                write!(encoded, "%{b:02X}").unwrap();
            } else {
                encoded.push(char::from(b));
            }
        }
    }
    encoded
}
