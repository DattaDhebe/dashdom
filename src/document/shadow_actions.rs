//! References emitted by the opt-in open shadow tree locator scan.
use super::{semantics::Budget, Dom, ElementRef};
use base64::{engine::general_purpose::URL_SAFE_NO_PAD, Engine};
use once_cell::sync::OnceCell;
use ring::{hmac, rand::SystemRandom};

// Ordinary references use predictable arena indices. A separate, per-page
// key keeps an index alone from granting access to a shadow control. Only
// allocate the key when the first open shadow record is actually requested.
#[derive(Default)]
pub(super) struct References(OnceCell<Box<hmac::Key>>);

impl Dom {
    // Walk each physical tree up to its root. Every boundary must lead
    // through an open host, all the way back to this page's main document.
    fn open_hosts<'a>(&'a self, el: ElementRef<'a>) -> Option<Vec<ElementRef<'a>>> {
        let mut hosts = Vec::new();
        let mut node = *el;
        // Match the ancestor limit of a locator record, counting each host
        // as one step instead of walking unbounded detached subtrees.
        for _ in 0..=128 {
            let parent = node.parent()?;
            if parent.id() == self.html.tree.root().id() {
                return Some(hosts);
            }
            if !parent.value().is_fragment() {
                node = parent;
                continue;
            }
            let host = self.shadows.host(parent.id())?;
            if self.open_shadow_root(host) != Some(parent.id()) {
                return None;
            }
            node = self.html.tree.get(host)?;
            hosts.push(ElementRef::wrap(node)?);
        }
        None
    }

    // Bind the element to its complete host path. An earlier handle must
    // not authorize the same element after a move into another component.
    fn shadow_binding(&self, index: usize, hosts: &[ElementRef<'_>]) -> Vec<u8> {
        let mut binding = self.generation.to_le_bytes().to_vec();
        binding.extend_from_slice(&index.to_le_bytes());
        for host in hosts {
            binding.extend_from_slice(&self.indices[&host.id()].to_le_bytes());
        }
        binding
    }

    pub(crate) fn locator_reference(&self, el: ElementRef<'_>) -> Result<String, String> {
        let hosts = self.open_hosts(el).ok_or("element outside open tree")?;
        self.issue_reference(el, &hosts)
    }

    pub(super) fn focused_locator_reference(&self, shadow: bool) -> Result<Option<String>, String> {
        if let Some(reference) = self.focus_reference() {
            return Ok(Some(reference));
        }
        if shadow {
            if let Some(el) = self.active().and_then(|index| self.element(index).ok()) {
                if let Some(hosts) = self.open_hosts(el) {
                    return self.issue_reference(el, &hosts).map(Some);
                }
            }
        }
        Ok(None)
    }

    fn issue_reference(
        &self,
        el: ElementRef<'_>,
        hosts: &[ElementRef<'_>],
    ) -> Result<String, String> {
        if hosts.is_empty() {
            return Ok(self.id(el));
        }
        let key = self.shadow_references.0.get_or_try_init(|| {
            hmac::Key::generate(hmac::HMAC_SHA256, &SystemRandom::new())
                .map(Box::new)
                .map_err(|_| "cannot issue shadow reference")
        })?;
        let index = self.indices[&el.id()];
        let tag = hmac::sign(key, &self.shadow_binding(index, hosts));
        let signature = URL_SAFE_NO_PAD.encode(tag.as_ref());
        Ok(format!("g{}-s{signature}-e{index}", self.generation))
    }

    pub(super) fn shadow_reference_index(&self, reference: &str) -> Option<usize> {
        let key = self.shadow_references.0.get()?;
        let (signature, suffix) = reference
            .strip_prefix(&format!("g{}-s", self.generation))?
            .rsplit_once("-e")?;
        let index = suffix.parse::<usize>().ok()?;
        if signature.len() != 43 || suffix != index.to_string() {
            return None;
        }
        let tag = URL_SAFE_NO_PAD.decode(signature).ok()?;
        let hosts = self.open_hosts(self.element(index).ok()?)?;
        if hosts.is_empty() {
            return None;
        }
        hmac::verify(key, &self.shadow_binding(index, &hosts), &tag).ok()?;
        // A host can be hidden or disabled after the read. Recheck it on
        // each action even when the caller did not pin the page revision.
        let mut budget = Budget::default();
        for host in hosts {
            Self::check_enabled(host, &mut budget).ok()?;
        }
        Some(index)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use url::Url;

    fn page() -> Dom {
        Dom::new(
            Url::parse("https://example.org/").unwrap(),
            200,
            r#"<button id="outside">Other</button>
            <main><x-panel><template shadowrootmode="open">
                <x-form><template shadowrootmode="open">
                    <input id="field"><button id="save">Save</button>
                </template></x-form>
                <button id="next">Next</button>
            </template></x-panel></main>
            <x-secret><template shadowrootmode="closed">
                <x-nested><template shadowrootmode="open">
                    <button id="inner">Hidden</button>
                </template></x-nested>
            </template></x-secret>
            <template><input id="inert"></template>
            <div id="other"></div>"#,
            7,
        )
        .unwrap()
    }

    fn find<'a>(dom: &'a Dom, id: &str) -> ElementRef<'a> {
        dom.html
            .tree
            .nodes()
            .filter_map(ElementRef::wrap)
            .find(|el| el.attr("id") == Some(id))
            .unwrap()
    }

    #[test]
    fn shadow_reference_rejects_guesses_other_pages_and_nonpublic_trees() {
        let dom = page();
        let light = find(&dom, "outside");
        let save = find(&dom, "save");
        assert_eq!(dom.locator_reference(light).unwrap(), dom.id(light));
        assert!(dom.shadow_references.0.get().is_none());
        for id in ["inner", "inert"] {
            assert!(dom.locator_reference(find(&dom, id)).is_err());
        }
        let reference = dom.locator_reference(save).unwrap();
        assert_eq!(dom.locator_reference(save).unwrap(), reference);
        assert_eq!(
            dom.click_reference(&reference).unwrap(),
            dom.indices[&save.id()]
        );
        assert!(dom.click_reference(&dom.id(save)).is_err());
        let (prefix, _) = reference.rsplit_once("-e").unwrap();
        let field_index = dom.indices[&find(&dom, "field").id()];
        assert!(dom.reference(&format!("{prefix}-e{field_index}")).is_err());
        // Same generation and arena indices in another session.
        let second = page();
        let other = second.locator_reference(find(&second, "save")).unwrap();
        assert_ne!(reference, other);
        assert!(second.click_reference(&reference).is_err());
    }

    #[test]
    fn shadow_actions_recheck_live_visibility_attachment_and_host_identity() {
        let mut dom = page();
        let save = find(&dom, "save");
        let index = dom.indices[&save.id()];
        let reference = dom.locator_reference(save).unwrap();
        let main = dom.call("query", -1, "main", "").unwrap().as_i64().unwrap() as i32;
        for (key, value) in [("inert", ""), ("hidden", ""), ("aria-disabled", "true")] {
            dom.call("set", main, key, value).unwrap();
            assert_eq!(
                dom.locator_reference(find(&dom, "save")).unwrap(),
                reference
            );
            assert!(dom.click_reference(&reference).is_err());
            dom.call("unset", main, key, "").unwrap();
            assert_eq!(dom.click_reference(&reference).unwrap(), index);
        }
        dom.call("remove", main, "", "").unwrap();
        assert!(dom.click_reference(&reference).is_err());
        assert!(dom.locator_reference(find(&dom, "save")).is_err());
        let host = dom.indices[&find(&dom, "other").id()] as i32;
        let root = dom
            .call("attachShadow", host, "open", "")
            .unwrap()
            .as_i64()
            .unwrap() as i32;
        dom.call("append", root, &index.to_string(), "").unwrap();
        let moved = dom.locator_reference(find(&dom, "save")).unwrap();
        assert!(dom.click_reference(&reference).is_err());
        assert_eq!(dom.click_reference(&moved).unwrap(), index);
    }

    #[test]
    fn shadow_focus_preserves_targetless_edit_and_tab_boundaries() {
        let mut dom = page();
        let field = find(&dom, "field");
        let save = find(&dom, "save");
        let index = dom.indices[&field.id()];
        let reference = dom.locator_reference(field).unwrap();
        assert_eq!(dom.focusable_reference(&reference).unwrap(), index);
        assert_eq!(
            dom.focus_step(field, "Tab").unwrap(),
            Some(dom.indices[&save.id()])
        );
        assert_eq!(dom.focus_step(save, "Shift+Tab").unwrap(), Some(index));
        dom.call("focus", index as i32, "true", "").unwrap();
        assert_eq!(dom.active(), Some(index));
        assert!(dom.focus_reference().is_none());
        assert!(dom.locator_focus(false).unwrap()["focused_ref"].is_null());
        assert_eq!(dom.locator_focus(true).unwrap()["focused_ref"], reference);
        let closed = dom.indices[&find(&dom, "inner").id()];
        dom.call("focus", closed as i32, "true", "").unwrap();
        assert!(dom.locator_focus(true).unwrap()["focused_ref"].is_null());
    }
}
