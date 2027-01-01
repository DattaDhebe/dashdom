"""Offline tests for the live range boundary comparison."""

from contextlib import nullcontext
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_range_edits as edits


def trial(matrix=None, all_browsers=True):
    rows = edits.expected()
    hashes = {"dashdom": "a"*64}
    observed = {"dashdom": ("2.1.1", rows if matrix is None else matrix)}
    if all_browsers:
        hashes["chrome"] = "b"*64
        for name, version in zip(("chrome", *edits.EXTRA), ("159.0.1.0", "159.0.0.1", "162.0.1", "27.2"), strict=True):
            observed[name] = (version, rows)
    return edits.report(hashes, observed)


class RangeEdits(unittest.TestCase):
    def test_every_input_and_original_boundary_is_pinned(self):
        self.assertEqual(len(edits.EDITS), 35)
        self.assertEqual(edits.POINTS, [[0, 0], [0, 1], [0, 2], [1, 0], [1, 1], [2, 0], [2, 1],
                                       [3, 0], [3, 1], [3, 2], [3, 3], [4, 0], [4, 1], [4, 2], [4, 3], [5, 0]])
        self.assertEqual(edits.fingerprint(trial()["page_sha256"]),
                         "9e2c57be365441ac3d7762bb5a7bc4876f877bcb8e16858fa95ad05d23a5cbff")
        for name, code in edits.EDITS.items():
            page = edits.PAGES[name + ".html"].decode()
            self.assertLess(page.index("range.collapse(true)"), page.index(code))
            self.assertLess(page.index(code), page.index("const rows = ranges.map"))
            self.assertIn("nodes.indexOf(r.endContainer), r.endOffset", page)
            self.assertEqual(page.count("<script>"), 1)
            self.assertNotIn("fetch(", page)

    def test_before_and_replace_self_preserve_order_but_move_seven_positions_each(self):
        matrix = edits.expected()
        unchanged = [[node, offset, node, offset, 1] for node, offset in edits.POINTS]
        for edit in ("before-self", "replace-self"):
            matrix[edit] = unchanged
        data = trial(matrix)
        run = data["engines"]["dashdom"]
        self.assertEqual((run["matching_edits"], run["matching_points"]), (33, 546))
        self.assertEqual(run["mismatched_points"],
                         {key: [1, 3, 4, 7, 8, 9, 10] for key in ("before-self", "replace-self")})
        self.assertEqual(len(data["matrices"]), 2)
        self.assertFalse(data["passed"])
        with self.assertRaises(ValueError):
            edits.verify(data)

    def test_split_tail_identity_and_both_endpoints_are_required(self):
        rows = edits.expected()
        self.assertEqual(edits.NODES[6], "splitTail")
        self.assertEqual(rows["split-inside"][9], [6, 1, 6, 1, 1])
        self.assertEqual(rows["split-start"][10], [6, 3, 6, 3, 1])
        self.assertEqual(rows["split-end"][10], [3, 3, 3, 3, 1])
        for index, value in enumerate((-1, 0, -1, 0, 0)):
            bad = deepcopy(rows)
            bad["split-inside"][9][index] = value
            data = trial(bad)
            self.assertEqual(data["engines"]["dashdom"]["matching_points"], 559)
            self.assertEqual(data["engines"]["chrome"]["matching_points"], 560)
            self.assertFalse(data["passed"])
            # Even a consistently re-hashed disagreement cannot pass replay.
            with self.assertRaises(ValueError):
                edits.verify(data, all_browsers=True)

    def test_inline_request_order_is_exact(self):
        pages = list(edits.PAGES)
        for trace in (pages[:-1], pages + [None], [pages[0]]*len(pages), list(reversed(pages))):
            with patch.object(edits, "fixture", return_value=nullcontext(("localhost", trace))):
                with self.assertRaises(ValueError):
                    edits.collect(lambda origin: ("1.2.3", edits.expected()))

    def test_malformed_observations_cannot_compare_equal_to_integers(self):
        for value in (True, 1.0, None, "1"):
            matrix = edits.expected()
            matrix["clear"][0][-1] = value
            with self.assertRaises(ValueError):
                trial(matrix)
        matrix = edits.expected()
        matrix["clear"].pop()
        with self.assertRaises(ValueError):
            trial(matrix)
        del matrix["clear"]
        with self.assertRaises(ValueError):
            trial(matrix)

    def test_offline_replay_checks_matrices_versions_hashes_and_counts(self):
        trial_data = trial()
        restored = json.loads(edits.render(trial_data))
        self.assertEqual(restored, trial_data)
        self.assertEqual(len(restored["matrices"]), 1)
        self.assertEqual(restored["matrices"][edits.REFERENCE_SHA256], edits.expected())
        edits.verify(restored, all_browsers=True)
        edits.verify(trial(all_browsers=False))
        with self.assertRaises(ValueError):
            edits.verify(trial(all_browsers=False), all_browsers=True)
        with patch.object(edits, "digest", return_value="1"*64), self.assertRaises(ValueError):
            edits.verify(restored, binary="candidate")
        for path, value in (
            ("pass", True), ("passed", 1), ("public_corpus_credit", False),
            ("page_sha256", {}), ("binary_sha256.chrome", "a"*64),
            ("binary_sha256.dashdom", "invalid"), ("engines.webkit.requests", 34),
            ("engines.firefox.version", "private"), ("engines.edge.matrix_sha256", "c"*64),
            ("engines.dashdom.matching_points", 561), ("engines.dashdom.mismatched_points", {"remove": [0]}),
            ("matrices", {}), ("positions", []), ("edits.clear", "root.remove()"),
        ):
            data = deepcopy(restored)
            parent = data
            *fields, key = path.split(".")
            for field in fields:
                parent = parent[field]
            parent[key] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                edits.verify(data, all_browsers=True)
        del restored["engines"]["webkit"]
        with self.assertRaises(ValueError):
            edits.verify(restored, all_browsers=True)


if __name__ == "__main__":
    unittest.main()
