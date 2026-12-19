import json
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from demo import AGENT, Approval, Change, simulate

ROOT = Path(__file__).resolve().parents[1]
C = Change("test")
OK = Approval("supervisor-01", C)


class PolicyTests(unittest.TestCase):
    def check_case(self, reason, change=C, review=None, allowed=False):
        summary, events = simulate(change, review)
        self.assertEqual(summary["reason"], reason)
        self.assertEqual(summary["decision"], "ALLOWED" if allowed else "DENIED")
        self.assertEqual(events[-1]["applied"], allowed)
        self.assertEqual(events[-1]["after_cents"],
                         change.proposed_cents if allowed else 20000)

    def test_limit_inclusive(self):
        self.check_case("within_limit", Change("limit", 22500), allowed=True)

    def test_one_cent_over(self):
        self.check_case("missing_approval", Change("over", 22501))

    def test_missing(self):
        self.check_case("missing_approval")

    def test_self(self):
        self.check_case("self_approval", review=Approval(AGENT, C))

    def test_other_agent(self):
        self.check_case("unauthorized_reviewer", review=Approval("agent-02", C))

    def test_declined(self):
        self.check_case("review_declined", review=replace(OK, approved=False))

    def test_exact(self):
        self.check_case("exact_human_approval", review=OK, allowed=True)

    def test_binding(self):
        for key, value in dict(transaction="other", booking="other", action="cancel",
                               original_cents=19999, proposed_cents=25999,
                               requester="other").items():
            with self.subTest(field=key):
                terms = replace(C, **{key: value})
                self.check_case("terms_mismatch", review=Approval(OK.actor, terms))

    def test_scope(self):
        for change in (replace(C, action="cancel"), replace(C, booking="other"),
                       replace(C, requester="other")):
            self.check_case("outside_agent_scope", change, Approval(OK.actor, change))

    def test_stale_price(self):
        self.check_case("stale_price", replace(C, original_cents=25900))

    def test_invalid_money(self):
        for amount in (-1, True, 26000.0, "26000"):
            self.check_case("invalid_cents", Change("invalid", amount))

    def test_trail(self):
        _, trail = simulate(C, OK)
        self.assertEqual([e["event"] for e in trail],
                         ["request", "review_submitted", "decision", "result"])
        self.assertEqual(trail[1]["actor"], OK.actor)
        self.assertEqual(trail[0]["terms"], trail[1]["terms"])
        self.assertTrue(all(e["synthetic"] and e["transaction"] == "test"
                            and e["sequence"] == i for i, e in enumerate(trail, 1)))

    def test_cli_and_example(self):
        def read_events(path):
            rows = [json.loads(line) for line in path.read_text().splitlines()]
            for row in rows:
                del row["utc"]
            return rows

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "run.jsonl"
            cmd = [sys.executable, str(ROOT / "demo.py"), "--audit", str(path)]
            result = subprocess.run(cmd, capture_output=True, check=True)
            self.assertEqual(len(json.loads(result.stdout)["cases"]), 8)
            self.assertEqual(read_events(path), read_events(ROOT / "sample_audit.jsonl"))
            original = path.read_bytes()
            self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
            self.assertEqual(path.read_bytes(), original)
