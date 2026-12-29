//! Small local JSON Schema subset. No references, regular expressions or I/O.
use super::bounded_depth;
use serde::{Deserialize, Deserializer};
use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet};

#[derive(Clone, Debug, Deserialize)]
#[serde(tag = "type", rename_all = "lowercase", deny_unknown_fields)]
pub(super) enum Rule {
    Object {
        #[serde(default, deserialize_with = "properties")]
        properties: BTreeMap<String, Rule>,
        #[serde(default)]
        required: Vec<String>,
    },
    Array {
        #[serde(default, deserialize_with = "item_rule")]
        items: Option<Box<Rule>>,
        #[serde(rename = "minItems", default)]
        min: usize,
        #[serde(rename = "maxItems", default = "max_items")]
        max: usize,
    },
    Boolean {},
    Integer {},
    Number {},
    Null {},
    String {},
}

fn max_items() -> usize {
    super::MAX_VALUES
}

// A duplicate property declaration must not silently replace the first rule.
fn properties<'de, D: Deserializer<'de>>(d: D) -> Result<BTreeMap<String, Rule>, D::Error> {
    struct Properties;
    impl<'de> serde::de::Visitor<'de> for Properties {
        type Value = BTreeMap<String, Rule>;

        fn expecting(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
            f.write_str("unique property rules")
        }

        fn visit_map<A: serde::de::MapAccess<'de>>(
            self,
            mut entries: A,
        ) -> Result<Self::Value, A::Error> {
            let mut fields = BTreeMap::new();
            while let Some((name, rule)) = entries.next_entry()? {
                if fields.insert(name, rule).is_some() {
                    return Err(serde::de::Error::custom("duplicate property rule"));
                }
            }
            Ok(fields)
        }
    }
    d.deserialize_map(Properties)
}

// An absent keyword is optional. An explicit null is an invalid rule.
fn item_rule<'de, D: Deserializer<'de>>(d: D) -> Result<Option<Box<Rule>>, D::Error> {
    Box::<Rule>::deserialize(d).map(Some)
}

impl Rule {
    pub(super) fn parse(bytes: &[u8]) -> Option<Self> {
        if !bounded_depth(bytes) {
            return None;
        }
        let rule: Self = serde_json::from_slice(bytes).ok()?;
        let mut remaining = 64;
        (matches!(rule, Self::Object { .. }) && rule.valid(&mut remaining)).then_some(rule)
    }

    fn valid(&self, remaining: &mut usize) -> bool {
        let Some(n) = remaining.checked_sub(1) else {
            return false;
        };
        *remaining = n;
        let valid_key = |k: &String| !k.is_empty() && k.len() <= 128;
        match self {
            Self::Object {
                properties,
                required,
            } => {
                required.len() <= 64
                    && required.iter().all(valid_key)
                    && required.iter().collect::<BTreeSet<_>>().len() == required.len()
                    && properties.keys().all(valid_key)
                    && properties.values().all(|r| r.valid(remaining))
            }
            Self::Array { min, max, items } => {
                min <= max
                    && *max <= max_items()
                    && items.as_ref().is_none_or(|item| item.valid(remaining))
            }
            _ => true,
        }
    }

    pub(super) fn matches(&self, value: &Value) -> bool {
        match self {
            Self::Object {
                properties,
                required,
            } => value.as_object().is_some_and(|map| {
                required.iter().all(|key| map.contains_key(key))
                    && properties
                        .iter()
                        .all(|(key, rule)| map.get(key).is_none_or(|v| rule.matches(v)))
            }),
            Self::Array { min, max, items } => value.as_array().is_some_and(|array| {
                (*min..=*max).contains(&array.len())
                    && items
                        .as_ref()
                        .is_none_or(|rule| array.iter().all(|v| rule.matches(v)))
            }),
            Self::Boolean {} => value.is_boolean(),
            Self::Integer {} => {
                value.is_i64() || value.is_u64() || value.as_f64().is_some_and(|n| n.fract() == 0.0)
            }
            Self::Number {} => value.is_number(),
            Self::Null {} => value.is_null(),
            Self::String {} => value.is_string(),
        }
    }
}
