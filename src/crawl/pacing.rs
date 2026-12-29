//! One start clock for all work on an origin. Sleeping must release the
//! clock so a response can extend an already scheduled wait.
use super::{invalid, retry_after_ms, BrowserError, Duration, Instant, Response};
use serde::{Deserialize, Serialize};

const MAX_PENALTY_MS: u64 = 8000;
const FIRST_PENALTY_MS: u64 = 250;

#[derive(Clone, Copy, Debug, Default, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct SavedDelay {
    penalty_ms: u64,
    wait_ms: u64,
}

impl SavedDelay {
    pub fn valid(self) -> bool {
        self.penalty_ms <= MAX_PENALTY_MS && self.wait_ms <= 60000
    }
}

#[derive(Debug, Default, Serialize)]
pub struct PacingStats {
    /// Responses with status 429 or 503 during this invocation.
    pub slowdowns: usize,
    /// Longest server or client cooldown applied in this invocation.
    pub longest_wait_ms: u64,
}

pub(super) struct Pace {
    pub delay: Duration,
    last: Option<Instant>,
    cooldown: Option<Instant>,
    penalty_ms: u64,
    stopped: bool,
    pub stats: Option<PacingStats>,
}

impl Pace {
    pub fn new(base_ms: u64, saved: Option<SavedDelay>) -> Self {
        let prior = saved.unwrap_or_default();
        Self {
            delay: Duration::from_millis(base_ms),
            last: None,
            cooldown: (prior.wait_ms > 0)
                .then(|| Instant::now() + Duration::from_millis(prior.wait_ms)),
            penalty_ms: prior.penalty_ms,
            stopped: false,
            stats: saved.map(|_| PacingStats {
                slowdowns: 0,
                longest_wait_ms: prior.wait_ms,
            }),
        }
    }

    fn next(&self) -> Option<Instant> {
        let spacing = self.delay.max(Duration::from_millis(self.penalty_ms));
        self.last.map(|time| time + spacing).max(self.cooldown)
    }

    fn check(&self) -> Result<(), BrowserError> {
        if self.stopped {
            Err(invalid(
                "crawl stopped because Retry-After was unsupported or exceeded 60 seconds",
            ))
        } else {
            Ok(())
        }
    }

    pub fn reserve(&mut self) -> Result<Option<Instant>, BrowserError> {
        self.check()?;
        let now = Instant::now();
        if let Some(next) = self.next().filter(|at| *at > now) {
            return Ok(Some(next));
        }
        self.last = Some(now);
        Ok(None)
    }

    pub fn save(&self) -> Result<Option<SavedDelay>, BrowserError> {
        self.check()?;
        Ok(self.stats.as_ref().map(|_| SavedDelay {
            penalty_ms: self.penalty_ms,
            // Round up so a restart never shortens the remaining wait.
            wait_ms: self.next().map_or(0, |at| {
                at.saturating_duration_since(Instant::now())
                    .as_nanos()
                    .div_ceil(1_000_000) as u64
            }),
        }))
    }

    pub fn observe(&mut self, response: &Response) {
        let status = response.status();
        if matches!(status.as_u16(), 429 | 503) {
            self.slow_down(retry_after_ms(status, response.headers()));
        } else if status.is_success() {
            self.success();
        }
    }

    fn success(&mut self) {
        self.penalty_ms = if self.penalty_ms <= FIRST_PENALTY_MS {
            0
        } else {
            self.penalty_ms / 2
        };
    }

    fn slow_down(&mut self, retry_ms: Option<u64>) {
        let Some(stats) = &mut self.stats else { return };
        let Some(wait) = retry_ms else {
            self.stopped = true;
            return;
        };
        self.penalty_ms = (self.penalty_ms * 2).clamp(FIRST_PENALTY_MS, MAX_PENALTY_MS);
        let ms = self.penalty_ms.max(wait);
        self.cooldown = self
            .cooldown
            .max(Some(Instant::now() + Duration::from_millis(ms)));
        stats.slowdowns += 1;
        stats.longest_wait_ms = stats.longest_wait_ms.max(ms);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn response_can_extend_a_pending_start_without_shortening_the_robots_floor() {
        let mut pace = Pace::new(2100, Some(SavedDelay::default()));
        assert!(pace.reserve().unwrap().is_none());
        let floor = pace.reserve().unwrap().unwrap();
        pace.slow_down(Some(6000));
        let extended = pace.reserve().unwrap().unwrap();
        assert!(extended > floor);
        pace.success();
        assert_eq!(pace.reserve().unwrap(), Some(extended));
        let prior = pace.save().unwrap().unwrap();
        assert!(prior.valid() && prior.wait_ms > 0);
        let restored = Pace::new(0, Some(prior));
        assert!(restored.next().unwrap() >= extended);
        assert_eq!(pace.delay, Duration::from_millis(2100));
    }

    #[test]
    fn only_opted_in_crawls_back_off_and_abort_on_ambiguous_retry_after() {
        let mut off = Pace::new(0, None);
        off.slow_down(None);
        assert!(off.save().unwrap().is_none());
        let mut on = Pace::new(0, Some(SavedDelay::default()));
        for delay in [250, 500, 1000, 2000, 4000, 8000, 8000] {
            on.slow_down(Some(0));
            assert_eq!(on.penalty_ms, delay);
        }
        on.success();
        assert_eq!(on.penalty_ms, 4000);
        on.slow_down(None);
        assert!(on.reserve().is_err());
        assert!(on.save().is_err());
        assert!(!SavedDelay {
            penalty_ms: 8001,
            wait_ms: 0
        }
        .valid());
        assert!(!SavedDelay {
            penalty_ms: 0,
            wait_ms: 60001
        }
        .valid());
    }
}
