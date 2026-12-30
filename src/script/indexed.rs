//! Session-only storage. The host binds the origin at page creation and
//! replaces a complete database snapshot only after a successful transaction.
use serde_json::{json, Value};
use std::collections::HashMap;

const PER_ORIGIN: usize = 128 * 1024;
const PER_BROWSER: usize = 512 * 1024;
const QUOTA: &str = "QuotaExceededError";

#[derive(Default)]
pub(super) struct Databases {
    snapshots: HashMap<(String, String), Snapshot>,
    revision: i32,
}

struct Snapshot {
    revision: i32,
    data: String,
}

impl Databases {
    pub(super) fn access(
        &mut self,
        origin: &str,
        op: &str,
        expected: i32,
        name: String,
        value: String,
    ) -> Result<Value, String> {
        if !origin.starts_with("https://") && !origin.starts_with("http://") {
            return Err("SecurityError".into());
        }
        if name.len() > 1024 || value.len() > PER_ORIGIN {
            return Err(QUOTA.into());
        }
        let key = (origin.to_owned(), name);
        let current = self.snapshots.get(&key);
        let revision = current.map_or(0, |s| s.revision);
        if op == "idbLoad" {
            return Ok(json!({"revision":revision, "data":current.map(|s| &s.data)}));
        }
        // A delayed write from a superseded page cannot overwrite a newer
        // result, even if the same name has been deleted and recreated.
        if revision != expected {
            return Err("AbortError".into());
        }
        match op {
            "idbDelete" => {
                self.snapshots.remove(&key);
            }
            "idbCommit" => {
                let mut bytes = key.1.len() + value.len();
                let mut total = bytes;
                let mut count = 1;
                for (other, saved) in &self.snapshots {
                    if other != &key {
                        let size = other.1.len() + saved.data.len();
                        total += size;
                        if other.0 == origin {
                            bytes += size;
                            count += 1;
                        }
                    }
                }
                if bytes > PER_ORIGIN
                    || total > PER_BROWSER
                    || count > 8
                    || (current.is_none() && self.snapshots.len() >= 32)
                {
                    return Err(QUOTA.into());
                }
                self.revision = self.revision.checked_add(1).ok_or(QUOTA)?;
                self.snapshots.insert(
                    key,
                    Snapshot {
                        revision: self.revision,
                        data: value,
                    },
                );
            }
            _ => return Err("NotSupportedError".into()),
        }
        Ok(Value::Null)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const A: &str = "https://example.test";
    const B: &str = "https://example.test:8443";

    fn read(db: &mut Databases, origin: &str) -> Value {
        db.access(origin, "idbLoad", 0, "db".into(), String::new())
            .unwrap()
    }

    #[test]
    fn indexed_snapshots_are_scoped_and_never_reused_after_delete() {
        let mut db = Databases::default();
        db.access(A, "idbCommit", 0, "db".into(), "first".into())
            .unwrap();
        assert_eq!(read(&mut db, A)["data"], "first");
        assert!(read(&mut db, B)["data"].is_null());
        assert!(read(&mut Databases::default(), A)["data"].is_null());
        assert_eq!(
            db.access("null", "idbLoad", 0, "db".into(), "".into())
                .unwrap_err(),
            "SecurityError"
        );
        db.access(A, "idbDelete", 1, "db".into(), "".into())
            .unwrap();
        db.access(A, "idbCommit", 0, "db".into(), "second".into())
            .unwrap();
        assert_eq!(
            db.access(A, "idbCommit", 1, "db".into(), "stale".into())
                .unwrap_err(),
            "AbortError"
        );
        assert_eq!(read(&mut db, A)["data"], "second");
    }

    #[test]
    fn indexed_browser_quota_covers_all_origins() {
        let mut db = Databases::default();
        for port in 0..(PER_BROWSER / PER_ORIGIN) {
            let origin = format!("https://example.test:{}", port + 9000);
            db.access(
                &origin,
                "idbCommit",
                0,
                "db".into(),
                "x".repeat(PER_ORIGIN - 2),
            )
            .unwrap();
        }
        assert_eq!(
            db.access(A, "idbCommit", 0, "db".into(), "x".into())
                .unwrap_err(),
            QUOTA
        );
        assert!(read(&mut db, A)["data"].is_null());
    }

    #[test]
    fn indexed_quota_replacement_and_deletion_are_atomic() {
        let mut db = Databases::default();
        let full = "x".repeat(PER_ORIGIN - 2);
        db.access(A, "idbCommit", 0, "db".into(), full.clone())
            .unwrap();
        db.access(A, "idbCommit", 1, "db".into(), full).unwrap();
        assert_eq!(
            db.access(A, "idbCommit", 0, "more".into(), "x".into())
                .unwrap_err(),
            QUOTA
        );
        assert_eq!(
            db.access(A, "idbCommit", 2, "db".into(), "x".repeat(PER_ORIGIN))
                .unwrap_err(),
            QUOTA
        );
        assert_eq!(read(&mut db, A)["revision"], 2);
        db.access(A, "idbDelete", 2, "db".into(), "".into())
            .unwrap();
        db.access(A, "idbCommit", 0, "more".into(), "x".into())
            .unwrap();
    }
}
