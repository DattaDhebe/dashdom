//! Network evidence for one observed page. A failed check is final. Only the
//! enclosing crawl can freeze or verify a gate, never the observed document.
use super::{invalid, Access, BrowserError};
use std::sync::{Mutex, MutexGuard};
use url::Url;

#[derive(Default)]
struct State {
    pending: usize,
    responses: usize,
    frozen: bool,
    failed: bool,
}

pub(super) struct Gate(Mutex<State>);

pub(super) fn new() -> Gate {
    Gate(Mutex::default())
}

impl Gate {
    fn state(&self) -> MutexGuard<'_, State> {
        self.0.lock().unwrap_or_else(|poison| {
            let mut state = poison.into_inner();
            state.failed = true;
            state
        })
    }

    fn begin(&self, allowed: bool) -> Result<Attempt<'_>, BrowserError> {
        let mut state = self.state();
        if !allowed || state.frozen || state.failed {
            state.failed = true;
            return Err(invalid("unexpected observation request"));
        }
        state.pending += 1;
        Ok(Attempt {
            gate: self,
            responses: 0,
            complete: false,
        })
    }

    pub(super) fn freeze(&self, admitted: usize) -> Result<(), BrowserError> {
        self.check(admitted, false)
    }

    pub(super) fn verify(&self, admitted: usize) -> Result<(), BrowserError> {
        self.check(admitted, true)
    }

    fn check(&self, admitted: usize, expect_frozen: bool) -> Result<(), BrowserError> {
        let mut state = self.state();
        let valid = !state.failed
            && state.frozen == expect_frozen
            && state.pending == 0
            && state.responses == admitted;
        // Even a failed freeze prevents later admissions. The pending count
        // includes requests still waiting for robots, pacing, DNS or a body.
        state.frozen = true;
        if !valid {
            state.failed = true;
            return Err(invalid(
                "incomplete or unexpected observation network activity",
            ));
        }
        Ok(())
    }
}

impl Access {
    pub(crate) fn observing(&self) -> bool {
        self.observation.is_some()
    }

    pub(crate) fn observation_rejected(&self) {
        if let Some(gate) = &self.observation {
            gate.state().failed = true;
        }
    }

    pub(crate) fn observe_script_request(
        &self,
        source: Option<&Url>,
        script_get: bool,
    ) -> Result<Option<Attempt<'_>>, BrowserError> {
        let Some(gate) = &self.observation else {
            return Ok(None);
        };
        gate.begin(script_get && source.is_some_and(|url| url.origin() == self.origin))
            .map(Some)
    }
}

// Exactly one guard per logical request, created before any validation. The
// only successful exit is after the final body has been read and decoded.
// Cancellation, timeout and early returns drop an unfinished guard.
pub(crate) struct Attempt<'a> {
    gate: &'a Gate,
    responses: usize,
    complete: bool,
}

impl Attempt<'_> {
    pub(crate) fn before_send(&self) -> Result<(), BrowserError> {
        let state = self.gate.state();
        if state.failed || state.frozen {
            return Err(invalid("observation network is closed"));
        }
        Ok(())
    }

    pub(crate) fn response(&mut self) {
        self.responses += 1;
    }

    pub(crate) fn complete(mut self, status: u16) {
        self.complete = (200..300).contains(&status);
    }
}

impl Drop for Attempt<'_> {
    fn drop(&mut self) {
        let mut state = self.gate.state();
        state.pending -= 1;
        if self.complete && self.responses > 0 {
            state.responses += self.responses;
        } else {
            state.failed = true;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn observation_accepts_only_complete_chains_and_matching_hop_counts() {
        let gate = new();
        let mut asset = gate.begin(true).unwrap();
        let mut fetch = gate.begin(true).unwrap();
        asset.response(); // Redirect
        fetch.response();
        fetch.complete(204);
        asset.before_send().unwrap();
        asset.response();
        asset.complete(200);
        gate.freeze(3).unwrap();
        gate.verify(3).unwrap();
        assert!(gate.verify(4).is_err());
        assert!(gate.verify(3).is_err());
    }

    #[test]
    fn observation_rejects_new_attempts_even_if_no_http_request_was_sent() {
        let gate = new();
        gate.freeze(0).unwrap();
        assert!(gate.begin(true).is_err());
        assert!(gate.verify(0).is_err());

        let gate = new();
        assert!(gate.begin(false).is_err());
        assert!(gate.freeze(0).is_err());
    }

    #[test]
    fn observation_fails_closed_on_incomplete_pacing_body_or_policy_checks() {
        let gate = new();
        let attempt = gate.begin(true).unwrap();
        assert!(gate.freeze(0).is_err());
        assert!(attempt.before_send().is_err());
        drop(attempt);
        assert!(gate.verify(0).is_err());

        let gate = new();
        let mut cancelled = gate.begin(true).unwrap();
        cancelled.response();
        drop(cancelled);
        assert!(gate.freeze(0).is_err());

        let gate = new();
        drop(gate.begin(true).unwrap());
        assert!(gate.freeze(0).is_err());
    }

    #[test]
    fn observation_requires_success_and_a_frozen_matching_total() {
        let gate = new();
        assert!(gate.verify(0).is_err());
        let gate = new();
        assert!(gate.freeze(1).is_err());
        let gate = new();
        gate.begin(true).unwrap().complete(200);
        assert!(gate.freeze(0).is_err());
        for status in [301, 304, 403, 429, 500] {
            let gate = new();
            let mut attempt = gate.begin(true).unwrap();
            attempt.response();
            attempt.complete(status);
            assert!(gate.freeze(1).is_err());
            assert!(gate.freeze(0).is_err());
        }
    }
}
