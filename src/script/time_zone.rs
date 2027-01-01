//! Named time zones come only from the bundled IANA database. The page
//! never selects a filesystem path or depends on the machine's time zone.
use jiff::{tz::TimeZoneDatabase, Timestamp};
use serde_json::{json, Value};

const INVALID_ZONE: &str = "invalid time zone";
const INVALID_TIME: &str = "invalid time value";

pub(super) fn access(key: &str, value: &str) -> Result<Value, String> {
    if key.len() > 128
        || key.split('/').any(|part| {
            part.is_empty()
                || !part
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'-' | b'+'))
        })
    {
        return Err(INVALID_ZONE.into());
    }
    let db = TimeZoneDatabase::bundled();
    let zone = db.get(key).map_err(|_| INVALID_ZONE)?;
    // Jiff's primary identifiers follow ECMA-402 and exclude Etc/Unknown.
    let primary = zone.primary_iana_name().ok_or(INVALID_ZONE)?;
    if value.is_empty() {
        return Ok(Value::String(primary.to_owned()));
    }
    if value.len() > 20 {
        return Err(INVALID_TIME.into());
    }
    let millis = value.parse::<i64>().map_err(|_| INVALID_TIME)?;
    let timestamp = Timestamp::from_millisecond(millis).map_err(|_| INVALID_TIME)?;
    // Aliases such as GMT should give the same abbreviation as their primary.
    let zone = if zone.iana_name() == Some(primary) {
        zone
    } else {
        db.get(primary).map_err(|_| INVALID_ZONE)?
    };
    let info = zone.to_offset_info(timestamp);
    Ok(json!({
        "offset": info.offset().seconds(),
        "abbreviation": info.abbreviation(),
    }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn canonical_names_are_case_insensitive_and_resolve_links() {
        for (alias, expected) in [
            ("US/Eastern", "America/New_York"),
            ("america/new_YORK", "America/New_York"),
            ("Asia/Calcutta", "Asia/Kolkata"),
            ("utc", "UTC"),
            ("Etc/UTC", "UTC"),
            ("Etc/GMT", "UTC"),
            ("GMT", "UTC"),
            ("Zulu", "UTC"),
        ] {
            assert_eq!(access(alias, "").unwrap(), expected, "{alias}");
        }
        assert_eq!(
            access("GMT", "-1").unwrap(),
            json!({"offset": 0, "abbreviation": "UTC"})
        );
    }

    #[test]
    fn eastern_transitions_use_the_offset_at_the_requested_instant() {
        let standard = json!({"offset": -18000, "abbreviation": "EST"});
        let daylight = json!({"offset": -14400, "abbreviation": "EDT"});
        // New York switched at 07:00 UTC on March 10 and 06:00 UTC on November 3, 2024.
        for (millis, expected) in [
            ("1710053999999", &standard),
            ("1710054000000", &daylight),
            ("1730613599999", &daylight),
            ("1730613600000", &standard),
        ] {
            assert_eq!(&access("US/Eastern", millis).unwrap(), expected);
        }
    }

    #[test]
    fn offsets_preserve_fractional_hours_and_iana_signs() {
        assert_eq!(
            access("Asia/Kolkata", "+0").unwrap(),
            json!({"offset": 19800, "abbreviation": "IST"})
        );
        assert_eq!(
            access("Asia/Kathmandu", "1710054000000").unwrap()["offset"],
            20700
        );
        assert_eq!(access("Etc/GMT+5", "-1").unwrap()["offset"], -18000);
    }

    #[test]
    fn invalid_identifiers_and_out_of_range_instants_are_rejected() {
        for name in [
            "",
            "Etc/Unknown",
            "America/Nowhere",
            "/UTC",
            "US//Eastern",
            "../UTC",
            "America\\New_York",
            "Etc/UTC/",
            "UTC\0",
            " UTC",
            "+05:30",
            "ÜTC",
        ] {
            assert_eq!(access(name, "").unwrap_err(), INVALID_ZONE);
            assert_eq!(access(name, "0").unwrap_err(), INVALID_ZONE);
        }
        assert!(access(&"A".repeat(129), "").is_err());
        for millis in [
            "+",
            "-",
            " 0",
            "1.5",
            "1e3",
            "0x10",
            "8640000000000000",
            "-8640000000000000",
            "9223372036854775808",
            "000000000000000000000",
        ] {
            assert_eq!(access("Europe/London", millis).unwrap_err(), INVALID_TIME);
        }
    }
}
