# CustodyChain — how the website works, page by page

This guide explains every screen of the website, what each button does, and what happens in the
databases behind it. Read it top to bottom once; afterwards use §4 as a reference and §6 as a
hands-on tour with the seeded data.

Start everything with `scripts/local_db.sh start` (or `make setup` the first time), then `make worker`
and `make run`, and open <http://localhost:5050>. Every seed account uses the password **`Demo@123`**.

---

## 1. The big picture — what happens on every click

```
Browser ──► Flask route ──► login check + role check ──► actions/services ──► MySQL procedure or view
   ▲                         (403 + DENIED log if refused)                   └─► MongoDB (GPS, reports, sessions)
   └──────────── HTML page (Jinja template) or JSON (for the animated parts) ◄──┘
                                             │
                           MySQL trigger writes a copy into ledger_outbox (same transaction)
                                             │
                  ledger worker (separate program) ──► MongoDB hash-chained ledger ──► anchors file
```

Four rules shape everything you see:

1. **The website cannot touch tables.** Its MySQL account may only *call stored procedures* (to change
   things) and *read views* (to show things). Every procedure checks "who are you, and are you allowed?"
   itself, so the database refuses illegal actions even if the website had a bug.
2. **Nothing is ever edited or deleted.** Custody history only grows. Mistakes are fixed with a
   *correction* that another officer approves; the original stays visible underneath.
3. **Every change is copied into a tamper-evident ledger** (MongoDB), whose latest fingerprint is
   saved outside both databases and printed on court certificates. *Verify* compares all of these.
4. **Every view, transfer, download and refused attempt is logged** in `access_log`.

---

## 2. Signing in and sessions

**Page:** `/login` (the evidence-tape screen).

1. Enter a badge number (e.g. `KA-IO-101`) and password.
2. The server looks the badge up in the view `v_officer_auth` and checks the password against its
   **bcrypt** hash (the password itself is never stored).
3. Outcomes:
   - wrong password → "Badge number or password is incorrect… *N* attempts left before a 15-minute lock";
     procedure `sp_record_login` adds 1 to `failed_attempts`;
   - 5 failures in a row → the account is **locked for 15 minutes** (an ADMIN can unlock it);
   - deactivated account → "This account is deactivated…";
   - every failure is written to the access log as `LOGIN · DENIED`.
4. On success a random **session token** is stored in MongoDB (`sessions` collection) and only that token
   goes into your browser cookie (HttpOnly, SameSite=Lax).
5. **Idle timeout:** each request pushes the session's expiry 15 minutes forward. After 15 idle minutes
   MongoDB's TTL index deletes the session and you are sent back to the login page with
   "Your session ended after 15 minutes of inactivity".
6. **Sign out** (bottom of the sidebar) deletes the session document.

Every form carries a hidden **CSRF token**; a form submitted from another site is refused with
"Your form expired… Reload the page" and logged as `CSRF_REJECTED · DENIED`.

---

## 3. The screen layout (same on every page)

| Area | What it does |
|---|---|
| **Sidebar** (left) | Only the pages your role may open. Your name, role and badge at the bottom, plus *Sign out*. On a phone it slides in from the ☰ button. |
| **Top bar** | Page title · **Search box / Ctrl+K** opens the command palette · **moon/sun button** switches dark ↔ light theme (remembered in your browser). |
| **Toasts** (bottom-right) | Short success/error messages that fade out. |
| **Error pages** | 403 "Access denied" (explains which roles may open the page and says the attempt was logged), 404, 413 "File too large", 500. |

### Who can open what

| Page | IO | Analyst | Custodian | Court | Admin | Auditor |
|---|:-:|:-:|:-:|:-:|:-:|:-:|
| Dashboard, Search, Evidence detail* | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| Cases | ✔ | | | | ✔ | ✔ |
| Register seizure | ✔ | | | | | |
| Register derivative / Upload report | | ✔ | | | | |
| Corrections | ✔ | ✔ | ✔ | | ✔ | |
| Verify integrity | | | | ✔ | ✔ | ✔ |
| Reports | | | | | ✔ | ✔ |
| Audit log | | | | | | ✔ |
| Administration | | | | | ✔ | |

\* **Row-level access:** you only see items of cases you can access — the view `v_case_access` says who:
case team members and the lead, anyone who ever held one of the case's items, court officers of a court
the item was submitted to, and all ADMIN/AUDITOR accounts. Typing a URL for an item outside your cases
gives a 403 and a `VIEW · DENIED` log entry ("You are not on this item's case team…").

---

## 4. Every page in detail

### 4.1 Dashboard — `/`
Different for each role. All of it is read from views.

- **KPI tiles** (numbers count up when the page loads):
  - IO: cases you can see · items you hold · items awaiting a witness · corrections waiting for your decision
  - Analyst: jobs at your bench · items you hold · recent derivatives · items at labs
  - Custodian: items in your custody · items in transit · evidence count · pending corrections
  - Court: submissions to your court · items you hold · all submissions · open cases
  - Admin / Auditor: open cases · evidence items · in transit · refused attempts in the last 7 days
- **IO** also sees: *Sealed — waiting for a witness*, *Your cases* table, *Corrections to decide*.
- **Analyst**: *At your bench* (items you hold for ANALYSIS, hours at lab vs the lab's average, a *Derive* button).
- **Custodian**: *In your custody*, *Consignments in transit* (how long they have been on the road).
- **Court**: *Submitted to your court* with a *Verify* button per item.
- **Admin / Auditor**:
  - **Charts** — custody events per day (stacked by purpose), lab turnaround (average hours per lab),
    refused attempts per day;
  - **Ledger & anchors** — outbox size and how many entries are still waiting for the worker, the latest
    anchor (block number, time, hash fingerprint), replica-set name and current MongoDB primary;
  - **Alerts & refused attempts** feed (slides in) — DENIED events and broken-seal alerts;
  - **Suspicious access** — refused attempts per officer per day; 3 or more in a day is flagged red.

### 4.2 Cases — `/cases/` and `/cases/<id>`
- **List:** FIR number, title, station, sections of law, lead officer, item count, registration date, status
  (Open / Under trial / Closed). Click a row to open it.
- **Case detail:**
  - *Evidence* table — each item with its type icon, **hash fingerprint**, current holder and status;
  - *Provenance* — every device of the case with what was derived from it (see 4.4);
  - *Sections of law* (from `case_section`) and *Case team* (lead / member / analyst);
  - IOs get a **Register seizure** button pre-filled with this case.

### 4.3 Register seizure (wizard) — `/seizure/new` · IO only
A five-step wizard with a progress bar at the top.

| Step | What you do | What happens behind it |
|---|---|---|
| **1. Case** | Pick one of your open cases. | Only cases where you are lead or team member are listed. |
| **2. Item** | Kind (*Physical device* or *Digital file*), type (phone, laptop, HDD, USB, SIM / CCTV export, document…), seizure place, description, optional eSakshya capture ID and e-Malkhana barcode. | Checked in the browser (description ≥ 5 chars, place ≥ 3). |
| **3. Upload & hash** | Drag-and-drop the file (required for digital items; optional seizure photo/clip for physical items). Choose **five officers** who will each hold a key share. Press **Encrypt & register**. | Your browser computes the file's **SHA-256** (Web Crypto) before upload. The upload bar shows progress. The server checks type (pdf, jpg, png, mp4, zip, e01, dd, json, txt) and size (≤ 100 MB), hashes the file again, **refuses if the two hashes differ**, encrypts it with **AES-256-GCM** using a fresh random key, and saves `evidence_store/<random>.enc`. Then `sp_register_seizure` inserts the item as **SEALED_PENDING**; for a physical item it also creates the first custody record (purpose SEIZURE, holder = you). The key is split **3-of-5** (Shamir); only the *hashes* of the shares go into `key_share`. The "Server" hash row fills in and a green tick draws when both hashes match. |
| **4. Witness** | A second officer types **their own** badge and password. | The server checks that officer's password. `sp_add_witness` refuses if the witness is the seizing officer (trigger rule). `sp_activate_evidence` then moves the item to **ACTIVE** — a trigger refuses this if no witness exists. A wrong password shakes the box and explains the error. |
| **5. Key shares** | Hand out the five shares one at a time — **Copy** or **Download slip**, then *next holder*. | Each share is shown **once** and is never stored anywhere; when you move on it disappears. Any 3 shares can later decrypt the file; 2 cannot. |

If you leave after step 3, the item stays **Sealed** and appears on your dashboard. Any IO of the case can
open the item and use the **Witness signature** card to complete it (see 4.4).

### 4.4 Evidence detail — `/evidence/<id>`
The central page. Opening it writes a `VIEW · OK` log entry.

**Header:** item number and description, status badge (Sealed / Active / In court / Disposed), kind/type,
"derived from #N" link, and buttons depending on your role:
*Transfer* (current holder only) · *Register derivative* and *Upload report* (analysts) ·
*Verify* (court, auditor, admin) · *Chain-of-custody PDF* (everyone with access).

**Identity & hashes card**
- **Hash fingerprint** — the SHA-256 drawn as a 16-colour bar. Two different files always look different.
  Hover (or tap) to see a small identicon, the full 64-character hash and a *Copy hash* button.
- Second fingerprint: the hash of the *encrypted* file (Verify checks it without decrypting).
- Seized by/at, place, eSakshya ID, Malkhana barcode, witnesses with signing time.
- If a correction was **approved** for a field (e.g. seizure place), the old value is shown struck through,
  the corrected value in teal, and a "corrected #N" chip. The database row itself is never edited.

**Custody timeline** (physical items)
- One block per hand-over, oldest first: holder's initials and name, badge, unit, purpose
  (Seizure / Storage / Transport / Analysis / Court), received and released times, how long they held it.
- The amber links between blocks **draw in one after another** when the page opens.
- The current holder's block is outlined in amber with a *Current holder* badge.
- A **custody gap** (received time ≠ previous release time) shows as a red dashed link with a warning
  such as "Custody gap of 120 min before this hand-over". These come from the `LAG()` view `v_custody_gaps`.

**Transport map** (physical items)
- Every TRANSPORT leg's GPS route on a Bengaluru street map (needs internet for map tiles).
- The route **draws progressively**; points where the vehicle reported a **broken seal pulse red**.
- **Replay** re-runs the trip; the slider scrubs through it and shows the time of each ping.
- Below: number of legs and pings, and either "seal intact throughout" or "N pings report a broken seal".

**Provenance tree** — device → forensic image → extracted files → lab report, connected by drawn lines,
each node with its own fingerprint; the item you are looking at is highlighted. Click a node to open it.

**Forensic reports** — one entry per lab report: tool and version (Cellebrite, Autopsy, FTK, custom), date,
the tool-specific findings (different fields per tool), the report's fingerprint and a link to the report item.

**Access history** (IO, court, admin, auditor) — the last 50 log entries for this item: who, what, OK/Denied, detail.

**Right-hand column**
- **Current holder** — "You hold this item. Only you can hand it over." when it is you.
- **Witness signature** (sealed items, IOs of the case) — the second officer signs here; the page reloads as ACTIVE.
- **Key shares (3 of 5)** (digital items) — who holds share #1–#5 ("you" marks yours). IOs, analysts and court
  officers see three share boxes and **Decrypt & download** (see 4.7).
- **Court** — previous submissions (court, time, anchor block, anchor fingerprint, certificate link); IOs of the case
  can submit to a court here (see 4.8).
- **Corrections** — every correction for this item or its custody records with its status; IOs, analysts and
  custodians can **Request a correction** (see 4.11).

### 4.5 Transfer (hand-over) — button on the evidence page · current holder only
1. A dialog shows **you → receiver** with avatars.
2. Choose **Purpose**; the receiver list filters itself: Storage → custodians, Analysis → analysts,
   Court → court officers, Transport → anyone (e.g. a driver). The unit defaults to the receiver's posting
   (you may change it — the custody record keeps the unit *at that moment*).
3. **Review hand-over**, then **Confirm transfer**.
4. Behind it: `sp_transfer` locks the item's row (`SELECT … FOR UPDATE`), re-reads who holds it, refuses if
   it is not you, closes your record and opens the receiver's record linked to yours, all in one transaction.
5. **Success:** an evidence token **slides from your avatar to the receiver's**, the receiver's avatar pops,
   "Handed over to …" appears and the timeline below **appends the new block** without reloading the page.
6. **Refused:** the dialog **shakes** and shows the reason, e.g. "Only the current holder can transfer"
   (someone moved it first), "Receiver role does not match purpose…", "Item must be ACTIVE…". The refusal is
   logged as `TRANSFER · DENIED` in a separate transaction (a log written inside the rolled-back transfer would vanish).

### 4.6 Register derivative / Upload report — analysts
- **Register derivative** (`/evidence/<id>/derive`): type (forensic image, extracted file, video export),
  description, drop the file, choose 5 share holders → *Encrypt & register*. The browser hash is compared with
  the server's; the new item is linked to its parent forever (`parent_evidence_id` is a frozen column) and
  appears in the provenance tree. Then hand out the shares as in the wizard.
- **Upload report** (`/evidence/<id>/report`): pick the tool — the findings box fills with that tool's template
  (a JSON object you can edit) — enter the version, drop the signed report, choose share holders. The report file
  becomes a hashed, encrypted "document" item under the analysed item; the findings are stored in MongoDB
  (`forensic_reports`) and shown on the evidence page. Invalid JSON is rejected with a clear message.

### 4.7 Decrypt & download — evidence page, digital items · IO, analyst, court
1. Paste **three** shares (format `CC-<item>-<n>-<64 hex characters>`) from three different holders.
2. A confirm dialog reminds you the download is logged.
3. The server checks each share's format, that it belongs to this item, and that its SHA-256 equals the stored
   `share_hash`. A wrong share is refused: "Share 2 (holder #3) does not match the hash recorded at seizure".
4. The key is rebuilt **in memory only**, the file is decrypted (AES-GCM also proves the file was not altered),
   its SHA-256 is compared with the one recorded at seizure, and the file downloads.
5. Logged as `DOWNLOAD · OK` (or `DENIED` with the reason). Custodians and auditors cannot decrypt even with shares.

> Demo shares for the seeded files are in `seed_output/demo_shares.json` (demo only — real shares are never stored).

### 4.8 Court submission and certificates — evidence page · IO of the case
1. Choose the court; optionally attach a **signed** certificate PDF; press *Submit to court* and confirm.
2. The website reads the **latest anchor** (block number + head hash) from `anchors/anchors.jsonl`. If the worker
   has not anchored yet it refuses: "The ledger worker has not anchored the ledger yet. Start it (make worker) and retry."
3. Without an uploaded file it **generates** a *Certificate under Section 63(4)(c), Bharatiya Sakshya Adhiniyam*
   (Part A filled in: item, file, hash value; Part B for the expert) with the anchor printed as text **and a QR code**.
4. `sp_submit_to_court` stores the certificate's SHA-256 and the anchor, marks the item **In court** and the case
   **Under trial**.
5. **Section 63(4) certificate** link (in the Court card) downloads that exact PDF.
6. **Chain-of-custody PDF** (header button): item details, hashes, the full custody table, witnesses, provenance,
   approved corrections, court submissions and the current anchor with QR.

### 4.9 Search and the command palette
- **Search** (`/search/`): keyword (matches description, FIR, case title, eSakshya ID, barcode, hash),
  case, type, status, seized from/to dates, sort (seized date, item no., FIR, type, status) and order.
  Results update **as you type** (htmx) with skeleton loaders, 15 per page with Previous/Next.
  All filtering runs in `sp_search_evidence`, which builds the SQL dynamically but passes every value as a
  bound parameter (`EXECUTE … USING`), so typing `' OR 1=1 --` simply finds nothing.
- **Ctrl+K palette** (or the search box in the top bar): type a page name, an item number like `#12`, or any text.
  ↑/↓ to move, Enter to open, Esc to close. It only ever shows items and cases you are allowed to see.

### 4.10 Verify integrity — `/verify/` · court, auditor, admin
1. Choose **one item** or **Whole system** (court officers only see items submitted to their court).
2. Press **Run verification**. The right-hand panel shows ledger blocks; they **light up green one by one**,
   then the five checks tick in sequence (about 1.5 s in total).
3. The five checks:

| # | Check | Fails when… |
|---|---|---|
| 1 | Ledger hash chain is internally consistent | a ledger block in MongoDB was edited (its hash no longer matches its content or the previous block) |
| 2 | Ledger matches the external anchors | the ledger was rewritten — even consistently — because the hashes no longer match `anchors.jsonl` / the certificates |
| 3 | MySQL rows match their latest ledger snapshot | someone changed or deleted a row directly in MySQL, or inserted one without a ledger entry |
| 4 | Encrypted files match their recorded hashes | an `.enc` file was modified or deleted on disk |
| 5 | Custody chains have no gaps or branches | a chain has a time gap, a broken/branched link, or not exactly one current holder |

4. **On failure** the animation **stops on the offending block, which pulses red**; the failing step expands
   with the exact table, row, field and ledger sequence number, and an **Expected (ledger/anchor)** vs **Found** panel.
5. The verdict banner says "All checks passed…" or "Tampering detected…". Every run is logged as `VERIFY`.
6. The *External anchor* card shows the anchor Verify compared against.

### 4.11 Corrections — `/corrections/`
- **Request** (from an evidence page): choose the record (the item or one of its custody records), the field
  (only a fixed list: description, seizure place, seized at, eSakshya ID, barcode; received/released time,
  purpose), the correct value and a reason (≥ 10 characters). It is stored as PENDING with the current value
  copied as "old value".
- **Decide** (`/corrections/` inbox): the **case's lead officer** (or an admin) presses Approve or Reject after a
  confirm dialog. You **cannot approve your own request** — the database itself refuses (CHECK constraint and
  procedure), and a correction can be decided only once.
- Approved values appear on the evidence page and in the PDF on top of the original, never replacing it.
- The page also lists *Your requests* and *Recently decided by you*.

### 4.12 Reports — `/reports/` · admin, auditor
Each panel names the view behind it:
- custody events per day and refused attempts per day (charts);
- **Lab turnaround** (`v_lab_turnaround`, window functions `RANK()`/`AVG() OVER`) — slowest jobs, hours, lab average, "running";
- **Items per custodian** (holding now / ever held);
- **Custody gaps** (`v_custody_gaps`, `LAG()`);
- **Suspicious access** (refused attempts per officer per day);
- **Ledger outbox** — entries still waiting for the worker (empty = everything is in the ledger).

### 4.13 Audit log — `/audit/` · auditor
- Every access-log row: time, officer and badge, action, item, OK/Denied, detail, IP address.
- Filters (officer, action prefix such as `TRANSFER`, outcome, item number, date range) update the table live.
- **Export CSV** — the filtered rows as a spreadsheet.
- **Export ledger (offline verify)** — the whole MongoDB ledger as JSON. A court can check it on its own laptop:
  `python tools/verify_offline.py ledger.json anchors.jsonl --anchor SEQ:HASH` (SEQ:HASH from a certificate).

### 4.14 Administration — `/admin/` · admin
- **Officers:** list with role, unit and status (Active / Locked / Inactive); *Deactivate*, *Activate* or *Unlock*.
  **New officer** form (badge, role, name, designation, unit, initial password — at least 8 characters with a
  capital letter and a digit; stored only as a bcrypt hash).
- **Units** (station, cyber cell, malkhana, FSL, court) and **Jurisdictions** (state + district) — add new ones.
- **Transport vehicles:** register a vehicle → its **API key is shown once** (only its SHA-256 is stored);
  the vehicle's GPS tracker uses it to post pings.
- Duplicate badges/units/registrations are refused with a readable message.

---

## 5. Things that happen without a page

| What | How it works |
|---|---|
| **Ledger worker** (`make worker`) | Every second it reads new rows from `ledger_outbox` in order, appends each to MongoDB as a hash-chained block (`hash = SHA-256(previous hash + entry)`, written to a majority of replicas), marks the row shipped and, after each batch, appends `{seq, head_hash, ts}` to `anchors/anchors.jsonl`. If it crashes mid-batch, the next run recognises blocks it already wrote. If it is not running, pages still work but the dashboard shows entries "pending", Verify notes "waiting in outbox", and court submission asks you to start it. |
| **GPS pings** (`POST /api/transport`) | A vehicle sends `custody_id, lat, lng, time, seal_intact` with its `X-API-Key`. Accepted only for an **open TRANSPORT** custody leg. Points go into one MongoDB document per leg per hour (max 60). A broken seal creates a `SEAL_BROKEN` alert. Try it: `make demo-gps` while item #20 is open. |
| **MongoDB failover** | Three MongoDB servers form a replica set; if the primary dies another is elected in seconds and the site keeps working (`make demo-failover`). |
| **JSON endpoints** | `/api/chain/<id>`, `/api/search`, `/api/verify/<id>`, `/api/transfer`, `/api/seizure`, `/api/transport` — the same rules and logging as the pages; the animated parts of the site use them. |

---

## 6. A guided tour with the seeded data

Follow one phone from seizure to court, then break something and catch it.

1. **IO view** — sign in as `KA-IO-101` (Insp. Arjun Hegde).
   Dashboard → *Your cases* → **CEN-112/2026 UPI collect-request fraud** → item **#1 Redmi Note 12**.
   Notice the corrected seizure place, the 8-block timeline (seizure → transport → malkhana → transport → FSL →
   transport → malkhana → court), the transport map, and the provenance tree #1 → #5 image → #6 WhatsApp DB, #7 report.
2. **Sealed item** — sign in as `KA-IO-103` (PSI Rohan Kulkarni) → item **#23 Nokia 105** → *Witness signature*:
   sign as `KA-IO-104` / `Demo@123`. The item becomes Active. (Signing as `KA-IO-103` himself is refused.)
3. **Transfer** — as `KA-CU-301` (HC Manjunath Gowda, malkhana) open item **#2 Airtel SIM** → *Transfer* →
   Purpose *Storage* → receiver ASI Lakshmi Devi → Confirm. Watch the hand-over animation and the new block.
   To see a refusal, open the item in two tabs, transfer it in one, then try again in the other: the dialog
   shakes with "Only the current holder can transfer".
4. **Decrypt** — as `KA-IO-101`, open item **#4 Bank statement**, paste three shares for item 4 from
   `seed_output/demo_shares.json`, Decrypt & download. Change one character of a share to see the refusal.
5. **Live GPS** — open item **#20** (in transit) and run `make demo-gps` in a terminal; press *Replay*.
6. **Court view** — `KA-CT-401` → dashboard lists items submitted to the court → *Verify* item #1 → all green.
   Open the item's *Section 63(4) certificate* and look at the anchor and QR code.
7. **Catch tampering** — in a terminal run `make demo-tamper` (it pauses after tampering). As `KA-AU-501` open
   *Verify integrity*, pick the item it names, run it: the blocks stop on red and the diff shows who the ledger
   says held the item vs what MySQL now says. Press Enter in the terminal to restore. Repeat with
   `make demo-tamper-full` — now check 1 passes but **check 2 (anchors)** fails.
8. **Audit** — still as `KA-AU-501`: *Audit log*, filter Outcome = Denied — you will see your own test refusals.
   *Reports* shows gaps, turnaround and suspicious access.
9. **Admin** — `KA-ADM-001`: dashboard (charts, ledger/anchor, replica set), *Administration* to add an officer
   or register a vehicle.

To start again from the original seed: `make setup && make seed` (or `python scripts/setup.py && python scripts/seed.py`).

---

## 7. Common messages and what to do

| Message | Meaning / fix |
|---|---|
| "Only the current holder can transfer" | Someone else holds the item now (maybe a simultaneous transfer won). Reload the page. |
| "Receiver role does not match purpose…" | Storage → custodian, Analysis → analyst, Court → court officer. |
| "Item must be ACTIVE (witnessed and unsealed) before it can move." | Get the witness signature first. |
| "The seizing officer cannot witness their own seizure" | A different officer must sign. |
| "You cannot approve your own correction…" | Another officer (the case lead) must decide it. |
| "The file changed during upload (browser and server hashes differ)" | Upload the file again. |
| "Share N … does not match the hash recorded at seizure" | That holder's share was mistyped or belongs to another item. |
| "The ledger worker has not anchored…" | Run `make worker`, wait a few seconds, retry. |
| "Your session ended after 15 minutes of inactivity" | Sign in again. |
| "Too many failed attempts — this account is locked until HH:MM" | Wait 15 minutes or ask an admin to unlock. |
