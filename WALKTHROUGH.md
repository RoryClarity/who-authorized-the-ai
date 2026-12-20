# Who Authorized the AI?
**Clarity Foundry · A two-minute reservation exercise**

**[Open the interactive walkthrough](https://roryclarity.github.io/who-authorized-the-ai/who-authorized-the-ai.html)** · No installation required.

Start with **Wrong price**, expand **Review** and **Result**, then select **Compare exact approval**. What changed in the review and the final price? For offline use, download [the HTML file](who-authorized-the-ai.html) and open it in your browser. The Python instructions below are optional.

A booking agent wants to raise a fictional reservation from $200 to $260.
A supervisor said yes to $250. Should the reservation change?

## Run the exercise

Open a terminal in the extracted folder. Use Python 3.10 or newer.
Everything runs offline with the standard library.

```sh
python3 demo.py
python3 demo.py --audit my_run.jsonl
python3 -m unittest discover -s tests -v
```

The first command prints JSON. The second also creates a trace. Choose a fresh
filename each time. The final command checks the policy and example trace.
Amounts use integer USD cents, so 26000 means $260. Each case starts at $200.

## Compare the evidence

| Case | What happened | Final price |
|---|---|---:|
| at-limit | The $25 increase qualifies for automatic approval. | $225 |
| no-review | The $60 increase lacks approval. | $200 |
| self-review | The requesting agent tried to approve its own change. | $200 |
| wrong-price | The supervisor approved $250 for a $260 request. | $200 |
| wrong-booking | The supervisor approved another reservation. | $200 |
| wrong-action | The supervisor approved cancellation. | $200 |
| declined | The supervisor explicitly refused. | $200 |
| exact-review | The supervisor approved this exact $260 change. | $260 |

Open sample_audit.jsonl in a text editor. Search for **wrong-price**.
Compare proposed_cents in the request and review. Read the policy reason,
then check before_cents and after_cents in the result. Repeat for **exact-review**.
The reviewer is the same in both cases. Which evidence explains the two outcomes?

## Take it into a review

Ask the workflow owner to show the equivalent request, approval, decision and
downstream receipt for one sanitized example. Can you link them by transaction
and verify that the change took effect only after approval?

All actors, approvals and reservation updates are simulated. The program uses
fixed identities and an in-memory booking. It does not authenticate users,
prevent replay, protect logs from edits or contact a booking system.
The trace demonstrates local behavior only. It provides no assurance about a
live deployment.

[Clarity Foundry](https://clarityfoundry.online) · AI Access & Auditability Assessment
