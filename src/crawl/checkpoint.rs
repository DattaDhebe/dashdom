//! A checkpoint contains only canonical, query-free URLs and traversal metadata.
//! Files are immutable. A partial final batch never destroys an earlier one.
use super::{
    invalid, BrowserError, CrawlOptions, CrawlSettings, Progress, Url, MAX_PAGES, MAX_URL,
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
    version: u8,
    seed: String,
    max_depth: usize,
    javascript: bool,
    completed: Vec<String>,
    pending: Vec<(String, usize)>,
}

fn bad_queue() -> BrowserError {
    invalid("incompatible or invalid crawl checkpoint")
}

fn parse_url(value: &str, seed: &Url) -> Result<Url, BrowserError> {
    let url = Url::parse(value).map_err(|_| bad_queue())?;
    if value.len() > MAX_URL
        || url.as_str() != value
        || url.scheme() != seed.scheme()
        || url.origin() != seed.origin()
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
    pub seen: HashSet<Url>,
    pub queue: VecDeque<(Url, usize)>,
    pub limit: usize,
    pub skipped_queries: usize,
    seed: Url,
    max_depth: usize,
    javascript: bool,
    enabled: bool,
    directory: Option<PathBuf>,
    last_checkpoint: Option<String>,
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
            directory: settings.checkpoint.clone(),
            last_checkpoint: None,
        };
        if let Some(file) = &settings.resume {
            frontier.restore(load(file)?)?;
        } else {
            frontier.seen.insert(seed.clone());
            frontier.queue.push_back((seed.clone(), 0));
        }
        if let Some(dir) = &frontier.directory {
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
        }
        Ok(frontier)
    }

    fn restore(&mut self, file: QueueFile) -> Result<(), BrowserError> {
        if file.version != 1
            || file.seed != self.seed.as_str()
            || file.javascript != self.javascript
            || file.max_depth != self.max_depth
            || file.completed.len() + file.pending.len() > MAX_PAGES
        {
            return Err(bad_queue());
        }
        for value in file.completed {
            if !self.seen.insert(parse_url(&value, &self.seed)?) {
                return Err(bad_queue());
            }
        }
        if !self.seen.contains(&self.seed) {
            return Err(bad_queue());
        }
        for (value, depth) in file.pending {
            let url = parse_url(&value, &self.seed)?;
            if depth > self.max_depth
                || self.queue.back().is_some_and(|(_, prev)| *prev > depth)
                || !self.seen.insert(url.clone())
            {
                return Err(bad_queue());
            }
            self.queue.push_back((url, depth));
        }
        Ok(())
    }

    pub fn resumable(&self) -> bool {
        self.enabled
    }

    pub fn save(&mut self) -> Result<(), BrowserError> {
        let Some(dir) = &self.directory else {
            return Ok(());
        };
        let queued: HashSet<_> = self.queue.iter().map(|(url, _)| url).collect();
        let mut completed: Vec<_> = self
            .seen
            .iter()
            .filter(|url| !queued.contains(url))
            .map(Url::to_string)
            .collect();
        completed.sort_unstable();
        let name = format!("batch-{:03}.json", completed.len());
        let file = QueueFile {
            version: 1,
            seed: self.seed.to_string(),
            javascript: self.javascript,
            max_depth: self.max_depth,
            completed,
            pending: self
                .queue
                .iter()
                .map(|(url, depth)| (url.to_string(), *depth))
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
