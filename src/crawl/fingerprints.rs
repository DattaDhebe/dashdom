//! Fingerprints describe successful HTML content, independently of URL and queue order.
//! Only the ordered hashes needed for recovery are persisted. Never load URLs from a manifest.
use super::{invalid, BrowserError, CrawlSettings, Dom, Url, MAX_PAGES};
use ring::digest::{Context, SHA256};
use serde::{Deserialize, Serialize};
use std::{
    collections::{HashMap, HashSet},
    fmt::Write as _,
    fs::{File, OpenOptions},
    io::{Read, Write},
    path::Path,
};

const MANIFEST: &str = "fingerprints.json";
const MAX_MANIFEST: u64 = 32 * 1024;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Change {
    New,
    Changed,
    Unchanged,
}

impl Change {
    pub(super) fn label(self) -> &'static str {
        match self {
            Self::New => "new",
            Self::Changed => "changed",
            Self::Unchanged => "unchanged",
        }
    }
}

#[derive(Debug, Serialize)]
pub struct Fingerprint {
    pub sha256: String,
    pub change: Change,
    /// First successful page with this content in the current traversal.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub duplicate_of: Option<String>,
}

/// Cumulative for this output, including a restored prefix.
#[derive(Default, Debug, Serialize)]
pub struct FingerprintReport {
    pub new: usize,
    pub changed: usize,
    pub unchanged: usize,
    pub duplicates: usize,
    pub omitted: usize,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub manifest: Option<&'static str>,
}

fn hex(hash: Context) -> String {
    let mut text = String::with_capacity(64);
    for byte in hash.finish().as_ref() {
        write!(&mut text, "{byte:02x}").expect("string write");
    }
    text
}

fn sha(bytes: &[u8]) -> String {
    let mut h = Context::new(&SHA256);
    h.update(bytes);
    hex(h)
}

/// A changed data block can matter even when visible text did not change.
/// Keep incomplete and invalid records visible in changed-only exports.
pub(super) fn projection(
    html: Option<&str>,
    data: &super::StructuredPage,
) -> Result<Option<String>, BrowserError> {
    if data.truncated
        || data.invalid_json > 0
        || data.invalid_tables > 0
        || data.schema_valid == Some(false)
    {
        return Ok(None);
    }
    // Page URLs and revision numbers identify the source, not its contents.
    // Retain outgoing article links and every sanitized JSON field.
    let article = data.article.as_ref().map(|a| (&a.root, &a.blocks));
    let tables: Vec<_> = data
        .tables
        .iter()
        .map(|t| (t.index, &t.caption, &t.columns, &t.rows))
        .collect();
    let bytes = serde_json::to_vec(&(
        "projection-v1",
        html,
        article,
        tables,
        &data.data,
        &data.schema_org,
    ))
    .map_err(|_| invalid("could not fingerprint structured page"))?;
    Ok(Some(sha(&bytes)))
}

/// Length-prefix the snapshot title, then stream the complete normalized
/// body from the same revision. Avoid allocating another page-sized string.
pub(super) fn content(dom: &Dom, title: &str) -> String {
    let mut hash = Context::new(&SHA256);
    hash.update(&(title.len() as u64).to_be_bytes());
    hash.update(title.as_bytes());
    let mut buf = [0; 4096];
    let mut used = 0;
    for c in dom.body_chars() {
        if used + 4 > buf.len() {
            hash.update(&buf[..used]);
            used = 0;
        }
        used += c.encode_utf8(&mut buf[used..]).len();
    }
    hash.update(&buf[..used]);
    hex(hash)
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Entry {
    url_sha256: String,
    sha256: String,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Manifest {
    version: u8,
    scope_sha256: String,
    pages: Vec<Entry>,
}

fn incompatible() -> BrowserError {
    invalid("expected a valid fingerprint manifest with matching seed, settings and baseline")
}

fn valid_hash(s: &str) -> bool {
    s.len() == 64
        && s.bytes()
            .all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase())
}

impl Manifest {
    fn validate(&self, scope: &str) -> Result<(), BrowserError> {
        let mut seen = HashSet::new();
        if self.version != 1
            || self.scope_sha256 != scope
            || self.pages.len() > MAX_PAGES
            || self.pages.iter().any(|entry| {
                !valid_hash(&entry.sha256)
                    || !valid_hash(&entry.url_sha256)
                    || !seen.insert(&entry.url_sha256)
            })
        {
            return Err(incompatible());
        }
        Ok(())
    }

    fn read(path: &Path, scope: &str) -> Result<(Self, String), BrowserError> {
        if !path
            .symlink_metadata()
            .is_ok_and(|m| m.is_file() && m.len() <= MAX_MANIFEST)
        {
            return Err(incompatible());
        }
        let mut bytes = Vec::new();
        File::open(path)
            .and_then(|f| f.take(MAX_MANIFEST + 1).read_to_end(&mut bytes))
            .map_err(|_| incompatible())?;
        if bytes.len() > MAX_MANIFEST as usize {
            return Err(incompatible());
        }
        let manifest: Self = serde_json::from_slice(&bytes).map_err(|_| incompatible())?;
        manifest.validate(scope)?;
        Ok((manifest, sha(&bytes)))
    }

    fn write(&self, directory: &Path) -> Result<(), BrowserError> {
        let fail = || invalid("could not write completed crawl fingerprints");
        let data = serde_json::to_vec(self).map_err(|_| fail())?;
        if data.len() > MAX_MANIFEST as usize {
            return Err(fail());
        }
        let temp = directory.join("fingerprints.partial");
        let mut options = OpenOptions::new();
        options.write(true).create_new(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::OpenOptionsExt;
            options.mode(0o600);
        }
        let mut file = options.open(&temp).map_err(|_| fail())?;
        file.write_all(&data)
            .and_then(|_| file.sync_all())
            .map_err(|_| fail())?;
        drop(file);
        std::fs::rename(temp, directory.join(MANIFEST)).map_err(|_| fail())
    }
}

/// Saved alongside the committed export prefix. No previous page data is copied.
#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Saved {
    state: State,
    sha256: String,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct State {
    current: Manifest,
    previous_sha256: Option<String>,
    changed_only: bool,
}

impl State {
    // Unchanged pages can be absent from the export. Check their stored
    // fingerprints independently of the output prefix on every restart.
    fn checksum(&self) -> String {
        sha(&serde_json::to_vec(self).expect("serializable fingerprint state"))
    }
}

pub(super) struct Tracker {
    saved: State,
    previous: HashMap<String, String>,
    first: HashMap<String, String>,
    report: FingerprintReport,
}

impl Tracker {
    pub(super) fn open(
        seed: &Url,
        settings: &CrawlSettings,
        settings_id: &[u8; 32],
    ) -> Result<Self, BrowserError> {
        let mut scope = Context::new(&SHA256);
        scope.update(settings_id);
        scope.update(seed.as_str().as_bytes());
        let scope_sha256 = hex(scope);
        let mut previous = HashMap::new();
        let mut previous_sha256 = None;
        if let Some(path) = &settings.incremental {
            let (manifest, digest) = Manifest::read(path, &scope_sha256)?;
            previous_sha256 = Some(digest);
            for entry in manifest.pages {
                previous.insert(entry.url_sha256, entry.sha256);
            }
        }
        Ok(Self {
            saved: State {
                current: Manifest {
                    version: 1,
                    scope_sha256,
                    pages: Vec::new(),
                },
                previous_sha256,
                changed_only: settings.changed_only,
            },
            previous,
            first: HashMap::new(),
            report: FingerprintReport::default(),
        })
    }

    pub(super) fn restore(
        &mut self,
        saved: Saved,
        completed: &[String],
    ) -> Result<(), BrowserError> {
        if saved.state.checksum() != saved.sha256 {
            return Err(incompatible());
        }
        let saved = saved.state;
        if saved.previous_sha256 != self.saved.previous_sha256
            || saved.changed_only != self.saved.changed_only
        {
            return Err(incompatible());
        }
        saved.current.validate(&self.saved.current.scope_sha256)?;
        let mut urls: HashMap<_, _> = completed.iter().map(|u| (sha(u.as_bytes()), u)).collect();
        for entry in saved.current.pages {
            let url = urls.remove(&entry.url_sha256).ok_or_else(incompatible)?;
            self.record(url, entry.sha256);
        }
        Ok(())
    }

    pub(super) fn snapshot(&self) -> Saved {
        Saved {
            state: self.saved.clone(),
            sha256: self.saved.checksum(),
        }
    }

    pub(super) fn omitted(&self) -> usize {
        self.report.omitted
    }

    pub(super) fn recorded(&self) -> usize {
        self.saved.current.pages.len()
    }

    pub(super) fn record(&mut self, url: &str, sha256: String) -> Fingerprint {
        let url_sha256 = sha(url.as_bytes());
        let change = match self.previous.get(&url_sha256) {
            None => {
                self.report.new += 1;
                Change::New
            }
            Some(old) if old == &sha256 => {
                self.report.unchanged += 1;
                if self.saved.changed_only {
                    self.report.omitted += 1;
                }
                Change::Unchanged
            }
            Some(_) => {
                self.report.changed += 1;
                Change::Changed
            }
        };
        let duplicate_of = self.first.get(&sha256).cloned();
        if duplicate_of.is_some() {
            self.report.duplicates += 1;
        } else {
            self.first.insert(sha256.clone(), url.to_owned());
        }
        self.saved.current.pages.push(Entry {
            url_sha256,
            sha256: sha256.clone(),
        });
        Fingerprint {
            sha256,
            change,
            duplicate_of,
        }
    }

    pub(super) fn omit(&self, fingerprint: &Fingerprint) -> bool {
        self.saved.changed_only && fingerprint.change == Change::Unchanged
    }

    pub(super) fn finish(
        mut self,
        dir: &Path,
        complete: bool,
    ) -> Result<FingerprintReport, BrowserError> {
        if complete {
            self.saved.current.write(dir)?;
            self.report.manifest = Some(MANIFEST);
        }
        Ok(self.report)
    }
}
