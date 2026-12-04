"""DBMS Laboratory engine — every function here runs REAL statements and returns what the
database actually reported (row counts, errors, EXPLAIN ANALYZE output, lock tables, timings).

Writes are confined to the sandbox investigation LAB-0000 (hidden from normal lists) and go
through stored procedures as the application account. Reads that the application account is
not allowed to make (EXPLAIN ANALYZE on a table, InnoDB lock tables, row counts) use the
read-only `coc_lab_user`, which has no INSERT/UPDATE/DELETE privilege anywhere.
"""
import json
import re
import statistics
import threading
import time

from . import config, db, integrity

ACID_STEPS = [
    ("BEGIN", "START TRANSACTION;"),
    ("Insert evidence", "INSERT INTO evidence(case_id, kind, evidence_type, title, …) VALUES (LAB-0000, 'PHYSICAL', …);"),
    ("Insert custody record", "INSERT INTO custody_record(evidence_id, holder_officer_id, purpose, received_at) VALUES (…);"),
    ("Record seal metadata", "INSERT INTO physical_seal(evidence_id, seal_no, packaging, condition_note, …) VALUES (…);"),
    ("Insert audit event", "INSERT INTO access_log(officer_id, action, evidence_id, outcome) VALUES (…, 'LAB_ACID_TXN', …);"),
    ("COMMIT", "COMMIT;"),
]
CONSTRAINT_FAULTS = {1: "UNIQUE (malkhana_barcode) — re-uses an existing barcode",
                     2: "CHECK ck_times — released_at earlier than received_at",
                     3: "FOREIGN KEY fk_ps_off — recorded_by = -1 (no such officer)",
                     4: "ENUM outcome — 'MAYBE' is not a legal value (strict mode)"}


def lab_case_id():
    r = db.query_one("SELECT case_id FROM evidence WHERE title = 'Lab concurrency specimen' LIMIT 1", who="lab")
    if not r:
        raise LabError("The DBMS Laboratory sandbox is missing. Run: python scripts/lab.py")
    return r["case_id"]


class LabError(Exception):
    pass


def counts(case_id):
    """Row counts read on a separate connection (read-only lab account)."""
    q = lambda sql: db.query_one(sql, (case_id,), who="lab")["n"]  # noqa: E731
    return {
        "evidence": q("SELECT COUNT(*) AS n FROM evidence WHERE case_id = %s"),
        "custody_record": q("SELECT COUNT(*) AS n FROM custody_record cr JOIN evidence e ON e.evidence_id = "
                            "cr.evidence_id WHERE e.case_id = %s"),
        "physical_seal": q("SELECT COUNT(*) AS n FROM physical_seal ps JOIN evidence e ON e.evidence_id = "
                           "ps.evidence_id WHERE e.case_id = %s"),
        "access_log": q("SELECT COUNT(*) AS n FROM access_log a JOIN evidence e ON e.evidence_id = a.evidence_id "
                        "WHERE e.case_id = %s AND a.action = 'LAB_ACID_TXN'"),
        "ledger_outbox": db.query_one("SELECT COUNT(*) AS n FROM ledger_outbox", who="lab")["n"],
    }


# ---------------------------------------------------------------------------
# Module 01 — ACID
# ---------------------------------------------------------------------------
def acid(actor_id, fail_step=0, fail_kind="SIGNAL", hold_ms=1200):
    fail_step = max(0, min(int(fail_step or 0), 5))
    fail_kind = "CONSTRAINT" if fail_kind == "CONSTRAINT" and 1 <= fail_step <= 4 else "SIGNAL"
    case_id = lab_case_id()
    before = counts(case_id)
    out = {}

    def run():
        cn = db.connect("app")
        t0 = time.perf_counter()
        try:
            out["row"] = db.call_one("sp_lab_acid", (actor_id, fail_step, fail_kind, hold_ms), cn=cn)
        except db.DbError as exc:
            out["error"] = {"msg": exc.msg, "errno": exc.errno, "sqlstate": exc.sqlstate}
        finally:
            out["ms"] = round(1000 * (time.perf_counter() - t0), 1)
            cn.close()

    th = threading.Thread(target=run)
    th.start()
    time.sleep(min(hold_ms, 1200) / 2000)           # while the transaction is still open …
    during = counts(case_id)                        # … another connection looks at the same tables
    th.join()
    after = counts(case_id)
    steps = []
    for i, (label, sql) in enumerate(ACID_STEPS):
        if i == 0:
            state = "done"
        elif i == 5:
            state = "failed" if fail_step else "done"
        elif not fail_step or i < fail_step:
            state = "done"
        elif i == fail_step:
            state = "failed" if fail_kind == "CONSTRAINT" else "done-then-fail"
        else:
            state = "skipped"
        steps.append({"n": i, "label": label, "sql": sql, "state": state,
                      "fault": CONSTRAINT_FAULTS.get(i) if fail_kind == "CONSTRAINT" and i == fail_step else None})
    durable = None
    if "row" in out and out["row"]:
        ev = out["row"]["evidence_id"]
        fresh = db.connect("lab")       # a brand-new connection: committed data is visible to everyone
        cur = fresh.cursor(dictionary=True)
        cur.execute("SELECT evidence_id, title, status, seized_at FROM evidence WHERE evidence_id = %s", (ev,))
        durable = {"row": cur.fetchone()}
        cur.execute("SELECT outbox_id, table_name, op FROM ledger_outbox WHERE row_json->'$.evidence_id' = %s "
                    "ORDER BY outbox_id", (ev,))
        durable["outbox"] = cur.fetchall()
        fresh.close()
    return {"ok": "error" not in out, "fail_step": fail_step, "fail_kind": fail_kind,
            "steps": steps, "error": out.get("error"), "result": out.get("row"), "elapsed_ms": out.get("ms"),
            "counts": {"before": before, "during": during, "after": after}, "durable": durable,
            "hold_ms": hold_ms}


# ---------------------------------------------------------------------------
# Module 03 — indexing & EXPLAIN ANALYZE
# ---------------------------------------------------------------------------
_ACTUAL = re.compile(r"actual time=([\d.]+)\.\.([\d.]+) rows=(\d+)")


def _explain(sql, params):
    tree = list(db.query_one("EXPLAIN ANALYZE " + sql, params, who="lab").values())[0]
    plan = json.loads(list(db.query_one("EXPLAIN FORMAT=JSON " + sql, params, who="lab").values())[0])
    times = []
    for _ in range(7):
        t0 = time.perf_counter()
        db.query(sql, params, who="lab")
        times.append((time.perf_counter() - t0) * 1000)
    matches = _ACTUAL.findall(tree)
    table = plan.get("query_block", {}).get("table") or {}
    return {"sql": sql.replace("%s", str(params[0])) if params else sql, "tree": tree.strip(),
            "rows_examined": int(matches[-1][2]) if matches else None,
            "server_ms": float(matches[0][1]) if matches else None,
            "median_ms": round(statistics.median(times), 3), "runs_ms": [round(t, 3) for t in times],
            "access_type": table.get("access_type"), "key": table.get("key"),
            "possible_keys": table.get("possible_keys"), "estimated_rows": table.get("rows_examined_per_scan")}


def index_compare(officer_id=42):
    officer_id = max(1, min(int(officer_id or 42), 500))
    total = db.query_one("SELECT COUNT(*) AS n FROM lab_access_bench", who="lab")["n"]
    base = "SELECT COUNT(*), MAX(at) FROM lab_access_bench {hint} WHERE officer_id = %s"
    return {
        "table_rows": total,
        "indexed": _explain(base.format(hint="FORCE INDEX (ix_bench_officer_at)"), (officer_id,)),
        "full_scan": _explain(base.format(hint="IGNORE INDEX (ix_bench_officer_at)"), (officer_id,)),
        # composite index (officer_id, at): a filter on `at` alone cannot use it (leftmost-prefix rule)
        "prefix": _explain("SELECT COUNT(*) FROM lab_access_bench WHERE at BETWEEN '2026-03-15' AND '2026-03-16'", ()),
        "officer_id": officer_id,
    }


# ---------------------------------------------------------------------------
# Module 04 — concurrency control
# ---------------------------------------------------------------------------
def _bots():
    return {r["badge_no"]: r["officer_id"] for r in
            db.query("SELECT officer_id, badge_no FROM v_officers WHERE badge_no LIKE 'LAB-CU-%%'")}


def concurrency(actor_id):
    spec = db.query_one("SELECT evidence_id FROM evidence WHERE title = 'Lab concurrency specimen' LIMIT 1", who="lab")
    if not spec:
        raise LabError("The DBMS Laboratory sandbox is missing. Run: python scripts/lab.py")
    ev = spec["evidence_id"]
    bots = _bots()
    unit = db.query_one("SELECT unit_id FROM v_units WHERE unit_name = 'DBMS Laboratory (sandbox)'")["unit_id"]
    holder = db.query_one("SELECT holder_officer_id AS h FROM custody_record WHERE open_evidence_id = %s", (ev,),
                          who="lab")["h"]
    names = {v: k for k, v in bots.items()}
    others = [o for o in bots.values() if o != holder]
    t0 = time.perf_counter()
    stamp = lambda: round(1000 * (time.perf_counter() - t0), 1)  # noqa: E731
    events, results = [], {}

    # Phase A — T1 holds the row locks; T2's transfer must wait for them.
    def hold():
        cn = db.connect("app")
        events.append({"t": stamp(), "lane": "A", "kind": "begin", "text": "START TRANSACTION"})
        events.append({"t": stamp(), "lane": "A", "kind": "lock",
                       "text": "SELECT … FROM evidence … FOR UPDATE · SELECT … FROM custody_record … FOR UPDATE"})
        db.call("sp_lab_hold_lock", (actor_id, ev, 1500), cn=cn)
        events.append({"t": stamp(), "lane": "A", "kind": "commit", "text": "COMMIT — locks released"})
        cn.close()

    def transfer_b():
        time.sleep(0.25)
        cn = db.connect("app")
        events.append({"t": stamp(), "lane": "B", "kind": "begin",
                       "text": f"CALL sp_transfer({names[holder]} → {names[others[0]]})"})
        events.append({"t": stamp(), "lane": "B", "kind": "wait", "text": "requests X lock on the evidence row — WAITING"})
        try:
            db.call("sp_transfer", (holder, ev, holder, others[0], unit, "STORAGE"), cn=cn)
            events.append({"t": stamp(), "lane": "B", "kind": "commit", "text": "lock granted · holder re-read · COMMIT"})
            results["B"] = "committed"
        except db.DbError as exc:
            events.append({"t": stamp(), "lane": "B", "kind": "rollback", "text": exc.msg})
            results["B"] = exc.msg
        cn.close()

    ta, tb = threading.Thread(target=hold), threading.Thread(target=transfer_b)
    ta.start()
    tb.start()
    time.sleep(0.75)
    locks = db.query("SELECT ENGINE_TRANSACTION_ID AS trx, OBJECT_NAME AS tbl, INDEX_NAME AS idx, LOCK_TYPE AS type, "
                     "LOCK_MODE AS mode, LOCK_STATUS AS status, LOCK_DATA AS data FROM performance_schema.data_locks "
                     "WHERE OBJECT_SCHEMA = DATABASE() AND OBJECT_NAME IN ('evidence','custody_record') "
                     "ORDER BY trx, tbl", who="lab")
    waits = db.query_one("SELECT COUNT(*) AS n FROM performance_schema.data_lock_waits", who="lab")["n"]
    events.append({"t": stamp(), "lane": "M", "kind": "snapshot",
                   "text": f"performance_schema.data_locks: {len(locks)} lock(s), {waits} waiting"})
    ta.join()
    tb.join()

    # Phase B — two transfers of the same item at the same instant.
    holder2 = db.query_one("SELECT holder_officer_id AS h FROM custody_record WHERE open_evidence_id = %s", (ev,),
                           who="lab")["h"]
    targets = [o for o in bots.values() if o != holder2]
    barrier = threading.Barrier(2)
    race = []

    def racer(label, to):
        cn = db.connect("app")
        barrier.wait()
        t = time.perf_counter()
        try:
            db.call("sp_transfer", (holder2, ev, holder2, to, unit, "STORAGE"), cn=cn)
            race.append({"txn": label, "to": names[to], "outcome": "COMMITTED",
                         "ms": round(1000 * (time.perf_counter() - t), 2)})
        except db.DbError as exc:
            race.append({"txn": label, "to": names[to], "outcome": "REFUSED", "message": exc.msg,
                         "ms": round(1000 * (time.perf_counter() - t), 2)})
        cn.close()

    rs = [threading.Thread(target=racer, args=(lab, to)) for lab, to in zip(("T1", "T2"), targets)]
    [r.start() for r in rs]
    [r.join() for r in rs]
    open_rows = db.query_one("SELECT COUNT(*) AS n FROM custody_record WHERE open_evidence_id = %s", (ev,), who="lab")["n"]
    final = db.query_one("SELECT holder_officer_id AS h FROM custody_record WHERE open_evidence_id = %s", (ev,),
                         who="lab")["h"]
    return {"evidence_id": ev, "phase_a": {"events": sorted(events, key=lambda e: e["t"]), "locks": locks,
                                           "waits": waits, "result": results.get("B"),
                                           "from": names[holder], "to": names[others[0]]},
            "phase_b": {"from": names[holder2], "attempts": sorted(race, key=lambda r: r["txn"]),
                        "open_records": open_rows, "final_holder": names.get(final)}}


# ---------------------------------------------------------------------------
# Module 05 — audit trail & hash chain
# ---------------------------------------------------------------------------
def audit_chain(limit=14):
    led = db.mongo("auditor").ledger
    blocks = list(led.find({}, {"_id": 0, "seq": 1, "ts": 1, "table": 1, "op": 1, "pk": 1, "prev_hash": 1,
                                "hash": 1}).sort("seq", -1).limit(limit))
    blocks.reverse()
    for b in blocks:
        full = led.find_one({"seq": b["seq"]}, {"_id": 0})
        b["recomputed"] = integrity.entry_hash(full)
        b["matches"] = b["recomputed"] == b["hash"]
    events = db.query("SELECT log_id, officer_id, full_name, action, evidence_id, outcome, at FROM v_access_log "
                      "ORDER BY log_id DESC LIMIT 12")
    return {"blocks": blocks, "anchor": integrity.latest_anchor(config.ANCHORS_PATH), "events": events,
            "total_blocks": led.estimated_document_count()}


# ---------------------------------------------------------------------------
# Module 06 — security probes (each one is a real statement; the refusals are real errors)
# ---------------------------------------------------------------------------
def security_probes(actor_id):
    probes = [
        ("app", "Read a base table directly", "SELECT * FROM evidence LIMIT 1", "Refused: the app has no table privileges"),
        ("app", "Read the same data through a view", "SELECT COUNT(*) AS n FROM v_evidence_overview",
         "Allowed: SELECT is granted on views only"),
        ("app", "Change an officer's account directly", "UPDATE officer SET is_active = 0 WHERE officer_id = -1",
         "Refused: no UPDATE privilege"),
        ("worker", "Ledger worker edits an outbox payload", "UPDATE ledger_outbox SET table_name = 'x' WHERE outbox_id = -1",
         "Refused: column-level grant allows only shipped_at"),
        ("lab", "Read-only lab account tries to write", "DELETE FROM lab_access_bench WHERE bench_id = -1",
         "Refused: SELECT only"),
    ]
    out = []
    for who, label, sql, expect in probes:
        try:
            rows = db.query(sql, who=who)
            out.append({"account": config.MYSQL_USERS[who][0], "label": label, "sql": sql, "expect": expect,
                        "outcome": "ALLOWED", "detail": f"{len(rows)} row(s) returned" if rows is not None else "ok"})
        except db.DbError as exc:
            out.append({"account": config.MYSQL_USERS[who][0], "label": label, "sql": sql, "expect": expect,
                        "outcome": "REFUSED", "detail": f"ERROR {exc.errno}: {exc.msg}"})
    spec = db.query_one("SELECT evidence_id FROM evidence WHERE title = 'Lab concurrency specimen' LIMIT 1", who="lab")
    label = "Your account calls sp_transfer on an item you do not hold"
    receiver = db.query_one("SELECT officer_id FROM v_officers WHERE badge_no = 'LAB-CU-A'")["officer_id"]
    unit = db.query_one("SELECT unit_id FROM v_units WHERE unit_name = 'DBMS Laboratory (sandbox)'")["unit_id"]
    try:
        db.call("sp_transfer", (actor_id, spec["evidence_id"], actor_id, receiver, unit, "STORAGE"))
        out.append({"account": "you (via coc_app)", "label": label, "sql": "CALL sp_transfer(…)", "outcome": "ALLOWED",
                    "expect": "The procedure checks the caller itself", "detail": "unexpected"})
    except db.DbError as exc:
        out.append({"account": "you (via coc_app)", "label": label, "sql": f"CALL sp_transfer({actor_id}, …)",
                    "expect": "Refused inside the procedure (SQL SECURITY DEFINER + own permission check)",
                    "outcome": "REFUSED", "detail": f"SQLSTATE {exc.sqlstate}: {exc.msg}"})
    return out


def catalog():
    try:
        return json.loads(config.CATALOG_PATH.read_text())
    except FileNotFoundError:
        raise LabError("The schema catalog has not been generated. Run: python scripts/migrate.py") from None
