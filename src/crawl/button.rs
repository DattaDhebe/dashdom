//! One explicitly requested action on one reviewed document. The ordinary
//! crawl path never creates a plan, and a plan cannot be resumed or retried.
use super::*;
use crate::document::PageSnapshot;
use std::sync::OnceLock;

#[derive(Debug, Serialize)]
pub struct ButtonReport {
    #[serde(flatten)]
    pub crawl: CrawlReport,
    /// Absent when the document, initial observation or final check failed.
    pub observation: Option<ButtonEvidence>,
}

#[derive(Debug, Serialize)]
pub struct ButtonEvidence {
    pub initial: Vec<String>,
    pub clicks: usize,
    pub network_sealed: bool,
}

pub(super) struct Plan {
    url: Url,
    name: String,
    before: Option<String>,
    initial: OnceLock<Vec<String>>,
}

fn normalized(text: &str) -> String {
    text.split_whitespace().collect::<Vec<_>>().join(" ")
}

fn label(text: &str) -> bool {
    !text.is_empty()
        && text.len() <= 1000
        && normalized(text) == text
        && !text.chars().any(char::is_control)
}

/// Observe one approved, local-state button action. Require one direct GET,
/// strict scripts, static comparison and the exact pre-click request budget.
/// The expected final answer is never passed to the engine.
pub async fn crawl_with_button(
    seed: &str,
    policy: NetworkPolicy,
    options: CrawlOptions,
    settings: CrawlSettings,
    name: String,
    before: Option<String>,
) -> Result<ButtonReport, BrowserError> {
    let url = policy.parse_url(seed)?;
    if url.query().is_some()
        || url.fragment().is_some()
        || options.max_pages != 1
        || options.max_depth != 0
        || options.concurrency != 1
        || options.delay_ms < 2_000
        || settings.retries != 0
        || settings.recover_scripts
        || settings.max_scripts.is_some()
        || settings.sitemaps
        || settings.canonical
        || settings.pagination
        || settings.track_content()
        || settings.checkpoint.is_some()
        || settings.resume.is_some()
        || settings.export.is_some()
        || settings.structured.is_some()
        || settings.changed_only
        || !settings
            .extract
            .as_ref()
            .is_some_and(|e| e.compare_static && e.limit == 100)
        || !settings
            .javascript
            .as_ref()
            .is_some_and(|s| s.idle_ms >= 300 && s.wait_for.is_none() && s.max_subrequests <= 8)
        || !label(&name)
        || before
            .as_ref()
            .is_some_and(|s| !label(s) || s.chars().count() >= 1000)
    {
        return Err(invalid(
            "button observation requires a direct, single-page strict study configuration",
        ));
    }
    let plan = Arc::new(Plan {
        url,
        name,
        before,
        initial: OnceLock::new(),
    });
    let crawl = run_crawl(seed, policy, options, settings, Some(plan.clone())).await?;
    let observation = match crawl.pages.as_slice() {
        [page] if page.error.is_none() && !crawl.truncated && crawl.blocked == 0 => {
            plan.initial.get().map(|initial| ButtonEvidence {
                initial: initial.clone(),
                clicks: 1,
                network_sealed: true,
            })
        }
        _ => None,
    };
    Ok(ButtonReport { crawl, observation })
}

impl Plan {
    pub(super) fn check_route(&self, dom: &Dom) -> Result<(), String> {
        if dom.url != self.url || dom.history_changed {
            return Err("button observation changed the document URL".into());
        }
        Ok(())
    }

    pub(super) async fn activate(
        &self,
        access: &Access,
        tab: &mut Browser,
        revision: u64,
        page: &CrawledPage,
    ) -> Result<PageSnapshot, BrowserError> {
        let extract = access
            .extract
            .as_ref()
            .ok_or_else(|| invalid("missing observation target"))?;
        let js = access
            .scripts
            .as_ref()
            .ok_or_else(|| invalid("missing script settings"))?;
        let gate = access
            .observation
            .as_ref()
            .ok_or_else(|| invalid("missing request guard"))?;
        if !page.control.as_ref().is_some_and(|c| {
            c.initialized
                && c.script_candidates > 0
                && c.texts.len() < extract.limit
                && c.texts.iter().all(|s| s.chars().count() < 1000)
        }) {
            return Err(invalid("missing or truncated static control"));
        }
        let initial = tab.read_page(0, Some(revision), |dom| {
            self.check_route(dom)?;
            Ok(extract.texts(dom))
        })?;
        match (initial.as_slice(), &self.before) {
            ([], None) => {}
            ([value], Some(expected))
                if value.chars().count() < 1000 && normalized(value) == *expected => {}
            _ => return Err(invalid("unexpected initial state")),
        }
        let admitted = access.requests.load(Ordering::Relaxed);
        if admitted != js.max_subrequests {
            return Err(invalid("unexpected pre-click GET count"));
        }
        gate.freeze(admitted)?;
        self.initial
            .set(initial)
            .map_err(|_| invalid("button observation already attempted"))?;
        tab.observe_button(&self.name, revision).await?;
        tab.wait_for(
            None,
            None,
            Some(Duration::from_millis(js.idle_ms)),
            Duration::from_secs(10),
        )
        .await
    }
}
