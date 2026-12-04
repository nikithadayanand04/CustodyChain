"""v3 classification: jurisdiction -> unit -> officer, and the reasons in v_case_access_reason.

* an IO sees every FIR registered at their own unit (STATION), even when not on the team;
* an IO of another unit does not;
* officers of a second jurisdiction see nothing of the first, and vice versa;
* every (officer, case) pair in v_case_access has at least one reason, and vice versa.
"""
from app import db
from app.bootstrap import hash_password
from tests.conftest import PW


def access(officer_id):
    return {r["case_id"] for r in db.query("SELECT case_id FROM v_case_access WHERE officer_id = %s", (officer_id,))}


def reasons(officer_id, case_id):
    return {r["reason"] for r in db.query("SELECT reason FROM v_case_access_reason WHERE officer_id = %s "
                                          "AND case_id = %s", (officer_id, case_id))}


def officer(w, badge, role, unit):
    return db.call_one("sp_create_officer", (w.admin, badge, f"Officer {badge}", "Inspector", role, unit,
                                             hash_password(PW, 4)))["officer_id"]


def test_station_level_visibility(world):
    w = world
    # a second IO at the cyber unit who is NOT on the case team still sees the unit's FIR
    io4 = officer(w, "T-IO-4", "IO", w.cyber_unit)
    assert w.case in access(io4)
    assert reasons(io4, w.case) == {"STATION"}
    # the case lead sees it as LEAD (and STATION, being at the same unit)
    assert {"LEAD", "STATION"} <= reasons(w.io1, w.case)
    # an IO at a different station, not involved, does not see it
    assert w.case not in access(w.io3)
    # a custodian at the same unit is NOT given station visibility — the rule is for IOs only
    cu_same_unit = officer(w, "T-CU-9", "CUSTODIAN", w.cyber_unit)
    assert w.case not in access(cu_same_unit)


def test_second_jurisdiction_is_isolated(world):
    w = world
    j2 = db.call_one("sp_create_jurisdiction", (w.admin, "Karnataka", "Test District 2"))["jurisdiction_id"]
    unit2 = db.call_one("sp_create_unit", (w.admin, j2, "District 2 CEN Station", "cyber_cell"))["unit_id"]
    io_d2 = officer(w, "T-D2-IO", "IO", unit2)
    io_d2b = officer(w, "T-D2-IO2", "IO", unit2)
    case2 = db.call_one("sp_create_case", (io_d2, unit2, "D2-001/2026", "District two fraud", "2026-02-01",
                                           io_d2, "BNS-318", None))["case_id"]
    # district 2 officers see only district 2's case
    assert access(io_d2) == {case2}
    assert access(io_d2b) == {case2} and reasons(io_d2b, case2) == {"STATION"}
    # district 1 officers do not see it; oversight roles do
    for o in (w.io1, w.io2, w.io3, w.cust, w.analyst, w.courto):
        assert case2 not in access(o)
    assert case2 in access(w.auditor) and reasons(w.auditor, case2) == {"ALL_CASES"}
    # v_officers exposes the classification
    row = db.query_one("SELECT state, district, unit_type FROM v_officers WHERE officer_id = %s", (io_d2,))
    assert (row["state"], row["district"], row["unit_type"]) == ("Karnataka", "Test District 2", "cyber_cell")


def test_access_equals_union_of_reasons(world):
    a = {(r["officer_id"], r["case_id"]) for r in db.query("SELECT officer_id, case_id FROM v_case_access")}
    b = {(r["officer_id"], r["case_id"]) for r in db.query("SELECT DISTINCT officer_id, case_id "
                                                           "FROM v_case_access_reason")}
    assert a == b and a
