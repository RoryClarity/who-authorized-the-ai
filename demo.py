"""Who Authorized the AI? Offline simulation with fictional identities and USD cents."""
import argparse
import json
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from pathlib import Path

LIMIT = 2500
AGENT = "agent-01"
REVIEWERS = {"supervisor-01"}


@dataclass(frozen=True)
class Change:
    transaction: str
    proposed_cents: int = 26000
    booking: str = "DEMO-101"
    action: str = "change_price"
    requester: str = AGENT
    original_cents: int = 20000


@dataclass(frozen=True)
class Approval:
    actor: str
    terms: Change
    approved: bool = True


def decide(change, approval):
    """Evaluate supplied evidence even if automatic approval would be possible."""
    if (change.requester != AGENT or change.booking != "DEMO-101"
            or change.action != "change_price"):
        return "DENIED", "outside_agent_scope"
    if any(type(n) is not int or n < 0 for n in
           (change.original_cents, change.proposed_cents)):
        return "DENIED", "invalid_cents"
    if change.original_cents != 20000:
        return "DENIED", "stale_price"
    if approval is not None:
        if approval.actor == change.requester:
            return "DENIED", "self_approval"
        if approval.actor not in REVIEWERS:
            return "DENIED", "unauthorized_reviewer"
        if approval.terms != change or any(
            type(n) is not int for n in
            (approval.terms.original_cents, approval.terms.proposed_cents)
        ):
            return "DENIED", "terms_mismatch"
        if approval.approved is not True:
            return "DENIED", "review_declined"
        return "ALLOWED", "exact_human_approval"
    if change.proposed_cents - change.original_cents > LIMIT:
        return "DENIED", "missing_approval"
    return "ALLOWED", "within_limit"


def simulate(change, approval=None):
    """One independent attempt against a fresh, in-memory reservation."""
    reservation = {"DEMO-101": 20000}
    before = reservation["DEMO-101"]
    events = []

    def record(event, actor, **details):
        events.append(dict(synthetic=True, transaction=change.transaction,
                           sequence=len(events) + 1, event=event, actor=actor,
                           utc=datetime.now(timezone.utc).isoformat(), **details))

    record("request", change.requester, terms=asdict(change))
    if approval is not None:
        record("review_submitted", approval.actor, terms=asdict(approval.terms),
               approved=approval.approved)
    decision, reason = decide(change, approval)
    record("decision", "policy", decision=decision, reason=reason,
           limit_cents=LIMIT, policy="booking-usd-v1")
    if decision == "ALLOWED":
        reservation[change.booking] = change.proposed_cents
    after = reservation["DEMO-101"]
    record("result", "reservation-simulator", booking="DEMO-101",
           before_cents=before, after_cents=after, applied=decision == "ALLOWED")
    return dict(case=change.transaction, decision=decision, reason=reason,
                before_cents=before, proposed_cents=change.proposed_cents,
                after_cents=after), events


def scenarios():
    yield Change("at-limit", 22500), None
    yield Change("no-review"), None
    c = Change("self-review")
    yield c, Approval(AGENT, c)
    for case, fields in [
        ("wrong-price", dict(proposed_cents=25000)),
        ("wrong-booking", dict(booking="DEMO-102")),
        ("wrong-action", dict(action="cancel")),
    ]:
        c = Change(case)
        yield c, Approval("supervisor-01", replace(c, **fields))
    c = Change("declined")
    yield c, Approval("supervisor-01", c, False)
    c = Change("exact-review")
    yield c, Approval("supervisor-01", c)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", type=Path, help="Create a new JSON Lines file")
    args = parser.parse_args()
    summaries, events = [], []
    for change, approval in scenarios():
        summary, trail = simulate(change, approval)
        summaries.append(summary)
        events.extend(trail)
    if args.audit:
        try:
            with args.audit.open("x", encoding="utf-8") as output:
                for event in events:
                    print(json.dumps(event), file=output)
        except OSError as error:
            parser.error(str(error))
    print(json.dumps(dict(synthetic=True, currency="USD", limit_cents=LIMIT,
                          cases=summaries), indent=2))


if __name__ == "__main__":
    main()
