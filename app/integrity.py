"""Tamper-evidence core: canonical JSON, the hash chain, external anchors and Verify.

The same canonical_json() is used by the ledger worker (to build hashes), by
verify() (to recompute them) and by tools/verify_offline.py (no database).
Top-level imports are standard-library only so the offline verifier can run
on a machine that has no database drivers.
"""
import datetime as dt
import decimal
import hashlib
import json
import re
from pathlib import Path

GENESIS = "0" * 64

# Columns copied into the ledger for each table (mirrors the JSON_OBJECT lists in
# db/mysql/02_triggers.sql) and how each table's primary key is rendered.
TABLE_COLUMNS = {
    "case_file": ["case_id", "unit_id", "fir_no", "title", "summary", "status", "registered_on", "lead_officer_id"],
    "evidence": ["evidence_id", "case_id", "item_no", "parent_evidence_id", "kind", "evidence_type", "title", "description",
                 "seized_by", "seized_at", "seizure_place", "sakshya_id", "malkhana_barcode", "sha256",
                 "enc_sha256", "storage_uri", "file_name", "file_size", "status"],
    "custody_record": ["custody_id", "evidence_id", "holder_officer_id", "unit_id", "purpose", "received_at",
                       "released_at", "prev_custody_id"],
    "seizure_witness": ["evidence_id", "officer_id", "signed_at"],
    "correction": ["correction_id", "target_table", "target_id", "field_name", "old_value", "new_value", "reason",
                   "requested_by", "approved_by", "status", "created_at", "decided_at"],
    "court_submission": ["submission_id", "evidence_id", "court_unit_id", "submitted_by", "submitted_at",
                         "certificate_sha256", "ledger_seq", "ledger_head_hash"],
    "key_share": ["evidence_id", "share_index", "holder_officer_id", "share_hash"],
    "physical_seal": ["evidence_id", "seal_no", "packaging", "condition_note", "recorded_by", "recorded_at"],
    "custody_ack": ["custody_id", "acknowledged_by", "acknowledged_at", "seal_intact", "note"],
    "integrity_check": ["check_id", "evidence_id", "scope", "result", "checks_passed", "checks_total", "ledger_seq",
                        "detail", "checked_by", "checked_at"],
}
TABLE_PK = {
    "case_file": ("case_id",), "evidence": ("evidence_id",), "custody_record": ("custody_id",),
    "seizure_witness": ("evidence_id", "officer_id"), "correction": ("correction_id",),
    "court_submission": ("submission_id",), "key_share": ("evidence_id", "share_index"),
    "physical_seal": ("evidence_id",), "custody_ack": ("custody_id",), "integrity_check": ("check_id",),
}

# "2026-01-05 10:22:01.123000" (MySQL JSON_OBJECT) or ISO "2026-01-05T10:22:01.123"
_DT_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}:\d{2})(?:\.(\d{1,6}))?$")


def _norm_dt_string(s):
    m = _DT_RE.match(s)
    if not m:
        return s
    frac = (m.group(3) or "").ljust(6, "0")[:3]
    return f"{m.group(1)}T{m.group(2)}.{frac}"


def normalize(value):
    """Map any value we may meet (MySQL, JSON, Mongo) onto one canonical JSON-safe form."""
    if isinstance(value, dict):
        return {str(k): normalize(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [normalize(v) for v in value]
    if isinstance(value, dt.datetime):
        if value.tzinfo is not None:
            value = value.astimezone(dt.timezone.utc).replace(tzinfo=None)
        return value.strftime("%Y-%m-%dT%H:%M:%S.") + f"{value.microsecond // 1000:03d}"
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, decimal.Decimal):
        return str(value.normalize()) if value == value.to_integral() else str(value)
    if isinstance(value, (bytes, bytearray)):
        return value.hex()
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, str):
        return _norm_dt_string(value)
    if value is None:
        return None
    return str(value)


def canonical_json(obj) -> str:
    """Sorted keys, no whitespace, normalized datetimes/decimals — byte-identical everywhere."""
    return json.dumps(normalize(obj), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def entry_hash(entry: dict) -> str:
    """hash = SHA256(prev_hash + canonical_json(entry without its own hash))."""
    body = {k: v for k, v in entry.items() if k not in ("hash", "_id")}
    return hashlib.sha256((entry["prev_hash"] + canonical_json(body)).encode("utf-8")).hexdigest()


def make_entry(seq, ts, table, op, pk, row, prev_hash):
    entry = {"seq": int(seq), "ts": normalize(ts), "table": table, "op": op, "pk": str(pk),
             "row": normalize(row), "prev_hash": prev_hash}
    entry["hash"] = entry_hash(entry)
    return entry


def pk_string(table, row):
    return ":".join(str(row[c]) for c in TABLE_PK[table])


# ---------------------------------------------------------------------------
# anchors (outside both databases)
# ---------------------------------------------------------------------------
def read_anchors(path: Path):
    path = Path(path)
    if not path.exists():
        return []
    out = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if line:
            out.append(json.loads(line))
    return out


def latest_anchor(path: Path):
    anchors = read_anchors(path)
    return anchors[-1] if anchors else None


# ---------------------------------------------------------------------------
# chain checks (pure functions — used online and offline)
# ---------------------------------------------------------------------------
def check_chain(entries):
    """Step 1: recompute every hash and every prev link. Returns (ok, failures, blocks)."""
    failures, blocks, prev = [], [], GENESIS
    for e in entries:
        expected = entry_hash(e)
        ok = True
        if e["prev_hash"] != prev:
            failures.append({"seq": e["seq"], "table": e["table"], "pk": e["pk"], "field": "prev_hash",
                             "expected": prev, "found": e["prev_hash"],
                             "message": f"Ledger block {e['seq']} does not link to the block before it"})
            ok = False
        if e["hash"] != expected:
            failures.append({"seq": e["seq"], "table": e["table"], "pk": e["pk"], "field": "hash",
                             "expected": expected, "found": e["hash"],
                             "message": f"Ledger block {e['seq']} content does not match its hash "
                                        f"({e['table']} {e['pk']} was altered inside the ledger)"})
            ok = False
        ev = e["row"].get("evidence_id") if isinstance(e.get("row"), dict) else None
        blocks.append({"seq": e["seq"], "hash": e["hash"], "table": e["table"], "pk": e["pk"], "ok": ok,
                       "ev": None if ev is None else str(ev)})
        prev = e["hash"]
    return not failures, failures, blocks


def check_anchors(entries, anchors):
    """Step 2: every external anchor (seq, head_hash) must match the ledger exactly."""
    by_seq = {e["seq"]: e for e in entries}
    head = entries[-1] if entries else None
    failures, notes = [], []
    if not anchors:
        notes.append("No external anchors recorded yet.")
    for a in anchors:
        e = by_seq.get(a["seq"])
        if e is None:
            failures.append({"seq": a["seq"], "table": "ledger", "pk": str(a["seq"]), "field": "seq",
                             "expected": a["head_hash"], "found": None,
                             "message": f"Anchored block {a['seq']} is missing from the ledger (ledger truncated or rewritten)"})
        elif e["hash"] != a["head_hash"]:
            failures.append({"seq": a["seq"], "table": e["table"], "pk": e["pk"], "field": "hash",
                             "expected": a["head_hash"], "found": e["hash"],
                             "message": f"Ledger block {a['seq']} differs from the hash anchored outside the "
                                        f"database at {a.get('ts', '?')} — the ledger was rewritten"})
    if anchors and head:
        last = anchors[-1]
        if head["seq"] > last["seq"]:
            notes.append(f"{head['seq'] - last['seq']} newest block(s) not yet anchored (worker anchors after each batch).")
    return not failures, failures, notes


# ---------------------------------------------------------------------------
# full Verify (online: MySQL + Mongo + files)
# ---------------------------------------------------------------------------
def _step(name, ok, detail, failures=None, notes=None):
    return {"name": name, "ok": ok, "detail": detail, "failures": failures or [], "notes": notes or []}


def load_ledger(mongo_db):
    return list(mongo_db.ledger.find({}, {"_id": 0}).sort("seq", 1))


def verify(evidence_id=None, mongo_db=None, mysql_cn=None, anchors_path=None, store=None):
    """Run all five checks. evidence_id=None verifies the whole system."""
    from . import config, db  # lazy: keeps this module importable offline

    mongo_db = mongo_db if mongo_db is not None else db.mongo("auditor")
    own_cn = mysql_cn is None
    mysql_cn = mysql_cn or db.connect("verifier")
    anchors_path = anchors_path or config.ANCHORS_PATH
    store = Path(store or config.EVIDENCE_STORE)
    try:
        cur = mysql_cn.cursor(dictionary=True)
        entries = load_ledger(mongo_db)
        anchors = read_anchors(anchors_path)
        steps = []

        # 1 — chain consistency
        ok1, f1, blocks = check_chain(entries)
        steps.append(_step("Ledger hash chain is internally consistent", ok1,
                           f"Recomputed {len(entries)} block hashes and links.", f1))

        # 2 — external anchors
        ok2, f2, notes2 = check_anchors(entries, anchors)
        steps.append(_step("Ledger matches the external anchors", ok2,
                           f"Checked {len(anchors)} anchors from {Path(anchors_path).name}.", f2, notes2))

        # scope of the row-level checks
        scope = _scope(cur, evidence_id)

        # 3 — current MySQL rows == latest ledger snapshot of each row
        snapshot = {}
        for e in entries:
            snapshot[(e["table"], e["pk"])] = e
        cur.execute("SELECT table_name, pk_value FROM ledger_outbox WHERE shipped_at IS NULL")
        pending = {(r["table_name"], r["pk_value"]) for r in cur.fetchall()}
        f3, notes3, checked = [], [], 0
        for table, rows in _current_rows(cur, scope).items():
            seen = set()
            for row in rows:
                pk = pk_string(table, row)
                seen.add(pk)
                checked += 1
                if (table, pk) in pending:
                    notes3.append(f"{table} {pk}: change waiting in outbox (worker not run yet)")
                    continue
                snap = snapshot.get((table, pk))
                if snap is None:
                    f3.append({"seq": None, "table": table, "pk": pk, "field": "*", "expected": "a ledger entry",
                               "found": "row exists only in MySQL",
                               "message": f"{table} {pk} was inserted directly into MySQL (no ledger entry)"})
                    continue
                for col, expected in snap["row"].items():
                    found = normalize(row.get(col))
                    if found != expected:
                        f3.append({"seq": snap["seq"], "table": table, "pk": pk, "field": col,
                                   "expected": expected, "found": found,
                                   "message": f"{table} {pk}.{col} was changed directly in MySQL "
                                              f"(ledger block {snap['seq']} says {expected!r}, MySQL has {found!r})"})
            for (t, pk), snap in snapshot.items():
                if t == table and pk not in seen and _in_scope(t, snap["row"], scope):
                    f3.append({"seq": snap["seq"], "table": t, "pk": pk, "field": "*", "expected": "row present",
                               "found": "row missing", "message": f"{t} {pk} was deleted from MySQL"})
        steps.append(_step("MySQL rows match their latest ledger snapshot", not f3,
                           f"Compared {checked} rows field by field.", f3, notes3[:5]))

        # 4 — encrypted files on disk
        f4, nfiles = [], 0
        cur.execute("SELECT evidence_id, storage_uri, enc_sha256 FROM evidence WHERE kind = 'DIGITAL'"
                    + (" AND evidence_id IN (%s)" % ",".join(["%s"] * len(scope["evidence"])) if scope["evidence"] else ""),
                    tuple(scope["evidence"]))
        for r in cur.fetchall():
            nfiles += 1
            path = store / r["storage_uri"]
            if not path.exists():
                f4.append({"seq": None, "table": "evidence", "pk": str(r["evidence_id"]), "field": "storage_uri",
                           "expected": r["storage_uri"], "found": "file missing",
                           "message": f"Encrypted file for evidence {r['evidence_id']} is missing"})
                continue
            h = sha256_file(path)
            if h != r["enc_sha256"]:
                f4.append({"seq": None, "table": "evidence", "pk": str(r["evidence_id"]), "field": "enc_sha256",
                           "expected": r["enc_sha256"], "found": h,
                           "message": f"Encrypted file for evidence {r['evidence_id']} was modified on disk"})
        steps.append(_step("Encrypted files match their recorded hashes", not f4,
                           f"Hashed {nfiles} encrypted file(s) without decrypting them.", f4))

        # 5 — custody chain shape
        f5 = custody_chain_failures(cur, scope["evidence"])
        steps.append(_step("Custody chains have no gaps or branches", not f5,
                           "Walked every custody chain in order.", f5))

        if evidence_id is not None:
            ev_pks = {str(x) for x in scope["evidence"]}
            blocks = [b for b in blocks if _block_concerns(b, entries, ev_pks)] or blocks[-12:]
        else:
            blocks = blocks[-40:]
        failed_seqs = {f["seq"] for s in steps for f in s["failures"] if f.get("seq") is not None}
        for b in blocks:
            if b["seq"] in failed_seqs:
                b["ok"] = False
        head = entries[-1] if entries else None
        return {
            "ok": all(s["ok"] for s in steps),
            "evidence_id": evidence_id,
            "steps": steps,
            "blocks": blocks,
            "head": {"seq": head["seq"], "hash": head["hash"]} if head else None,
            "anchor": anchors[-1] if anchors else None,
            "checked_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
    finally:
        if own_cn:
            mysql_cn.close()


def _block_concerns(block, entries, ev_pks):
    return block.get("ev") in ev_pks


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _scope(cur, evidence_id):
    if evidence_id is None:
        return {"all": True, "evidence": [], "custody": [], "case": []}
    cur.execute("SELECT case_id FROM evidence WHERE evidence_id = %s", (evidence_id,))
    r = cur.fetchone()
    cur.execute("SELECT custody_id FROM custody_record WHERE evidence_id = %s", (evidence_id,))
    custody = [x["custody_id"] for x in cur.fetchall()]
    return {"all": False, "evidence": [int(evidence_id)], "custody": custody, "case": [r["case_id"]] if r else []}


def _in_scope(table, row, scope):
    if scope["all"]:
        return True
    ev = scope["evidence"]
    if table == "case_file":
        return row.get("case_id") in scope["case"]
    if table == "correction":
        return ((row.get("target_table") == "evidence" and row.get("target_id") in ev)
                or (row.get("target_table") == "custody_record" and row.get("target_id") in scope["custody"]))
    if table == "custody_ack":
        return row.get("custody_id") in scope["custody"]
    return row.get("evidence_id") in ev


def _current_rows(cur, scope):
    out = {}
    for table, cols in TABLE_COLUMNS.items():
        sql = f"SELECT {', '.join(cols)} FROM {table}"
        params = ()
        if not scope["all"]:
            if table == "case_file":
                ids = scope["case"] or [-1]
                sql += " WHERE case_id IN (%s)" % ",".join(["%s"] * len(ids))
                params = tuple(ids)
            elif table == "custody_ack":
                cids = scope["custody"] or [-1]
                sql += " WHERE custody_id IN (%s)" % ",".join(["%s"] * len(cids))
                params = tuple(cids)
            elif table == "correction":
                cids = scope["custody"] or [-1]
                sql += (" WHERE (target_table = 'evidence' AND target_id = %s) OR (target_table = 'custody_record'"
                        " AND target_id IN (" + ",".join(["%s"] * len(cids)) + "))")
                params = (scope["evidence"][0], *cids)
            else:
                sql += " WHERE evidence_id = %s"
                params = (scope["evidence"][0],)
        cur.execute(sql, params)
        out[table] = cur.fetchall()
    return out


def custody_chain_failures(cur, evidence_ids):
    sql = ("SELECT cr.custody_id, cr.evidence_id, cr.prev_custody_id, cr.received_at, cr.released_at, e.status "
           "FROM custody_record cr JOIN evidence e ON e.evidence_id = cr.evidence_id")
    params = ()
    if evidence_ids:
        sql += " WHERE cr.evidence_id IN (%s)" % ",".join(["%s"] * len(evidence_ids))
        params = tuple(evidence_ids)
    cur.execute(sql + " ORDER BY cr.evidence_id, cr.received_at, cr.custody_id", params)
    chains = {}
    for r in cur.fetchall():
        chains.setdefault(r["evidence_id"], []).append(r)
    failures = []
    for ev, recs in chains.items():
        prev = None
        open_count = 0
        for r in recs:
            if r["released_at"] is None:
                open_count += 1
            if prev is None:
                if r["prev_custody_id"] is not None:
                    failures.append(_cf(ev, r, "prev_custody_id", None, r["prev_custody_id"],
                                        "first custody record should not have a predecessor"))
            else:
                if r["prev_custody_id"] != prev["custody_id"]:
                    failures.append(_cf(ev, r, "prev_custody_id", prev["custody_id"], r["prev_custody_id"],
                                        "chain link is broken or branched"))
                if prev["released_at"] != r["received_at"]:
                    failures.append(_cf(ev, r, "received_at", normalize(prev["released_at"]),
                                        normalize(r["received_at"]),
                                        "custody gap: received time differs from previous release time"))
            prev = r
        if open_count != 1 and recs[-1]["status"] != "DISPOSED":
            failures.append(_cf(ev, recs[-1], "released_at", "exactly one open record", f"{open_count} open",
                                "item must have exactly one current holder"))
    return failures


def _cf(ev, r, field, expected, found, why):
    return {"seq": None, "table": "custody_record", "pk": str(r["custody_id"]), "field": field,
            "expected": expected, "found": found, "message": f"Evidence {ev}, custody {r['custody_id']}: {why}"}
