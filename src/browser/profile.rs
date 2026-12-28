//! Operator-selected, origin-bound Web Storage. Never use a tab name as a path.
use super::{Browser, BrowserError};
use crate::security::NetworkPolicy;
use serde::{Deserialize, Serialize};
use std::{
    collections::{BTreeMap, BTreeSet},
    fs::{self, File, OpenOptions},
    io::{Read, Write},
    path::{Path, PathBuf},
    sync::Mutex,
};

type Values = [BTreeMap<String, String>; 2];
const LIMIT: u64 = 1024 * 1024;

#[derive(Deserialize, Serialize, Clone)]
#[serde(deny_unknown_fields)]
struct Saved {
    version: u8,
    origin: String,
    keys: BTreeSet<String>,
    tabs: BTreeMap<String, Values>,
}

/// Exclusive handle to one application profile. Only selected keys in the two
/// Web Storage areas of the specified origin may survive a restart.
pub struct StorageProfile {
    path: PathBuf,
    _lock: File,
    saved: Mutex<Saved>,
}

fn invalid() -> BrowserError {
    BrowserError::Profile
}

fn valid(s: &str) -> bool {
    (1..=128).contains(&s.len())
        && s.bytes()
            .all(|c| c.is_ascii_alphanumeric() || b"._-".contains(&c))
}

fn check(values: &Values, keys: &BTreeSet<String>) -> bool {
    values.iter().all(|area| {
        area.iter()
            .all(|(k, v)| keys.contains(k) && v.len() <= 4096)
    })
}

fn private_file() -> OpenOptions {
    let mut opts = OpenOptions::new();
    opts.read(true).write(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        opts.mode(0o600);
    }
    opts
}

fn regular_or_absent(path: &Path) -> Result<bool, BrowserError> {
    match path.symlink_metadata() {
        Ok(m) if m.is_file() => Ok(true),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(false),
        _ => Err(invalid()),
    }
}

impl StorageProfile {
    /// Open or create a private directory. The caller chooses the origin and
    /// between 1 and 16 non-sensitive keys, e.g. language or theme.
    pub fn open(
        path: &Path,
        origin: &str,
        keys: &[String],
        policy: NetworkPolicy,
    ) -> Result<Self, BrowserError> {
        let url = policy.parse_url(origin)?;
        if url.path() != "/"
            || url.query().is_some()
            || url.fragment().is_some()
            || keys.is_empty()
            || keys.len() > 16
            || !keys.iter().all(|k| valid(k))
        {
            return Err(invalid());
        }
        let keys: BTreeSet<_> = keys.iter().cloned().collect();
        let origin = url.origin().ascii_serialization();
        let mut dir = fs::DirBuilder::new();
        dir.recursive(false);
        #[cfg(unix)]
        {
            use std::os::unix::fs::DirBuilderExt;
            dir.mode(0o700);
        }
        if let Err(e) = dir.create(path) {
            if e.kind() != std::io::ErrorKind::AlreadyExists {
                return Err(invalid());
            }
        }
        let meta = path.symlink_metadata().map_err(|_| invalid())?;
        if !meta.is_dir() {
            return Err(invalid());
        }
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            if meta.permissions().mode() & 0o077 != 0 {
                return Err(invalid());
            }
        }
        let path = path.canonicalize().map_err(|_| invalid())?;
        let lock_path = path.join("dashdom.lock");
        regular_or_absent(&lock_path)?;
        let lock = private_file()
            .create(true)
            .open(lock_path)
            .map_err(|_| invalid())?;
        lock.try_lock().map_err(|_| invalid())?;
        let path = path.join("dashdom-state.json");
        let saved = if regular_or_absent(&path)? {
            let mut raw = Vec::new();
            File::open(&path)
                .and_then(|file| file.take(LIMIT + 1).read_to_end(&mut raw))
                .map_err(|_| invalid())?;
            if raw.len() as u64 > LIMIT {
                return Err(invalid());
            }
            let saved: Saved = serde_json::from_slice(&raw).map_err(|_| invalid())?;
            if saved.version != 1
                || saved.origin != origin
                || saved.keys != keys
                || saved.tabs.len() > 32
                || !saved
                    .tabs
                    .iter()
                    .all(|(s, values)| valid(s) && check(values, &keys))
            {
                return Err(invalid());
            }
            saved
        } else {
            Saved {
                version: 1,
                origin,
                keys,
                tabs: BTreeMap::new(),
            }
        };
        Ok(Self {
            path,
            _lock: lock,
            saved: Mutex::new(saved),
        })
    }

    /// Construct an isolated tab with saved state available to its first script.
    pub fn browser(&self, policy: NetworkPolicy, session: &str) -> Result<Browser, BrowserError> {
        if !valid(session) {
            return Err(invalid());
        }
        let browser = Browser::new(policy);
        let saved = self.saved.lock().map_err(|_| invalid())?;
        if let Some(values) = saved.tabs.get(session) {
            browser.stores.lock().map_err(|_| invalid())?.data.insert(
                saved.origin.clone(),
                values.clone().map(|v| v.into_iter().collect()),
            );
        }
        Ok(browser)
    }

    /// Save selected storage values. Passing None explicitly forgets the named tab.
    pub fn save(&self, session: &str, tab: Option<&Browser>) -> Result<(), BrowserError> {
        if !valid(session) {
            return Err(invalid());
        }
        let mut saved = self.saved.lock().map_err(|_| invalid())?;
        let mut values = Values::default();
        if let Some(tab) = tab {
            let stores = tab.stores.lock().map_err(|_| invalid())?;
            if let Some(areas) = stores.data.get(&saved.origin) {
                for (from, to) in areas.iter().zip(&mut values) {
                    for k in &saved.keys {
                        if let Some(v) = from.get(k) {
                            if v.len() > 4096 {
                                return Err(invalid());
                            }
                            to.insert(k.clone(), v.clone());
                        }
                    }
                }
            }
        }
        let keep = values.iter().any(|area| !area.is_empty());
        if saved.tabs.get(session) == keep.then_some(&values) {
            return Ok(());
        }
        let mut next = saved.clone();
        if keep {
            next.tabs.insert(session.to_owned(), values);
        } else {
            next.tabs.remove(session);
        }
        if next.tabs.len() > 32 {
            return Err(invalid());
        }
        let bytes = serde_json::to_vec(&next).map_err(|_| invalid())?;
        if bytes.len() as u64 > LIMIT {
            return Err(invalid());
        }
        let tmp = self
            .path
            .with_extension(format!("{}.tmp", std::process::id()));
        let mut output = private_file()
            .create_new(true)
            .open(&tmp)
            .map_err(|_| invalid())?;
        let write = output.write_all(&bytes).and_then(|_| output.sync_all());
        drop(output);
        if write.and_then(|_| fs::rename(&tmp, &self.path)).is_err() {
            let _ = fs::remove_file(&tmp);
            return Err(invalid());
        }
        *saved = next;
        Ok(())
    }
}
