# Who Authorized the AI?

**[Try the Chatbot Accountability Demo](https://roryclarity.github.io/who-authorized-the-ai/chatbot-accountability.html)** · Test seven synthetic refund cases, compare approvals with payments and export the decision record. [Request the $1,250 assessment](https://clarityfoundry.online/book?need=Assessment).

**[Try the One-Tag Test](https://roryclarity.github.io/who-authorized-the-ai/one-tag-test.html)** · Two customers have invoice #1042. Change the customer tags to see which reads the simulated check blocks and when matching tags can still mislead.

**[Try the $0.01 invoice test](https://roryclarity.github.io/who-authorized-the-ai/invoice-penny-test.html)** · Change the amount, supplier or agent role, then inspect the decision record. This standalone simulation uses synthetic data and makes no payments or Snowflake calls.

**[Open the interactive walkthrough](https://roryclarity.github.io/who-authorized-the-ai/who-authorized-the-ai.html)** · No installation required.

Compare a $260 request approved only for $250 with a review approving the full $260. Explore eight recorded scenarios and 30 synthetic audit events. The browser replays sample evidence without testing a live system.

A small, runnable Python demonstration of approval boundaries and audit evidence for AI-agent workflows.

## [Explore the 96-case Booking Lab](https://roryclarity.github.io/who-authorized-the-ai/Clarity-Foundry-Booking-Lab.html)

Compare [the $225 boundary](https://roryclarity.github.io/who-authorized-the-ai/Clarity-Foundry-Booking-Lab.html#CF-003) with [one cent over](https://roryclarity.github.io/who-authorized-the-ai/Clarity-Foundry-Booking-Lab.html#CF-004). Every cell opens its synthetic event trail. Across six prices, eight review conditions and two booking scopes, the simulator applied 9 requests and blocked 87. All 96 matched the specified outcomes. These selected cases are separate from the original eight below and do not estimate production reliability.

**[Download the evidence pack](https://roryclarity.github.io/who-authorized-the-ai/Clarity-Foundry-Evidence.zip)** · Extract the ZIP and run `python3 check.py` in a working copy with Python 3.10+. Compare the counts with `run.txt`. The pack includes the simulator snapshot, checks, CSV and 372 synthetic events.

## The scenario

An AI booking agent is allowed to manage a reservation, but a price increase from **$200 to $260** crosses a human-approval threshold. The agent may request approval; it may not approve its own request. Approval is bound to the exact booking, amount, and action.

This repository uses synthetic data only. It is an educational reference implementation, not a production authorization system or a security certification.

## What the demo demonstrates

- A defined policy threshold for price increases.
- A human approval decision tied to one exact change.
- Rejection of missing, mismatched, or agent-originated approval.
- Structured audit events for the request and decision.
- Unit tests for expected and rejected paths.

## Run it

Requires Python 3.10 or newer. No third-party packages are required.

```bash
python demo.py
python -m unittest discover -s tests -v
```

The demo prints a JSON summary and writes no personal or customer data. A sample event sequence is in [sample_audit.jsonl](sample_audit.jsonl).

## Example policy

| Condition | Result |
|---|---|
| Increase is at or below $25 | Automatically allowed |
| Increase exceeds $25 | Human approval required |
| Approval amount or booking does not match | Denied |
| Approver is the AI agent itself | Denied |

The demo's sample booking changes from $200 to $260, so the $60 increase requires an explicit human approval.

## Important design boundary

An approval is not a general permission slip. It authorizes only the specific booking change represented by the booking ID and proposed amount. A production system should additionally enforce identity and authorization server-side, use tamper-evident centralized logging, protect secrets, handle concurrency and replay, and independently verify the approver's authority.

## Clarity Foundry

Clarity Foundry helps organizations assess AI workflow access boundaries, human approvals, audit evidence, control failures, and prioritized remediation.

The **AI Access & Auditability Assessment** is a focused review of one AI workflow. Contact Clarity Foundry through [clarityfoundry.online](https://clarityfoundry.online).

## License

MIT. See [LICENSE](LICENSE).
