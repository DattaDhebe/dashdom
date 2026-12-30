//! Per-tab session history. A document owns its live journal so that a script
//! can update location and history atomically, including inside a timer.
use super::{json, Dom, Url, Value};
use std::sync::Arc;

const MAX_ENTRIES: usize = 50;
const MAX_STATE: usize = 64 * 1024;
const MAX_URL: usize = 16384;

#[derive(Clone)]
struct Entry {
    // Keep the entry identity across reload and replaceState. URLs can repeat,
    // and the position of an entry changes when the journal reaches its cap.
    id: u64,
    document: u64,
    url: Url,
    state: Option<Arc<str>>,
    manual_scroll: bool,
}

#[derive(Clone, Default)]
pub(crate) struct History {
    entries: Vec<Arc<Entry>>,
    index: usize,
    // Detect intervening same-document navigations, including a return
    // to the same URL or entry before a queued action runs.
    pub(crate) last_route: u64,
}

impl History {
    pub(super) fn len(&self) -> usize {
        self.entries.len()
    }

    pub(super) fn state(&self) -> Option<&str> {
        self.entries.get(self.index)?.state.as_deref()
    }

    fn manual_scroll(&self) -> bool {
        self.entries
            .get(self.index)
            .is_some_and(|entry| entry.manual_scroll)
    }

    fn set(&mut self, mut entry: Entry, replace: bool) {
        if replace && !self.entries.is_empty() {
            entry.id = self.entries[self.index].id;
            self.entries[self.index] = Arc::new(entry);
        } else {
            self.entries.truncate(self.index + 1);
            self.entries.push(Arc::new(entry));
            if self.entries.len() > MAX_ENTRIES {
                self.entries.remove(0);
            }
            self.index = self.entries.len() - 1;
        }
    }

    /// A network load gets a new DOM generation. Reloaded history entries
    /// retain their document group and state, never their old element IDs.
    pub(crate) fn load(&mut self, url: Url, generation: u64, revision: u64, at: Option<usize>) {
        if let Some(index) = at {
            self.index = index;
            let entry = Arc::make_mut(&mut self.entries[index]);
            if entry.url.origin() != url.origin() {
                entry.state = None;
                entry.manual_scroll = false;
                entry.document = generation;
            }
            entry.url = url;
        } else {
            self.set(
                Entry {
                    id: revision,
                    document: generation,
                    url,
                    state: None,
                    manual_scroll: false,
                },
                false,
            );
        }
    }

    pub(crate) fn target(&self, delta: isize) -> Option<(usize, &Url, bool)> {
        let index = self.index.checked_add_signed(delta)?;
        let entry = self.entries.get(index)?;
        let current = self.entries.get(self.index)?;
        let local =
            current.document == entry.document && current.url.origin() == entry.url.origin();
        Some((index, &entry.url, local))
    }

    pub(crate) fn delta(&self, id: u64) -> Option<i32> {
        let index = self.entries.iter().position(|entry| entry.id == id)?;
        Some(index as i32 - self.index as i32)
    }
}

pub(crate) fn location_fields(url: &Url) -> Value {
    json!({
        "href":url.as_str(), "origin":url.origin().ascii_serialization(),
        "protocol":format!("{}:",url.scheme()),
        "host":&url[url::Position::BeforeHost..url::Position::AfterPort],
        "hostname":url.host_str().unwrap_or_default(), "pathname":url.path(),
        "port":url.port().map(|n|n.to_string()).unwrap_or_default(),
        "search":url.query().filter(|q| !q.is_empty()).map(|q|format!("?{q}")).unwrap_or_default(),
        "hash":url.fragment().filter(|s| !s.is_empty()).map(|s|format!("#{s}")).unwrap_or_default()
    })
}

impl Dom {
    pub(crate) fn navigation_history(&self) -> Value {
        let entries: Vec<_> = self
            .history
            .entries
            .iter()
            .map(|entry| json!({"id":entry.id, "url":crate::security::redact_url(&entry.url)}))
            .collect();
        json!({
            "entries":entries, "current_index":self.history.index,
            "document_id":self.generation, "revision":self.revision,
            "url":crate::security::redact_url(&self.url), "status":self.status
        })
    }

    // The mode belongs to the entry. It records router preference only,
    // without fabricating scroll coordinates or a visual viewport.
    pub(super) fn scroll_restoration(&mut self, mode: &str) -> Result<Value, String> {
        let current = self.history.manual_scroll();
        let manual = match mode {
            "" => current,
            "manual" => true,
            "auto" => false,
            _ => return Err("invalid scroll restoration mode".into()),
        };
        if current != manual {
            self.charge(0)?;
            let entry = self
                .history
                .entries
                .get_mut(self.history.index)
                .ok_or("missing history entry")?;
            Arc::make_mut(entry).manual_scroll = manual;
        }
        Ok(json!(if manual { "manual" } else { "auto" }))
    }

    fn same_origin_target(&self, input: &str) -> Result<Url, String> {
        if input.is_empty() {
            return Ok(self.url.clone());
        }
        if input.len() > MAX_URL {
            return Err("history URL too long".into());
        }
        let url = self
            .base_url()
            .join(input)
            .map_err(|_| "invalid history URL")?;
        if url.as_str().len() > MAX_URL
            || url.origin() != self.url.origin()
            || !matches!(url.scheme(), "http" | "https")
            || !url.username().is_empty()
            || url.password().is_some()
        {
            return Err("history requires a same-origin HTTP(S) URL without credentials".into());
        }
        Ok(url)
    }

    fn record_route(
        &mut self,
        url: Url,
        state: Option<Arc<str>>,
        replace: bool,
    ) -> Result<Value, String> {
        self.charge(url.as_str().len() + state.as_ref().map_or(0, |s| s.len()))?;
        let document = self
            .history
            .entries
            .get(self.history.index)
            .map_or(self.generation, |entry| entry.document);
        self.history_changed |= !replace || self.url != url;
        self.history.last_route = self.revision;
        self.url = url.clone();
        self.history.set(
            Entry {
                id: self.revision,
                document,
                url,
                state,
                manual_scroll: self.history.manual_scroll(),
            },
            replace,
        );
        Ok(location_fields(&self.url))
    }

    pub(super) fn change_state(
        &mut self,
        input: &str,
        state: &str,
        replace: bool,
    ) -> Result<Value, String> {
        let url = self.same_origin_target(input)?;
        if state.len() > MAX_STATE || serde_json::from_str::<Value>(state).is_err() {
            return Err("expected JSON history state of at most 65536 bytes".into());
        }
        self.record_route(url, Some(Arc::from(state)), replace)
    }

    pub(super) fn fragment(&mut self, input: &str, replace: bool) -> Result<Value, String> {
        let url = self.same_origin_target(input)?;
        if url[..url::Position::AfterQuery] != self.url[..url::Position::AfterQuery] {
            return Err("expected a same-document fragment".into());
        }
        if url == self.url {
            return Ok(Value::Null);
        }
        self.record_route(url, None, replace)
    }

    pub(super) fn traverse_history(&mut self, delta: isize) -> Result<Value, String> {
        let Some((index, url, true)) = self.history.target(delta) else {
            return Ok(Value::Null);
        };
        if delta == 0 {
            return Ok(Value::Null);
        }
        let url = url.clone();
        self.charge(0)?;
        self.history_changed = true;
        self.history.last_route = self.revision;
        self.history.index = index;
        self.url = url;
        Ok(location_fields(&self.url))
    }
}
