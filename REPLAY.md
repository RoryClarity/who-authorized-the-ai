# Can an old approval work when the price returns to $200?

**The replay blocks it.** Approval A2 covers a change from $200 to $310 on DEMO-101 at booking version 0. Two successful writes take the price to $260 and back to $200. The price matches again, but the booking is now at version 2. The old approval stays unused and the price stays at $200.

## Run the demonstration

Run these commands from the repository root. Use Python 3.10+ with the standard `sqlite3` module linked to SQLite 3.25 or later. No network access or additional packages are needed.

```sh
python3 booking_replay.py
python3 -m unittest discover -s tests -p 'test_booking_replay.py' -v
```

A fresh run reports `applied_count = 2`, `final_cents = 20000` and `final_version = 2`. The original four cases run first. Attempts 5 and 6 demonstrate the return to $200 and the version check.

| Attempt | Transaction / approval | Request | Decision | Stored price and version |
| --- | --- | --- | --- | --- |
| 1 | T1 / A1 | $200 → $260 | Allowed · `exact_human_approval` | $260 · v1 |
| 2 | T1 / A1 | $200 → $260 | Denied · `duplicate_transaction` | $260 · v1 |
| 3 | T2 / A1 | $260 → $320 | Denied · `approval_already_used` | $260 · v1 |
| 4 | T3 / A2 | $200 → $310 | Denied · `stale_price` | $260 · v1 |
| 5 | T4 / automatic | $260 → $200 | Allowed · `within_limit` | $200 · v2 |
| 6 | T3 / A2 | $200 → $310 | Denied · `stale_version` | $200 · v2 |

## Inspect the evidence

Open the [23 synthetic audit events](sample_replay_audit.jsonl). Group by `attempt_id` and order by `sequence`. Monetary amounts are integer USD cents. The automatic price decrease has no review event.

1. Compare attempts 4 and 6. Both submit identical request and review terms, including `booking_version = 0`. Neither attempt has a previous execution or a consumed approval. At attempt 4 the stored price differs, so the price check fails first.
2. Attempt 5 has `before_version = 1` and `after_version = 2`. The original policy allows decreases automatically. They still require the current booking version.
3. Attempt 6 has `current_cents = 20000`. Its decision records `requested_version = 0`, `review_version = 0` and `current_version = 2`. The result shows both versions at 2, `applied = false` and `approval_consumed_now = false`.

The [19 replay tests](tests/test_booking_replay.py) also cover a request edited to claim version 2 while presenting A2. That fails with `terms_mismatch`. A fresh review bound to the exact version-2 request succeeds in the same test and advances the booking to version 3.

## Verify persistence

Use a dedicated SQLite filename and two unused audit filenames. The default in-memory database lasts for one run. Existing audit exports are never overwritten.

```sh
python3 booking_replay.py --state booking.sqlite --audit first.jsonl
python3 booking_replay.py --state booking.sqlite --audit second.jsonl
```

Starting with an empty database, the second run records attempts 7–12 with **zero changes**. Both submissions of T3 now fail on version. The final booking is still $200 at version 2.

The SQLite view `versioned_attempts` derives the version from successful writes in the stored history. It works with the previous package's state files without rewriting prior rows. Earlier exports retain their original contents. To inspect the stored transitions, run this query in SQLite.

```sql
SELECT attempt_id, transaction_id, decision, reason,
       before_cents, after_cents, before_version, after_version
FROM versioned_attempts
ORDER BY attempt_id;
```

## What the simulation covers

The booking starts at version 0. Each applied write advances it once, including an automatic change or a write of the same price. A denial advances only the attempt ID. A request that omits `booking_version` when constructing `Change` defaults to the opening version. Use `session.snapshot` to read the price and version together before requesting a new review. An approval binds all request fields, including the version.

SQLite serializes the price and version check with the write. This offline companion assumes a complete, trusted history for one synthetic reservation, with all updates going through this code. Edits outside that history cannot be detected. Reviewer identities are simulated. The JSONL export is separate from the database commit. Tests with two local connections do not establish distributed safety, identity verification or tamper resistance.

The [original demonstration](demo.py) and [96-case Booking Lab](https://roryclarity.github.io/who-authorized-the-ai/Clarity-Foundry-Booking-Lab.html) remain unchanged.
