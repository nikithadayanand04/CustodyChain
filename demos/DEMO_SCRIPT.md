# CustodyChain — 5-minute exhibition run

Before visitors arrive: `make setup && make seed`, then in two terminals `make run` and `make worker`.
Open <http://localhost:5050>. All seed logins use the password **Demo@123**.

| Time | Show | Say |
|---|---|---|
| 0:00 | Login page | "eSakshya and e-Malkhana *record* custody. We make the record itself trustworthy: the database enforces the rules, and any later change — even by the database administrator — is detected." |
| 0:30 | Sign in as **KA-IO-101** → item **#1** (Redmi phone) | Hash fingerprint (hover → full SHA-256), custody timeline drawing in, the approved correction shown on top of the original (never an edit), provenance tree phone → image → WhatsApp DB → lab report. |
| 1:15 | Terminal: `make demo-race` | Two transfers of one item at the same instant → exactly one succeeds. Then the lock table from `performance_schema.data_locks` while T1 holds the row: strict 2PL. |
| 2:00 | Terminal: `make demo-append-only` | Even **root** cannot rewrite or delete custody history — triggers refuse it; a second current holder is refused by a UNIQUE index on a generated column. |
| 2:30 | Terminal: `make demo-tamper` | Root drops the triggers, changes who held the item, puts them back. Sign in as **KA-AU-501**, open *Verify integrity*, pick the item → the blocks light up and stop on the changed row with expected vs found. |
| 3:30 | Terminal: `make demo-tamper-full` | The attacker also rewrites the MongoDB hash chain consistently. The chain check passes — but the **external anchor** printed on the court certificate does not. Show the QR on a certificate PDF (item #1 → Court → certificate). |
| 4:15 | `make demo-gps` while item **#20** page is open | Live GPS pings, a broken seal pulses red; press *Replay*. |
| 4:40 | (optional) `make demo-failover` | Kill the Mongo primary; election in seconds; the app keeps working. |
| 5:00 | Close | "Tamper-evident: we cannot stop a root user from changing data, but we can prove exactly what they changed." |

Reset between groups: `make setup && make seed` (about 20 seconds). The tamper demos restore the
original values themselves, so they can be repeated without a reset.

Other demos for questions: `make demo-deadlock` (InnoDB deadlock detection), `make demo-mapreduce`
(map → shuffle → reduce vs `$group`), `python tools/verify_offline.py` (court-side verification).
