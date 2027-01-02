"""Offline reference-worker and broker tests. No website evidence."""
from email.message import Message
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import roster
import roster_reference as ref


ROW = dict(id="fixture.invalid", url="https://fixture.invalid/times", language="en",
           target_id="departure", button="Show departures", before="Choose", after="12:30",
           documents=1, subrequests=0)
DOCUMENT = {"headers": {"content-type": "text/html"}, "body": ""}
RESOURCE = dict(url="https://fixture.invalid/app.js", method="GET", resource="script")


class InlineScripts(unittest.TestCase):
    def setUp(self):
        factory = self.enterContext(patch.object(ref, "HTTPSConnection"))
        self.response = factory.return_value.getresponse.return_value
        self.response.status = 200
        self.response.read.return_value = b"void 0"

    def get(self, *dispositions, script=True, mime="text/javascript; charset=utf-8", encodings=()):
        headers = self.response.headers = Message()
        headers["Content-Type"] = mime
        for value in dispositions:
            headers["Content-Disposition"] = value
        for value in encodings:
            headers["Content-Encoding"] = value
        return ref.request(ROW["id"], "192.0.2.1", "/app.js", "en", script=script)

    def test_preserve_inline_script_disposition(self):
        for value in ("inline", "inline; filename=app-1.2.min.js", 'INLINE; filename="app.js"'):
            data = self.get(value, mime="application/javascript", encodings=["identity"])
            self.assertEqual(data["headers"]["content-disposition"], value)

    def test_reject_downloads_ambiguity_and_non_scripts_before_body(self):
        for value in ("attachment", "attachment; filename=app.js", "inline, attachment",
                      "inline; filename=app.js; filename=x", "inline; filename=../app.js",
                      'inline; filename="app.js', "inline; filename*=app.js", "", "inline\n"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.get(value)
        with self.assertRaises(ValueError):
            self.get("inline", "inline")
        for change in (dict(script=False), dict(mime="text/html"), dict(encodings=["identity", "gzip"])):
            with self.assertRaises(ValueError):
                self.get("inline", **change)
        self.response.read.assert_not_called()


class Broker(unittest.TestCase):
    def setUp(self):
        self.resolve = self.enterContext(patch.object(ref.collect, "resolve", return_value="192.0.2.1"))
        self.enterContext(patch.object(ref.collect, "get", return_value=(404, "", b"")))
        self.read = self.enterContext(patch.object(ref.Transport, "read", return_value=DOCUMENT))

    def exchange(self, row, *messages):
        proc = Mock(stdin=io.BytesIO(), stdout=io.BytesIO())
        proc.wait.return_value = 0
        for item in ({"version": "1.0"}, *messages):
            ref.send(proc.stdout, item)
        proc.stdout.seek(0)
        result = ref.exchange(proc, "1.0", row)
        return result, [json.loads(line) for line in proc.stdin.getvalue().splitlines()]

    def test_budget_and_single_document_before_network(self):
        for change in (dict(documents=2), dict(subrequests=9), dict(subrequests=True)):
            with self.assertRaises(ValueError):
                ref.Transport(dict(ROW, **change))
        self.resolve.assert_not_called()
        transport = ref.Transport(dict(ROW, subrequests=1))
        with self.assertRaises(ValueError):
            transport.seal()
        transport.resource(RESOURCE)
        with self.assertRaises(ValueError):
            transport.resource(RESOURCE)
        self.assertEqual(self.read.call_count, 2)

    def test_resource_kind_reaches_policy(self):
        transport = ref.Transport(dict(ROW, subrequests=3))
        self.read.assert_called_once_with(ROW["url"])
        for kind in ("script", "fetch", "xhr"):
            transport.resource(dict(RESOURCE, resource=kind))
            self.read.assert_called_with(RESOURCE["url"], kind=kind)

    def test_worker_cannot_report_success_before_seal_or_reopen_transport(self):
        record = dict(result="observed", documents=1, subrequests=0, http=200, clicks=1)
        seal = {"seal": True}
        for messages in [({"record": record},), (seal, seal), (seal, RESOURCE),
                         (seal, {"record": dict(record, clicks=0)})]:
            self.read.reset_mock()
            with self.assertRaises(ValueError):
                self.exchange(ROW, *messages)
            self.read.assert_called_once_with(ROW["url"])
        result, receipts = self.exchange(dict(ROW, subrequests=1), RESOURCE, seal,
                                         {"record": dict(record, subrequests=1)})
        self.assertEqual(receipts[-1], {"sealed": True})
        self.assertEqual(result["subrequests"], 1)

    def test_worker_requires_a_positive_acknowledgement(self):
        with patch.object(ref, "send") as send, patch.object(ref, "receive") as receive:
            for receipt in (None, {}, {"sealed": False}, {"sealed": 1}, {"sealed": True, "extra": 0}):
                receive.return_value = receipt
                with self.assertRaises(ValueError):
                    ref.seal_transport()
            receive.return_value = {"sealed": True}
            ref.seal_transport()
            self.assertTrue(all(call.args[1] == {"seal": True} for call in send.call_args_list))


class Replay:
    """Script the two Playwright contexts with local answers and no real sockets."""
    def __init__(self, **change):
        self.row = dict(ROW, **change)
        self.browser, self.static, self.context = Mock(), Mock(), Mock()
        self.browser.new_context.side_effect = [self.static, self.context]
        self.page = self.context.new_page.return_value
        self.page.evaluate.return_value = True
        self.buttons = self.page.get_by_role.return_value
        self.node = Mock()
        self.node.is_visible.return_value = self.node.is_enabled.return_value = True
        self.buttons.count.return_value = 1
        self.buttons.element_handles.return_value = [self.node]
        self.buttons.evaluate_all.return_value = True
        self.seal, self.send = Mock(), Mock()
        self.loads = []
        initial = [] if self.row["before"] is None else [self.row["before"]]
        self.texts = [[], initial, [self.row["after"]]]
        self.quiet = [True, True]
        for context in (self.static, self.context):
            page = context.new_page.return_value
            page.url = self.row["url"]

            def navigate(url, ctx=context, **kwargs):
                doc = self.route("document", ctx)
                doc.fulfill.assert_called_once()
                if ctx is self.context:
                    for kind in self.loads:
                        self.route(kind)
                return Mock(status=200)
            page.goto.side_effect = navigate

    def route(self, kind, context=None):
        ctx = context or self.context
        req = Mock(resource_type=kind, url=self.row["url"] if kind == "document" else RESOURCE["url"],
                   method="GET", post_data_buffer=None, frame=ctx.new_page.return_value.main_frame)
        route = Mock(request=req)
        ctx.route.call_args.args[1](route)
        route.continue_.assert_not_called()
        return route

    def emit(self, kind):
        for call in self.page.on.call_args_list:
            if call.args[0] == kind:
                call.args[1](Mock())
                return
        raise AssertionError("Missing event subscription")

    def run(self):
        with patch.object(ref, "seal_transport", self.seal), patch.object(ref, "send", self.send), \
                patch.object(ref, "receive", return_value=DOCUMENT), \
                patch.object(ref.Reference, "texts", side_effect=self.texts), \
                patch.object(ref.Activity, "settled", side_effect=self.quiet):
            return ref.reference(self.browser, dict(row=self.row, document=DOCUMENT))


class Action(unittest.TestCase):
    def test_scripted_routes_stop_at_the_reviewed_count_before_contacting_broker(self):
        for limit in (0, 1, 6):
            replay = Replay(subrequests=limit)
            del replay.row["button"], replay.row["before"]
            replay.texts.pop(1)
            replay.loads = (["script", "fetch", "xhr"] * 3)[:limit + 1]
            with self.subTest(limit=limit):
                self.assertEqual(replay.run(), {"result": "partial"})
                self.assertEqual(replay.send.call_count, limit)

    def test_class_targets_use_the_same_light_dom_selector_in_both_contexts(self):
        for action in (False, True):
            replay = Replay(target_css="div.quote:nth-child(4) small.author")
            del replay.row["target_id"]
            if not action:
                del replay.row["button"], replay.row["before"]
                replay.texts.pop(1)
            record = replay.run()
            cohort = "interaction" if action else "scripted"
            self.assertEqual(roster.outcome(cohort, replay.row, record), "pass")
            for context in (replay.static, replay.context):
                context.new_page.return_value.locator.assert_called_once_with(
                    "css:light=body div.quote:nth-child(4) small.author:not(title)")

    def test_exact_initial_state_then_one_bound_activation(self):
        for before in ("Choose", None):
            replay = Replay(before=before, subrequests=3)
            replay.loads = ["script", "fetch", "xhr"]
            record = replay.run()
            self.assertEqual(roster.outcome("interaction", replay.row, record), "pass")
            self.assertEqual([call.args[1]["resource"] for call in replay.send.call_args_list],
                             replay.loads)
            replay.seal.assert_called_once_with()
            replay.page.add_init_script.assert_called_once_with(ref.COUNT_CLICKS)
            replay.page.get_by_role.assert_called_once_with("button", name=ROW["button"], exact=True)
            replay.page.evaluate_handle.assert_called_once_with(ref.WATCH)
            bound = dict(button=replay.node, url=ROW["url"], stable=replay.page.evaluate_handle.return_value)
            replay.buttons.evaluate_all.assert_called_once_with(ref.ACTIVATE, bound)
            replay.buttons.click.assert_not_called()
            self.assertNotIn(ROW["after"], json.dumps(record))
            for context in (replay.static, replay.context):
                context.close.assert_called_once()

    def test_late_click_invalidates_evidence(self):
        replay = Replay()
        replay.page.evaluate.return_value = False
        self.assertEqual(replay.run(), {"result": "partial"})
        replay.buttons.evaluate_all.assert_called_once()

    def test_failed_control_wrong_initial_or_missing_request_never_clicks(self):
        for phase, texts in [(0, [ROW["after"]]), (0, ["x" * 1000]), (1, []),
                             (1, ["wrong"]), (1, ["Choose", "Choose"])]:
            replay = Replay()
            replay.texts[phase] = texts
            self.assertNotEqual(replay.run()["result"], "observed")
            replay.buttons.evaluate_all.assert_not_called()
        for limit, loads in [(1, []), (0, ["fetch"]), (1, ["fetch", "xhr"]), (0, ["eventsource"])]:
            replay = Replay(subrequests=limit)
            replay.loads = loads
            self.assertEqual(replay.run(), {"result": "partial"})
            self.assertLessEqual(replay.send.call_count, limit)
            replay.buttons.evaluate_all.assert_not_called()

    def test_not_actionable_or_replaced(self):
        for count, visible, enabled in [(0, True, True), (2, True, True), (1, False, True), (1, True, False)]:
            replay = Replay()
            replay.buttons.element_handles.return_value = [replay.node] * count
            replay.node.is_visible.return_value = visible
            replay.node.is_enabled.return_value = enabled
            self.assertEqual(replay.run(), {"result": "miss"})
            replay.buttons.evaluate_all.assert_not_called()
        replay = Replay()
        replay.buttons.evaluate_all.return_value = False
        self.assertEqual(replay.run(), {"result": "partial"})
        replay.buttons.evaluate_all.assert_called_once()

    def test_changed_url_or_new_requests_during_binding_prevent_dispatch(self):
        for event in ("changed_url", "request", "framenavigated"):
            replay = Replay()

            def binding():
                if event == "changed_url":
                    replay.page.url += "#elsewhere"
                else:
                    replay.emit(event)
                return True
            replay.node.is_visible.side_effect = binding
            self.assertEqual(replay.run(), {"result": "partial"})
            replay.buttons.evaluate_all.assert_not_called()

    def test_post_click_never_forwards_even_one_get(self):
        for kind in ("image", "script", "fetch", "xhr", "document"):
            replay = Replay()

            def activate(*_):
                replay.seal.assert_called_once()
                route = replay.route(kind)
                route.abort.assert_called_once()
                route.fulfill.assert_not_called()
                return True
            replay.buttons.evaluate_all.side_effect = activate
            self.assertEqual(replay.run(), {"result": "partial"})
            replay.send.assert_not_called()

    def test_navigation_popup_error_activity_and_timeout_cannot_pass(self):
        for event in ("framenavigated", "popup", "pageerror", "requestfinished"):
            replay = Replay()
            replay.buttons.evaluate_all.side_effect = lambda *_: replay.emit(event) or True
            self.assertEqual(replay.run(), {"result": "partial"})
        replay = Replay()
        replay.quiet = [True, False]
        self.assertEqual(replay.run(), {"result": "timeout"})
        replay.buttons.evaluate_all.assert_called_once()


if __name__ == "__main__":
    unittest.main()
