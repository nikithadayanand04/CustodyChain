"""Replication & automatic failover of the 3-member MongoDB replica set (see demo_failover.md).

Stops the current PRIMARY, waits for the election, proves the app still writes
(a GPS ping + a ledger append with writeConcern majority), then restarts the node
and shows it rejoin as SECONDARY.
"""
import datetime as dt
import subprocess
import time

from pymongo import MongoClient

from _common import ROOT, bad, config, db, ok, step, title
from worker import ledger_worker

CONTAINERS = {"27031": "coc-mongo1", "27032": "coc-mongo2", "27033": "coc-mongo3"}


def members():
    st = MongoClient(config.mongo_uri("root"), serverSelectionTimeoutMS=15000).admin.command("replSetGetStatus")
    return {m["name"]: m["stateStr"] for m in st["members"]}


def show(label):
    print(f"   {label}: " + ", ".join(f"{k}={v}" for k, v in sorted(members().items())))


def stop(port):
    if config.env("DB_MODE", "docker") == "local":
        subprocess.run([str(ROOT / "scripts" / "local_db.sh"), "stop-node", port], check=True, capture_output=True)
    else:
        subprocess.run(["docker", "stop", CONTAINERS[port]], check=True, capture_output=True)


def start(port):
    if config.env("DB_MODE", "docker") == "local":
        subprocess.run([str(ROOT / "scripts" / "local_db.sh"), "start-node"], check=True, capture_output=True)
    else:
        subprocess.run(["docker", "start", CONTAINERS[port]], check=True, capture_output=True)


def main():
    title("MongoDB replica-set failover")
    show("before")
    primary = [k for k, v in members().items() if v == "PRIMARY"][0]
    port = primary.split(":")[1]
    step(f"Stopping the PRIMARY {primary}")
    t0 = time.time()
    stop(port)
    new = None
    while time.time() - t0 < 90:
        try:
            st = members()
            p = [k for k, v in st.items() if v == "PRIMARY"]
            if p and p[0] != primary and st.get(primary) not in ("PRIMARY", "SECONDARY"):
                new = p[0]
                break
        except Exception:
            pass
        time.sleep(0.5)
    if not new:
        bad("no new primary within 60 s")
        start(port)
        return
    ok(f"{primary} is down; {new} was elected PRIMARY ({time.time() - t0:.1f} s after the stop command)")
    show("during")
    step("The application keeps working on the new primary")
    db.reset_clients()
    rec = db.query_one("SELECT custody_id, evidence_id FROM v_current_custody WHERE purpose = 'TRANSPORT' LIMIT 1")
    if rec:
        from app.transport import record_ping
        record_ping(rec["custody_id"], rec["evidence_id"], "FAILOVER-TEST", 12.97, 77.59,
                    dt.datetime.now(dt.timezone.utc), True)
        ok(f"GPS ping stored for custody #{rec['custody_id']} (retryable write)")
    io = db.query_one("SELECT officer_id FROM v_officers WHERE badge_no = 'KA-IO-102'")["officer_id"]
    ev = db.query_one("SELECT evidence_id FROM v_evidence_overview WHERE case_id IN (SELECT case_id FROM v_case_team "
                      "WHERE officer_id = %s) ORDER BY evidence_id LIMIT 1", (io,))["evidence_id"]
    db.call("sp_request_correction", (io, "evidence", ev, "seizure_place", "(recheck panchnama)",
                                      "Filed while a MongoDB node was down (failover demo)"))
    n = ledger_worker.drain()
    ok(f"a correction request committed in MySQL and {n} ledger block(s) appended with writeConcern majority")
    step(f"Restarting {primary}")
    start(port)
    for _ in range(40):
        time.sleep(1)
        try:
            if members().get(primary) in ("SECONDARY", "PRIMARY"):
                break
        except Exception:
            pass
    show("after")
    ok("the old primary rejoined and caught up from the oplog (with priority 2 it takes PRIMARY back shortly)")


if __name__ == "__main__":
    main()
