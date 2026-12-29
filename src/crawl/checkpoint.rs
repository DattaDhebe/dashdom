//! A checkpoint contains only canonical, query-free URLs and traversal metadata.
//! Files are immutable. A partial final write never destroys an earlier one.
use super::journal::{Journal, Prefix};
use super::pacing::SavedDelay;
use super::{
    invalid, BrowserError, CrawlOptions, CrawlSettings, Progress, Relations, Url, MAX_PAGES,
    MAX_URL,
};
use serde::{Deserialize, Serialize};
use std::{
    collections::{HashSet, VecDeque},
    fs::{DirBuilder, File, OpenOptions},
    io::{Read, Write},
    path::{Path, PathBuf},
};

const MAX_FILE: u64 = 512 * 1024;

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct QueueFile {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    delay: Option<SavedDelay>,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    require_robots: bool,
    version: u8,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    export: Option<Prefix>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    relations: Option<Relations>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    structured_sha256: Option<[u8; 32]>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    path_prefix: Option<String>,
    seed: String,
    max_depth: usize,
    javascript: bool,
    completed: Vec<String>,
    pending: Vec<Pending>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    retry: Option<RetryState>,
}

// Keep the compact version 1 tuple for new URLs. A retry also records
// the next one-based attempt number and the full minimum wait.
#[derive(Deserialize, Serialize)]
#[serde(untagged)]
enum Pending {
    First(String, usize),
    Retry(String, usize, u8, u64),
}

#[derive(Clone, Copy, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct RetryState {
    limit: u8,
    requeued: usize,
}

#[derive(Clone)]
pub(super) struct Job {
    pub url: Url,
    pub depth: usize,
    pub attempt: u8,
    pub wait_ms: u64,
}

impl Job {
    pub fn first(url: Url, depth: usize) -> Self {
        Self {
            url,
            depth,
            attempt: 1,
            wait_ms: 0,
        }
    }
}

fn backoff(attempt: u8) -> u64 {
    // This is the upcoming retry, numbered 2 through 4.
    250 << (attempt - 2)
}

fn bad_queue() -> BrowserError {
    invalid("incompatible or invalid crawl checkpoint")
}

fn parse_url(value: &str, seed: &Url, prefix: Option<&str>) -> Result<Url, BrowserError> {
    let url = Url::parse(value).map_err(|_| bad_queue())?;
    if value.len() > MAX_URL
        || url.as_str() != value
        || url.scheme() != seed.scheme()
        || url.origin() != seed.origin()
        || !super::paths::allows(prefix, &url)
        || url.query().is_some()
        || url.fragment().is_some()
        || !url.username().is_empty()
        || url.password().is_some()
    {
        return Err(bad_queue());
    }
    Ok(url)
}

fn load(path: &Path) -> Result<QueueFile, BrowserError> {
    if !path.is_file() {
        return Err(bad_queue());
    }
    let file = File::open(path).map_err(|_| bad_queue())?;
    let mut data = Vec::new();
    file.take(MAX_FILE + 1)
        .read_to_end(&mut data)
        .map_err(|_| bad_queue())?;
    if data.len() > MAX_FILE as usize {
        return Err(bad_queue());
    }
    serde_json::from_slice(&data).map_err(|_| bad_queue())
}

pub(super) struct Frontier {
    pub delay: Option<SavedDelay>,
    require_robots: bool,
    pub seen: HashSet<Url>,
    pub queue: VecDeque<Job>,
    pub limit: usize,
    pub skipped_queries: usize,
    seed: Url,
    max_depth: usize,
    javascript: bool,
    enabled: bool,
    retry: Option<RetryState>,
    directory: Option<PathBuf>,
    last_checkpoint: Option<String>,
    journal: Option<Journal>,
    relations: Option<Relations>,
    structured_sha256: Option<[u8; 32]>,
    path_prefix: Option<String>,
}

pub(super) fn create_directory(dir: &Path) -> Result<(), BrowserError> {
    let mut builder = DirBuilder::new();
    builder.recursive(false);
    #[cfg(unix)]
    {
        use std::os::unix::fs::DirBuilderExt;
        builder.mode(0o700);
    }
    builder
        .create(dir)
        .map_err(|_| invalid("checkpoint requires a new, writable directory"))?;
    Ok(())
}

impl Frontier {
    pub fn new(
        seed: &Url,
        options: CrawlOptions,
        settings: &CrawlSettings,
    ) -> Result<Self, BrowserError> {
        let enabled = settings.checkpoint.is_some() || settings.resume.is_some();
        if enabled && seed.query().is_some() {
            return Err(invalid(
                "resumable crawls require a URL without a query string",
            ));
        }
        let mut frontier = Self {
            delay: settings.adaptive.then(SavedDelay::default),
            require_robots: settings.require_robots,
            seen: HashSet::new(),
            queue: VecDeque::new(),
            limit: if enabled {
                MAX_PAGES
            } else {
                options.max_pages
            },
            skipped_queries: 0,
            seed: seed.clone(),
            max_depth: options.max_depth,
            javascript: settings.javascript.is_some(),
            enabled,
            retry: (settings.retries > 0).then_some(RetryState {
                limit: settings.retries,
                requeued: 0,
            }),
            directory: settings.checkpoint.clone(),
            last_checkpoint: None,
            journal: None,
            relations: settings.relations(),
            structured_sha256: settings.structured.as_ref().map(|s| s.fingerprint()),
            path_prefix: settings.path_prefix.clone(),
        };
        if settings.export.is_some() && settings.checkpoint.is_none() {
            return Err(invalid("crawl exports require a new output directory"));
        }
        if settings.track_content() && settings.export.is_none() {
            return Err(invalid("fingerprints require a crawl export"));
        }
        if settings.changed_only && settings.incremental.is_none() {
            return Err(invalid("changed-only requires a previous manifest"));
        }
        let prefix = if let Some(file) = &settings.resume {
            let mut saved = load(file)?;
            if matches!(saved.version, 3 | 4) != saved.export.is_some()
                || saved.export.is_some() != settings.export.is_some()
                || (saved.version == 4) != settings.track_content()
            {
                return Err(bad_queue());
            }
            let prefix = saved.export.take().map(|p| (p, saved.completed.clone()));
            // v3/v4 retain the exact v1/v2 traversal and retry invariants.
            if matches!(saved.version, 3 | 4) {
                saved.version = if saved.retry.is_some() { 2 } else { 1 };
            }
            frontier.restore(saved)?;
            // v1/v2 queues only retain destinations. Never claim a new discovery
            // option is active after the complete depth-zero outcome was saved.
            if settings.sitemaps && (frontier.queue.len() != 1 || frontier.queue[0].depth != 0) {
                return Err(invalid(
                    "omit sitemap discovery after the seed was committed",
                ));
            }
            prefix
        } else {
            frontier.seen.insert(seed.clone());
            frontier.queue.push_back(Job::first(seed.clone(), 0));
            None
        };
        if let Some(dir) = &frontier.directory {
            if let Some(format) = settings.export {
                frontier.journal = Some(Journal::open(dir, seed, settings, format, prefix)?);
            } else {
                create_directory(dir)?;
            }
        }
        Ok(frontier)
    }

    fn restore(&mut self, file: QueueFile) -> Result<(), BrowserError> {
        if file.delay.is_some() != self.delay.is_some() || file.delay.is_some_and(|d| !d.valid()) {
            return Err(bad_queue());
        }
        self.delay = file.delay;
        if file.seed != self.seed.as_str()
            || (file.require_robots && !self.require_robots)
            || file.relations != self.relations
            || file.structured_sha256 != self.structured_sha256
            || file.path_prefix != self.path_prefix
            || file.javascript != self.javascript
            || file.max_depth != self.max_depth
            || file.completed.len() + file.pending.len() > MAX_PAGES
        {
            return Err(bad_queue());
        }
        let requeued = match (file.version, file.retry, self.retry) {
            (1, None, None) => 0,
            (2, Some(saved), Some(expected)) if saved.limit == expected.limit => {
                self.retry = Some(saved);
                saved.requeued
            }
            _ => return Err(bad_queue()),
        };
        let completed = file.completed.len();
        for value in file.completed {
            if !self
                .seen
                .insert(parse_url(&value, &self.seed, self.path_prefix.as_deref())?)
            {
                return Err(bad_queue());
            }
        }
        let limit = self.retry.map_or(0, |state| state.limit);
        let mut outstanding = 0;
        for pending in file.pending {
            let (value, depth, attempt, wait_ms) = match pending {
                Pending::First(value, depth) => (value, depth, 1, 0),
                Pending::Retry(value, depth, attempt, wait_ms) => {
                    if !(2..=limit + 1).contains(&attempt)
                        || !(backoff(attempt)..=60_000).contains(&wait_ms)
                    {
                        return Err(bad_queue());
                    }
                    outstanding += usize::from(attempt - 1);
                    (value, depth, attempt, wait_ms)
                }
            };
            let url = parse_url(&value, &self.seed, self.path_prefix.as_deref())?;
            if depth > self.max_depth
                || (url == self.seed
                    && (depth != 0 || attempt == 1 || completed != 0 || !self.queue.is_empty()))
                || self.queue.back().is_some_and(|prev| prev.depth > depth)
                || !self.seen.insert(url.clone())
            {
                return Err(bad_queue());
            }
            self.queue.push_back(Job {
                url,
                depth,
                attempt,
                wait_ms,
            });
        }
        if !self.seen.contains(&self.seed)
            || (completed == 0 && self.queue.len() != 1)
            || !(outstanding..=outstanding + completed * usize::from(limit)).contains(&requeued)
        {
            return Err(bad_queue());
        }
        Ok(())
    }

    pub fn reschedule(&mut self, mut job: Job, minimum_ms: u64) {
        let state = self.retry.as_mut().expect("retries enabled");
        state.requeued += 1;
        job.attempt += 1;
        job.wait_ms = minimum_ms.max(backoff(job.attempt));
        // Let already discovered peers run first, keeping the depth order.
        let at = self
            .queue
            .iter()
            .take_while(|j| j.depth == job.depth)
            .count();
        self.queue.insert(at, job);
    }

    pub fn resumable(&self) -> bool {
        self.enabled
    }

    pub fn skip_denied(&mut self, count: usize) {
        if let Some(journal) = &mut self.journal {
            journal.skip_denied(count);
        }
    }

    pub fn finish_fingerprints(
        &mut self,
    ) -> Result<Option<super::FingerprintReport>, BrowserError> {
        if let (Some(dir), Some(journal)) = (&self.directory, &mut self.journal) {
            return journal.finish_fingerprints(dir, self.queue.is_empty());
        }
        Ok(None)
    }

    pub fn record(
        &mut self,
        page: &mut super::CrawledPage,
        digest: Option<String>,
    ) -> Result<(), BrowserError> {
        if let Some(journal) = &mut self.journal {
            journal.append(page, digest)?;
        }
        Ok(())
    }

    pub fn save(&mut self) -> Result<(), BrowserError> {
        let Some(dir) = &self.directory else {
            return Ok(());
        };
        let queued: HashSet<_> = self.queue.iter().map(|job| &job.url).collect();
        let mut completed: Vec<_> = self
            .seen
            .iter()
            .filter(|url| !queued.contains(url))
            .map(Url::to_string)
            .collect();
        completed.sort_unstable();
        let sequence = completed.len() + self.retry.map_or(0, |state| state.requeued);
        let name = format!("batch-{sequence:03}.json");
        let file = QueueFile {
            version: if self.journal.as_ref().is_some_and(Journal::tracks_content) {
                4
            } else if self.journal.is_some() {
                3
            } else if self.retry.is_some() {
                2
            } else {
                1
            },
            export: self
                .journal
                .as_ref()
                .map(|j| j.prefix(completed.len()))
                .transpose()?,
            retry: self.retry,
            delay: self.delay,
            require_robots: self.require_robots,
            relations: self.relations,
            structured_sha256: self.structured_sha256,
            path_prefix: self.path_prefix.clone(),
            seed: self.seed.to_string(),
            javascript: self.javascript,
            max_depth: self.max_depth,
            completed,
            pending: self
                .queue
                .iter()
                .map(|job| {
                    let url = job.url.to_string();
                    if job.attempt == 1 {
                        Pending::First(url, job.depth)
                    } else {
                        Pending::Retry(url, job.depth, job.attempt, job.wait_ms)
                    }
                })
                .collect(),
        };
        let fail = || invalid("could not save crawl checkpoint");
        let json = serde_json::to_vec(&file).map_err(|_| fail())?;
        if json.len() > MAX_FILE as usize {
            return Err(fail());
        }
        let mut output = OpenOptions::new();
        output.create_new(true).write(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::OpenOptionsExt;
            output.mode(0o600);
        }
        let mut output = output.open(dir.join(&name)).map_err(|_| fail())?;
        output
            .write_all(&json)
            .and_then(|_| output.sync_all())
            .map_err(|_| fail())?;
        self.last_checkpoint = Some(name);
        Ok(())
    }

    pub fn progress(self) -> Option<Progress> {
        self.enabled.then_some(Progress {
            skipped_queries: self.skipped_queries,
            pending: self.queue.len(),
            last_checkpoint: self.last_checkpoint,
        })
    }
}
