//! Live form ownership and selection, shared by scripts and agent discovery.
use super::{Dom, ElementRef, HashMap};
use ego_tree::iter::Edge;

/// Rebuilt lazily after mutation. Group IDs are the indices of the first
/// members. An unnamed radio is its own group, even inside a form.
#[derive(Default)]
pub(super) struct Forms {
    owners: HashMap<usize, usize>,
    fields: HashMap<usize, Vec<usize>>,
    groups: HashMap<usize, usize>,
    members: HashMap<usize, Vec<usize>>,
    selected: HashMap<usize, usize>,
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
        let root = dom.html.root_element();
        // An explicit form attribute uses the first element with that ID,
        // even when that element occurs after the control.
        let mut ids = HashMap::new();
        for el in root.descendent_elements() {
            if let Some(id) = el.attr("id").filter(|id| !id.is_empty()) {
                ids.entry(id).or_insert_with(|| {
                    (el.value().name() == "form").then(|| dom.indices[&el.id()])
                });
            }
        }
        let mut forms = Self::default();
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
                forms.owners.insert(index, form);
                forms.fields.entry(form).or_default().push(index);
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
                forms.groups.insert(index, group);
                forms.members.entry(group).or_default().push(index);
                if dom.raw_checked(el) {
                    // For duplicate checked attributes the last one wins.
                    forms.selected.insert(group, index);
                }
            }
        }
        forms
    }
}

impl Dom {
    pub(super) fn forms(&self) -> &Forms {
        self.forms.get_or_init(|| Forms::build(self))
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
