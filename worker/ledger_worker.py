"""Ledger worker — ships the MySQL transactional outbox into the MongoDB hash chain.

    python worker/ledger_worker.py          # run forever (poll every second)
    python worker/ledger_worker.py --once   # ship what is pending and exit

Safe to crash and restart at any point:
  * ledger.seq has a UNIQUE index and seq = outbox_id, so a row appended to Mongo
    but not yet marked shipped in MySQL is recognised on restart and only marked;
  * the next hash always links to the current head stored in Mongo itself.
After every batch that appended something, the new head is anchored OUTSIDE both
databases in anchors/anchors.jsonl (and printed on certificates).

Ordering: auto-increment ids are handed out at INSERT time, but transactions can
commit in a different order, and rolled-back transactions leave holes. A hole
just after the head is therefore waited for (GAP_GRACE seconds) before it is
treated as a rollback and skipped, so the chain is always in seq order.
"""
import argparse
import datetime as dt
import json
import logging
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pymongo import DESCENDING, WriteConcern  # noqa: E402
from pymongo.errors import DuplicateKeyError  # noqa: E402

from app import config, db  # noqa: E402
from app.integrity import GENESIS, make_entry  # noqa: E402

log = logging.getLogger("ledger_worker")
GAP_GRACE = float(os.environ.get("LEDGER_GAP_GRACE", "5"))
_gap_first_seen = {}


def ledger_collection():
    return db.mongo("ledger").get_collection("ledger", write_concern=WriteConcern("majority", wtimeout=10000))


def current_head(ledger):
    doc = ledger.find_one({}, {"_id": 0, "seq": 1, "hash": 1}, sort=[("seq", DESCENDING)])
    return (doc["seq"], doc["hash"]) if doc else (0, GENESIS)


def write_anchor(seq, head_hash, path=None):
    path = Path(path or config.ANCHORS_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps({"seq": seq, "head_hash": head_hash,
                       "ts": dt.datetime.now().strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3]})
    with open(path, "a") as fh:
        fh.write(line + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def mark_shipped(cn, outbox_id):
    cur = cn.cursor()
    cur.execute("UPDATE ledger_outbox SET shipped_at = NOW(3) WHERE outbox_id = %s AND shipped_at IS NULL",
                (outbox_id,))
    cur.close()


def ship_once(batch=500, crash_after_append=None):
    """Ship pending outbox rows in order. Returns the number of new ledger entries.

    crash_after_append (tests only): raise right after the n-th Mongo append,
    before the outbox row is marked shipped — simulates a worker killed mid-batch.
    """
    ledger = ledger_collection()
    cn = db.connect("worker")
    appended = 0
    try:
        cur = cn.cursor(dictionary=True)
        cur.execute("SELECT outbox_id, table_name, op, pk_value, row_json, created_at FROM ledger_outbox "
                    "WHERE shipped_at IS NULL ORDER BY outbox_id LIMIT %s", (batch,))
        rows = cur.fetchall()
        cur.close()
        head_seq, head_hash = current_head(ledger)
        for r in rows:
            seq = int(r["outbox_id"])
            if ledger.find_one({"seq": seq}, {"_id": 1}):
                mark_shipped(cn, seq)          # appended before a crash: just acknowledge
                continue
            if seq < head_seq:
                log.critical("outbox row %s committed after the ledger moved past it (head %s); "
                             "left unshipped for manual review", seq, head_seq)
                continue
            if seq != head_seq + 1:
                first = _gap_first_seen.setdefault(head_seq + 1, time.monotonic())
                if time.monotonic() - first < GAP_GRACE:
                    break                       # an earlier transaction may still commit
            _gap_first_seen.clear()
            row = json.loads(r["row_json"]) if isinstance(r["row_json"], (str, bytes)) else r["row_json"]
            entry = make_entry(seq, r["created_at"], r["table_name"], r["op"], r["pk_value"], row, head_hash)
            try:
                ledger.insert_one(dict(entry))
            except DuplicateKeyError:
                mark_shipped(cn, seq)
                continue
            appended += 1
            if crash_after_append is not None and appended >= crash_after_append:
                raise RuntimeError("simulated crash after Mongo append, before marking shipped")
            mark_shipped(cn, seq)
            head_seq, head_hash = seq, entry["hash"]
        if appended:
            write_anchor(head_seq, head_hash)
        return appended
    finally:
        cn.close()


def pending_count():
    cn = db.connect("worker")
    try:
        cur = cn.cursor()
        cur.execute("SELECT COUNT(*) FROM ledger_outbox WHERE shipped_at IS NULL")
        return cur.fetchone()[0]
    finally:
        cn.close()


def drain(max_wait=None):
    """Ship until the outbox is empty (waiting out rollback holes). Used by seed, demos, tests."""
    deadline = time.monotonic() + (GAP_GRACE + 5 if max_wait is None else max_wait)
    total = 0
    while True:
        n = ship_once()
        total += n
        if pending_count() == 0 or (n == 0 and time.monotonic() > deadline):
            return total
        if n == 0:
            time.sleep(0.2)


def run_forever(poll=1.0, schedule=True):
    log.info("ledger worker started (db=%s, anchors=%s)", config.MYSQL_DB, config.ANCHORS_PATH)
    if schedule:   # nightly whole-system verification + encrypted backup (app/scheduler.py)
        try:
            from app import scheduler
            scheduler.start()
        except Exception as exc:   # the ledger must keep shipping even if the scheduler cannot start
            log.error("scheduler not started: %s", exc)
    while True:
        try:
            n = ship_once()
            if n:
                log.info("appended %d ledger entries", n)
        except Exception as exc:  # keep running; the next poll retries idempotently
            log.error("ship failed: %s", exc)
            time.sleep(3)
        time.sleep(poll)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--no-schedule", action="store_true", help="do not run the nightly verify/backup jobs")
    args = ap.parse_args()
    if args.once:
        print(f"appended {drain()} ledger entries")
    else:
        run_forever(schedule=not args.no_schedule)
