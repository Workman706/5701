import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from beam5701.actions.lines import apply_line_edits
from beam5701.environment.source import source_digest
from beam5701.evaluation.recheck import rebuild
from beam5701.evaluation.replay import replay
from beam5701.io import below, rows
from beam5701.rollout.collect import collect
from beam5701.rollout.import_run import apply_diff
from beam5701.rollout.trace import Trace
from beam5701.search.policy import accepted, select


class ReplayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.trace = Trace(ROOT / "datasets/rollouts/beam5")

    def test_offline(self):
        with patch("socket.socket.connect", side_effect=AssertionError("offline")):
            summary = replay(ROOT)
        self.assertEqual(
            [summary[k] for k in ("tasks", "states", "actions", "correct", "mixed", "new_cny")],
            [5, 30, 120, 1, 0, 0],
        )

    def test_cli_from_elsewhere(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = subprocess.check_output([sys.executable, "-I", str(ROOT / "run.py")], cwd=tmp)
            self.assertEqual(json.loads(s)["calls"], 268)

    def test_rejected_if_not_explicitly_authorized(self):
        with self.assertRaises(ValueError):
            collect(ROOT, "example", None, None, None, None, 1.0, False)

    def test_no_hidden_features(self):
        fields = {
            "y",
            "regression",
            "resolved",
            "terminal",
            "selected",
            "after",
            "probe",
            "grade",
            "submit",
        }
        for row in rows(ROOT / "experiments/001_beam5/states.jsonl"):
            self.assertFalse(fields & row["x"].keys())
            self.assertNotIn("FAIL_TO_PASS", str(row["x"]))
            self.assertEqual(len(row["actions"]), {1: 3, 2: 5, 3: 3}[row["x"]["round"]])

    def test_public_gates(self):
        r = {"source_sha256": "original"}
        s = dict(sha="changed", test={"kind": "LOCAL", "sha": "changed", "passed": True})
        self.assertFalse(accepted(r, s))
        s["test"]["kind"] = "BROAD"
        self.assertTrue(accepted(r, s))
        s["test"]["sha"] = "old"
        self.assertFalse(accepted(r, s))
        s["sha"] = s["test"]["sha"] = "original"
        self.assertFalse(accepted(r, s))

    def test_counterfactual_only_success_cannot_win(self):
        t = next(iter(self.trace.tasks))
        r = self.trace.tasks[t]
        steps = {"pruned": dict(active=False, actions=["STANDARD"], fixed="STANDARD")}
        fake = dict(
            key="diagnostic", sha="other", test=dict(sha="other", kind="BROAD", passed=True)
        )
        result = select(r, dict(steps=steps), lambda *_: fake)
        self.assertFalse(result["submit"])
        self.assertEqual(result["fixed"], ["diagnostic"])

    def test_no_missing_newline_corruption(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "base"
            work = Path(tmp) / "work"
            for location, body in [(base, "a=0"), (work, "a=1\nb=2")]:
                (location / "foo").mkdir(parents=True)
                (location / "foo/f.py").write_bytes(body.encode())
            delta = apply_diff(work, base, ["foo/f.py"])
            self.assertIn("No newline", delta)
            rebuild(
                base,
                Path(tmp) / "after",
                dict(source_sha256=source_digest(base, "foo"), repository_short="foo"),
                dict(sha=source_digest(work, "foo"), diff=delta),
            )
            self.assertEqual((Path(tmp) / "after/foo/f.py").read_text(), "a=1\nb=2")

    def test_edits_limited_to_displayed_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "a.py"
            target.write_text("x=1\ny=2\n")
            edit = dict(path="a.py", start_line=2, end_line=2, replacement="y=3\n")
            result = apply_line_edits(
                tmp, json.dumps(dict(edits=[edit])), ["a.py"], {"a.py": [[1, 1]]}
            )
            self.assertFalse(result["ok"])
            self.assertEqual(target.read_text(), "x=1\ny=2\n")

    def test_paths_are_confined(self):
        with self.assertRaises(ValueError):
            below(ROOT, "../unexpected")

    def test_same_input_escalation(self):
        cases = 0
        for t, k in self.trace.nodes:
            if k.endswith(".ESCALATE") and k.count(".") == 1:
                messages = self.trace.request(t, k)["messages"]
                self.assertEqual(
                    messages, self.trace.request(t, k.split(".")[0] + ".STANDARD")["messages"]
                )
                cases += 1
        self.assertEqual(cases, 10)


if __name__ == "__main__":
    unittest.main()
