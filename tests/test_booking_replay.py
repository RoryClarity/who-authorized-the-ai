import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from threading import Barrier

from booking_replay import AGENT, Approval, Change, Replay, run

ROOT = Path(__file__).resolve().parents[1]
CLI = [sys.executable, str(ROOT / "booking_replay.py")]
FIRST = Change("T1")
NEXT = Change("T2", 32000, original_cents=26000, booking_version=1)
RESTORE = Change("T4", 20000, original_cents=26000, booking_version=1)
OK = Approval("supervisor-01", FIRST)


class ReplayTests(unittest.TestCase):
    def test_only_approved_increase_and_automatic_return_apply(self):
        report, _ = run()
        self.assertEqual((report["applied_count"], report["final_cents"],
                          report["final_version"]), (2, 20000, 2))
        self.assertEqual([(s["before_version"], s["after_version"]) for s in report["cases"]],
                         [(0, 1), (1, 1), (1, 1), (1, 1), (1, 2), (2, 2)])
        self.assertEqual([
            (s["transaction"], s["approval_id"], s["decision"], s["reason"],
             s["before_cents"], s["after_cents"], s["applied"], s["approval_consumed_now"])
            for s in report["cases"]
        ], [
            ("T1", "A1", "ALLOWED", "exact_human_approval", 20000, 26000, True, True),
            ("T1", "A1", "DENIED", "duplicate_transaction", 26000, 26000, False, False),
            ("T2", "A1", "DENIED", "approval_already_used", 26000, 26000, False, False),
            ("T3", "A2", "DENIED", "stale_price", 26000, 26000, False, False),
            ("T4", None, "ALLOWED", "within_limit", 26000, 20000, True, False),
            ("T3", "A2", "DENIED", "stale_version", 20000, 20000, False, False),
        ])

    def test_duplicate_even_with_current_price_and_new_review(self):
        altered = replace(NEXT, transaction=FIRST.transaction)
        with Replay({"A1": OK, "new": replace(OK, terms=altered)}) as book:
            book.attempt(FIRST, "A1")
            denied, trail = book.attempt(altered, "new")
            self.assertEqual(denied["reason"], "duplicate_transaction")
            self.assertIsNone(trail[-2]["prior_approval_use_attempt"])
            self.assertEqual(book.price, 26000)

    def test_spent_review_does_not_block_retry_with_correct_new_review(self):
        with Replay({"A1": OK, "A2": replace(OK, terms=NEXT)}) as book:
            book.attempt(FIRST, "A1")
            denied, _ = book.attempt(NEXT, "A1")
            self.assertEqual(denied["reason"], "approval_already_used")
            allowed, _ = book.attempt(NEXT, "A2")
            self.assertEqual(allowed["reason"], "exact_human_approval")
            self.assertEqual(book.price, 32000)

    def test_mismatch_does_not_consume_or_reserve_either_id(self):
        with Replay({"A1": OK}) as book:
            denied, _ = book.attempt(replace(FIRST, proposed_cents=26001), "A1")
            self.assertEqual(denied["reason"], "terms_mismatch")
            self.assertEqual(book.price, 20000)
            allowed, trail = book.attempt(FIRST, "A1")
            self.assertTrue(allowed["applied"])
            self.assertIsNone(trail[-2]["prior_approval_use_attempt"])
            self.assertIsNone(trail[-2]["prior_execution_attempt"])

    def test_stale_price_even_with_exact_unused_review(self):
        old = Change("old", 31000)
        with Replay({"A1": OK, "A2": replace(OK, terms=old)}) as book:
            book.attempt(FIRST, "A1")
            for _ in range(2):
                denied, trail = book.attempt(old, "A2")
                self.assertEqual(denied["reason"], "stale_price")
                self.assertEqual(trail[0]["terms"], trail[1]["terms"])
                self.assertIsNone(trail[-2]["prior_approval_use_attempt"])
                self.assertFalse(denied["approval_consumed_now"])
                self.assertEqual(book.price, 26000)

    def test_return_to_200_blocks_unused_approval_without_consuming_it(self):
        old = Change("old", 31000)
        with Replay({"A1": OK, "A2": replace(OK, terms=old)}) as book:
            self.assertEqual(book.snapshot, (20000, 0))
            book.attempt(FIRST, "A1")
            self.assertEqual(book.attempt(old, "A2")[0]["reason"], "stale_price")
            self.assertEqual(book.snapshot, (26000, 1))
            book.attempt(RESTORE)
            self.assertEqual(book.snapshot, (20000, 2))
            self.assertEqual(book.attempt(FIRST, "A1")[0]["reason"], "duplicate_transaction")
            self.assertEqual(book.attempt(old, "A1")[0]["reason"], "approval_already_used")
            for _ in range(2):
                denied, trail = book.attempt(old, "A2")
                self.assertEqual(denied["reason"], "stale_version")
                self.assertFalse(denied["applied"])
                self.assertFalse(denied["approval_consumed_now"])
                self.assertEqual(trail[0]["terms"], trail[1]["terms"])
                self.assertEqual(trail[0]["terms"]["original_cents"], trail[2]["current_cents"])
                self.assertIsNone(trail[2]["prior_approval_use_attempt"])
                self.assertEqual(book.snapshot, (20000, 2))

    def test_updating_only_the_request_cannot_refresh_an_old_review(self):
        old = Change("pending", 31000)
        fresh = replace(old, booking_version=2)
        reviews = {"A1": OK, "A2": replace(OK, terms=old), "A3": replace(OK, terms=fresh)}
        with Replay(reviews) as book:
            book.attempt(FIRST, "A1")
            book.attempt(RESTORE)
            denied, trail = book.attempt(fresh, "A2")
            self.assertEqual(denied["reason"], "terms_mismatch")
            self.assertEqual(trail[2]["requested_version"], 2)
            self.assertEqual(trail[2]["review_version"], 0)
            self.assertEqual(book.snapshot, (20000, 2))
            allowed, _ = book.attempt(fresh, "A3")
            self.assertEqual(allowed["reason"], "exact_human_approval")
            self.assertTrue(allowed["approval_consumed_now"])
            self.assertEqual(book.snapshot, (31000, 3))

    def test_automatic_request_also_needs_current_version(self):
        with Replay({"A1": OK}) as book:
            book.attempt(FIRST, "A1")
            book.attempt(RESTORE)
            small = Change("small", 20500)
            for version in (0, 1, 3):
                denied, _ = book.attempt(replace(small, booking_version=version))
                self.assertEqual(denied["reason"], "stale_version")
                self.assertEqual(book.version, 2)
            self.assertTrue(book.attempt(replace(small, booking_version=2))[0]["applied"])
            self.assertEqual(book.snapshot, (20500, 3))

    def test_versions_are_strict_integers_in_requests_and_reviews(self):
        for version in (-1, False, 0.0, "0", None, 2**63):
            altered = replace(FIRST, booking_version=version)
            with self.subTest(version=version), Replay({"R": replace(OK, terms=altered)}) as book:
                self.assertEqual(book.attempt(altered, "R")[0]["reason"], "invalid_version")
                self.assertEqual(book.attempt(FIRST, "R")[0]["reason"], "terms_mismatch")
                self.assertEqual(book.snapshot, (20000, 0))

    def test_threshold_moves_with_price_and_automatic_changes_are_single_use(self):
        with Replay({"A1": OK}) as book:
            book.attempt(FIRST, "A1")
            at_limit = Change("at-limit", 28500, original_cents=26000, booking_version=1)
            over = replace(at_limit, proposed_cents=28501)
            self.assertEqual(book.attempt(over)[0]["reason"], "missing_approval")
            self.assertEqual(book.attempt(at_limit)[0]["reason"], "within_limit")
            self.assertEqual(book.attempt(at_limit)[0]["reason"], "duplicate_transaction")
            following = Change("next", 29000, original_cents=28500, booking_version=2)
            self.assertTrue(book.attempt(following)[0]["applied"])
            self.assertEqual(book.snapshot, (29000, 3))

    def test_every_approved_term_is_bound(self):
        for name, value in dict(transaction="other", requester="other", action="cancel",
                                booking="DEMO-102", original_cents=19999,
                                proposed_cents=26000.0, booking_version=1).items():
            review = replace(OK, terms=replace(FIRST, **{name: value}))
            with self.subTest(field=name), Replay({"R": review}) as book:
                self.assertEqual(book.attempt(FIRST, "R")[0]["reason"], "terms_mismatch")
                self.assertEqual(book.price, 20000)

    def test_invalid_reviews_never_fall_back_to_automatic_permission(self):
        small = Change("small", 21000)
        exact = replace(OK, terms=small)
        with Replay({"self": replace(exact, actor=AGENT),
                     "other": replace(exact, actor="agent-02"),
                     "no": replace(exact, approved=False)}) as book:
            for key, reason in [("unknown", "unknown_approval"), ("self", "self_approval"),
                                ("other", "unauthorized_reviewer"), ("no", "review_declined")]:
                with self.subTest(review=key):
                    self.assertEqual(book.attempt(small, key)[0]["reason"], reason)
                    self.assertEqual(book.price, 20000)

    def test_scope_and_money(self):
        with Replay({}) as book:
            for fields in [dict(action="cancel"), dict(requester="other"), dict(booking="other")]:
                change = replace(FIRST, **fields)
                self.assertEqual(book.attempt(change)[0]["reason"], "outside_agent_scope")
            for value in (-1, True, "20000", 20000.0, 2**63):
                for field in ("original_cents", "proposed_cents"):
                    with self.subTest(field=field, value=value):
                        change = replace(FIRST, **{field: value})
                        self.assertEqual(book.attempt(change)[0]["reason"], "invalid_cents")
            self.assertEqual(book.price, 20000)

    def test_two_local_connections_apply_once(self):
        start = Barrier(2, timeout=10)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "race.sqlite"

            def submit():
                with Replay({"A1": OK}, path) as book:
                    start.wait()
                    return book.attempt(FIRST, "A1")[0]["reason"]

            with ThreadPoolExecutor(max_workers=2) as pool:
                jobs = [pool.submit(submit) for _ in range(2)]
                self.assertCountEqual([j.result() for j in jobs],
                                      ["exact_human_approval", "duplicate_transaction"])
            with Replay({"A1": OK}, path) as book:
                self.assertEqual(book.snapshot, (26000, 1))
                self.assertEqual(book.attempt(NEXT, "A1")[0]["reason"], "approval_already_used")

    def test_two_distinct_writers_cannot_both_commit_against_version_zero(self):
        # Both submit the same current price, so only the version can distinguish them.
        start = Barrier(2, timeout=10)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "versions.sqlite"

            def submit(txn):
                change = Change(txn, proposed_cents=20000)
                with Replay({txn: replace(OK, terms=change)}, path) as book:
                    start.wait()
                    return book.attempt(change, txn)[0]["reason"]

            with ThreadPoolExecutor(max_workers=2) as pool:
                reasons = list(pool.map(submit, ["one", "two"]))
            self.assertCountEqual(reasons, ["exact_human_approval", "stale_version"])
            with Replay({}, path) as book:
                self.assertEqual(book.snapshot, (20000, 1))


class EvidenceTests(unittest.TestCase):
    def test_trail_links_attempts_to_original_review(self):
        report, events = run()
        self.assertEqual(len(events), 23)
        decisions = [e for e in events if e["event"] == "decision"]
        self.assertEqual([(e["prior_execution_attempt"], e["prior_approval_use_attempt"])
                          for e in decisions],
                         [(None, None), (1, 1), (None, 1), (None, None), (None, None), (None, None)])
        self.assertEqual([(e["requested_version"], e["review_version"], e["current_version"])
                          for e in decisions],
                         [(0, 0, 0), (0, 0, 1), (1, 0, 1), (0, 0, 1), (1, None, 1), (0, 0, 2)])
        for i, case in enumerate(report["cases"], 1):
            trail = [e for e in events if e["attempt_id"] == i]
            kinds = ["request", "decision", "result"]
            if case["approval_id"] is not None:
                kinds.insert(1, "review_submitted")
                self.assertEqual(trail[1]["terms"]["booking_version"], case["review_version"])
            self.assertEqual([e["event"] for e in trail], kinds)
            for seq, event in enumerate(trail, 1):
                self.assertTrue(event["synthetic"])
                self.assertEqual(event["sequence"], seq)
                self.assertEqual(event["transaction"], case["transaction"])
                self.assertEqual(event["approval_id"], case["approval_id"])
                self.assertEqual(datetime.fromisoformat(event["utc"]).utcoffset(), timedelta(0))
            self.assertEqual(trail[0]["terms"]["booking_version"], case["requested_version"])
            self.assertEqual(trail[-2]["reason"], case["reason"])
            self.assertEqual(trail[-2]["current_version"], case["before_version"])
            self.assertEqual(trail[-2]["policy"], "booking-usd-v2-replay")
            for key in ("before_cents", "after_cents", "before_version", "after_version",
                        "applied", "approval_consumed_now"):
                self.assertEqual(trail[-1][key], case[key])
        self.assertEqual(events[8]["terms"]["transaction"], "T2")
        self.assertEqual(events[9]["terms"], events[1]["terms"])
        self.assertEqual(events[12]["terms"], events[-4]["terms"])
        self.assertEqual(events[13]["terms"], events[-3]["terms"])

    def test_sql_history_records_the_same_versions_as_json(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "history.sqlite"
            report, _ = run(path)
            with closing(sqlite3.connect(path)) as conn:
                rows = conn.execute("""
                    SELECT attempt_id, before_version, after_version, reason
                    FROM versioned_attempts ORDER BY attempt_id
                """).fetchall()
            self.assertEqual(rows, [(s["attempt_id"], s["before_version"], s["after_version"],
                                     s["reason"]) for s in report["cases"]])

    def test_cli_matches_example_and_refuses_overwrite(self):
        def records(path):
            rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
            for event in rows:
                del event["utc"]
            return rows

        with tempfile.TemporaryDirectory() as directory:
            audit = Path(directory) / "audit.jsonl"
            cmd = CLI + ["--audit", str(audit)]
            self.assertEqual(json.loads(subprocess.check_output(cmd)), run()[0])
            self.assertEqual(records(audit), records(ROOT / "sample_replay_audit.jsonl"))
            original = audit.read_bytes()
            state = Path(directory) / "unused.sqlite"
            retry = subprocess.run(cmd + ["--state", str(state)], capture_output=True)
            self.assertNotEqual(retry.returncode, 0)
            self.assertEqual(audit.read_bytes(), original)
            self.assertFalse(state.exists())

    def test_reopen_same_state_in_second_process(self):
        with tempfile.TemporaryDirectory() as directory:
            cmd = CLI + ["--state", str(Path(directory) / "booking.sqlite")]
            first = json.loads(subprocess.check_output(cmd))
            again = json.loads(subprocess.check_output(cmd))
            self.assertEqual(first["applied_count"], 2)
            self.assertEqual((again["applied_count"], again["final_cents"],
                              again["final_version"]), (0, 20000, 2))
            self.assertEqual([s["attempt_id"] for s in again["cases"]], list(range(7, 13)))
            self.assertEqual([s["reason"] for s in again["cases"]],
                             ["duplicate_transaction", "duplicate_transaction",
                              "approval_already_used", "stale_version",
                              "duplicate_transaction", "stale_version"])
            for case in again["cases"]:
                self.assertEqual((case["before_version"], case["after_version"]), (2, 2))


if __name__ == "__main__":
    unittest.main()
