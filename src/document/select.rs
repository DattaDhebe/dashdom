//! Live option state is separate from the selected attributes in the markup.
use super::{semantics::Budget, truncate, Dom, ElementRef};
use serde_json::{json, Value};
use std::{borrow::Cow, collections::HashSet};

pub(super) fn listbox(el: ElementRef<'_>) -> bool {
    el.attr("multiple").is_some()
        || el
            .attr("size")
            .and_then(|s| s.trim().parse::<usize>().ok())
            .is_some_and(|n| n > 1)
}

fn owner(option: ElementRef<'_>) -> Option<ElementRef<'_>> {
    let parent = ElementRef::wrap(option.parent()?)?;
    let select = if parent.value().name() == "optgroup" {
        ElementRef::wrap(parent.parent()?)?
    } else {
        parent
    };
    (select.value().name() == "select").then_some(select)
}

pub(super) fn disabled(option: ElementRef<'_>) -> bool {
    option.attr("disabled").is_some()
        || option
            .parent()
            .and_then(ElementRef::wrap)
            .is_some_and(|p| p.value().name() == "optgroup" && p.attr("disabled").is_some())
}

pub(super) fn value(option: ElementRef<'_>) -> Cow<'_, str> {
    if let Some(value) = option.attr("value") {
        return Cow::Borrowed(value);
    }
    let text: String = option.text().collect();
    let mut result = String::new();
    for part in text.split_ascii_whitespace() {
        if !result.is_empty() {
            result.push(' ');
        }
        result.push_str(part);
    }
    Cow::Owned(result)
}

pub(super) struct Options {
    // Node identities survive reordering. Public positions use the current DOM order.
    pub nodes: Vec<usize>,
    pub selected: Vec<usize>,
}

impl Dom {
    pub(super) fn options(
        &self,
        el: ElementRef<'_>,
        budget: &mut Budget,
    ) -> Result<Options, String> {
        if el.value().name() != "select" {
            return Err("expected a select control".into());
        }
        let multiple = el.attr("multiple").is_some();
        let mut nodes = Vec::new();
        let mut selected = Vec::new();
        let mut first_enabled = None;
        let mut edited = false;
        for node in el.descendants() {
            budget.charge(0)?;
            let Some(opt) = ElementRef::wrap(node).filter(|o| o.value().name() == "option") else {
                continue;
            };
            if owner(opt).is_none_or(|s| s.id() != el.id()) {
                continue;
            }
            let index = self.indices[&opt.id()];
            let pos = nodes.len();
            nodes.push(index);
            if first_enabled.is_none() && !disabled(opt) {
                first_enabled = Some(pos);
            }
            let chosen = if let Some(&live) = self.selected.get(&index) {
                edited = true;
                live
            } else if let Some(v) = el.attr("value").filter(|_| !multiple) {
                let actual = value(opt);
                budget.charge(actual.len())?;
                v == actual
            } else {
                opt.attr("selected").is_some()
            };
            if chosen {
                if !multiple {
                    selected.clear();
                }
                selected.push(pos);
            }
        }
        if !edited && selected.is_empty() && !listbox(el) && el.attr("value").is_none() {
            selected.extend(first_enabled);
        }
        Ok(Options { nodes, selected })
    }

    // Validate the entire replacement before changing focus or selectedness. Repeat
    // at commit because focus handlers can remove options or change their values.
    fn selection(&self, index: usize, values: &[String]) -> Result<(Options, Vec<usize>), String> {
        let el = self.element(index)?;
        let options = self.options(el, &mut Budget::default())?;
        let multiple = el.attr("multiple").is_some();
        if !multiple && values.len() > 1 {
            return Err("multiple values require a multiple select".into());
        }
        if values.is_empty() {
            return Ok((options, Vec::new()));
        }
        let wanted: HashSet<_> = values.iter().map(String::as_str).collect();
        let mut found = HashSet::new();
        let mut positions = Vec::new();
        for (pos, &node) in options.nodes.iter().enumerate() {
            let option = self.element(node)?;
            if disabled(option) {
                continue;
            }
            if let Some(&v) = wanted.get(value(option).as_ref()) {
                found.insert(v);
                positions.push(pos);
                if !multiple {
                    break;
                }
            }
        }
        if found != wanted {
            return Err("select option unavailable or disabled".into());
        }
        Ok((options, positions))
    }

    pub(crate) fn validate_selection(&self, index: usize, values: &[String]) -> Result<(), String> {
        self.selection(index, values).map(|_| ())
    }

    pub(super) fn option_list(&self, el: ElementRef<'_>, key: &str) -> Result<Value, String> {
        let options = self.options(el, &mut Budget::default())?;
        if key == "index" {
            return Ok(json!(options.selected.first()));
        }
        if key == "value" {
            return Ok(match options.selected.first() {
                Some(&pos) => json!(value(self.element(options.nodes[pos])?)),
                None => json!(""),
            });
        }
        let nodes = if key == "all" {
            options.nodes
        } else {
            options
                .selected
                .into_iter()
                .map(|pos| options.nodes[pos])
                .filter(|&i| key != "enabled" || self.element(i).is_ok_and(|o| !disabled(o)))
                .collect()
        };
        if nodes.len() > 4096 {
            return Err("select option limit exceeded".into());
        }
        Ok(json!(nodes))
    }

    pub(super) fn select_snapshot_value(&self, el: ElementRef<'_>) -> Option<String> {
        if !self.selected.is_empty() {
            let options = self.options(el, &mut Budget::default()).ok()?;
            if options.nodes.iter().any(|i| self.selected.contains_key(i)) {
                let option = self
                    .element(options.nodes[*options.selected.first()?])
                    .ok()?;
                return Some(truncate(&value(option), 256));
            }
        }
        el.attr("value").map(|v| truncate(v, 256))
    }

    pub(super) fn select_values(
        &mut self,
        index: usize,
        values: &[String],
    ) -> Result<bool, String> {
        self.check_control_state(index, true)?;
        let (options, positions) = self.selection(index, values)?;
        self.replace_selection(options, positions)
    }

    fn replace_selection(
        &mut self,
        options: Options,
        positions: Vec<usize>,
    ) -> Result<bool, String> {
        if options.selected == positions {
            return Ok(false);
        }
        self.charge(options.nodes.len() * 8)?;
        let mut chosen = positions.into_iter().peekable();
        for (pos, node) in options.nodes.into_iter().enumerate() {
            self.selected
                .insert(node, chosen.next_if_eq(&pos).is_some());
        }
        Ok(true)
    }

    pub(super) fn option_selected(&self, option: ElementRef<'_>) -> Result<bool, String> {
        let index = self.indices[&option.id()];
        if let Some(el) = owner(option).filter(|s| s.attr("multiple").is_none()) {
            let options = self.options(el, &mut Budget::default())?;
            return Ok(options.selected.iter().any(|&i| options.nodes[i] == index));
        }
        Ok(self
            .selected
            .get(&index)
            .copied()
            .unwrap_or_else(|| option.attr("selected").is_some()))
    }

    pub(super) fn set_option_selected(
        &mut self,
        index: usize,
        selected: bool,
    ) -> Result<(), String> {
        let opt = self.element(index)?;
        if opt.value().name() != "option" {
            return Err("expected an option".into());
        }
        if let Some(el) = owner(opt).filter(|s| s.attr("multiple").is_none()) {
            let options = self.options(el, &mut Budget::default())?;
            let pos = options
                .nodes
                .iter()
                .position(|&i| i == index)
                .ok_or("invalid option")?;
            if selected || options.selected.first() == Some(&pos) {
                self.replace_selection(options, selected.then_some(pos).into_iter().collect())?;
            }
        } else {
            self.charge(8)?;
            self.selected.insert(index, selected);
        }
        Ok(())
    }

    // DOM setters may select a disabled option. They never dispatch input or change.
    pub(super) fn set_select(&mut self, index: usize, op: &str, key: &str) -> Result<(), String> {
        let options = self.options(self.element(index)?, &mut Budget::default())?;
        let pos = if op == "selectIndex" {
            key.parse::<usize>()
                .ok()
                .filter(|&i| i < options.nodes.len())
        } else {
            options
                .nodes
                .iter()
                .position(|&i| self.element(i).is_ok_and(|opt| value(opt) == key))
        };
        self.replace_selection(options, pos.into_iter().collect())?;
        Ok(())
    }
}
