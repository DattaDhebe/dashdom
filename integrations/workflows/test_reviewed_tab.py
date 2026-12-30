"""Offline tests for the host-side human review checkpoint."""
import argparse
from pathlib import Path
import sys
from threading import Thread
import unittest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "devtools")]
from dashdom_devtools import BaseHTTPRequestHandler, DashDOM, LoopbackServer
from reviewed_tab import ApprovalError, Button, ReviewedTab

URL = "https://example.org/guide"
BUTTON = Button(URL, "Keep", "Keep the selected item")
BINARY = None


class Tab:
    def __init__(self):
        self.clicks = []
        self.row = dict(name="Keep", role="button", reference="g1-e0", disabled=False)
        self.page = dict(url=URL, total=1, next_offset=None, revision=13, controls=[self.row])

    def call(self, tool, **args):
        if tool != "dashdom_controls" or args != dict(role="button", name="Keep", limit=2):
            raise ValueError()
        return self.page

    def click_once(self, *args, **kw):
        self.clicks.append((args, kw))
        return {"revision": 14}


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.tab = Tab()
        self.now = 0

    def gate(self, ask):
        return ReviewedTab(self.tab, actors=["agent"], buttons={"keep": BUTTON},
                           ask_human=ask, clock=lambda: self.now)

    def denied(self, gate, reason):
        with self.assertRaisesRegex(ApprovalError, "^" + reason + "$"):
            gate.request("agent", "job", "keep")
        self.assertFalse(self.tab.clicks)

    def test_human_sees_fixed_action_and_consequence(self):
        prompts = []
        gate = self.gate(lambda prompt: prompts.append(prompt) is None)
        self.assertEqual(gate.request("agent", "job", "keep"), {"revision": 14})
        self.assertEqual(vars(prompts[0]), dict(actor="agent", action_id="job", slot="keep",
                                                page=URL, label="Keep", consequence=BUTTON.consequence,
                                                revision=13))
        self.assertEqual(self.tab.clicks, [(("job", "button", "Keep"), dict(revision=13))])
        with self.assertRaisesRegex(ApprovalError, "duplicate"):
            gate.request("agent", "job", "keep")
        self.assertEqual(len(prompts), 1)

    def test_deny_unknown_caller_and_invalid_slot(self):
        prompts = []
        gate = self.gate(prompts.append)
        for args in (("other", "job", "keep"), ("agent", "job", "arbitrary"), ("agent", 2, "keep")):
            with self.assertRaisesRegex(ApprovalError, "forbidden"):
                gate.request(*args)
        self.assertFalse(prompts)
        for page in ("http://example.org/", URL + "?private=1", URL + "#x", "https://a@b.org/"):
            with self.assertRaises(ValueError):
                Button(page, "Label", "Consequence")

    def test_only_an_explicit_boolean_accepts(self):
        for answer in (None, False, "yes", 1, {"approved": True}):
            gate = self.gate(lambda prompt: answer)
            self.denied(gate, "denied")
            self.denied(gate, "duplicate")
        self.denied(self.gate(lambda _: 1 / 0), "review_failed")

    def test_recheck_revision_reference_page_and_actionability(self):
        for item, updates, error in (
                ("page", dict(revision=14), "changed"),
                ("row", dict(reference="g1-e1"), "changed"),
                ("row", dict(disabled=True), "unavailable"),
                ("page", dict(total=2), "unavailable"),
                ("page", dict(url=URL + "/new"), "unavailable")):
            self.tab = Tab()

            def change(_):
                getattr(self.tab, item).update(updates)
                return True

            self.denied(self.gate(change), error)

    def test_timeout_and_concurrent_request(self):
        def review(_):
            with self.assertRaisesRegex(ApprovalError, "busy"):
                gate.request("agent", "another", "keep")
            self.now = 60
            return True

        gate = self.gate(review)
        self.denied(gate, "expired")

    def test_failure_after_dispatch_is_not_replayed(self):
        def fail(*args, **kwargs):
            self.tab.clicks.append(args)
            raise TimeoutError("private details")
        self.tab.click_once = fail
        gate = self.gate(lambda _: True)
        for reason in ("unconfirmed", "duplicate"):
            with self.assertRaisesRegex(ApprovalError, "^" + reason + "$"):
                gate.request("agent", "job", "keep")
        self.assertEqual(len(self.tab.clicks), 1)

    def test_native_once(self):
        if BINARY is None:
            self.skipTest("supply a native executable")

        class Fixture(BaseHTTPRequestHandler):
            def do_GET(self):
                body = (b'<button type="button">Keep</button><output>Pending</output>'
                        b'<script>let count=0;document.querySelector("button").onclick=()=>{'
                        b'document.querySelector("output").textContent="Clicks "+(++count)}</script>')
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        with LoopbackServer(Fixture) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                origin = f"http://127.0.0.1:{server.server_port}"
                with DashDOM(binary=BINARY, allow_private_network=True,
                             allow_origins=[origin]) as browser:
                    tab = browser.tab("review")
                    tab.read(origin + "/")
                    gate = ReviewedTab(tab, actors=["agent"],
                                       buttons={"keep": Button(origin + "/", "Keep", "Update counter")},
                                       ask_human=lambda prompt: prompt.action_id == "once")
                    with self.assertRaisesRegex(ApprovalError, "denied"):
                        gate.request("agent", "blocked", "keep")
                    gate.request("agent", "once", "keep")
                    with self.assertRaisesRegex(ApprovalError, "duplicate"):
                        gate.request("agent", "once", "keep")
                    self.assertIn("Clicks 1", tab.call("dashdom_snapshot")["text"])
            finally:
                server.shutdown()
                thread.join()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--dashdom", type=Path)
    options, remaining = parser.parse_known_args()
    if options.dashdom:
        BINARY = options.dashdom.resolve(strict=True)
    unittest.main(argv=[sys.argv[0], *remaining])
