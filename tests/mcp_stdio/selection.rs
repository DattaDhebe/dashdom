//! Live DOM ranges and the document selection, separate from form control offsets.
use super::{keyboard::page, mutation_observers::check, Client};
use serde_json::json;

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn first_range_access_inside_a_promise_keeps_the_job_queue_and_live_bindings() {
    let mut client = page(
        r#"<span>Train G24</span><script>
        const trace = [], text = document.querySelector("span").firstChild;
        Promise.resolve().then(() => {
            trace.push("enter");
            // Loading the bindings must not run the already queued promise.
            const ctor = window.Range, selectionType = window.Selection;
            const range = document.createRange(), selection = getSelection();
            range.setStart(text, 6);
            range.setEnd(text, 9);
            selection.addRange(range);
            trace.push("return");
            queueMicrotask(() => trace.push("nested"));
            setTimeout(() => {
                text.insertData(0, "🚆");
                const output = document.getElementById("log");
                output.textContent = JSON.stringify([
                    trace, Range === ctor, Selection === selectionType, new Range() instanceof ctor,
                    range instanceof ctor, range instanceof AbstractRange, selection instanceof selectionType,
                    selection === document.getSelection(), selection.getRangeAt(0) === range,
                    range.startOffset, range.endOffset, String(selection)
                ]);
                output.setAttribute("data-ready", "");
            }, 0);
        });
        Promise.resolve().then(() => trace.push("queued"));
        </script>"#,
    )
    .await;
    client.call(
        "dashdom_wait",
        json!({"selector":"#log[data-ready]","timeout_ms":3000}),
    );
    let result = client.call(
        "dashdom_extract",
        json!({"selector":"#log","text_only":true}),
    );
    client.finish();
    assert_eq!(
        result["texts"][0],
        json!([
            ["enter", "return", "queued", "nested"],
            true,
            true,
            true,
            true,
            true,
            true,
            true,
            true,
            8,
            11,
            "G24"
        ])
        .to_string()
    );
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn first_range_access_in_a_second_live_tab_uses_its_own_prototype_and_selection() {
    use tokio::{
        io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
        net::TcpListener,
    };

    const PAGE: &str = r#"<!doctype html><button>Read</button><span></span><output></output>
        <script>
        const label = document.querySelector("span");
        label.textContent = location.pathname;
        document.querySelector("button").onclick = () => {
            const range = document.createRange(), selection = document.getSelection();
            const previous = [range.tabName ?? null, selection.rangeCount, String(selection)];
            Range.prototype.tabName = label.textContent;
            range.selectNodeContents(label);
            selection.removeAllRanges();
            selection.addRange(range);
            document.querySelector("output").textContent = JSON.stringify([
                previous, range instanceof Range, range.tabName, String(selection)
            ]);
        };
        </script>"#;
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let origin = format!("http://{}", listener.local_addr().unwrap());
    let server = tokio::spawn(async move {
        let reply = format!(
            "HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nConnection: close\r\n\r\n{PAGE}"
        );
        for _ in 0..2 {
            let mut reader = BufReader::new(listener.accept().await.unwrap().0);
            let mut headers = String::new();
            while !headers.ends_with("\r\n\r\n") {
                assert_ne!(reader.read_line(&mut headers).await.unwrap(), 0);
            }
            reader
                .into_inner()
                .write_all(reply.as_bytes())
                .await
                .unwrap();
        }
    });
    let mut client = Client::start(true);
    for id in ["north", "south"] {
        client.call(
            "dashdom_navigate",
            json!({"session_id":id,"url":format!("{origin}/{id}")}),
        );
    }
    server.await.unwrap();
    // Both tabs exist before either first reads Range. Revisit each after
    // its peer has written a different prototype property and selection.
    for visit in 0..2 {
        for id in ["north", "south"] {
            client.call(
                "dashdom_click",
                json!({"session_id":id,"target":{"role":"button","name":"Read"}}),
            );
            let result = client.call(
                "dashdom_extract",
                json!({"session_id":id,"selector":"output","text_only":true}),
            );
            let path = format!("/{id}");
            let previous = if visit == 0 {
                json!([null, 0, ""])
            } else {
                json!([path, 1, path])
            };
            assert_eq!(
                result["texts"][0],
                json!([previous, true, path, path]).to_string(),
                "{id} visit {visit}"
            );
        }
    }
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn range_clones_partial_branches_and_slices_utf16_without_including_comments() {
    check(
        r#"
        left.textContent = "A🚆B";
        right.innerHTML = "<em>C</em>D";
        root.insertBefore(document.createComment("internal"), right);
        const range = document.createRange();
        const initial = [range instanceof Range, range.collapsed,
            range.startContainer === document, range.startOffset];
        range.setStart(left.firstChild, 1);
        range.setEnd(right.lastChild, 1);
        const copy = range.cloneRange(), fragment = range.cloneContents();
        range.collapse(true);
        fragment.firstChild.textContent = "draft";
        done([...initial, range.collapsed, range.startOffset, range.endOffset,
            copy.commonAncestorContainer === root, String(copy), copy.collapsed,
            fragment instanceof DocumentFragment, fragment.childNodes.length,
            fragment.firstChild.getAttribute("data-state"), fragment.childNodes[1].data,
            fragment.lastChild.firstChild.localName, fragment.lastChild.textContent,
            left.textContent, right.textContent]);
        "#,
        json!([
            true, true, true, 0, true, 1, 1, true, "🚆BCD", false, true, 3, "draft", "internal",
            "em", "CD", "A🚆B", "CD"
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn node_and_content_boundaries_reject_invalid_offsets_before_mutation() {
    check(
        r#"
        const range = new Range();
        range.selectNode(right);
        const log = [range.startContainer === root, range.startOffset, range.endOffset];
        range.selectNodeContents(right);
        log.push(range.startContainer === right, range.startOffset, range.endOffset,
            failure(() => range.setStart(right, 2)),
            failure(() => range.setEnd(right.firstChild, -1)),
            failure(() => range.selectNode(document)),
            failure(() => range.selectNodeContents(document.doctype)),
            String(range));
        range.setEnd(left.firstChild, 2);
        done([...log, range.collapsed, range.startContainer === left.firstChild, range.startOffset]);
        "#,
        json!([
            true, 1, 2, true, 0, 1, "IndexSizeError", "IndexSizeError",
            "InvalidNodeTypeError", "InvalidNodeTypeError", "last", true, true, 2
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn backward_selection_keeps_anchor_and_focus_separate_from_ordered_range() {
    check(
        r#"
        const selection = getSelection(), a = left.firstChild, b = right.firstChild;
        selection.setBaseAndExtent(b, 3, a, 2);
        const range = selection.getRangeAt(0);
        const log = [selection === document.getSelection(), selection instanceof Selection,
            selection.type, selection.anchorNode === b, selection.anchorOffset,
            selection.focusNode === a, selection.focusOffset, String(selection),
            range.startContainer === a, range.endContainer === b,
            range === selection.getRangeAt(0)];
        selection.removeRange(range);
        log.push(selection.type, selection.rangeCount, selection.anchorNode, selection.focusNode,
            failure(() => selection.getRangeAt(0)));
        selection.addRange(range);
        range.setEnd(b, 1);
        log.push(selection.getRangeAt(0) === range, String(selection));
        selection.removeAllRanges();
        done([...log, selection.isCollapsed, selection.rangeCount, String(selection)]);
        "#,
        json!([
            true,
            true,
            "Range",
            true,
            3,
            true,
            2,
            "artlas",
            true,
            true,
            true,
            "None",
            0,
            null,
            null,
            "IndexSizeError",
            true,
            "artl",
            true,
            0,
            ""
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn selections_are_scoped_to_the_connected_browsing_document() {
    check(
        r#"
        const draft = document.implementation.createHTMLDocument("draft");
        const frame = document.createElement("iframe");
        root.append(frame);
        const doc = frame.contentDocument;
        doc.body.textContent = "local";
        const outer = getSelection(), inner = frame.contentWindow.getSelection();
        const a = document.createRange(), b = doc.createRange();
        a.selectNodeContents(left);
        b.selectNodeContents(doc.body);
        outer.addRange(b);
        inner.addRange(a);
        const log = [draft.getSelection() === null, inner === doc.getSelection(),
            inner !== outer, outer.rangeCount, inner.rangeCount];
        outer.addRange(a);
        inner.addRange(b);
        log.push(String(outer), String(inner));
        frame.remove();
        root.append(frame);
        done([...log, String(outer), frame.contentDocument.getSelection().rangeCount]);
        "#,
        json!([true, true, true, 0, 0, "start", "local", "start", 0]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn child_insertions_and_moves_adjust_live_ranges_at_the_original_parent() {
    check(
        r#"
        const whole = document.createRange(), inside = document.createRange();
        whole.selectNode(right);
        inside.selectNodeContents(right.firstChild);
        const marker = document.createElement("span"), extra = document.createElement("span");
        extra.textContent = "new";
        root.insertBefore(marker, left);
        const log = [whole.startOffset, whole.endOffset];
        root.insertBefore(extra, right);
        log.push(whole.startOffset, whole.endOffset, String(whole));
        extra.remove();
        left.appendChild(right);
        log.push(whole.collapsed, whole.startOffset, inside.collapsed,
            inside.startContainer === root, inside.startOffset);
        marker.remove();
        log.push(whole.startOffset, inside.startOffset);
        root.textContent = "replacement";
        done([...log, whole.startOffset, inside.startOffset, String(inside)]);
        "#,
        json!([2, 3, 2, 4, "newlast", true, 2, true, true, 2, 1, 1, 0, 0, ""]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn character_edits_adjust_ranges_by_the_changed_utf16_interval() {
    check(
        r#"
        const text = left.firstChild, range = document.createRange();
        text.data = "a🚆bcdef";
        range.setStart(text, 3);
        range.setEnd(text, 7);
        const snapshot = () => [range.startOffset, range.endOffset, String(range)];
        const log = [text.length, text.substringData(1, 2), snapshot()];
        text.insertData(3, "X");
        log.push(snapshot());
        text.replaceData(1, 4, "Q");
        text.appendData("!");
        log.push(text.data, snapshot(), failure(() => text.deleteData(99, 1)));
        text.deleteData(4, 20);
        log.push(snapshot());
        text.nodeValue = "new";
        done([...log, snapshot()]);
        "#,
        json!([
            8,
            "🚆",
            [3, 7, "bcde"],
            [3, 8, "Xbcde"],
            "aQcdef!",
            [1, 5, "Qcde"],
            "IndexSizeError",
            [1, 4, "Qcd"],
            [0, 0, ""]
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn splitting_text_keeps_exact_boundary_and_moves_later_endpoints_to_the_tail() {
    check(
        r#"
        const text = left.firstChild, range = document.createRange(), whole = new Range();
        text.data = "a🚆bcde";
        whole.selectNode(text);
        range.setStart(text, 3);
        range.setEnd(text, 5);
        const tail = text.splitText(3);
        done([text.data, tail.data, tail.previousSibling === text, range.startContainer === text,
            range.startOffset, range.endContainer === tail, range.endOffset, String(range),
            whole.startOffset, whole.endOffset, String(whole)]);
        "#,
        json!(["a🚆", "bcde", true, true, 3, true, 2, "bc", 0, 2, "a🚆bcde"]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn splitting_between_utf16_surrogates_keeps_both_units_and_live_text() {
    check(
        r#"
        left.textContent = "A🚆B";
        const first = left.firstChild, range = new Range();
        range.selectNodeContents(first);
        const tail = first.splitText(2);
        const copy = left.cloneNode(true);
        const log = [first.length, tail.length, first.data.charCodeAt(1), tail.data.charCodeAt(0),
            range.endContainer === tail, range.endOffset, range.toString(), left.textContent,
            copy.textContent, copy.lastChild.data.charCodeAt(0)];
        const observer = new MutationObserver(() => {});
        observer.observe(tail, {characterDataOldValue:true});
        tail.data = "C";
        first.deleteData(1, 1);
        done([...log, observer.takeRecords()[0].oldValue.charCodeAt(0),
            left.textContent, copy.textContent, String(range)]);
        "#,
        json!([
            2, 2, 55357, 56966, true, 2, "A🚆B", "A🚆B", "A🚆B", 56966, 56966, "AC", "A🚆B", "A"
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn partial_extraction_preserves_unselected_text_and_rejects_incomplete_surrounds() {
    check(
        r#"
        const range = document.createRange(), wrapper = document.createElement("mark");
        range.setStart(left.firstChild, 2);
        range.setEnd(right.firstChild, 2);
        const log = [failure(() => range.surroundContents(wrapper)), String(range), root.textContent];
        const fragment = range.extractContents();
        log.push(fragment.firstChild.localName, fragment.lastChild.localName, fragment.textContent,
            left.textContent, right.textContent, range.collapsed, range.startContainer === root,
            range.startOffset);
        range.insertNode(fragment);
        log.push(String(range), range.startOffset, range.endOffset);
        range.surroundContents(wrapper);
        done([...log, wrapper.textContent, wrapper.parentNode === root, root.textContent,
            range.startOffset, range.endOffset]);
        "#,
        json!([
            "InvalidStateError", "artla", "startlast", "i", "b", "artla",
            "st", "st", true, true, 1, "artla", 1, 3, "artla", true, "startlast", 1, 2
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn editing_inside_text_splits_at_the_caret_and_selects_only_the_inserted_node() {
    check(
        r#"
        const text = left.firstChild, range = document.createRange();
        range.setStart(text, 1);
        range.setEnd(text, 4);
        range.deleteContents();
        const log = [text.data, range.collapsed, range.startContainer === text, range.startOffset];
        const code = document.createElement("code");
        code.textContent = "ART";
        range.insertNode(code);
        log.push(left.childNodes.length, left.textContent, String(range),
            text === left.firstChild, code.previousSibling === text, code.nextSibling.data,
            range.startContainer === text, range.startOffset, range.endContainer === left, range.endOffset);
        range.deleteContents();
        done([...log, code.parentNode === null, left.textContent, range.collapsed,
            range.startContainer === left, range.startOffset]);
        "#,
        json!([
            "st", true, true, 1, 3, "sARTt", "ART", true, true, "t",
            true, 1, true, 2, true, "st", true, true, 1
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn contextual_fragment_parses_table_rows_and_inserts_before_existing_content() {
    check(
        r#"
        const table = root.appendChild(document.createElement("table"));
        const body = table.appendChild(document.createElement("tbody"));
        body.innerHTML = "<tr><td>Later</td></tr>";
        const last = body.firstChild, range = document.createRange();
        range.setStartBefore(last);
        range.collapse(true);
        const rows = range.createContextualFragment(
            "<tr><th>G24</th><td>08:15</td></tr><tr><th>E12</th><td>08:25</td></tr>");
        const first = rows.firstChild;
        const log = [rows instanceof DocumentFragment, rows.ownerDocument === document,
            rows.childNodes.length, first.localName, first.firstChild.localName, first.lastChild.localName];
        range.insertNode(rows);
        done([...log, rows.childNodes.length, body.firstChild === first, body.lastChild === last,
            body.querySelectorAll("tr").length, first.nextSibling.lastChild.textContent,
            range.startContainer === body, range.startOffset, range.endOffset, String(range)]);
        "#,
        json!([
            true, true, 2, "tr", "th", "td", 0, true, true, 3, "08:25", true, 0, 2, "G2408:15E1208:25"
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn contextual_fragments_keep_their_owner_and_scripts_remain_inert_after_insertion() {
    check(
        r#"
        const draft = document.implementation.createHTMLDocument("draft");
        const range = draft.createRange();
        range.selectNodeContents(draft.body);
        const fragment = range.createContextualFragment(
            "<em>Platform 7</em><script>window.draftRan = true;<\/script>");
        const item = fragment.firstChild, script = fragment.lastChild;
        const log = [fragment.ownerDocument === draft, item.ownerDocument === draft,
            script.ownerDocument === draft, script.localName, script.textContent];
        range.insertNode(fragment);
        log.push(item.parentNode === draft.body, item.ownerDocument === draft);
        const live = document.createRange();
        live.selectNodeContents(root);
        live.collapse(false);
        live.insertNode(live.createContextualFragment("<script>window.liveRan = true;<\/script>"));
        root.appendChild(item);
        root.appendChild(script);
        done([...log, item.ownerDocument === document, script.ownerDocument === document,
            item.textContent, root.querySelectorAll("script").length, !!window.liveRan, !!window.draftRan]);
        "#,
        json!([
            true, true, true, "script", "window.draftRan = true;", true, true, true, true,
            "Platform 7", 2, false, false
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn failed_hierarchy_edits_leave_text_live_ranges_and_selection_intact() {
    check(
        r#"
        const text = left.firstChild, range = document.createRange(), selection = getSelection();
        range.setStart(text, 2);
        range.setEnd(right.firstChild, 2);
        selection.addRange(range);
        const observer = new MutationObserver(() => {});
        observer.observe(document, {subtree:true, childList:true, characterData:true});
        const errors = [failure(() => range.insertNode(root)), failure(() => left.appendChild(root))];
        done([...errors, observer.takeRecords().length, left.childNodes.length, text.data,
            root.firstChild === left, range.startContainer === text, range.startOffset,
            range.endContainer === right.firstChild, range.endOffset,
            selection.getRangeAt(0) === range, String(selection)]);
        "#,
        json!([
            "HierarchyRequestError", "HierarchyRequestError", 0, 1, "start", true, true, 2,
            true, 2, true, "artla"
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn rejecting_a_shadow_host_cycle_does_not_split_text_or_record_mutations() {
    check(
        r#"
        const host = document.createElement("div");
        root.appendChild(host);
        const shadow = host.attachShadow({mode:"closed"});
        const span = shadow.appendChild(document.createElement("span"));
        const text = span.appendChild(new Text("abc"));
        const range = document.createRange(), observer = new MutationObserver(() => {});
        observer.observe(shadow, {childList:true, characterData:true, subtree:true});
        range.setStart(text, 1);
        range.setEnd(text, 2);
        done([failure(() => range.insertNode(host)), failure(() => range.surroundContents(root)),
            observer.takeRecords().length, span.childNodes.length, text.data, String(range),
            range.startContainer === text, range.endContainer === text, host.parentNode === root]);
        "#,
        json!([
            "HierarchyRequestError",
            "HierarchyRequestError",
            0,
            1,
            "abc",
            "b",
            true,
            true,
            true
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn empty_fragment_in_a_text_node_ends_just_before_the_new_tail() {
    check(
        r#"
        const range = document.createRange(), text = left.firstChild;
        range.setStart(text, 2);
        range.collapse(true);
        for (let i = 0; i < 300; i++) document.createRange().selectNodeContents(left);
        range.insertNode(document.createDocumentFragment());
        done([text.data, left.lastChild.data, left.childNodes.length, range.startContainer === text,
            range.startOffset, range.endContainer === left, range.endOffset, range.collapsed, String(range)]);
        "#,
        json!(["st", "art", 2, true, 2, true, 1, false, ""]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn missing_arguments_fail_before_editing_text_or_changing_boundaries() {
    check(
        r#"
        const t = left.firstChild, r = document.createRange(), s = getSelection();
        r.selectNodeContents(t);
        s.addRange(r);
        const calls = [() => t.splitText(), () => t.substringData(1), () => t.appendData(),
            () => t.insertData(1), () => t.deleteData(1), () => t.replaceData(0, 1),
            () => r.setStart(t), () => r.setEnd(t), () => r.comparePoint(t),
            () => r.isPointInRange(t), () => s.getRangeAt(), () => s.setBaseAndExtent(t, 0, t)];
        const errors = calls.map(failure);
        const unchanged = [String(s), s.getRangeAt(0) === r, left.childNodes.length];
        // Explicit undefined is a supplied argument, converted to unsigned long zero.
        r.setEnd(t, undefined);
        done([errors.filter(name => name === "TypeError").length, ...unchanged, r.collapsed, t.data]);
        "#,
        json!([12, "start", true, 1, true, "start"]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn reinserting_the_anchor_itself_still_moves_endpoints_and_reports_both_changes() {
    check(
        r#"
        const range = document.createRange(), selection = getSelection(), results = [];
        const observer = new MutationObserver(() => {});
        observer.observe(root, {childList:true});
        range.selectNode(left);
        selection.addRange(range);
        for (const method of ["insertBefore", "replaceChild"]) {
            range.selectNodeContents(left);
            root[method](left, left);
            const records = observer.takeRecords();
            results.push([
                root.firstChild === left && root.lastChild === right, selection.isCollapsed,
                range.startContainer === root, range.startOffset, range.endOffset,
                records.length, records[0].removedNodes[0] === left, records[1].addedNodes[0] === left,
                records.every(r => !r.previousSibling && r.nextSibling === right)
            ]);
        }
        done(results);
        "#,
        json!([
            [true, true, true, 0, 0, 2, true, true, true],
            [true, true, true, 0, 0, 2, true, true, true]
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn selectionchange_runs_after_microtasks_and_coalesces_same_turn_changes() {
    let mut client = page(
        r#"<span>first</span><b>second</b><script>
        const log = [], selection = getSelection(), range = document.createRange();
        document.addEventListener("selectionchange", event => {
            log.push([event.target === document, event.bubbles, String(selection)]);
            const output = document.getElementById("log");
            output.textContent = JSON.stringify(log);
            output.setAttribute("data-ready", "");
        });
        range.selectNodeContents(document.querySelector("span"));
        selection.addRange(range);
        selection.removeAllRanges();
        range.selectNodeContents(document.querySelector("b"));
        selection.addRange(range);
        log.push("sync");
        queueMicrotask(() => log.push("microtask"));
        </script>"#,
    )
    .await;
    client.call(
        "dashdom_wait",
        json!({"selector":"#log[data-ready]","timeout_ms":3000}),
    );
    client.call("dashdom_wait", json!({"idle_ms":20}));
    let result = client.call(
        "dashdom_extract",
        json!({"selector":"#log","text_only":true}),
    );
    client.finish();
    assert_eq!(
        result["texts"][0],
        json!(["sync", "microtask", [true, false, "second"]]).to_string()
    );
}
