//! Exercise page traversal, template attributes and CSS selectors through MCP.
use super::mutation_observers::check;
use serde_json::json;

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn parsed_attribute_names_keep_source_order_and_allow_removing_template_markers() {
    check(
        r#"
        const template = document.createElement("template");
        template.innerHTML = '<button data-z="first" @click$lit$="part" title="label" data-a="last"></button>';
        const button = template.content.firstChild;
        const initial = button.getAttributeNames();
        const log = [button.hasAttributes(), initial, button.getAttribute("@click$lit$")];
        button.removeAttribute("@click$lit$");
        button.setAttribute("DATA-Z", "updated");
        log.push(button.hasAttribute("@click$lit$"), button.getAttributeNames(), button.getAttribute("data-z"));
        button.removeAttribute("data-z");
        button.setAttribute("data-z", "again");
        log.push(button.getAttributeNames());
        for (const name of button.getAttributeNames()) button.removeAttribute(name);
        done([...log, button.hasAttributes(), button.getAttributeNames()]);
        "#,
        json!([
            true, ["data-z","@click$lit$","title","data-a"], "part",
            false, ["data-z","title","data-a"], "updated",
            ["title","data-a","data-z"], false, []
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn css_escape_serializes_identifiers_that_select_the_original_element() {
    check(
        r##"
        const inputs = ["", "1st", "-5up", "-", "\x1fa", "\x7f", "two words", "🚄", "\0", null];
        const escaped = inputs.map(value => CSS.escape(value));
        const found = ["1st", "-5up", "-", "two words", "line:🚄.1"].map(id => {
            left.id = id;
            return root.querySelector("#" + CSS.escape(id)) === left;
        });
        done([escaped, failure(() => CSS.escape()), found]);
        "##,
        json!([
            [
                "",
                "\\31 st",
                "-\\35 up",
                "\\-",
                "\\1f a",
                "\\7f ",
                "two\\ words",
                "🚄",
                "�",
                "null"
            ],
            "TypeError",
            [true, true, true, true, true]
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn tree_walker_exposes_filter_constants_and_starts_on_a_real_root() {
    check(
        r#"
        const kinds = ["ELEMENT", "ATTRIBUTE", "TEXT", "CDATA_SECTION", "ENTITY_REFERENCE",
            "ENTITY", "PROCESSING_INSTRUCTION", "COMMENT", "DOCUMENT", "DOCUMENT_TYPE",
            "DOCUMENT_FRAGMENT", "NOTATION"];
        const walker = document.createTreeWalker(root);
        const empty = document.createTreeWalker(root, 0, () => { throw new Error("masked"); });
        done([
            NodeFilter.FILTER_ACCEPT, NodeFilter.FILTER_REJECT, NodeFilter.FILTER_SKIP,
            NodeFilter.SHOW_ALL, kinds.every((name, i) => NodeFilter["SHOW_" + name] === (1 << i)),
            walker instanceof TreeWalker, walker.root === root && walker.currentNode === root,
            walker.whatToShow, walker.filter === null, empty.firstChild() === null,
            failure(() => document.createTreeWalker(null)),
            failure(() => document.createTreeWalker.call({}, root)),
            failure(() => { walker.currentNode = Object.create(Node.prototype); }),
            failure(() => { walker.currentNode = null; }),
            walker.currentNode === root, walker.nextNode() === left, walker.nextNode() === left.firstChild
        ]);
        "#,
        json!([
            1, 2, 3, 4294967295u32, true, true, true, 4294967295u32, true, true,
            "TypeError", "TypeError", "TypeError", "TypeError", true, true, true
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn document_walker_can_be_reused_for_detached_template_parts() {
    check(
        r#"
        const template = document.createElement("template");
        template.innerHTML = '<p>text<!--part--><b>more</b></p><template><!--inert--></template><!--end-->';
        const mask = NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_COMMENT;
        // Lit assigns template content to a reusable walker rooted at the document.
        const walker = document.createTreeWalker(document, mask);
        function scan(fragment) {
            walker.currentNode = fragment;
            const parts = [];
            for (let node; (node = walker.nextNode()); )
                parts.push(node.nodeType === 8 ? node.data : node.nodeName);
            return [parts, walker.currentNode === fragment.lastChild, walker.root === document];
        }
        const original = scan(template.content);
        const copy = template.content.cloneNode(true);
        copy.firstChild.firstChild.nextSibling.data = "copied";
        const cloned = scan(copy);
        walker.currentNode = document;
        done([walker.whatToShow, original, cloned, walker.currentNode === document,
            template.content.firstChild.firstChild.nextSibling.data]);
        "#,
        json!([
            129,
            [["P","part","B","TEMPLATE","end"], true, true],
            [["P","copied","B","TEMPLATE","end"], true, true],
            true, "part"
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn skipped_wrappers_promote_children_while_rejected_subtrees_disappear_in_both_directions() {
    check(
        r#"
        root.id = "root";
        root.innerHTML = '<section id="skip"><i id="one">text</i><div id="cut"><u id="hidden"></u></div>' +
            '<b id="two"></b></section><footer id="end"><span id="child"></span></footer>';
        const visited = [];
        const filter = {acceptNode(node) {
            if (this !== filter || node.nodeType !== 1) throw new Error("unexpected filter call");
            visited.push(node.id);
            if (node.id === "skip") return NodeFilter.FILTER_SKIP;
            if (node.id === "cut") return NodeFilter.FILTER_REJECT;
            return NodeFilter.FILTER_ACCEPT;
        }};
        const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT, filter);
        const move = method => walker[method]()?.id ?? null;
        const path = ["parentNode", "previousNode", "firstChild", "nextSibling", "nextSibling",
            "previousSibling", "parentNode", "lastChild", "firstChild", "nextSibling", "previousNode",
            "previousNode", "previousSibling", "previousSibling", "parentNode", "nextSibling"];
        const movements = path.map(move);
        const forward = [];
        for (let node; (node = walker.nextNode()); ) forward.push(node.id);
        done([walker.filter === filter, movements, forward, visited.includes("cut"),
            visited.includes("hidden"), walker.currentNode.id]);
        "#,
        json!([
            true,
            [null,null,"one","two","end","two","root","end","child",null,
             "end","two","one",null,"root",null],
            ["one","two","end","child"], true, false, "child"
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn text_mask_skips_elements_before_calling_the_function_filter() {
    check(
        r#"
        const seen = [];
        const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, node => {
            seen.push(node.data);
            return NodeFilter.FILTER_ACCEPT;
        });
        done([walker.firstChild() === left.firstChild, walker.nextSibling() === right.firstChild,
            walker.previousSibling() === left.firstChild, walker.parentNode() === null,
            walker.currentNode === left.firstChild, seen]);
        "#,
        json!([true, true, true, true, true, ["start", "last", "start"]]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn reentry_and_thrown_filters_leave_the_walker_ready_for_retry() {
    check(
        r#"
        const marker = {};
        let attempt = 0;
        const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT, node => {
            if (++attempt === 1) walker.firstChild();
            if (attempt === 2) throw marker;
            return NodeFilter.FILTER_ACCEPT;
        });
        const errors = [];
        try { walker.nextNode(); } catch (e) { errors.push(e instanceof DOMException, e.name); }
        errors.push(walker.currentNode === root);
        try { walker.nextNode(); } catch (e) { errors.push(e === marker); }
        done([errors, walker.currentNode === root, walker.nextNode() === left,
            walker.nextNode() === right, attempt]);
        "#,
        json!([[true, "InvalidStateError", true, true], true, true, true, 4]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn traversal_observes_insertions_and_keeps_a_removed_current_node_until_it_moves() {
    check(
        r#"
        const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT);
        const inserted = document.createElement("span");
        const log = [walker.nextNode() === left];
        root.insertBefore(inserted, right);
        log.push(walker.nextNode() === inserted);
        inserted.remove();
        log.push(walker.currentNode === inserted, walker.nextNode() === null,
            walker.parentNode() === null, walker.currentNode === inserted);
        root.append(inserted);
        log.push(walker.previousSibling() === right);
        root.prepend(inserted);
        log.push(walker.previousNode() === left, walker.previousNode() === inserted,
            walker.previousNode() === root, walker.previousNode() === null);
        done(log);
        "#,
        json!([true, true, true, true, true, true, true, true, true, true, true]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn custom_reactions_observers_and_slots_share_the_same_edit() {
    check(
        r#"
        const log = [], pageType = function PageType() {};
        window.CustomElementRegistry = pageType;
        delete window.MutationRecord;
        const tree = root.attachShadow({mode:"open"});
        tree.innerHTML = '<slot name="route"></slot>';
        const slot = tree.firstChild;
        const item = document.createElement("x-route");
        item.slot = "route";
        slot.addEventListener("slotchange", () => log.push(["slot", slot.assignedElements()[0] === item]));
        queueMicrotask(() => {
            const registry = customElements;
            class Route extends HTMLElement {
                static get observedAttributes() { return ["data-stop"]; }
                connectedCallback() { log.push("connected"); this.dataset.stop = "Paris"; }
                attributeChangedCallback(name, old, value) { log.push([name, old, value]); }
            }
            registry.define("x-route", Route);
            registry.upgrade(item);
            const observer = new MutationObserver(records => {
                log.push(["observer", ...records.map(r => r.type), records[0].addedNodes[0] === item,
                    records[1].target === item, records[1].attributeName]);
            });
            observer.observe(root, {childList:true, attributes:true, subtree:true});
            root.append(item);
            log.push(["sync", item instanceof Route, customElements === registry]);
            queueMicrotask(() => {
                observer.disconnect();
                done([log, CustomElementRegistry === pageType, !("MutationRecord" in window)]);
            });
        });
        "#,
        json!([
            ["connected", ["data-stop", null, "Paris"], ["sync", true, true],
                ["observer","childList","attributes",true,true,"data-stop"], ["slot", true]],
            true, true
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn first_access_to_dom_bindings_ignores_inherited_descriptor_fields() {
    check(
        r#"
        let validity, anchor, media, filter;
        try {
            Object.prototype.value = "from the page";
            validity = ValidityState;
            anchor = HTMLAnchorElement;
            media = HTMLMediaElement;
            // A data descriptor for a constant must also ignore inherited getters.
            Object.prototype.get = () => false;
            filter = NodeFilter;
        } finally {
            delete Object.prototype.get;
            delete Object.prototype.value;
        }
        const input = document.createElement("input");
        input.required = true;
        const link = document.createElement("a");
        link.href = "/schedule";
        const audio = document.createElement("audio");
        audio.controls = true;
        done([input.validity instanceof validity, input.validity.valueMissing,
            link instanceof anchor, link.pathname, audio instanceof media, audio.hasAttribute("controls"),
            filter.SHOW_ELEMENT, document.createTreeWalker(root, filter.SHOW_ELEMENT).nextNode() === left]);
        "#,
        json!([true, true, true, "/schedule", true, true, 1, true]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn request_clients_keep_private_signals_and_form_types_across_replacements() {
    check(
        r#"
        const pageController = function PageController() { throw Error("page controller"); };
        window.AbortController = pageController;
        delete window.FormDataEvent;
        const response = new Response("body");
        const data = new FormData();
        const rejectData = failure(() => new Response(data));
        const key = URL.createObjectURL(new Blob(["value"]));
        const xhr = new XMLHttpRequest();
        xhr.open("GET", key);
        const log = [];
        xhr.onabort = () => log.push("abort");
        xhr.onload = () => log.push("unexpected");
        xhr.send();
        xhr.abort();
        URL.revokeObjectURL(key);
        const signal = AbortSignal.abort("done");
        root.addEventListener("click", () => log.push("unexpected"), {signal});
        root.dispatchEvent(new Event("click"));
        done([log, response.status, rejectData, signal.reason, AbortController === pageController,
              !("FormDataEvent" in window)]);
        "#,
        json!([["abort"], 200, "TypeError", "done", true, true]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn select_validation_and_form_data_use_the_original_dom_classes() {
    check(
        r#"
        const pageType = function PageType() {};
        window.HTMLSelectElement = pageType;
        delete window.HTMLOptionElement;
        window.ValidityState = pageType;
        delete window.FormDataEvent;
        root.innerHTML = '<form><select name="route" required><option value="">Choose</option></select></form>';
        const form = root.firstChild, list = form.firstChild;
        const options = list.options, validity = list.validity;
        const log = [validity.valueMissing, form.checkValidity()];
        const item = new Option("Paris", "PAR");
        options.add(item);
        list.selectedIndex = 1;
        log.push(list.options === options, options.item(1) === item, item.selected,
            list.validity === validity, validity.valueMissing, form.checkValidity());
        list.setCustomValidity("Unavailable");
        log.push(validity.customError, list.validationMessage);
        list.setCustomValidity("");
        form.addEventListener("formdata", e => e.formData.append("valid", String(validity.valid)));
        const data = new FormData(form);
        done([log, data.get("route"), data.get("valid"), HTMLSelectElement === pageType,
            !("HTMLOptionElement" in window), ValidityState === pageType, !("FormDataEvent" in window)]);
        "#,
        json!([
            [true, false, true, true, true, true, false, true, true, "Unavailable"],
            "PAR", "true", true, true, true, true
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn hyperlink_component_writes_update_observed_attributes_after_global_overrides() {
    check(
        r#"
        const pageType = function PageLink() {};
        delete window.HTMLAnchorElement;
        window.HTMLAreaElement = pageType;
        root.innerHTML = '<a href="/departures?day=1">Trips</a><area href="/map">';
        const link = root.firstChild, area = root.lastChild;
        const style = getComputedStyle(link);
        const observer = new MutationObserver(() => {});
        observer.observe(root, {subtree:true, attributeFilter:["href"], attributeOldValue:true});
        link.pathname = "/next train";
        area.search = "?stop=PAR";
        link.style.display = "block";
        const records = observer.takeRecords();
        done([link.origin === location.origin, link.pathname, link.search, String(area) === location.origin + "/map?stop=PAR",
            records.map(r => [r.target.localName, r.oldValue]), style.display,
            !("HTMLAnchorElement" in window), HTMLAreaElement === pageType]);
        "#,
        json!([
            true, "/next%20train", "?day=1", true,
            [["a", "/departures?day=1"], ["area", "/map"]], "block", true, true
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn observer_created_after_a_pending_slot_edit_sees_only_later_changes() {
    check(
        r#"
        const tree = root.attachShadow({mode:"open"}), log = [];
        tree.innerHTML = '<slot name="late"></slot>';
        const slot = tree.firstChild;
        slot.addEventListener("slotchange", () => log.push(["slot", slot.assignedNodes().length]));
        left.slot = "late";
        queueMicrotask(() => log.push("marker"));
        const observer = new MutationObserver(rows => log.push(["records", rows.length,
            rows[0] instanceof MutationRecord, rows[0].target === right, rows[0].oldValue]));
        observer.observe(root, {attributeFilter:["slot"], attributeOldValue:true, subtree:true});
        right.slot = "late";
        queueMicrotask(() => done(log));
        "#,
        json!([["records", 1, true, true, null], ["slot", 2], "marker"]),
    )
    .await;
}
