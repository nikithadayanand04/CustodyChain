"""Upgrades an EXISTING CustodyChain database to the v2 schema without losing data.

    python scripts/migrate.py

* adds evidence.title and case_file.summary when missing (existing rows keep NULL —
  nothing is invented for them; the UI falls back to the description);
* re-creates triggers, views and procedures (DROP … IF EXISTS + CREATE);
* creates the new append-only tables (physical_seal, custody_ack, integrity_check);
* adds evidence.item_no (item number inside its FIR) — existing items are numbered 1, 2, 3 …
  in registration order (evidence_id) with ROW_NUMBER() OVER (PARTITION BY case_id), then
  UNIQUE(case_id, item_no) and CHECK(item_no >= 1) are added;
* creates backup_run, the BACKUP_KEY in .env, the MongoDB cctv_metadata collection and the
  scheduler bot account LAB-SYS-SCHED;
* creates the DBMS Laboratory objects, roles and users, the schema catalog and the
  lab sandbox (LAB-0000);
* v3 classification: v_case_access is rebuilt from v_case_access_reason (adds station-level
  visibility for IOs), v_officers gains state/district, and the second district (Karnataka /
  Mysuru: a CEN station, a court, three officers and one FIR) is added through the stored
  procedures when it is missing — so it is ledgered like any other change.
Existing evidence, custody history, corrections, the ledger and the anchors are untouched,
and Verify still passes afterwards (old ledger snapshots simply do not contain the new columns).
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import secrets  # noqa: E402

from app import config, db  # noqa: E402
from scripts.setup import apply_sql_files, create_users, export_catalog, mysql_root  # noqa: E402

COLUMNS = [("evidence", "title", "VARCHAR(120) NULL AFTER evidence_type"),
           ("case_file", "summary", "VARCHAR(600) NULL AFTER title")]


def migrate():
    cn = mysql_root()
    cur = cn.cursor()
    cur.execute(f"USE `{config.MYSQL_DB}`")
    for table, col, ddl in COLUMNS:
        cur.execute("SELECT COUNT(*) FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s "
                    "AND COLUMN_NAME=%s", (config.MYSQL_DB, table, col))
        if not cur.fetchone()[0]:
            cur.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
            print(f"  added {table}.{col}")
    _item_no(cur)
    apply_sql_files(cur, ["02b_extensions.sql", "02_triggers.sql", "03_views.sql", "04_procedures.sql",
                          "06_lab.sql", "05_roles.sql"])
    create_users(cur)
    export_catalog(cur)
    cn.close()
    db.reset_clients()
    _backup_key()
    from db.mongo.schema import ensure_cctv
    ensure_cctv(db.mongo("root"), config.USER_SUFFIX)
    print("  MongoDB: cctv_metadata collection, validator and indexes ready")
    from scripts.lab import ensure_sandbox
    ensure_sandbox()
    _second_district()
    from worker import ledger_worker
    print(f"  ledger: {ledger_worker.drain()} new block(s) shipped")
    print("Migration complete — existing data preserved.")


def _item_no(cur):
    cur.execute("SELECT COUNT(*) FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=%s AND TABLE_NAME='evidence' "
                "AND COLUMN_NAME='item_no'", (config.MYSQL_DB,))
    if cur.fetchone()[0]:
        return
    cur.execute("ALTER TABLE evidence ADD COLUMN item_no INT NOT NULL DEFAULT 0 AFTER case_id")
    # Number existing items inside each FIR in registration order (window function).
    cur.execute("UPDATE evidence e JOIN (SELECT evidence_id, ROW_NUMBER() OVER (PARTITION BY case_id "
                "ORDER BY evidence_id) AS rn FROM evidence) r ON r.evidence_id = e.evidence_id SET e.item_no = r.rn")
    n = cur.rowcount
    cur.execute("ALTER TABLE evidence ADD UNIQUE KEY uq_ev_case_item (case_id, item_no), "
                "ADD CONSTRAINT ck_item_no CHECK (item_no >= 1)")
    print(f"  added evidence.item_no and numbered {n} existing item(s) per FIR")


def _second_district():
    """Adds Karnataka / Mysuru exactly as scripts/seed.py does, unless it already exists or the
    database has not been seeded (no Bengaluru officers to anchor it to)."""
    if db.query_one("SELECT 1 AS ok FROM v_jurisdictions WHERE district = 'Mysuru'"):
        return
    admin = db.query_one("SELECT officer_id FROM v_officers WHERE badge_no = 'KA-ADM-001'")
    analyst = db.query_one("SELECT officer_id FROM v_officers WHERE badge_no = 'KA-AN-202'")
    if not admin or not analyst:
        print("  second district skipped: run scripts/seed.py for the demo data first")
        return
    from scripts.seed import Seeder
    s = Seeder()
    s.admin = admin["officer_id"]
    s.o["vikram"] = analyst["officer_id"]
    s.cn.cursor().execute("SET timestamp = DEFAULT")
    c, items = s.mysuru(when=None)
    s.cn.cursor().execute("SET timestamp = DEFAULT")
    s.cn.close()
    print(f"  added district Karnataka / Mysuru: 2 units, 3 officers, {c['fir']} with items {items}")


def _backup_key():
    if len(config.BACKUP_KEY) == 64:
        return
    key = secrets.token_hex(32)
    env = ROOT / ".env"
    text = env.read_text() if env.exists() else ""
    env.write_text(text.rstrip("\n") + f"\n# AES-256 key for encrypted backups (app/backup.py) — keep it safe\nBACKUP_KEY={key}\n")
    config.BACKUP_KEY = key
    print("  created BACKUP_KEY in .env")


if __name__ == "__main__":
    migrate()
