//! Live form ownership and selection, shared by scripts and agent discovery.
use super::{select, semantics::Budget, Dom, ElementRef, HashMap, Node};
use ego_tree::{iter::Edge, NodeRef};
use std::collections::HashSet;

// These controls use the content attribute for their submitted value.
// Checkedness and option selection already have independent live state.
pub(super) fn reflects_value(kind: &str) -> bool {
    matches!(
        kind.to_ascii_lowercase().as_str(),
        "hidden" | "submit" | "button" | "reset" | "image" | "radio" | "checkbox" | "file"
    )
}

/// Rebuilt lazily after mutation. Group IDs are the indices of the first
/// members. An unnamed radio is its own group, even inside a form.
#[derive(Default)]
pub(super) struct Forms {
    owners: HashMap<usize, usize>,
    fields: HashMap<usize, Vec<usize>>,
    groups: HashMap<usize, usize>,
    members: HashMap<usize, Vec<usize>>,
    selected: HashMap<usize, usize>,
    required: HashSet<usize>,
}

impl Forms {
    pub(super) fn owner(&self, index: usize) -> Option<usize> {
        self.owners.get(&index).copied()
    }

    pub(super) fn fields(&self, index: usize) -> Result<&[usize], String> {
        let fields = self.fields.get(&index).map_or(&[][..], Vec::as_slice);
        if fields.len() > 4096 {
            return Err("form field limit exceeded".into());
        }
        Ok(fields)
    }

    pub(super) fn group(&self, index: usize) -> Option<usize> {
        self.groups.get(&index).copied()
    }

    pub(super) fn selected(&self, index: usize) -> Option<usize> {
        self.selected.get(&self.group(index)?).copied()
    }

    fn build(dom: &Dom) -> Self {
        let mut forms = Self::default();
        forms.index_tree(dom, dom.html.tree.root());
        // Form IDs and radio groups never cross a document or shadow boundary.
        for root in dom.shadows.roots().chain(dom.auxiliary_roots()) {
            forms.index_tree(dom, dom.html.tree.get(root).unwrap());
        }
        forms
    }

    fn index_tree(&mut self, dom: &Dom, root: NodeRef<'_, Node>) {
        // An explicit form attribute uses the first element with that ID,
        // even when that element occurs after the control.
        let mut ids = HashMap::new();
        for el in root.descendants().filter_map(ElementRef::wrap) {
            if let Some(id) = el.attr("id").filter(|id| !id.is_empty()) {
                ids.entry(id).or_insert_with(|| {
                    (el.value().name() == "form").then(|| dom.indices[&el.id()])
                });
            }
        }
        let mut ancestors = Vec::new();
        let mut names = HashMap::new();
        for edge in root.traverse() {
            let (node, open) = match edge {
                Edge::Open(node) => (node, true),
                Edge::Close(node) => (node, false),
            };
            let Some(el) = ElementRef::wrap(node) else {
                continue;
            };
            let tag = el.value().name();
            if tag == "form" {
                if open {
                    ancestors.push(dom.indices[&el.id()]);
                } else {
                    ancestors.pop();
                }
                continue;
            }
            if !open || !matches!(tag, "input" | "select" | "textarea" | "button") {
                continue;
            }
            let index = dom.indices[&el.id()];
            let owner = match el.attr("form") {
                Some(id) => ids.get(id).copied().flatten(),
                None => ancestors.last().copied(),
            };
            if let Some(form) = owner {
                self.owners.insert(index, form);
                self.fields.entry(form).or_default().push(index);
            }
            if tag == "input"
                && el
                    .attr("type")
                    .is_some_and(|s| s.eq_ignore_ascii_case("radio"))
            {
                let group = match el.attr("name") {
                    None | Some("") => index,
                    Some(name) => *names.entry((owner, name)).or_insert(index),
                };
                self.groups.insert(index, group);
                self.members.entry(group).or_default().push(index);
                if el.attr("required").is_some() {
                    self.required.insert(group);
                }
                if dom.raw_checked(el) {
                    // For duplicate checked attributes the last one wins.
                    self.selected.insert(group, index);
                }
            }
        }
    }
}

impl Dom {
    pub(super) fn field_value<'a>(&'a self, el: ElementRef<'a>) -> Option<&'a str> {
        self.dirty_values
            .get(&el.id())
            .map(String::as_str)
            .or_else(|| {
                if el.value().name() == "textarea" {
                    // The caller supplies the textarea's child text as its default.
                    None
                } else {
                    el.attr("value")
                }
            })
    }

    pub(super) fn reset_form(&mut self, index: usize) -> Result<Vec<usize>, String> {
        if self.element(index)?.value().name() != "form" {
            return Err("expected a form".into());
        }
        // Resolve ownership after the reset event. Check all limits before
        // clearing any state, including options in externally owned selects.
        let fields = self.forms().fields(index)?.to_vec();
        let mut options = Vec::new();
        let mut budget = Budget::default();
        for &field in &fields {
            let el = self.element(field)?;
            if el.value().name() == "select" {
                options.extend(self.options(el, &mut budget)?.nodes);
            }
        }
        self.charge((fields.len() + options.len()) * 8)?;
        for &field in &fields {
            self.dirty_values.remove(&self.nodes[field]);
            self.checked.remove(&field);
        }
        for option in options {
            self.selected.remove(&option);
        }
        Ok(fields)
    }

    pub(super) fn forms(&self) -> &Forms {
        self.forms.get_or_init(|| Forms::build(self))
    }

    pub(super) fn radio_missing(&self, el: ElementRef<'_>) -> bool {
        let forms = self.forms();
        let index = self.indices[&el.id()];
        if let Some(group) = forms.group(index) {
            return forms.required.contains(&group) && !forms.selected.contains_key(&group);
        }
        el.attr("required").is_some() && !self.raw_checked(el)
    }

    pub(super) fn select_missing(&self, el: ElementRef<'_>) -> Result<bool, String> {
        let options = self.options(el, &mut Budget::default())?;
        let Some(&first) = options.selected.first() else {
            return Ok(true);
        };
        // An empty option is a placeholder only in a single-line select
        // and only when the first option is a direct child of the control.
        if first != 0 || select::listbox(el) {
            return Ok(false);
        }
        let option = self.element(options.nodes[first])?;
        Ok(option.parent().is_some_and(|n| n.id() == el.id()) && select::value(option).is_empty())
    }

    fn raw_checked(&self, el: ElementRef<'_>) -> bool {
        self.checked
            .get(&self.indices[&el.id()])
            .copied()
            .unwrap_or_else(|| el.attr("checked").is_some())
    }

    pub(super) fn is_checked(&self, el: ElementRef<'_>) -> bool {
        let index = self.indices[&el.id()];
        if !self.raw_checked(el) {
            return false;
        }
        if el
            .attr("type")
            .is_some_and(|s| s.eq_ignore_ascii_case("radio"))
            && self.forms().group(index).is_some()
        {
            return self.forms().selected(index) == Some(index);
        }
        true
    }

    // Live checkedness is separate from the HTML default. Programmatic
    // changes must not send click/input/change events or overwrite markup.
    pub(super) fn set_checked(&mut self, index: usize, value: bool) -> Result<(), String> {
        let forms = self.forms();
        let group = forms
            .group(index)
            .filter(|_| value || forms.selected(index) == Some(index));
        let members = group
            .map(|id| forms.members[&id].clone())
            .unwrap_or_default();
        self.charge(members.len() * 8)?;
        for peer in members {
            self.checked.insert(peer, false);
        }
        self.checked.insert(index, value);
        Ok(())
    }
}
