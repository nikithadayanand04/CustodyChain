"""Test fixtures. The suite runs against the REAL MySQL + MongoDB servers but in a
separate database/user set (`custodychain_test`, suffix `_test`), so the demo
data created by `make seed` is never touched."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.update({
    "MYSQL_DB": "custodychain_test", "MONGO_DB": "custodychain_test", "USER_SUFFIX": "_test",
    "ANCHORS_PATH": str(ROOT / ".test_data" / "anchors.jsonl"),
    "EVIDENCE_STORE": str(ROOT / ".test_data" / "store"),
    "BACKUP_DIR": str(ROOT / ".test_data" / "backups"),
})
sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from app import db  # noqa: E402
from app.bootstrap import bootstrap_admin, hash_password  # noqa: E402
from scripts import setup  # noqa: E402

PW = "Demo@123"


def rebuild():
    db.reset_clients()
    setup.setup_mysql()
    setup.setup_mongo()
    setup.reset_files()
    db.reset_clients()




class World:
    """A small, fully procedure-built world used by most tests."""


def build_world():
    w = World()
    boot = bootstrap_admin(rounds=4)
    w.admin = boot["admin_id"]
    j = boot["jurisdiction_id"]
    w.cyber_unit = boot["unit_id"]
    mk = lambda name, t: db.call_one("sp_create_unit", (w.admin, j, name, t))["unit_id"]  # noqa: E731
    w.station = mk("Test Station", "station")
    w.malkhana = mk("Test Malkhana", "malkhana")
    w.fsl = mk("Test FSL", "fsl")
    w.court = mk("Test Sessions Court", "court")
    h = hash_password(PW, 4)

    def officer(badge, role, unit):
        return db.call_one("sp_create_officer", (w.admin, badge, f"Officer {badge}", "Inspector", role, unit, h))[
            "officer_id"]

    w.io1 = officer("T-IO-1", "IO", w.cyber_unit)
    w.io2 = officer("T-IO-2", "IO", w.cyber_unit)
    w.io3 = officer("T-IO-3", "IO", w.station)        # not on the case
    w.cust = officer("T-CU-1", "CUSTODIAN", w.malkhana)
    w.cust2 = officer("T-CU-2", "CUSTODIAN", w.malkhana)
    w.analyst = officer("T-AN-1", "ANALYST", w.fsl)
    w.courto = officer("T-CT-1", "COURT", w.court)
    w.auditor = officer("T-AU-1", "AUDITOR", w.cyber_unit)
    return w


@pytest.fixture(scope="module")
def world():
    """Each test module starts from empty databases and a freshly built world."""
    rebuild()
    w = make_world()
    return w


def make_world():
    w = build_world()
    root = db.connect("root")
    cur = root.cursor()
    cur.executemany("INSERT INTO legal_section(section_code, act, title) VALUES (%s,%s,%s)", [
        ("IT_ACT-66C", "IT_ACT", "Identity theft"), ("IT_ACT-66D", "IT_ACT", "Cheating by personation"),
        ("BNS-318", "BNS", "Cheating")])
    root.close()
    w.case = db.call_one("sp_create_case", (w.io1, w.cyber_unit, "T-001/2026", "Test UPI fraud", "2026-01-10",
                                            w.io1, "IT_ACT-66C,IT_ACT-66D", None))["case_id"]
    db.call("sp_assign_officer", (w.io1, w.case, w.io2, "MEMBER"))
    db.call("sp_assign_officer", (w.io1, w.case, w.analyst, "ANALYST"))
    return w


def new_digital(w, data=b"CCTV export bytes", name="cctv.mp4"):
    from app import crypto
    enc = crypto.encrypt_bytes(data)
    ev = db.call_one("sp_register_seizure", (w.io1, w.case, "DIGITAL", "cctv_export", "CCTV export", "MG Road",
                                             None, None, enc["sha256"], enc["enc_sha256"], enc["storage_uri"],
                                             name, enc["size"], None))["evidence_id"]
    shares = crypto.split_key(enc["key"], ev)
    holders = [w.io1, w.io2, w.cust, w.analyst, w.auditor]
    for (i, share), h in zip(shares, holders):
        db.call("sp_add_key_share", (w.io1, ev, i, h, crypto.share_hash(share)))
    return ev, enc, shares


def new_physical(w, activate=True, desc="Seized phone"):
    ev = db.call_one("sp_register_seizure", (w.io1, w.case, "PHYSICAL", "phone", desc, "Koramangala",
                                             None, None, None, None, None, None, None, None))["evidence_id"]
    if activate:
        db.call("sp_add_witness", (w.io2, ev))
        db.call("sp_activate_evidence", (w.io1, ev))
    return ev


def root_exec(sql, params=()):
    cn = db.connect("root")
    try:
        cur = cn.cursor(dictionary=True)
        cur.execute(sql, params)
        rows = cur.fetchall() if cur.with_rows else None
        return rows
    finally:
        cn.close()
