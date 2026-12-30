//! A small, per-document completion journal for script network requests.
//! A dropped transport future is a cancellation, not an HTTP response.
use super::{Arc, Request, StdMutex, Url};
use serde_json::{json, Value};
use std::collections::VecDeque;

const CAPACITY: usize = 64;

#[derive(Default)]
struct Journal {
    sequence: u64,
    records: VecDeque<Record>,
}

#[derive(Default, Clone)]
pub(crate) struct RequestLog(Arc<StdMutex<Journal>>);

#[derive(Default, serde::Serialize)]
struct Record {
    id: u64,
    url: String,
    method: &'static str,
    kind: &'static str,
    status: Option<u16>,
    cancelled: bool,
}

pub(super) struct InFlight<'a> {
    log: &'a RequestLog,
    record: Record,
}

impl RequestLog {
    pub(super) fn start<'a>(
        &'a self,
        request: &Request,
        source: Option<&Url>,
        xhr: bool,
    ) -> Option<InFlight<'a>> {
        self.start_as(request, source, if xhr { "XHR" } else { "Fetch" })
    }

    fn start_as(
        &self,
        request: &Request,
        source: Option<&Url>,
        kind: &'static str,
    ) -> Option<InFlight<'_>> {
        let base = source?;
        if request.url.len() > 16384 {
            return None;
        }
        let mut url = base.join(&request.url).ok()?;
        // Keep only the original same-origin endpoint. Do not retain request
        // bodies, redirects, credentials, fragments, queries or error strings.
        if url.origin() != base.origin()
            || !matches!(url.scheme(), "http" | "https")
            || !url.username().is_empty()
            || url.password().is_some()
        {
            return None;
        }
        url.set_query(None);
        url.set_fragment(None);
        if url.as_str().len() > 2048 {
            return None;
        }
        Some(InFlight {
            log: self,
            record: Record {
                id: 0,
                url: url.to_string(),
                method: if request.post { "POST" } else { "GET" },
                kind,
                status: None,
                cancelled: true,
            },
        })
    }

    pub(super) fn event_source(&self, request: &Request, origin: &Url) -> Option<InFlight<'_>> {
        self.start_as(request, Some(origin), "EventSource")
    }

    pub(super) fn worker(&self, request: &Request, origin: &Url) -> Option<InFlight<'_>> {
        self.start_as(request, Some(origin), "Worker")
    }

    pub(super) fn web_socket(&self, request: &Request, origin: &Url) -> Option<InFlight<'_>> {
        self.start_as(request, Some(origin), "WebSocket")
    }

    pub(crate) fn read(&self, after: u64, scheduled: bool) -> Option<Value> {
        let journal = self.0.lock().unwrap();
        if after > journal.sequence {
            return None;
        }
        let records: Vec<_> = journal.records.iter().filter(|r| r.id > after).collect();
        Some(json!({
            "events":records,
            "cursor":journal.sequence,
            "truncated":journal.records.front().is_some_and(|r| after < r.id - 1),
            "scheduled": scheduled,
        }))
    }
}

impl InFlight<'_> {
    pub(super) fn finish(&mut self, status: Option<u16>) {
        self.record.cancelled = false;
        self.record.status = status;
    }
}

impl Drop for InFlight<'_> {
    fn drop(&mut self) {
        let mut record = std::mem::take(&mut self.record);
        let mut journal = self.log.0.lock().unwrap();
        journal.sequence += 1;
        record.id = journal.sequence;
        if journal.records.len() == CAPACITY {
            journal.records.pop_front();
        }
        journal.records.push_back(record);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn event_source_logs_one_redacted_record_per_connection() {
        let log = RequestLog::default();
        let base = Url::parse("https://example.org/").unwrap();
        let request = Request::get("/events?topic=private#fragment");
        let open = log.event_source(&request, &base).unwrap();
        assert_eq!(log.read(0, true).unwrap()["cursor"], 0);
        drop(open);
        log.event_source(&request, &base).unwrap().finish(Some(200));
        let result = log.read(0, false).unwrap();
        assert_eq!(
            result["events"],
            json!([
                {"id":1, "kind":"EventSource", "method":"GET", "url":"https://example.org/events",
                 "status":null, "cancelled":true},
                {"id":2, "kind":"EventSource", "method":"GET", "url":"https://example.org/events",
                 "status":200, "cancelled":false}
            ])
        );
    }

    #[test]
    fn completion_order_and_limited_metadata() {
        let log = RequestLog::default();
        let base = Url::parse("https://example.org/search").unwrap();
        let mut request = Request::get("/results?term=secret#private");
        request.post = true;
        request.body = "sensitive".into();
        let cancelled = log.start(&request, Some(&base), false).unwrap();
        log.start(&request, Some(&base), true)
            .unwrap()
            .finish(Some(404));
        drop(cancelled);
        let events = log.read(0, false).unwrap();
        assert_eq!(
            events["events"][0],
            json!({
                "id":1, "kind":"XHR", "method":"POST", "url":"https://example.org/results",
                "status":404, "cancelled":false
            })
        );
        assert_eq!(events["events"][1]["cancelled"], true);
        assert_eq!(events["events"][1]["status"], Value::Null);
        for url in ["https://elsewhere.invalid/", "https://user@example.org/"] {
            assert!(log.start(&Request::get(url), Some(&base), false).is_none());
        }
        assert!(log.read(3, false).is_none());
        for _ in 0..CAPACITY {
            log.start(&request, Some(&base), false)
                .unwrap()
                .finish(None);
        }
        let last = log.read(0, true).unwrap();
        assert_eq!(last["events"].as_array().unwrap().len(), CAPACITY);
        assert_eq!(last["truncated"], true);
        assert_eq!(last["events"][0]["cancelled"], false);
        assert_eq!(log.read(2, false).unwrap()["truncated"], false);
    }
}
