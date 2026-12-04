"""Creates (idempotently) the DBMS Laboratory sandbox, entirely through stored procedures:

  * unit  "DBMS Laboratory (sandbox)"
  * officers LAB-IO-1 (IO) and LAB-CU-A/B/C (custodians) — bot accounts with random,
    never-disclosed passwords, so nobody can sign in as them
  * investigation LAB-0000, hidden from every normal list by v_case_access
  * one physical "concurrency specimen" held by LAB-CU-A, used by Module 04

    python scripts/lab.py
"""
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import config, db  # noqa: E402
from app.bootstrap import hash_password  # noqa: E402

BOTS = [("LAB-IO-1", "Lab Investigator (bot)", "IO"), ("LAB-CU-A", "Lab Custodian Alpha (bot)", "CUSTODIAN"),
        ("LAB-CU-B", "Lab Custodian Beta (bot)", "CUSTODIAN"), ("LAB-CU-C", "Lab Custodian Gamma (bot)", "CUSTODIAN"),
        # the nightly scheduler (verify + backup) acts as this read-only AUDITOR account
        ("LAB-SYS-SCHED", "System scheduler (bot)", "AUDITOR")]
SCHEDULER_BADGE = "LAB-SYS-SCHED"


def _officer(badge):
    r = db.query_one("SELECT officer_id FROM v_officers WHERE badge_no = %s", (badge,))
    return r["officer_id"] if r else None


def ensure_sandbox(say=print):
    admin = db.query_one("SELECT officer_id FROM v_officers WHERE role = 'ADMIN' AND is_active = 1 ORDER BY officer_id")
    if not admin:
        raise SystemExit("No ADMIN officer exists yet — run the seed (or bootstrap) first.")
    admin = admin["officer_id"]
    unit = db.query_one("SELECT unit_id FROM v_units WHERE unit_name = 'DBMS Laboratory (sandbox)'")
    if not unit:
        j = db.query_one("SELECT jurisdiction_id FROM v_jurisdictions ORDER BY jurisdiction_id")["jurisdiction_id"]
        unit = db.call_one("sp_create_unit", (admin, j, "DBMS Laboratory (sandbox)", "malkhana"))
    unit_id = unit["unit_id"]
    unusable = hash_password(secrets.token_urlsafe(32), rounds=10)
    for badge, name, role in BOTS:
        if not _officer(badge):
            db.call("sp_create_officer", (admin, badge, name, "Laboratory bot account", role, unit_id, unusable))
    io, cu_a, cu_b = _officer("LAB-IO-1"), _officer("LAB-CU-A"), _officer("LAB-CU-B")
    case = db.query_one("SELECT case_id FROM v_cases WHERE fir_no = %s", (config.LAB_CASE_FIR,))
    if not case:
        case = db.call_one("sp_create_case", (io, unit_id, config.LAB_CASE_FIR,
                                              "DBMS Laboratory sandbox — not a real investigation",
                                              _today(), io, "",
                                              "Holds the specimens used by the DBMS Laboratory modules."))
    case_id = case["case_id"]
    spec = db.query_one("SELECT evidence_id FROM v_evidence_overview WHERE case_id = %s AND title = "
                        "'Lab concurrency specimen'", (case_id,))
    if not spec:
        ev = db.call_one("sp_register_evidence", (
            io, case_id, "PHYSICAL", "usb", "Lab concurrency specimen",
            "Specimen used by the DBMS Laboratory to demonstrate row locking — not real evidence",
            "DBMS Laboratory", None, None, None, None, None, None, None, None,
            f"LAB-SEAL-SPEC-{secrets.token_hex(3).upper()}", "Anti-static bag", "Lab specimen", cu_a, None))[
            "evidence_id"]
        db.call("sp_transfer", (io, ev, io, cu_b, unit_id, "STORAGE"))
        say(f"  lab sandbox: case {config.LAB_CASE_FIR}, specimen #{ev} held by LAB-CU-B")
    else:
        say(f"  lab sandbox already present (case {config.LAB_CASE_FIR}, specimen #{spec['evidence_id']})")
    return {"case_id": case_id, "unit_id": unit_id}


def _today():
    import datetime as dt
    return dt.date.today()


if __name__ == "__main__":
    ensure_sandbox()
