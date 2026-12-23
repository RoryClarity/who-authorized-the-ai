"""Replay six synthetic attempts against a versioned reservation. USD cents only."""
import argparse
import json
import sqlite3
from contextlib import nullcontext
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

BOOKING = "DEMO-101"
START_CENTS = 20000
LIMIT = 2500
AGENT = "agent-01"
REVIEWERS = {"supervisor-01"}


# Extend demo.py's frozen terms. Version zero is the original booking, never
# shorthand for "use whatever version happens to be current".
@dataclass(frozen=True)
class Change:
    transaction: str
    proposed_cents: int = 26000
    booking: str = BOOKING
    action: str = "change_price"
    requester: str = AGENT
    original_cents: int = START_CENTS
    booking_version: int = 0


@dataclass(frozen=True)
class Approval:
    actor: str
    terms: Change
    approved: bool = True


# Only ALLOWED rows count as executions. Denials cannot reserve either ID or
# set the price. SQLite permits multiple NULLs for changes without a review.
SCHEMA = """
CREATE TABLE IF NOT EXISTS attempts (
    attempt_id INTEGER PRIMARY KEY,
    transaction_id TEXT NOT NULL,
    approval_id TEXT,
    decision TEXT NOT NULL CHECK (decision IN ('ALLOWED', 'DENIED')),
    reason TEXT NOT NULL,
    before_cents INTEGER NOT NULL,
    after_cents INTEGER NOT NULL,
    CHECK (decision = 'ALLOWED' OR before_cents = after_cents)
);
CREATE UNIQUE INDEX IF NOT EXISTS executed_once
    ON attempts(transaction_id) WHERE decision = 'ALLOWED';
CREATE UNIQUE INDEX IF NOT EXISTS consumed_once
    ON attempts(approval_id) WHERE decision = 'ALLOWED';

-- Derive versions from the append-only history, including pre-version files.
-- A denial has an attempt ID but never increments the booking version.
CREATE VIEW IF NOT EXISTS versioned_attempts AS
    SELECT history.*, after_version - (decision = 'ALLOWED') AS before_version
    FROM (
        SELECT attempts.*,
               SUM(decision = 'ALLOWED') OVER (ORDER BY attempt_id) AS after_version
        FROM attempts
    ) AS history;
"""


def decide(change, current, version, approval_id, review, prior_execution, prior_use):
    """Check both the price and version observed inside the write transaction."""
    if (change.requester != AGENT or change.booking != BOOKING
            or change.action != "change_price"):
        return "DENIED", "outside_agent_scope"
    if any(type(n) is not int or not 0 <= n <= 2**63 - 1
           for n in (change.original_cents, change.proposed_cents)):
        return "DENIED", "invalid_cents"
    if type(change.booking_version) is not int or not 0 <= change.booking_version < 2**63:
        return "DENIED", "invalid_version"
    if prior_execution is not None:
        return "DENIED", "duplicate_transaction"
    if prior_use is not None:
        return "DENIED", "approval_already_used"
    if change.original_cents != current:
        return "DENIED", "stale_price"
    if change.booking_version != version:
        return "DENIED", "stale_version"
    if approval_id is not None:
        if review is None:
            return "DENIED", "unknown_approval"
        if review.actor == change.requester:
            return "DENIED", "self_approval"
        if review.actor not in REVIEWERS:
            return "DENIED", "unauthorized_reviewer"
        if review.terms != change or any(
            type(n) is not int for n in
            (review.terms.original_cents, review.terms.proposed_cents,
             review.terms.booking_version)
        ):
            return "DENIED", "terms_mismatch"
        if review.approved is not True:
            return "DENIED", "review_declined"
        return "ALLOWED", "exact_human_approval"
    if change.proposed_cents - current > LIMIT:
        return "DENIED", "missing_approval"
    return "ALLOWED", "within_limit"


class Replay:
    """Single-booking simulation. The caller supplies a trusted review fixture."""

    def __init__(self, approvals, state=":memory:"):
        self._approvals = dict(approvals)
        self._db = sqlite3.connect(state)
        try:
            self._db.executescript(SCHEMA)
        except sqlite3.Error:
            self._db.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._db.close()

    @property
    def snapshot(self):
        """Return price and version from one consistent read of the ledger."""
        row = self._db.execute("""
            SELECT after_cents, after_version FROM versioned_attempts
            WHERE decision = 'ALLOWED'
            ORDER BY attempt_id DESC LIMIT 1
        """).fetchone()
        return (START_CENTS, 0) if row is None else row

    @property
    def price(self):
        return self.snapshot[0]

    @property
    def version(self):
        return self.snapshot[1]

    def attempt(self, change, approval_id=None):
        """Resolve an ID to the original review. Never take new terms for that ID."""
        txn = change.transaction
        if not isinstance(txn, str) or not txn.strip():
            raise ValueError("A nonempty transaction ID is required")
        if approval_id is not None and (
                not isinstance(approval_id, str) or not approval_id.strip()):
            raise ValueError("Use a nonempty approval ID or None")
        events = []

        def record(event, actor, **details):
            events.append(dict(synthetic=True, transaction=txn, approval_id=approval_id,
                               sequence=len(events) + 1, event=event, actor=actor,
                               utc=datetime.now(timezone.utc).isoformat(), **details))

        record("request", change.requester, terms=asdict(change))
        review = self._approvals.get(approval_id) if approval_id is not None else None
        if review is not None:
            record("review_submitted", review.actor, terms=asdict(review.terms),
                   approved=review.approved)

        # Serialize the read/decide/append on this database. One accepted row
        # sets the price, advances the version and consumes any review.
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            before, before_version = self.snapshot
            prior_execution, prior_use = self._db.execute("""
                SELECT
                  (SELECT attempt_id FROM attempts
                   WHERE decision = 'ALLOWED' AND transaction_id = ?),
                  (SELECT attempt_id FROM attempts
                   WHERE decision = 'ALLOWED' AND approval_id = ?)
            """, (txn, approval_id)).fetchone()
            decision, reason = decide(change, before, before_version, approval_id, review,
                                      prior_execution, prior_use)
            versions = dict(requested_version=change.booking_version,
                            review_version=review.terms.booking_version if review else None)
            record("decision", "policy", decision=decision, reason=reason,
                   limit_cents=LIMIT, policy="booking-usd-v2-replay",
                   current_cents=before, current_version=before_version,
                   prior_execution_attempt=prior_execution,
                   prior_approval_use_attempt=prior_use, **versions)
            applied = decision == "ALLOWED"
            after = change.proposed_cents if applied else before
            after_version = before_version + int(applied)
            attempt_id = self._db.execute("""
                INSERT INTO attempts (transaction_id, approval_id, decision, reason,
                                      before_cents, after_cents)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (txn, approval_id, decision, reason, before, after)).lastrowid

        result = dict(before_cents=before, after_cents=after, applied=applied,
                      before_version=before_version, after_version=after_version,
                      approval_consumed_now=applied and approval_id is not None)
        record("result", "reservation-simulator", booking=BOOKING, **result)
        for event in events:
            event["attempt_id"] = attempt_id
        return dict(attempt_id=attempt_id, transaction=txn, approval_id=approval_id,
                    decision=decision, reason=reason,
                    proposed_cents=change.proposed_cents, **versions, **result), events


def run(state=":memory:"):
    first = Change("T1")
    next_change = Change("T2", original_cents=26000, proposed_cents=32000, booking_version=1)
    old_quote = Change("T3", original_cents=20000, proposed_cents=31000)
    restore = Change("T4", original_cents=26000, proposed_cents=20000, booking_version=1)
    approvals = {"A1": Approval("supervisor-01", first),
                 "A2": Approval("supervisor-01", old_quote)}
    attempts = [
        ("approved-change", first, "A1"),
        ("duplicate-execution", first, "A1"),
        ("consumed-approval", next_change, "A1"),
        ("stale-price", old_quote, "A2"),
        ("return-to-200", restore, None),
        ("stale-version", old_quote, "A2"),
    ]
    summaries, events = [], []
    with Replay(approvals, state) as session:
        for name, change, approval_id in attempts:
            summary, trail = session.attempt(change, approval_id)
            summaries.append(dict(case=name, **summary))
            events.extend(trail)
        final, version = session.snapshot
    return dict(synthetic=True, currency="USD", limit_cents=LIMIT, cases=summaries,
                applied_count=sum(s["applied"] for s in summaries),
                final_cents=final, final_version=version), events


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", type=Path, help="Create a new JSON Lines file")
    parser.add_argument("--state", type=Path,
                        help="Retain attempts in a dedicated SQLite file across runs")
    args = parser.parse_args()
    if args.audit and args.state and args.audit.resolve() == args.state.resolve():
        parser.error("Use different paths for --audit and --state")
    try:
        # Refuse existing output before attempting any change.
        with (args.audit.open("x", encoding="utf-8") if args.audit else nullcontext()) as out:
            summary, events = run(args.state or ":memory:")
            if out is not None:
                for event in events:
                    print(json.dumps(event), file=out)
    except (OSError, sqlite3.Error) as error:
        parser.error(str(error))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
