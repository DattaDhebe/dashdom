//! Detached document fragments share the document's node arena and write
//! budget. Only their children enter the live tree during insertion.
use super::*;
use std::collections::HashSet;

#[derive(Clone, Copy, Serialize)]
#[serde(rename_all = "lowercase")]
pub(super) enum ShadowMode {
    Open,
    Closed,
}

#[derive(Clone, Copy)]
enum FragmentKind {
    Template,
    Declarative(ShadowMode),
    Attached(ShadowMode),
}

struct Host {
    id: NodeId,
    kind: FragmentKind,
}

#[derive(Default)]
pub(super) struct HostFragments {
    contents: HashMap<NodeId, NodeId>,
    hosts: HashMap<NodeId, Host>,
}

impl HostFragments {
    fn associate(&mut self, host: NodeId, fragment: NodeId, kind: FragmentKind) {
        self.contents.insert(host, fragment);
        self.hosts.insert(fragment, Host { id: host, kind });
    }

    pub(super) fn host(&self, fragment: NodeId) -> Option<NodeId> {
        self.hosts.get(&fragment).map(|host| host.id)
    }

    pub(super) fn parsed_shadow(&self, host: NodeId) -> Option<(NodeId, ShadowMode)> {
        let root = *self.contents.get(&host)?;
        match self.hosts.get(&root)?.kind {
            FragmentKind::Declarative(mode) => Some((root, mode)),
            _ => None,
        }
    }

    pub(super) fn root_for(&self, host: NodeId) -> Option<NodeId> {
        self.contents.get(&host).copied()
    }

    pub(super) fn is_empty(&self) -> bool {
        self.contents.is_empty()
    }

    pub(super) fn roots(&self) -> impl Iterator<Item = NodeId> + '_ {
        self.hosts.keys().copied()
    }
}

// Use the same set of HTML hosts for parser insertion and attachShadow.
// Custom names follow the page registry's bounded ASCII subset in web.js.
fn shadow_host(el: ElementRef<'_>) -> bool {
    let tag = el.value().name();
    el.value().name.ns == html5ever::ns!(html)
        && (matches!(
            tag,
            "article"
                | "aside"
                | "blockquote"
                | "body"
                | "div"
                | "footer"
                | "header"
                | "h1"
                | "h2"
                | "h3"
                | "h4"
                | "h5"
                | "h6"
                | "main"
                | "nav"
                | "p"
                | "section"
                | "span"
        ) || (tag.len() <= 128
            && tag.starts_with(|c: char| c.is_ascii_lowercase())
            && tag.contains('-')
            && tag.bytes().all(|c| {
                c.is_ascii_lowercase() || c.is_ascii_digit() || matches!(c, b'_' | b'.' | b'-')
            })
            && !matches!(
                tag,
                "annotation-xml"
                    | "color-profile"
                    | "font-face"
                    | "font-face-src"
                    | "font-face-uri"
                    | "font-face-format"
                    | "font-face-name"
                    | "missing-glyph"
            )))
}

pub(super) fn child_indices(op: &str, key: &str, value: &str) -> Result<Vec<usize>, String> {
    if op != "editChildren" {
        return Ok(vec![key.parse().map_err(|_| "invalid child")?]);
    }
    if value.len() > 65536 || !matches!(key, "append" | "prepend" | "replace") {
        return Err("invalid child list".into());
    }
    let indices: Vec<usize> = serde_json::from_str(value).map_err(|_| "invalid child list")?;
    if indices.len() > 4096 {
        return Err("too many children".into());
    }
    Ok(indices)
}

impl Dom {
    // Shadow-including tree order for a named element or all custom elements. Template
    // contents are detached and participate only when explicitly selected.
    // A light-tree replacement leaves the host's own shadow root intact.
    pub(super) fn element_candidates(
        &self,
        index: i32,
        children_only: bool,
        name: &str,
    ) -> Result<Value, String> {
        let root = if index == -1 {
            self.html.tree.root().id()
        } else {
            *self.nodes.get(index as usize).ok_or("unknown node")?
        };
        let mut pending = vec![root];
        let mut handles = Vec::new();
        while let Some(id) = pending.pop() {
            let current = self.html.tree.get(id).unwrap();
            pending.extend(current.children().rev().map(|n| n.id()));
            if id == root && children_only {
                continue;
            }
            if let Some(shadow) = self.shadows.contents.get(&id) {
                pending.push(*shadow);
            }
            let Some(el) = ElementRef::wrap(current) else {
                continue;
            };
            let tag = el.value().name();
            let matches = match name {
                "" => tag.contains('-'),
                "iframe" => Self::is_inline_frame(el),
                _ => tag == name,
            };
            if el.value().name.ns == html5ever::ns!(html) && matches {
                if handles.len() >= 4096 {
                    return Err("element candidate limit exceeded".into());
                }
                handles.push(*self.indices.get(&id).ok_or("unindexed element")?);
            }
        }
        Ok(json!(handles))
    }

    // Resolve one boundary at a time. A host keeps its own root across
    // moves, so callers must start at the live document and walk inward.
    pub(crate) fn open_shadow_root(&self, host: NodeId) -> Option<NodeId> {
        let root = self.shadows.root_for(host)?;
        match self.shadows.hosts.get(&root)?.kind {
            FragmentKind::Declarative(ShadowMode::Open)
            | FragmentKind::Attached(ShadowMode::Open) => Some(root),
            _ => None,
        }
    }

    // Detached roots keep ordinary ancestry, selectors and serialization
    // scoped to each tree. Existing internal callers omit the mode.
    pub(super) fn attach_shadow(
        &mut self,
        host: NodeId,
        mode: &str,
    ) -> Result<Option<NodeId>, String> {
        let mode = match mode {
            "open" => ShadowMode::Open,
            "closed" | "" => ShadowMode::Closed,
            _ => return Err("invalid shadow mode".into()),
        };
        if !self
            .html
            .tree
            .get(host)
            .and_then(ElementRef::wrap)
            .is_some_and(shadow_host)
            || self.shadows.contents.contains_key(&host)
        {
            return Ok(None);
        }
        self.charge(0)?;
        let root = self.html.tree.orphan(Node::Fragment).id();
        self.shadows
            .associate(host, root, FragmentKind::Attached(mode));
        Ok(Some(root))
    }

    pub(crate) fn is_connected(&self, id: NodeId) -> bool {
        self.connected_to_document(id, false)
    }

    pub(super) fn connected_to_document(&self, mut id: NodeId, include_inert: bool) -> bool {
        loop {
            let node = self.html.tree.get(id).unwrap();
            let root = node.ancestors().last().unwrap_or(node);
            let Some(host) = self.shadows.host(root.id()) else {
                return root.id() == self.html.tree.root().id()
                    || (include_inert && self.is_auxiliary(root.id()));
            };
            id = host;
        }
    }

    /// html5ever places the template's content fragment under its host.
    /// Detach it once, so document queries, event paths and controls cannot
    /// see inert descendants. Index every element before doing this.
    pub(super) fn detach_template_contents(&mut self, root: NodeId) {
        self.detach_templates(root, false);
    }

    pub(super) fn detach_initial_templates(&mut self) {
        self.detach_templates(self.html.tree.root().id(), true);
    }

    fn declaration(&self, id: NodeId) -> Option<(NodeId, ShadowMode)> {
        let template = ElementRef::wrap(self.html.tree.get(id)?)?;
        if template.value().name.ns != html5ever::ns!(html) || template.value().name() != "template"
        {
            return None;
        }
        let mode = template.attr("shadowrootmode")?;
        let mode = if mode.eq_ignore_ascii_case("open") {
            ShadowMode::Open
        } else if mode.eq_ignore_ascii_case("closed") {
            ShadowMode::Closed
        } else {
            return None;
        };
        let host = ElementRef::wrap(template.parent()?)?;
        (shadow_host(host) && !self.shadows.contents.contains_key(&host.id()))
            .then_some((host.id(), mode))
    }

    fn detach_templates(&mut self, root: NodeId, initial: bool) {
        // Collect in document order before any detach. A nested declaration
        // still has its host even when an enclosing tree is already detached.
        let fragments: Vec<_> = self
            .html
            .tree
            .get(root)
            .unwrap()
            .descendants()
            .skip(1)
            .filter(|n| n.value().is_fragment())
            .map(|n| (n.parent().unwrap().id(), n.id()))
            .collect();
        for (template, fragment) in fragments {
            self.html.tree.get_mut(fragment).unwrap().detach();
            if initial {
                if let Some((host, mode)) = self.declaration(template) {
                    // Reuse the parsed fragment and its children in place.
                    // Shadow contents never enter the document query scope.
                    self.html.tree.get_mut(template).unwrap().detach();
                    self.shadows
                        .associate(host, fragment, FragmentKind::Declarative(mode));
                    self.node_handle(fragment);
                    continue;
                }
            }
            self.templates
                .associate(template, fragment, FragmentKind::Template);
        }
    }

    pub(super) fn template_content(&mut self, id: NodeId) -> Result<NodeId, String> {
        if let Some(fragment) = self.templates.contents.get(&id) {
            return Ok(*fragment);
        }
        let el = self
            .html
            .tree
            .get(id)
            .and_then(ElementRef::wrap)
            .ok_or("expected template")?;
        if el.value().name() != "template" || el.value().name.ns != html5ever::ns!(html) {
            return Err("expected template".into());
        }
        // Newly created and shallow-cloned templates start with an empty
        // content fragment. Its allocation is part of the host's charge.
        let fragment = self.html.tree.orphan(Node::Fragment).id();
        self.templates
            .associate(id, fragment, FragmentKind::Template);
        Ok(fragment)
    }

    // Compare physical trees, without following shadow or template host links.
    // Walk parent links in the arena so sorting need not create JS wrappers for
    // every intermediate node, and always sees the current order after moves.
    pub(super) fn document_position(&self, index: i32, other: i32) -> Result<u8, String> {
        const DISCONNECTED: u8 = 1;
        const PRECEDING: u8 = 2;
        const FOLLOWING: u8 = 4;
        const CONTAINS: u8 = 8;
        const CONTAINED_BY: u8 = 16;
        const IMPLEMENTATION_SPECIFIC: u8 = 32;

        let resolve = |handle: i32| {
            if handle == -1 {
                return Ok(self.html.tree.root());
            }
            self.nodes
                .get(handle as usize)
                .and_then(|id| self.html.tree.get(*id))
                .ok_or("unknown node")
        };
        let mut left = resolve(index)?;
        let mut right = resolve(other)?;
        if left == right {
            return Ok(0);
        }
        let left_depth = left.ancestors().count();
        let right_depth = right.ancestors().count();
        for _ in right_depth..left_depth {
            left = left.parent().unwrap();
        }
        for _ in left_depth..right_depth {
            right = right.parent().unwrap();
        }
        if left == right {
            return Ok(if left_depth < right_depth {
                FOLLOWING | CONTAINED_BY
            } else {
                PRECEDING | CONTAINS
            });
        }
        while let (Some(p), Some(q)) = (left.parent(), right.parent()) {
            if p == q {
                // Scan in both directions so comparing adjacent rows costs
                // one step even when sorting in reverse document order.
                let mut before = left.prev_siblings();
                for after in left.next_siblings() {
                    if after == right {
                        return Ok(FOLLOWING);
                    }
                    if before.next() == Some(right) {
                        break;
                    }
                }
                return Ok(PRECEDING);
            }
            left = p;
            right = q;
        }
        // Different roots need a consistent, reciprocal ordering.
        let direction = if left.id() < right.id() {
            FOLLOWING
        } else {
            PRECEDING
        };
        Ok(DISCONNECTED | IMPLEMENTATION_SPECIFIC | direction)
    }

    // Window named access covers only unambiguous HTML IDs in the main
    // document. Detached fragments, template contents and shadow trees
    // are outside this traversal. Never publish a partial list that could
    // turn a duplicate near the end of a large document into a unique ID.
    pub(crate) fn window_ids(&self) -> Vec<(&str, usize)> {
        let mut seen = HashSet::new();
        let mut duplicates = HashSet::new();
        let mut ids = Vec::new();
        let mut bytes = 0;
        for node in self.html.tree.root().descendants() {
            let Some(el) = node.value().as_element() else {
                continue;
            };
            let Some(id) = el.attr("id").filter(|s| !s.is_empty()) else {
                continue;
            };
            if el.name.ns != html5ever::ns!(html) {
                continue;
            }
            if !seen.insert(id) {
                duplicates.insert(id);
                continue;
            }
            bytes += id.len();
            if ids.len() == 4096 || bytes > 256 * 1024 {
                return Vec::new();
            }
            ids.push((id, self.indices[&node.id()]));
        }
        ids.retain(|(id, _)| !duplicates.contains(id));
        ids
    }

    // Inspect only potentially moved or removed branches before an edit.
    // Ordinary text, style and class updates do not rebuild the window.
    pub(crate) fn edits_window_ids(&self, op: &str, index: i32, key: &str, value: &str) -> bool {
        let contains = |index: usize, skip: usize| {
            self.nodes
                .get(index)
                .and_then(|id| self.html.tree.get(*id))
                .is_some_and(|root| {
                    root.descendants().skip(skip).any(|node| {
                        node.value()
                            .as_element()
                            .is_some_and(|el| el.attr("id").is_some())
                    })
                })
        };
        match op {
            "set" | "unset" => key.eq_ignore_ascii_case("id"),
            "setText" => contains(index as usize, 1),
            "remove" => contains(index as usize, 0),
            "setHtml" | "adjacent" => true,
            "editChildren" | "append" | "prepend" | "before" | "replaceChild" => {
                (op == "editChildren" && key == "replace" && contains(index as usize, 1))
                    || (op == "replaceChild" && value.parse().is_ok_and(|id| contains(id, 0)))
                    || child_indices(op, key, value)
                        .is_ok_and(|ids| ids.into_iter().any(|id| contains(id, 0)))
            }
            _ => false,
        }
    }

    pub(super) fn query_nodes(&self, index: i32, op: &str, key: &str) -> Result<Value, String> {
        let root = if index < 0 {
            self.html.tree.root()
        } else {
            self.html
                .tree
                .get(*self.nodes.get(index as usize).ok_or("unknown node")?)
                .unwrap()
        };
        let css = matches!(op, "query" | "all")
            .then(|| selector(key))
            .transpose()?;
        let classes: Vec<_> = if op == "byClass" {
            key.split_ascii_whitespace().collect()
        } else {
            Vec::new()
        };
        let mut matches = root
            .descendants()
            .skip(1)
            .filter_map(ElementRef::wrap)
            .filter(|el| match op {
                "byId" => !key.is_empty() && el.attr("id") == Some(key),
                "byTag" => key == "*" || el.value().name().eq_ignore_ascii_case(key),
                "byClass" => {
                    !classes.is_empty()
                        && el.attr("class").is_some_and(|attr| {
                            classes
                                .iter()
                                .all(|c| attr.split_ascii_whitespace().any(|s| s == *c))
                        })
                }
                _ => css
                    .as_ref()
                    .is_some_and(|css| css.matches_with_scope(el, ElementRef::wrap(root))),
            })
            .map(|el| self.indices[&el.id()]);
        Ok(if matches!(op, "query" | "byId") {
            json!(matches.next())
        } else {
            json!(matches.take(4096).collect::<Vec<_>>())
        })
    }

    pub(super) fn set_contents(&mut self, id: NodeId, op: &str, text: &str) -> Result<(), String> {
        let node = self.html.tree.get(id).unwrap();
        let dest = if op == "setHtml"
            && ElementRef::wrap(node).is_some_and(|el| {
                el.value().name() == "template" && el.value().name.ns == html5ever::ns!(html)
            }) {
            self.template_content(id)?
        } else if node.value().is_element()
            || (node.value().is_fragment() && (op == "setText" || self.shadows.host(id).is_some()))
        {
            id
        } else {
            return Err("invalid content target".into());
        };
        let fragment = if op == "setHtml" && !text.is_empty() {
            let context = self.shadows.host(id).unwrap_or(id);
            Some(self.prepare_fragment(Some(context), text, true)?)
        } else {
            self.charge(text.len())?;
            None
        };
        self.clear_removed_state(|_| false, Some(dest));
        let removed_base = self.contains_base(dest);
        self.remember_children(dest);
        let mut parent = self.html.tree.get_mut(dest).unwrap();
        while let Some(mut child) = parent.first_child() {
            child.detach();
        }
        if removed_base {
            self.refresh_base(None);
        }
        if let Some(fragment) = fragment {
            self.insert_fragment(dest, "beforeend", fragment);
        } else if !text.is_empty() {
            self.html
                .tree
                .get_mut(dest)
                .unwrap()
                .append(Node::Text(Text { text: text.into() }));
        }
        Ok(())
    }

    // Build a temporary tree for detached contents. Serialization must
    // neither connect those nodes nor change revisions.
    pub(super) fn serialize_element(&self, el: ElementRef<'_>, outer: bool) -> String {
        if self.templates.contents.is_empty()
            || !el
                .descendants()
                .any(|n| self.templates.contents.contains_key(&n.id()))
        {
            return if outer { el.html() } else { el.inner_html() };
        }
        self.serialize_contents(el.id(), el, outer)
    }

    pub(super) fn serialize_shadow(&self, root: NodeId) -> Result<String, String> {
        let host = self.shadows.host(root).ok_or("invalid shadow root")?;
        let el = ElementRef::wrap(self.html.tree.get(host).unwrap()).unwrap();
        Ok(self.serialize_contents(root, el, false))
    }

    fn serialize_contents(&self, source: NodeId, el: ElementRef<'_>, outer: bool) -> String {
        let mut tree = ego_tree::Tree::new(Node::Element(el.value().clone()));
        let mut pending = vec![(source, tree.root().id())];
        while let Some((source, target)) = pending.pop() {
            let children = self
                .templates
                .contents
                .get(&source)
                .copied()
                .unwrap_or(source);
            for child in self.html.tree.get(children).unwrap().children() {
                let copy = tree
                    .get_mut(target)
                    .unwrap()
                    .append(child.value().clone())
                    .id();
                if child.value().is_element() {
                    pending.push((child.id(), copy));
                }
            }
        }
        let copy = ElementRef::wrap(tree.root()).unwrap();
        if outer {
            copy.html()
        } else {
            copy.inner_html()
        }
    }

    pub(super) fn clone_node(&mut self, source: NodeId, deep: bool) -> Result<NodeId, String> {
        if self.shadows.host(source).is_some() {
            return Err("cannot clone a shadow root".into());
        }
        // Plan iteratively, reserving the full cost before allocating nodes.
        // Parent indices refer to earlier entries, including template hosts.
        let mut plan = vec![(source, None)];
        let mut cost = 0;
        let mut next = 0;
        while next < plan.len() {
            let node = self.html.tree.get(plan[next].0).unwrap();
            cost += 128
                + self.dirty_values.get(&node.id()).map_or(0, String::len)
                + match node.value() {
                    Node::Element(el) => {
                        el.name().len() + el.attrs().map(|(k, v)| k.len() + v.len()).sum::<usize>()
                    }
                    Node::Text(t) => t.text.len(),
                    Node::Comment(c) => c.comment.len(),
                    Node::Fragment => 0,
                    _ => return Err("unsupported node type".into()),
                };
            if cost > self.budget {
                return Err("document mutation limit exceeded".into());
            }
            if deep {
                plan.extend(node.children().map(|n| (n.id(), Some(next))));
                if let Some(&fragment) = self.templates.contents.get(&node.id()) {
                    plan.push((fragment, Some(next)));
                }
            }
            next += 1;
        }
        let empty_template = !deep && self.templates.contents.contains_key(&source);
        self.charge(if empty_template { cost } else { cost - 128 })?;
        let mut copies = Vec::with_capacity(plan.len());
        for (old, parent) in plan {
            let value = self.html.tree.get(old).unwrap().value().clone();
            let fragment = value.is_fragment();
            let element = value.is_element();
            let copy = self.html.tree.orphan(value).id();
            if let Some(parent) = parent {
                if fragment {
                    self.templates
                        .associate(copies[parent], copy, FragmentKind::Template);
                } else {
                    self.html
                        .tree
                        .get_mut(copies[parent])
                        .unwrap()
                        .append_id(copy);
                }
            }
            if element {
                let from = self.indices[&old];
                let to = self.node_handle(copy).0;
                if let Some(value) = self.dirty_values.get(&old).cloned() {
                    self.dirty_values.insert(copy, value);
                }
                for states in [&mut self.selected, &mut self.checked] {
                    if let Some(&state) = states.get(&from) {
                        states.insert(to, state);
                    }
                }
            }
            copies.push(copy);
        }
        if empty_template {
            self.template_content(copies[0])?;
        }
        Ok(copies[0])
    }

    // Validate and reserve the entire edit before moving a single node.
    pub(super) fn edit_children(
        &mut self,
        id: NodeId,
        op: &str,
        key: &str,
        value: &str,
    ) -> Result<(), String> {
        let target = self.html.tree.get(id).unwrap();
        if !target.value().is_element() && !target.value().is_fragment() {
            return Err("invalid hierarchy".into());
        }
        let action = if op == "editChildren" { key } else { op };
        let indices = child_indices(op, key, value)?;
        let sibling = if matches!(action, "before" | "replaceChild") {
            let index = value.parse::<usize>().map_err(|_| "invalid sibling")?;
            let sibling = *self.nodes.get(index).ok_or("invalid sibling")?;
            if self
                .html
                .tree
                .get(sibling)
                .unwrap()
                .parent()
                .is_none_or(|p| p.id() != id)
            {
                return Err("not a child".into());
            }
            Some(sibling)
        } else {
            None
        };
        let mut forbidden = HashSet::from([self.html.root_element().id()]);
        let mut ancestor = Some(id);
        while let Some(node) = ancestor {
            forbidden.insert(node);
            ancestor = self
                .html
                .tree
                .get(node)
                .unwrap()
                .parent()
                .map(|n| n.id())
                .or_else(|| self.templates.host(node))
                .or_else(|| self.shadows.host(node));
        }
        let mut expanded = Vec::new();
        let mut seen = HashSet::new();
        for index in indices {
            let child = *self.nodes.get(index).ok_or("invalid child")?;
            if forbidden.contains(&child)
                || self.is_auxiliary(child)
                || self.html.tree.get(child).unwrap().value().is_doctype()
            {
                return Err("invalid hierarchy".into());
            }
            let node = self.html.tree.get(child).unwrap();
            if node.value().is_fragment() {
                // A fragment is drained by its first occurrence. An explicitly
                // moved child no longer belongs to the fragment at that point.
                if seen.insert(child) {
                    expanded.extend(
                        node.children()
                            .map(|c| c.id())
                            .filter(|c| !seen.contains(c)),
                    );
                }
            } else {
                seen.insert(child);
                expanded.push(child);
            }
            if expanded.len() > 4096 {
                return Err("too many children".into());
            }
        }
        if expanded.is_empty() && !matches!(action, "replace" | "replaceChild") {
            return Ok(());
        }
        // Re-inserting the anchor itself still removes and inserts it in DOM
        // terms. Clear transient state and charge the edit, but do not link
        // a node to itself. The JS side updates ranges and queues both records.
        if let (Some(anchor), [child]) = (sibling, expanded.as_slice()) {
            if *child == anchor {
                self.charge(0)?;
                self.clear_removed_state(|node| node == anchor, None);
                return Ok(());
            }
        }
        let mut moved = HashSet::new();
        expanded.reverse();
        expanded.retain(|child| moved.insert(*child));
        self.charge(expanded.len().saturating_sub(1) * 128)?;
        self.clear_removed_state(
            |node| moved.contains(&node) || (action == "replaceChild" && sibling == Some(node)),
            (action == "replace").then_some(id),
        );
        if action == "replace" {
            self.remember_children(id);
        } else if let Some(old) = sibling.filter(|_| action == "replaceChild") {
            let owner = self.auxiliary_owner(id);
            self.remember_owner(old, owner);
        }
        // Insertion adopts the moved subtrees. Do not retain their old
        // orphan ownership when a later edit detaches them again.
        for &child in &expanded {
            self.remember_owner(child, None);
        }
        if let Some(sibling) = sibling {
            let mut anchor = self.html.tree.get_mut(sibling).unwrap();
            for child in expanded.into_iter().rev() {
                anchor.insert_id_before(child);
            }
            if action == "replaceChild" {
                anchor.detach();
            }
        } else {
            let mut parent = self.html.tree.get_mut(id).unwrap();
            if action == "replace" {
                while let Some(mut child) = parent.first_child() {
                    child.detach();
                }
            }
            if action == "prepend" {
                for child in expanded {
                    parent.prepend_id(child);
                }
            } else {
                for child in expanded.into_iter().rev() {
                    parent.append_id(child);
                }
            }
        }
        if self.has_base_elements {
            self.refresh_base(None);
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn page(html: &str) -> Dom {
        Dom::new(Url::parse("https://example.org/").unwrap(), 200, html, 1).unwrap()
    }

    fn query(dom: &mut Dom, css: &str) -> i32 {
        dom.call("query", -1, css, "").unwrap().as_i64().unwrap() as i32
    }

    #[test]
    fn window_ids_never_expose_a_truncated_or_ambiguous_list() {
        let mut html = String::new();
        for i in 0..4096 {
            html.push_str(&format!("<b id='item{i}'></b>"));
        }
        let full = page(&html);
        assert_eq!(full.window_ids().len(), 4096);
        html.push_str("<b id='item0'></b>");
        let duplicate = page(&html);
        assert_eq!(duplicate.window_ids().len(), 4095);
        assert!(!duplicate
            .window_ids()
            .iter()
            .any(|(key, _)| *key == "item0"));
        html.push_str("<b id='overflow'></b>");
        assert!(page(&html).window_ids().is_empty());
        let long = "a".repeat(256 * 1024);
        assert!(page(&format!("<i id='x'></i><b id='{long}'></b>"))
            .window_ids()
            .is_empty());
    }

    #[test]
    fn open_root_lookup_preserves_declarative_mode_and_ignores_templates() {
        let mut dom = page(
            "<main><template shadowrootmode=OPEN><b>Inside</b></template></main>\
             <aside><template shadowrootmode=closed>Private</template></aside>\
             <div><template>Inert</template></div>",
        );
        let open = query(&mut dom, "main");
        let closed = query(&mut dom, "aside");
        let inert = query(&mut dom, "template");
        let host = dom.nodes[open as usize];
        let root = dom.open_shadow_root(host).unwrap();
        assert_eq!(
            dom.call("tagInfo", open, "", "").unwrap(),
            json!(["main", dom.indices[&root], "open"])
        );
        assert!(dom.open_shadow_root(dom.nodes[closed as usize]).is_none());
        assert!(dom.open_shadow_root(dom.nodes[inert as usize]).is_none());
        assert!(dom
            .call("attachShadow", closed, "open", "")
            .unwrap()
            .is_null());
        assert!(dom.open_shadow_root(dom.nodes[closed as usize]).is_none());
        assert!(dom.extract("b", 10).unwrap().is_empty());
        let copy = dom.clone_node(host, true).unwrap();
        assert!(dom.open_shadow_root(copy).is_none());
    }

    #[test]
    fn script_roots_keep_their_mode_across_moves_and_refuse_reattachment() {
        for mode in ["open", "closed", ""] {
            let mut dom = page("<main><x-panel></x-panel></main>");
            let parent = query(&mut dom, "main");
            let index = query(&mut dom, "x-panel");
            let host = dom.nodes[index as usize];
            let revision = dom.revision;
            assert!(dom.call("attachShadow", index, "OPEN", "").is_err());
            assert_eq!(dom.revision, revision);
            let handle = dom.call("attachShadow", index, mode, "").unwrap();
            let root = dom.nodes[handle.as_u64().unwrap() as usize];
            let expected = (mode == "open").then_some(root);
            assert_eq!(dom.open_shadow_root(host), expected);
            // Only initial HTML declarations may be reclaimed by page code.
            assert_eq!(dom.call("tagInfo", index, "", "").unwrap(), "x-panel");
            assert!(dom
                .call("attachShadow", index, "open", "")
                .unwrap()
                .is_null());
            assert_eq!(dom.revision, revision + 1);
            dom.call("remove", index, "", "").unwrap();
            assert!(!dom.is_connected(root));
            dom.call("append", parent, &index.to_string(), "").unwrap();
            assert!(dom.is_connected(root));
            assert_eq!(dom.open_shadow_root(host), expected);
        }
    }
}
