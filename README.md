# CustodyChain

**Tamper-Evident Chain-of-Custody System for Digital Evidence using an Integrated MySQL–MongoDB Database**
RVCE · CD252IA Database Management Systems · Lab Part A

eSakshya (capture at the scene) and e-Malkhana (case-property storage) *record* custody. CustodyChain makes the
custody record itself *trustworthy and verifiable*:

1. **One current holder** — enforced by a UNIQUE index on a generated column and strict 2PL in `sp_transfer`; two simultaneous transfers → exactly one succeeds.
2. **Append-only history** — triggers refuse edits/deletes even for root; mistakes are fixed by approved correction entries.
3. **Provenance** — seized device → forensic image → extracted files → lab report, each SHA-256-hashed and linked to its parent.
4. **Tamper evidence** — every committed change is copied (transactional outbox) into a hash-chained ledger in MongoDB, anchored outside both databases and on every court certificate. Verify detects any direct edit, including by root.
5. **Full access log** — every view, transfer, download and refused attempt.

## Setup (≤ 10 commands)

Requirements: Python 3.10+, and either Docker (Docker Desktop on Windows/macOS) **or** a local MySQL 8.0 + MongoDB ≥ 6.0.

```bash
git clone <repo> custodychain && cd custodychain
```
```bash
make setup        # venv + deps, .env, keyFile, start MySQL + 3-node replica set, create schemas/users
```
```bash
make seed         # fictional Bengaluru data through the stored procedures (~15 s)
```
```bash
make worker       # terminal 1: ships the outbox into the ledger and writes anchors
```
```bash
make run          # terminal 2: http://localhost:5050
```
```bash
make test         # 82 tests against the real databases (incl. Playwright smoke test)
```

Windows (PowerShell, Docker Desktop): `.\make.ps1 setup`, `.\make.ps1 seed`, `.\make.ps1 worker`, `.\make.ps1 run`, `.\make.ps1 test`.

**No-Docker fallback:** set `DB_MODE=local` in `.env`. `scripts/local_db.sh start` runs MySQL on :3307 and three
`mongod`s on :27031–27033 from local binaries (Homebrew `mysql@8.0`; MongoDB from mongodb.com unpacked into
`.localdb/mongodb`, or any `mongod` on PATH), with data in `.localdb/`. Everything else is identical.
Playwright needs a browser once: `.venv/bin/python -m playwright install chromium`.

## Seed logins (password for all: `Demo@123`)

| Role | Badge | Name |
|---|---|---|
| Investigating Officer | `KA-IO-101` | Insp. Arjun Hegde (lead on most CEN cases) |
| Investigating Officer | `KA-IO-102`, `KA-IO-103`, `KA-IO-104`, `KA-IO-105` | SI Meera Nair, PSI Rohan Kulkarni, SI Fathima Begum, HC Naveen Kumar (driver) |
| Forensic Analyst | `KA-AN-201`, `KA-AN-202` | Dr. Sneha Iyer (FSL), Vikram Shetty (CID lab) |
| Malkhana Custodian | `KA-CU-301`, `KA-CU-302` | HC Manjunath Gowda, ASI Lakshmi Devi |
| Court Officer | `KA-CT-401`, `KA-CT-402` | Smt. Radha Krishnan, Sri Prakash Murthy |
| Administrator | `KA-ADM-001`, `KA-ADM-002` | Insp. Kavya Rao, Kiran Joshi |
| Auditor | `KA-AU-501`, `KA-AU-502` | Ananya Bhat, Suresh Patil |

Good starting points: item **#1** (phone → image → WhatsApp DB → report, in court), item **#8** (transport leg
with a broken seal), item **#20** (in transit now), item **#23** (sealed, awaiting a witness).

## Demo order (exhibition) — see `demos/DEMO_SCRIPT.md`

`make demo-race` → `make demo-append-only` → `make demo-tamper` → `make demo-tamper-full` → `make demo-gps`
→ `make demo-failover`; also `make demo-deadlock`, `make demo-mapreduce`. `make demo-all` runs everything and
records the output in `demos/OUTPUTS.md`.

## Layout

| Path | What |
|---|---|
| `db/mysql/01…05_*.sql` | schema, triggers, views, procedures, roles — each comment names the DBMS concept |
| `db/mongo/init.js`, `db/mongo/schema.py` | collections, validators, indexes, least-privilege roles |
| `app/` | Flask app (blueprints, auth/RBAC, crypto, integrity/Verify, PDFs, templates, static) |
| `worker/ledger_worker.py` | outbox → hash-chained ledger + anchors (crash-safe, idempotent) |
| `tools/verify_offline.py` | court-side verification of an exported ledger with no database |
| `demos/` | exhibition scripts, `DEMO_SCRIPT.md`, `OUTPUTS.md` |
| `docs/` | ER diagram, normalization, relational algebra, transactions, NoSQL design, syllabus mapping |
| `tests/` | pytest suite + Playwright tour; `screenshots/` holds every page per role |
| `DECISIONS.md` | design decisions and limitations, one line each |

## Independent verification (for a court)

```bash
python tools/export_ledger.py ledger.json
```
```bash
python tools/verify_offline.py ledger.json anchors/anchors.jsonl --anchor SEQ:HEAD_HASH
```

The `SEQ:HEAD_HASH` pair is printed (and QR-encoded) on every Section 63(4) certificate.
CustodyChain is **tamper-evident**: it cannot stop an administrator from changing data, but it
proves exactly what was changed.
