# Running and demonstrating CustodyChain from VS Code

Passwords for every badge are in `WEBSITE_GUIDE.md` (section 6).

## A. Start everything (one shortcut)

1. Open VS Code → **File → Open Folder… → Desktop/DBMS** (already open if Claude opened it).
   If asked "Do you trust the authors?", click **Yes, I trust**.
2. Everything starts automatically when the folder opens (allow automatic tasks if asked). Otherwise press **Cmd + Shift + B** → task **START DEMO (everything)**:
   - terminal 1: starts MySQL (port 3307) and the 3-node MongoDB replica set
   - terminal 2: starts the website — wait for `Running on http://127.0.0.1:5050`
   - terminal 3: starts the ledger worker (ships custody entries to the MongoDB hash chain)
   - terminal 4: live ledger view — MySQL custody rows, ledger_outbox, MongoDB ledger blocks (MATCH) and anchors, refreshed every 2 s

   For a full database snapshot (all tables, row counts, collections): **Run Task → Show databases & ledger (snapshot)**.
3. **Cmd + click** the link `http://127.0.0.1:5050` in terminal 2 (or open it in Chrome).
   Zoom the browser to ~90% for the projector.

Other tasks are under **Terminal → Run Task…**:
`Demo: live GPS (item #20)`, `Demo: tamper detection (run last)`, `Reset demo data (re-seed)`,
`Run tests`, `Stop databases`.

Alternative (debug mode): **Run and Debug** panel (Cmd + Shift + D) → choose
**CustodyChain: website + worker** → green ▶. Use either this *or* Cmd+Shift+B, not both (same port).

## B. Demo script (10–12 min)

| # | Sign in as | Do this | Say this |
|---|---|---|---|
| 1 | `KA-IO-101` | Show a wrong password being refused, then sign in | bcrypt hashes; lockout done by a stored procedure |
| 2 | — | **Investigation Desk** (home) | Each role sees only its rows; built from SQL views |
| 3 | — | **Evidence Vault → EV-0001** → tabs Chain of custody, Transport → **Verify now** | Physical items: seal + custody chain; digital files also get SHA-256 |
| 4 | — | **Register Evidence** wizard, walk to the Review step | Submitting runs one atomic transaction (all rows or none) |
| 5 | `KA-IO-103` | Item **#23 Nokia 105** → *Witness signature* as `KA-IO-104` → item becomes Active | Maker ≠ checker is enforced by the database |
| 6 | `KA-CU-301` | Item **#2 Airtel SIM** → *Transfer* → confirm; receiver acknowledges | Row locking stops double transfer; custody rows are append-only |
| 7 | — | **Chain of Custody** network | Officers = nodes, hand-overs = arrows |
| 8 | any | **DBMS Lab** → 01 ACID (inject fault → rollback), 07 Concurrency (one winner), 08 NoSQL console, 04 Normalisation | Real experiments on live MySQL/MongoDB, written to sandbox case LAB-0000 |
| 9 | `KA-CT-401` | Court view → item #1 → *Verify* → all green | Court sees a tamper-evident history |
| 10 | `KA-AU-501` | *Verify integrity* (blocks light up) → *Audit log*, filter Outcome = Denied | Every access is logged, including refusals |
| 11 | `KA-ADM-001` | Dashboard charts, replica-set status, Administration (backup, scheduler) | Roles/GRANTs, backups, nightly verification |
| 12 | `KA-AU-501` | *Optional finale:* run task **Demo: tamper detection**, then Verify the item it names → red block + diff | Tampering is detected, not prevented — tamper-evident |

## C. After the demo

- Steps 4–6 and 12 change data. To restore the original seed: **Run Task → Reset demo data (re-seed)**.
- Stop: click the 🗑 on terminals 2 and 3, then **Run Task → Stop databases**.

## If something goes wrong

| Message | Fix |
|---|---|
| "Address already in use" / port 5050 | Another copy is running — close the old terminal (🗑) and start again |
| "The ledger worker has not anchored…" | Make sure terminal 3 is running; wait a few seconds; retry |
| Database connection error | Run **Run Task → 1. Start databases**, wait 10 s, reload the page |
