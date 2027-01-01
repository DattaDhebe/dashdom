//! Track changes in named slot assignment across a successful DOM edit.
//! Only inspect the physical shadow trees touched by that edit. Native
//! node IDs let us compare text and elements without wrapping the subtree.
use super::*;
use std::collections::HashSet;

#[derive(Default)]
struct Assignments {
    // Each assigned node appears once, in insertion/removal order.
    order: Vec<NodeId>,
    slot: HashMap<NodeId, NodeId>,
    fallback: Vec<(NodeId, Vec<NodeId>)>,
}

pub(crate) struct SlotEdit {
    roots: Vec<NodeId>,
    parents: HashSet<NodeId>,
    moving: HashSet<NodeId>,
    before: Assignments,
}

impl Dom {
    fn assignments(&self, roots: &[NodeId], parents: &HashSet<NodeId>) -> Assignments {
        let tree = &self.html.tree;
        let mut result = Assignments::default();
        for &root in roots {
            let mut first = HashMap::new();
            let mut slots = Vec::new();
            for el in tree
                .get(root)
                .unwrap()
                .descendants()
                .filter_map(ElementRef::wrap)
            {
                if el.value().name() == "slot" && el.value().name.ns == html5ever::ns!(html) {
                    first
                        .entry(el.value().attr("name").unwrap_or(""))
                        .or_insert(slots.len());
                    slots.push((el.id(), Vec::new()));
                }
            }
            if slots.is_empty() {
                continue;
            }
            let host = self.shadows.host(root).unwrap();
            // A batch of light children signals in child order. An edit
            // inside the shadow root instead reassigns slots in tree order.
            let light = parents.contains(&host);
            for child in tree.get(host).unwrap().children() {
                let name = match child.value() {
                    Node::Element(el) => el.attr("slot").unwrap_or(""),
                    Node::Text(_) => "",
                    _ => continue,
                };
                if let Some(&index) = first.get(name) {
                    let (slot, assigned) = &mut slots[index];
                    result.slot.insert(child.id(), *slot);
                    assigned.push(child.id());
                    if light {
                        result.order.push(child.id());
                    }
                }
            }
            for (slot, assigned) in slots {
                // Only edits to direct fallback children matter, and only
                // while no light child is assigned.
                if assigned.is_empty() && parents.contains(&slot) {
                    let children = tree
                        .get(slot)
                        .unwrap()
                        .children()
                        .filter(|n| matches!(n.value(), Node::Text(_) | Node::Element(_)))
                        .map(|n| n.id())
                        .collect();
                    result.fallback.push((slot, children));
                }
                if !light {
                    result.order.extend(assigned);
                }
            }
        }
        result
    }

    pub(crate) fn slot_edit(
        &self,
        op: &str,
        index: i32,
        key: &str,
        value: &str,
    ) -> Option<SlotEdit> {
        if self.shadows.is_empty()
            || !match op {
                "set" | "unset" => matches!(key, "name" | "slot"),
                "remove" | "adjacent" | "setText" | "setHtml" | "editChildren" | "append"
                | "prepend" | "before" | "replaceChild" => true,
                _ => false,
            }
        {
            return None;
        }
        let mut moving = HashSet::new();
        let mut parents = HashSet::new();
        let mut roots = Vec::new();
        let mut seen = HashSet::new();
        let mut visit = |id: NodeId| {
            if !parents.insert(id) {
                return;
            }
            if let Some(shadow) = self.shadows.root_for(id) {
                if seen.insert(shadow) {
                    roots.push(shadow);
                }
            }
            let node = self.html.tree.get(id).unwrap();
            let tree = node.ancestors().last().unwrap_or(node).id();
            if self.shadows.host(tree).is_some() && seen.insert(tree) {
                roots.push(tree);
            }
        };
        let id = *self.nodes.get(index as usize)?;
        let target = self.html.tree.get(id)?;
        match op {
            "set" | "unset" if key == "slot" => visit(target.parent()?.id()),
            "set" | "unset" if key == "name" && target.value().as_element()?.name() == "slot" => {
                visit(id)
            }
            "remove" => visit(target.parent()?.id()),
            "adjacent" if matches!(key, "beforebegin" | "afterend") => visit(target.parent()?.id()),
            "adjacent" | "setText" | "setHtml" => visit(id),
            "editChildren" | "append" | "prepend" | "before" | "replaceChild" => {
                let children = tree::child_indices(op, key, value).ok()?;
                // Moving a child signals the previous slot before the next one.
                for index in children {
                    let child = self.html.tree.get(*self.nodes.get(index)?)?;
                    if child.value().is_fragment() {
                        visit(child.id());
                    } else if let Some(parent) = child.parent() {
                        visit(parent.id());
                        moving.insert(child.id());
                    }
                }
                visit(id);
            }
            _ => return None,
        }
        if roots.is_empty() {
            return None;
        }
        let before = self.assignments(&roots, &parents);
        Some(SlotEdit {
            roots,
            parents,
            moving,
            before,
        })
    }
}

impl SlotEdit {
    pub(crate) fn signals(self, dom: &Dom) -> Vec<usize> {
        let after = dom.assignments(&self.roots, &self.parents);
        let mut changed = Vec::new();
        let mut seen = HashSet::new();
        let mut signal = |slot| {
            if seen.insert(slot) {
                changed.push(dom.indices[&slot]);
            }
        };
        // Removing and reinserting an occupied slot or its wrapper signals
        // the slot even when the final assignment is unchanged.
        let mut moved_slots = HashMap::new();
        for child in &self.before.order {
            let slot = self.before.slot[child];
            if after.slot.get(child) != Some(&slot)
                || self.moving.contains(child)
                || (!self.moving.is_empty()
                    && *moved_slots.entry(slot).or_insert_with(|| {
                        self.moving.contains(&slot)
                            || dom
                                .html
                                .tree
                                .get(slot)
                                .unwrap()
                                .ancestors()
                                .any(|n| self.moving.contains(&n.id()))
                    }))
            {
                signal(slot);
            }
        }
        for (id, old) in self.before.fallback {
            if let Some((_, new)) = after.fallback.iter().find(|(slot, _)| *slot == id) {
                if old != *new || old.iter().any(|n| self.moving.contains(n)) {
                    signal(id);
                }
            }
        }
        for child in &after.order {
            let slot = after.slot[child];
            if self.before.slot.get(child) != Some(&slot) {
                signal(slot);
            }
        }
        changed
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample() -> Dom {
        Dom::new(
            Url::parse("https://example.org/").unwrap(),
            200,
            r#"<x-panel><template shadowrootmode="closed"><slot name="a"></slot><slot name="b"></slot></template><i slot="b"></i><b slot="b"></b></x-panel><div></div>"#,
            1,
        ).unwrap()
    }

    fn find(dom: &mut Dom, selector: &str) -> i32 {
        dom.call("query", -1, selector, "")
            .unwrap()
            .as_i64()
            .unwrap() as i32
    }

    #[test]
    fn assignment_notifications_follow_changed_children_in_an_unwrapped_closed_tree() {
        let mut dom = sample();
        let child = find(&mut dom, "i");
        let edit = dom.slot_edit("set", child, "slot", "a").unwrap();
        dom.call("set", child, "slot", "a").unwrap();
        let signals = edit.signals(&dom);
        let host = find(&mut dom, "x-panel");
        let root = dom.call("tagInfo", host, "", "").unwrap()[1]
            .as_i64()
            .unwrap() as i32;
        let slots = dom.call("children", root, "", "").unwrap();
        assert_eq!(json!(signals), json!([slots[1], slots[0]]));
        let edit = dom.slot_edit("set", child, "slot", "a").unwrap();
        dom.call("set", child, "slot", "a").unwrap();
        assert!(edit.signals(&dom).is_empty());
    }

    #[test]
    fn unrelated_edits_and_reads_do_not_collect_assignments() {
        let mut dom = sample();
        let host = find(&mut dom, "x-panel");
        let other = find(&mut dom, "div");
        assert!(dom.slot_edit("children", host, "", "").is_none());
        assert!(dom.slot_edit("set", host, "class", "active").is_none());
        assert!(dom
            .slot_edit("setHtml", other, "<slot></slot>", "")
            .is_none());
        assert!(dom
            .slot_edit("editChildren", host, "append", "bad")
            .is_none());
    }
}
