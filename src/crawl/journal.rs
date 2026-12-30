//! Append a final page before committing the matching immutable crawl frontier.
//! Resume always creates a new output directory. Bytes beyond a saved prefix
//! belong to a later checkpoint or to an interrupted write.
use super::{
    export::{write_header, write_page, ExportFormat},
    fingerprints::{FingerprintReport, Saved, Tracker},
    invalid, BrowserError, CrawlSettings, CrawledPage, Url,
};
use ring::digest::{Context, SHA256};
use serde::{Deserialize, Serialize};
use std::{
    fs::{File, OpenOptions},
    io::{self, BufWriter, Read, Write},
    path::Path,
};

const MAX_OUTPUT: u64 = 128 * 1024 * 1024;
const MAX_RECORD: u64 = 8 * 1024 * 1024;

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Prefix {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    fingerprints: Option<Saved>,
    format: ExportFormat,
    settings_sha256: [u8; 32],
    records: usize,
    skipped_by_robots: usize,
    bytes: u64,
    sha256: [u8; 32],
}

pub(super) struct Journal {
    tracker: Option<Tracker>,
    file: BufWriter<File>,
    structured: bool,
    format: ExportFormat,
    settings_sha256: [u8; 32],
    records: usize,
    skipped_by_robots: usize,
    bytes: u64,
    digest: Context,
}

fn digest(data: Context) -> [u8; 32] {
    data.finish()
        .as_ref()
        .try_into()
        .expect("SHA-256 is 32 bytes")
}

fn settings_id(settings: &CrawlSettings) -> [u8; 32] {
    // Do not write selectors or request configuration into a checkpoint.
    // Run-local scheduling and attempt budgets may differ after a restart.
    let values = serde_json::json!([
        1,
        settings.overview,
        settings.language,
        settings.recover_scripts,
        settings
            .extract
            .as_ref()
            .map(|x| (&x.selector, x.limit, x.compare_static)),
        settings
            .javascript
            .as_ref()
            .map(|js| (js.max_subrequests, js.idle_ms, &js.wait_for)),
    ]);
    let mut hash = Context::new(&SHA256);
    hash.update(values.to_string().as_bytes());
    // Keep the default configuration byte-compatible with older checkpoints.
    if let Some(limit) = settings
        .max_scripts
        .filter(|&n| n != crate::script::DEFAULT_SCRIPT_LIMIT)
    {
        hash.update(b"script-limit-v1\0");
        hash.update(&(limit as u64).to_le_bytes());
    }
    if let Some(mode) = &settings.structured {
        hash.update(&mode.fingerprint());
    }
    if let Some(prefix) = &settings.path_prefix {
        hash.update(b"path-prefix-v1\0");
        hash.update(prefix.as_bytes());
    }
    digest(hash)
}

fn invalid_export() -> BrowserError {
    invalid("expected a matching crawl export and complete committed output prefix")
}

#[test]
fn script_slots_are_part_of_export_identity_with_legacy_defaults() {
    let mut settings = CrawlSettings {
        javascript: Some(super::ScriptOptions::default()),
        ..Default::default()
    };
    let default = settings_id(&settings);
    settings.max_scripts = Some(64);
    assert_eq!(settings_id(&settings), default);
    settings.max_scripts = Some(65);
    assert_ne!(settings_id(&settings), default);
}

fn write_error() -> BrowserError {
    invalid("could not write crawl output within its byte limits")
}

fn filename(format: ExportFormat) -> String {
    format!("pages.{}", format.extension())
}

impl Journal {
    pub(super) fn open(
        directory: &Path,
        seed: &Url,
        settings: &CrawlSettings,
        format: ExportFormat,
        prefix: Option<(Prefix, Vec<String>)>,
    ) -> Result<Self, BrowserError> {
        let expected = settings_id(settings);
        let mut tracker = settings
            .track_content()
            .then(|| Tracker::open(seed, settings, &expected))
            .transpose()?;
        let resume = match (prefix, settings.resume.as_ref()) {
            (None, None) => None,
            (Some((mut p, completed)), Some(checkpoint))
                if p.format == format && p.settings_sha256 == expected && p.bytes <= MAX_OUTPUT =>
            {
                match (&mut tracker, p.fingerprints.take()) {
                    (Some(live), Some(saved)) => live.restore(saved, &completed)?,
                    (None, None) => {}
                    _ => return Err(invalid_export()),
                }
                let omitted = tracker.as_ref().map_or(0, Tracker::omitted);
                if p.records
                    .checked_add(p.skipped_by_robots)
                    .and_then(|n| n.checked_add(omitted))
                    != Some(completed.len())
                    || tracker
                        .as_ref()
                        .is_some_and(|t| t.recorded() > p.records + omitted)
                {
                    return Err(invalid_export());
                }
                let file = checkpoint
                    .parent()
                    .ok_or_else(invalid_export)?
                    .join(filename(format));
                if !file
                    .symlink_metadata()
                    .is_ok_and(|m| m.file_type().is_file() && m.len() >= p.bytes)
                {
                    return Err(invalid_export());
                }
                Some((p, File::open(file).map_err(|_| invalid_export())?))
            }
            _ => return Err(invalid_export()),
        };
        super::checkpoint::create_directory(directory)?;
        // Publish only a fully verified prefix. Leave incomplete copies
        // under an explicitly non-final name if storage fails mid-write.
        let temporary = directory.join("prefix.partial");
        let mut options = OpenOptions::new();
        options.create_new(true).write(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::OpenOptionsExt;
            options.mode(0o600);
        }
        let file = options.open(&temporary).map_err(|_| write_error())?;
        let mut journal = Self {
            tracker,
            file: BufWriter::new(file),
            structured: settings.structured.is_some(),
            format,
            settings_sha256: expected,
            records: 0,
            skipped_by_robots: 0,
            bytes: 0,
            digest: Context::new(&SHA256),
        };
        if let Some((p, previous)) = resume {
            let copied = io::copy(&mut previous.take(p.bytes), &mut journal)
                .map_err(|_| invalid_export())?;
            if copied != p.bytes || digest(journal.digest.clone()) != p.sha256 {
                return Err(invalid_export());
            }
            journal.records = p.records;
            journal.skipped_by_robots = p.skipped_by_robots;
        } else {
            write_header(
                &mut journal,
                format,
                settings.track_content(),
                settings.structured.is_some(),
            )
            .map_err(|_| write_error())?;
        }
        journal.sync()?;
        std::fs::rename(&temporary, directory.join(filename(format))).map_err(|_| write_error())?;
        Ok(journal)
    }

    pub(super) fn skip_denied(&mut self, count: usize) {
        self.skipped_by_robots += count;
    }

    pub(super) fn tracks_content(&self) -> bool {
        self.tracker.is_some()
    }

    pub(super) fn finish_fingerprints(
        &mut self,
        directory: &Path,
        complete: bool,
    ) -> Result<Option<FingerprintReport>, BrowserError> {
        self.tracker
            .take()
            .map(|tracker| tracker.finish(directory, complete))
            .transpose()
    }

    pub(super) fn append(
        &mut self,
        page: &mut CrawledPage,
        digest: Option<String>,
    ) -> Result<(), BrowserError> {
        if let (Some(tracker), Some(sha)) = (&mut self.tracker, digest) {
            let fingerprint = tracker.record(&page.url, sha);
            let skip = tracker.omit(&fingerprint);
            page.fingerprint = Some(fingerprint);
            if skip {
                return Ok(());
            }
        }
        let fingerprints = self.tracks_content();
        let format = self.format;
        let structured = self.structured;
        let first = self.bytes;
        // Bound a record while writing it. Never commit a queue file if a
        // partial record was written or the underlying flush failed.
        let mut bounded = Record {
            journal: self,
            start: first,
        };
        write_page(&mut bounded, format, page, fingerprints, structured)
            .map_err(|_| write_error())?;
        self.sync()?;
        self.records += 1;
        Ok(())
    }

    fn sync(&mut self) -> Result<(), BrowserError> {
        self.file
            .flush()
            .and_then(|_| self.file.get_ref().sync_all())
            .map_err(|_| write_error())
    }

    pub(super) fn prefix(&self, completed: usize) -> Result<Prefix, BrowserError> {
        if completed
            != self.records
                + self.skipped_by_robots
                + self.tracker.as_ref().map_or(0, Tracker::omitted)
        {
            return Err(invalid_export());
        }
        Ok(Prefix {
            fingerprints: self.tracker.as_ref().map(Tracker::snapshot),
            format: self.format,
            records: self.records,
            skipped_by_robots: self.skipped_by_robots,
            bytes: self.bytes,
            sha256: digest(self.digest.clone()),
            settings_sha256: self.settings_sha256,
        })
    }
}

impl Write for Journal {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        if bytes.len() as u64 > MAX_OUTPUT - self.bytes {
            return Err(io::Error::other("crawl export limit"));
        }
        let written = self.file.write(bytes)?;
        self.digest.update(&bytes[..written]);
        self.bytes += written as u64;
        Ok(written)
    }

    fn flush(&mut self) -> io::Result<()> {
        self.file.flush()
    }
}

struct Record<'a> {
    journal: &'a mut Journal,
    start: u64,
}

impl Write for Record<'_> {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        if bytes.len() as u64 > MAX_RECORD - (self.journal.bytes - self.start) {
            return Err(io::Error::other("crawl record limit"));
        }
        self.journal.write(bytes)
    }

    fn flush(&mut self) -> io::Result<()> {
        self.journal.flush()
    }
}
