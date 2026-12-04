"""Guarantee 1 — one current holder. Two transfers of the SAME item at the SAME instant:
exactly one succeeds (strict 2PL inside sp_transfer). Then we hold the lock open and
show the row locks in performance_schema.data_locks and the waiting transaction."""
import threading
import time

from _common import AMBER, RESET, bad, db, ok, officer_id, root_conn, step, title
from worker import ledger_worker


def pick_item():
    return db.query_one("SELECT c.evidence_id, c.custody_id, c.holder_officer_id, c.holder_name, e.description "
                        "FROM v_current_custody c JOIN v_evidence_overview e ON e.evidence_id = c.evidence_id "
                        "JOIN v_officers o ON o.officer_id = c.holder_officer_id "
                        "WHERE e.status = 'ACTIVE' AND o.role = 'CUSTODIAN' ORDER BY c.evidence_id LIMIT 1")


def main():
    title("Race: two simultaneous transfers of one item")
    item = pick_item()
    ev, holder = item["evidence_id"], item["holder_officer_id"]
    lakshmi, naveen, manju = officer_id("KA-CU-302"), officer_id("KA-IO-105"), officer_id("KA-CU-301")
    other_cust = lakshmi if holder != lakshmi else manju
    malkhana = db.query_one("SELECT unit_id FROM v_units WHERE unit_type = 'malkhana'")["unit_id"]
    cen = db.query_one("SELECT unit_id FROM v_officers WHERE officer_id = %s", (naveen,))["unit_id"]
    print(f"   item #{ev} ({item['description'][:50]}…) is held by {item['holder_name']}")
    step("T1 hands it to another custodian (STORAGE) while T2 hands it to a driver (TRANSPORT) — same instant")
    barrier, results = threading.Barrier(2), {}

    def attempt(name, to, unit, purpose):
        cn = db.connect("app")
        try:
            barrier.wait()
            t0 = time.perf_counter()
            db.call("sp_transfer", (holder, ev, holder, to, unit, purpose), cn=cn)
            results[name] = f"SUCCEEDED in {1000 * (time.perf_counter() - t0):.1f} ms"
        except db.DbError as exc:
            results[name] = f"REFUSED: {exc.msg}"
        finally:
            cn.close()

    ts = [threading.Thread(target=attempt, args=("T1", other_cust, malkhana, "STORAGE")),
          threading.Thread(target=attempt, args=("T2", naveen, cen, "TRANSPORT"))]
    [t.start() for t in ts]
    [t.join() for t in ts]
    for k in ("T1", "T2"):
        (ok if "SUCCEEDED" in results[k] else bad)(f"{k}: {results[k]}")
    winners = sum("SUCCEEDED" in r for r in results.values())
    open_count = db.query_one("SELECT COUNT(*) AS n FROM v_current_custody WHERE evidence_id = %s", (ev,))["n"]
    ok(f"exactly {winners} transfer succeeded; item #{ev} has {open_count} open custody record")

    # ---------------- show the locks ----------------
    title("Strict 2PL: the locks while T1 is inside the transfer")
    item = db.query_one("SELECT * FROM v_current_custody WHERE evidence_id = %s", (ev,))
    holder = item["holder_officer_id"]
    receiver = manju if holder != manju else lakshmi       # a valid receiver, so T2 only waits for the lock
    t1 = root_conn(autocommit=False)
    c1 = t1.cursor()
    step("T1: START TRANSACTION; SELECT … FROM evidence WHERE evidence_id = ? FOR UPDATE   (serialization point)")
    c1.execute("START TRANSACTION")
    c1.execute("SELECT evidence_id FROM evidence WHERE evidence_id = %s FOR UPDATE", (ev,))
    c1.fetchall()
    step("T1: SELECT … FROM custody_record WHERE open_evidence_id = ? FOR UPDATE")
    c1.execute("SELECT custody_id FROM custody_record WHERE open_evidence_id = %s FOR UPDATE", (ev,))
    c1.fetchall()

    waiting = {}

    def t2():
        cn = db.connect("app")
        t0 = time.perf_counter()
        try:
            db.call("sp_transfer", (holder, ev, holder, receiver, malkhana, "STORAGE"), cn=cn)
            waiting["r"] = "succeeded"
        except db.DbError as exc:
            waiting["r"] = f"refused ({exc.msg})"
        waiting["ms"] = 1000 * (time.perf_counter() - t0)
        cn.close()

    th = threading.Thread(target=t2)
    th.start()
    time.sleep(0.8)
    mon = root_conn()
    cur = mon.cursor(dictionary=True)
    cur.execute("SELECT ENGINE_TRANSACTION_ID AS trx, OBJECT_NAME AS tbl, INDEX_NAME AS idx, LOCK_TYPE AS type, "
                "LOCK_MODE AS mode, LOCK_STATUS AS status, LOCK_DATA AS data FROM performance_schema.data_locks "
                "WHERE OBJECT_SCHEMA = DATABASE() AND OBJECT_NAME IN ('evidence','custody_record') ORDER BY trx, tbl")
    rows = cur.fetchall()
    print(f"   {'trx':<16}{'table':<16}{'index':<14}{'type':<7}{'mode':<22}{'status':<9}data")
    for r in rows:
        color = AMBER if r["status"] == "WAITING" else ""
        print(f"   {color}{str(r['trx']):<16}{r['tbl']:<16}{str(r['idx']):<14}{r['type']:<7}{r['mode']:<22}"
              f"{r['status']:<9}{r['data']}{RESET}")
    cur.execute("SELECT COUNT(*) AS n FROM performance_schema.data_lock_waits")
    ok(f"{cur.fetchone()['n']} lock wait(s): T2 (sp_transfer) is blocked on T1's X lock on the evidence row")
    step("T1: ROLLBACK (releases all locks at once — the shrinking phase)")
    t1.rollback()
    th.join()
    ok(f"T2 then ran and {waiting['r']} after waiting {waiting['ms']:.0f} ms")
    t1.close()
    mon.close()
    ledger_worker.drain()


if __name__ == "__main__":
    main()
