//! One fixed sequence under the normal MCP session lock. There is no
//! replay or rollback of an action if a later operation fails.
use super::{Browser, BrowserError, ControlTarget, NavigationOptions};
use crate::{document, security::redact_url};
use rmcp::schemars;
use serde::Deserialize;
use serde_json::{json, Value};
use std::time::Duration;
use url::Url;

#[derive(Debug, Deserialize, schemars::JsonSchema)]
#[serde(deny_unknown_fields)]
struct Field {
    /// Exact accessible name of a single native textbox.
    name: String,
    value: String,
}

#[derive(Debug, Deserialize, schemars::JsonSchema)]
#[serde(deny_unknown_fields)]
pub(super) struct WorkflowArgs {
    /// Absolute HTTP(S) page to load in this session.
    url: String,
    language: Option<String>,
    javascript: Option<bool>,
    /// Fill in order, at most 8 unique names and 65536 bytes of values combined.
    #[serde(default)]
    #[schemars(length(max = 8))]
    fields: Vec<Field>,
    /// Click this uniquely named native button once. May submit a form.
    submit: Option<String>,
    /// Wait for this CSS selector after all actions.
    wait_selector: Option<String>,
    /// Required text within wait_selector.
    wait_text: Option<String>,
    /// Optional quiet period after the actions, shorter than timeout_ms.
    #[schemars(range(min = 1, max = 5000))]
    idle_ms: Option<u64>,
    /// Readiness deadline in milliseconds, only with a wait. Defaults to 5000.
    #[schemars(range(min = 1, max = 30000))]
    timeout_ms: Option<u64>,
    /// CSS selector to extract from the final document.
    selector: String,
    /// Maximum number of texts. Defaults to 20.
    #[schemars(range(min = 1, max = 100))]
    limit: Option<usize>,
    pub(super) session_id: Option<String>,
}

fn invalid(reason: &str) -> BrowserError {
    BrowserError::Document(reason.into())
}

fn name(value: &str) -> Result<String, BrowserError> {
    if value.trim().is_empty() || value.len() > 1024 {
        return Err(invalid("workflow control names require 1 to 1024 bytes"));
    }
    Ok(value.split_whitespace().collect::<Vec<_>>().join(" "))
}

// Bind the entire plan before the first edit. A later handler may remove a
// button or insert another with the same name. Never silently retarget it.
fn target(
    browser: &Browser,
    revision: u64,
    role: &str,
    name: &str,
) -> Result<String, BrowserError> {
    let mut page = browser.controls(Some(role), Some(name), 0, 1, Some(revision))?;
    if page.total > 1 {
        return Err(invalid("ambiguous control"));
    }
    page.controls
        .pop()
        .map(|control| control.reference)
        .ok_or_else(|| invalid("no matching control"))
}

impl WorkflowArgs {
    fn validate(&self) -> Result<(), BrowserError> {
        // Check even the last selector before performing any network I/O.
        for css in Some(&self.selector).into_iter().chain(&self.wait_selector) {
            document::selector(css).map_err(BrowserError::InvalidSelector)?;
        }
        if self.limit.is_some_and(|v| !(1..=100).contains(&v)) {
            return Err(invalid("limit must be 1 to 100"));
        }
        if self.fields.len() > 8 || self.fields.iter().map(|f| f.value.len()).sum::<usize>() > 65536
        {
            return Err(invalid("workflow field limit exceeded"));
        }
        let mut names = std::collections::HashSet::new();
        for field in &self.fields {
            if !names.insert(name(&field.name)?) {
                return Err(invalid("duplicate workflow field"));
            }
        }
        if let Some(submit) = &self.submit {
            name(submit)?;
        }
        if self.wait_text.as_ref().is_some_and(|t| {
            self.wait_selector.is_none() || t.is_empty() || t.chars().count() > 4000
        }) {
            return Err(invalid(
                "wait_text requires wait_selector and 1 to 4000 characters",
            ));
        }
        let ms = self.timeout_ms.unwrap_or(5000);
        if !(1..=30000).contains(&ms)
            || self.idle_ms.is_some_and(|i| i == 0 || i > 5000 || i >= ms)
            || (self.timeout_ms.is_some() && self.idle_ms.is_none() && self.wait_selector.is_none())
        {
            return Err(invalid("invalid workflow wait or timeout"));
        }
        Ok(())
    }

    pub(super) async fn run(self, browser: &mut Browser) -> Result<Value, BrowserError> {
        self.validate()?;
        let origin = Url::parse(&self.url)
            .map_err(|_| BrowserError::InvalidNavigationTarget)?
            .origin();
        let defaults = NavigationOptions::default();
        let options = NavigationOptions {
            language: self.language.unwrap_or(defaults.language),
            javascript: self.javascript.unwrap_or(defaults.javascript),
        };
        let mut page = browser.navigate_with_options(&self.url, options).await?;
        if !self.fields.is_empty() || self.submit.is_some() {
            // An initial redirect may have landed on a different site. Do
            // not send it the requested values or click any of its buttons.
            if browser.read_page(0, Some(page.revision), |dom| Ok(dom.url.origin()))? != origin {
                return Err(BrowserError::CrossOrigin);
            }
            let mut plan = Vec::new();
            for field in &self.fields {
                plan.push(("textbox", &field.name, Some(&field.value)));
            }
            if let Some(button) = &self.submit {
                plan.push(("button", button, None));
            }
            let references = plan
                .iter()
                .map(|(role, name, _)| target(browser, page.revision, role, name))
                .collect::<Result<Vec<_>, _>>()?;
            for ((role, name, value), reference) in plan.into_iter().zip(references) {
                if target(browser, page.revision, role, name)? != reference {
                    return Err(BrowserError::UnknownRevision);
                }
                let control = ControlTarget::Reference(&reference);
                let guard = Some(page.revision);
                page = match value {
                    Some(value) => browser.fill_target(control, value, guard).await?,
                    None => browser.click_target(control, guard).await?,
                };
            }
        }
        if self.wait_selector.is_some() || self.idle_ms.is_some() {
            page = browser
                .wait_for(
                    self.wait_selector.as_deref(),
                    self.wait_text.as_deref(),
                    self.idle_ms.map(Duration::from_millis),
                    Duration::from_millis(self.timeout_ms.unwrap_or(5000)),
                )
                .await?;
        }
        browser.read_page(0, Some(page.revision), |dom| {
            let texts: Vec<_> = dom
                .extract(&self.selector, self.limit.unwrap_or(20))?
                .into_iter()
                .map(|el| el.text)
                .collect();
            Ok(json!({"url":redact_url(&dom.url),"revision":dom.revision,"texts":texts}))
        })
    }
}
