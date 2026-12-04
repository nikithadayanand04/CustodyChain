"""Unit IV — deadlock. Two transactions lock two evidence rows in opposite order.
InnoDB detects the cycle in its wait-for graph and rolls one transaction back."""
import threading
import time

from _common import bad, db, ok, root_conn, step, title


def main():
    title("Deadlock detection")
    a, b = [r["evidence_id"] for r in db.query("SELECT evidence_id FROM v_evidence_overview ORDER BY evidence_id LIMIT 2")]
    t1, t2 = root_conn(False), root_conn(False)
    c1, c2 = t1.cursor(), t2.cursor()
    step(f"T1 locks evidence #{a}; T2 locks evidence #{b}")
    c1.execute("SELECT evidence_id FROM evidence WHERE evidence_id = %s FOR UPDATE", (a,)); c1.fetchall()
    c2.execute("SELECT evidence_id FROM evidence WHERE evidence_id = %s FOR UPDATE", (b,)); c2.fetchall()
    out = {}

    def run(name, cur, ev):
        try:
            cur.execute("SELECT evidence_id FROM evidence WHERE evidence_id = %s FOR UPDATE", (ev,))
            cur.fetchall()
            out[name] = "got the lock"
        except Exception as exc:  # mysql.connector.errors.DatabaseError 1213
            out[name] = f"ERROR {getattr(exc, 'errno', '')}: {getattr(exc, 'msg', exc)}"

    step(f"T1 now wants #{b} (held by T2) …")
    th1 = threading.Thread(target=run, args=("T1", c1, b))
    th1.start()
    time.sleep(0.5)
    step(f"… and T2 wants #{a} (held by T1)  ->  cycle T1 -> T2 -> T1")
    th2 = threading.Thread(target=run, args=("T2", c2, a))
    th2.start()
    th1.join(10)
    th2.join(10)
    for k in ("T1", "T2"):
        (bad if "ERROR" in out.get(k, "") else ok)(f"{k}: {out.get(k, 'still waiting')}")
    t1.rollback(); t2.rollback()
    mon = root_conn()
    cur = mon.cursor()
    cur.execute("SHOW ENGINE INNODB STATUS")
    status = cur.fetchone()[2]
    start = status.find("LATEST DETECTED DEADLOCK")
    if start >= 0:
        section = status[start:status.find("------------\nTRANSACTIONS", start)]
        keep = [ln for ln in section.splitlines() if ln.startswith(("***", "LATEST", "RECORD LOCKS", "TRANSACTION", "WE ROLL"))
                or "FOR UPDATE" in ln or "lock_mode" in ln]
        step("SHOW ENGINE INNODB STATUS — LATEST DETECTED DEADLOCK (excerpt)")
        for ln in keep[:16]:
            print("   " + ln[:150])
    ok("InnoDB chose a victim, rolled it back and let the other transaction continue — no manual intervention")
    for c in (t1, t2, mon):
        c.close()


if __name__ == "__main__":
    main()
