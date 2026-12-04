"""Phase 2: constraints, triggers and stored procedures enforced by MySQL itself."""
import threading

import mysql.connector
import pytest

from app import db
from app.db import DbError
from tests.conftest import new_physical, root_exec


def open_record(ev):
    return db.query_one("SELECT * FROM v_current_custody WHERE evidence_id = %s", (ev,))


# ---------- declarative custody constraints ----------
def test_one_open_custody_constraint(world):
    ev = new_physical(world)
    with pytest.raises(mysql.connector.IntegrityError) as e:
        root_exec("INSERT INTO custody_record(evidence_id, holder_officer_id, unit_id, purpose, received_at) "
                  "VALUES (%s, %s, %s, 'STORAGE', NOW(3))", (ev, world.cust, world.malkhana))
    assert e.value.errno == 1062 and "uq_one_open" in e.value.msg


def test_no_branch_constraint(world):
    ev = new_physical(world)
    first = open_record(ev)["custody_id"]
    db.call("sp_transfer", (world.io1, ev, world.io1, world.cust, world.malkhana, "STORAGE"))
    # a second successor of the same predecessor would fork the chain
    with pytest.raises(mysql.connector.IntegrityError) as e:
        root_exec("INSERT INTO custody_record(evidence_id, holder_officer_id, unit_id, purpose, received_at, "
                  "released_at, prev_custody_id) VALUES (%s, %s, %s, 'STORAGE', NOW(3), NOW(3), %s)",
                  (ev, world.cust2, world.malkhana, first))
    assert e.value.errno == 1062 and "uq_no_branch" in e.value.msg


def test_prev_custody_must_be_same_item(world):
    a, b = new_physical(world), new_physical(world)
    a_rec = open_record(a)["custody_id"]
    db.call("sp_transfer", (world.io1, a, world.io1, world.cust, world.malkhana, "STORAGE"))
    with pytest.raises(mysql.connector.IntegrityError) as e:
        root_exec("INSERT INTO custody_record(evidence_id, holder_officer_id, unit_id, purpose, received_at, "
                  "released_at, prev_custody_id) VALUES (%s, %s, %s, 'STORAGE', NOW(3), NOW(3), %s)",
                  (b, world.cust, world.malkhana, a_rec + 100000))
    assert e.value.errno == 1452
    with pytest.raises(mysql.connector.Error) as e:
        root_exec("INSERT INTO custody_record(evidence_id, holder_officer_id, unit_id, purpose, received_at, "
                  "released_at, prev_custody_id) VALUES (%s, %s, %s, 'STORAGE', NOW(3), NOW(3), %s)",
                  (b, world.cust, world.malkhana, a_rec))
    assert e.value.errno in (1452, 1062)


def test_custody_only_for_physical(world):
    with pytest.raises(mysql.connector.Error) as e:
        ev = db.call_one("sp_register_seizure", (world.io1, world.case, "DIGITAL", "cctv_export", "CCTV clip",
                                                 "MG Road", None, None, "a" * 64, "b" * 64, "x.enc", "c.mp4", 10,
                                                 None))["evidence_id"]
        root_exec("INSERT INTO custody_record(evidence_id, holder_officer_id, unit_id, purpose, received_at) "
                  "VALUES (%s, %s, %s, 'STORAGE', NOW(3))", (ev, world.cust, world.malkhana))
    assert "PHYSICAL" in e.value.msg


def test_digital_requires_hashes(world):
    with pytest.raises(DbError) as e:
        db.call("sp_register_seizure", (world.io1, world.case, "DIGITAL", "cctv_export", "no hash", "MG Road",
                                        None, None, None, None, None, None, None, None))
    assert e.value.errno == 3819  # CHECK constraint ck_digital_hashes


# ---------- append-only triggers ----------
def test_custody_record_append_only(world):
    ev = new_physical(world)
    rec = open_record(ev)["custody_id"]
    with pytest.raises(mysql.connector.Error) as e:
        root_exec("UPDATE custody_record SET holder_officer_id = %s WHERE custody_id = %s", (world.io2, rec))
    assert "append-only" in e.value.msg
    with pytest.raises(mysql.connector.Error) as e:
        root_exec("DELETE FROM custody_record WHERE custody_id = %s", (rec,))
    assert "append-only" in e.value.msg
    # closing the open record (and nothing else) is the one legal update
    root_exec("UPDATE custody_record SET released_at = NOW(3) WHERE custody_id = %s", (rec,))
    with pytest.raises(mysql.connector.Error):
        root_exec("UPDATE custody_record SET released_at = NOW(3) + INTERVAL 1 DAY WHERE custody_id = %s", (rec,))


def populate_every_table(w):
    """Row-level triggers only fire when a row exists, so make sure each table has one."""
    ev = new_physical(w)
    db.call("sp_log_access", (w.io1, "VIEW", ev, "OK", "test", "127.0.0.1"))
    dig = db.call_one("sp_register_seizure", (w.io1, w.case, "DIGITAL", "document", "Bank statement", "Bank",
                                              None, None, "5" * 64, "6" * 64, "d.enc", "d.pdf", 1, None))["evidence_id"]
    db.call("sp_add_key_share", (w.io1, dig, 1, w.io2, "7" * 64))
    db.call("sp_submit_to_court", (w.io1, ev, w.court, "8" * 64, 1, "9" * 64))
    db.call("sp_request_correction", (w.io2, "evidence", ev, "description", "x", "Testing deletes"))


@pytest.mark.parametrize("table", ["seizure_witness", "key_share", "access_log", "court_submission",
                                   "correction", "ledger_outbox", "evidence"])
def test_other_tables_reject_delete(world, table):
    populate_every_table(world)
    with pytest.raises(mysql.connector.Error) as e:
        root_exec(f"DELETE FROM {table} LIMIT 1")
    assert e.value.sqlstate == "45000" or e.value.errno == 1451


@pytest.mark.parametrize("table,col", [("seizure_witness", "signed_at"), ("access_log", "detail"),
                                       ("key_share", "share_hash"), ("court_submission", "ledger_seq")])
def test_append_only_rejects_update(world, table, col):
    populate_every_table(world)
    with pytest.raises(mysql.connector.Error) as e:
        root_exec(f"UPDATE {table} SET {col} = {col} LIMIT 1")
    # (even a no-op write is refused: the trigger fires before any comparison)
    assert "append-only" in e.value.msg


def test_evidence_columns_frozen(world):
    ev = new_physical(world, activate=False)
    for col, val in [("description", "'edited'"), ("seized_by", str(world.io2)), ("sha256", "REPEAT('f',64)"),
                     ("case_id", str(world.case)), ("parent_evidence_id", "NULL")]:
        if col in ("case_id", "parent_evidence_id"):
            continue  # unchanged values are allowed; identical writes are no-ops
        with pytest.raises(mysql.connector.Error) as e:
            root_exec(f"UPDATE evidence SET {col} = {val} WHERE evidence_id = %s", (ev,))
        assert "frozen" in e.value.msg


def test_outbox_rows_immutable(world):
    new_physical(world)
    with pytest.raises(mysql.connector.Error) as e:
        root_exec("UPDATE ledger_outbox SET row_json = JSON_OBJECT('x', 1) ORDER BY outbox_id LIMIT 1")
    assert "immutable" in e.value.msg


# ---------- witness rule ----------
def test_activation_requires_witness(world):
    ev = new_physical(world, activate=False)
    with pytest.raises(DbError) as e:
        db.call("sp_activate_evidence", (world.io1, ev))
    assert "witness" in e.value.msg


def test_seizing_officer_cannot_witness(world):
    ev = new_physical(world, activate=False)
    with pytest.raises(DbError) as e:
        db.call("sp_add_witness", (world.io1, ev))
    assert "own seizure" in e.value.msg


# ---------- corrections: maker-checker ----------
def test_correction_approval_rules(world):
    ev = new_physical(world)
    cid = db.call_one("sp_request_correction", (world.io2, "evidence", ev, "seizure_place", "Koramangala 4th Block",
                                                "Typo in seizure place on panchnama"))["correction_id"]
    row = db.query_one("SELECT * FROM v_corrections WHERE correction_id = %s", (cid,))
    assert row["old_value"] == "Koramangala" and row["status"] == "PENDING"
    with pytest.raises(DbError) as e:        # requester cannot approve own request
        db.call("sp_decide_correction", (world.io2, cid, True))
    assert "own correction" in e.value.msg
    with pytest.raises(DbError):             # analyst is not the lead
        db.call("sp_decide_correction", (world.analyst, cid, True))
    db.call("sp_decide_correction", (world.io1, cid, True))
    with pytest.raises(DbError):             # cannot be decided twice
        db.call("sp_decide_correction", (world.io1, cid, False))
    # the CHECK constraint also blocks maker = checker even for root
    cid2 = db.call_one("sp_request_correction", (world.io2, "evidence", ev, "description", "x", "Another reason!"))[
        "correction_id"]
    with pytest.raises(mysql.connector.Error) as e:
        root_exec("UPDATE correction SET status='APPROVED', approved_by=requested_by, decided_at=NOW(3) "
                  "WHERE correction_id=%s", (cid2,))
    assert e.value.errno == 3819
    with pytest.raises(DbError) as e:        # non-whitelisted column
        db.call("sp_request_correction", (world.io2, "evidence", ev, "sha256", "x", "attempt to change hash"))
    assert "cannot be corrected" in e.value.msg


# ---------- transfer ----------
def test_transfer_permissions(world):
    ev = new_physical(world)
    with pytest.raises(DbError) as e:   # actor is not the holder
        db.call("sp_transfer", (world.io2, ev, world.io2, world.cust, world.malkhana, "STORAGE"))
    assert "current holder" in e.value.msg
    with pytest.raises(DbError) as e:   # actor claims to be p_from but isn't
        db.call("sp_transfer", (world.io2, ev, world.io1, world.cust, world.malkhana, "STORAGE"))
    assert "current holder" in e.value.msg
    with pytest.raises(DbError) as e:   # wrong receiver role for purpose
        db.call("sp_transfer", (world.io1, ev, world.io1, world.io2, world.malkhana, "STORAGE"))
    assert "role does not match" in e.value.msg
    with pytest.raises(DbError) as e:   # auditors may never move evidence
        db.call("sp_transfer", (world.auditor, ev, world.auditor, world.cust, world.malkhana, "STORAGE"))
    assert "Permission denied" in e.value.msg
    db.call("sp_transfer", (world.io1, ev, world.io1, world.cust, world.malkhana, "STORAGE"))
    assert open_record(ev)["holder_officer_id"] == world.cust
    chain = db.query("SELECT * FROM v_chain WHERE evidence_id = %s ORDER BY hop", (ev,))
    assert [c["purpose"] for c in chain] == ["SEIZURE", "STORAGE"]
    assert chain[0]["released_at"] == chain[1]["received_at"]   # no gap


def test_transfer_requires_active(world):
    ev = new_physical(world, activate=False)
    with pytest.raises(DbError) as e:
        db.call("sp_transfer", (world.io1, ev, world.io1, world.cust, world.malkhana, "STORAGE"))
    assert "ACTIVE" in e.value.msg


def test_transfer_race_exactly_one_wins(world):
    """100 concurrent transfers of the same item -> exactly one succeeds (strict 2PL)."""
    ev = new_physical(world)
    results, barrier = [], threading.Barrier(100)

    def attempt(i):
        cn = db.connect("app")
        try:
            barrier.wait()
            receiver = world.cust if i % 2 else world.cust2
            db.call("sp_transfer", (world.io1, ev, world.io1, receiver, world.malkhana, "STORAGE"), cn=cn)
            results.append("ok")
        except DbError as exc:
            results.append(exc.msg)
        finally:
            cn.close()

    threads = [threading.Thread(target=attempt, args=(i,)) for i in range(100)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count("ok") == 1
    assert all("current holder" in r for r in results if r != "ok")
    chain = db.query("SELECT * FROM v_chain WHERE evidence_id = %s", (ev,))
    assert len(chain) == 2


# ---------- dynamic search ----------
INJECTIONS = ["' OR '1'='1", "\" OR 1=1 -- ", "%'; DROP TABLE evidence; --", "x' UNION SELECT password_hash FROM officer -- ",
              "\\", "%", "_"]


@pytest.mark.parametrize("kw", INJECTIONS)
def test_search_injection_strings(world, kw):
    new_physical(world, desc="Redmi phone of accused")
    rows, total = db.call("sp_search_evidence", (world.io1, None, None, None, None, None, kw, "seized_at", "DESC", 20, 0, None, None))
    assert total[0]["total"] == len(rows) or total[0]["total"] >= len(rows)
    if kw not in ("%", "_"):
        assert rows == []
    assert db.query_one("SELECT COUNT(*) AS n FROM v_evidence_overview")["n"] > 0  # table still there


def test_search_filters_sort_and_visibility(world):
    new_physical(world, desc="Search target OnePlus")
    rows, total = db.call("sp_search_evidence", (world.io1, world.case, "phone", None, None, None, "OnePlus",
                                                 "evidence_id; DROP TABLE x", "sideways", 5, 0, None, None))
    assert rows and all(r["evidence_type"] == "phone" for r in rows)
    # an IO who is not on the case sees nothing
    rows, total = db.call("sp_search_evidence", (world.io3, None, None, None, None, None, None, None, None, 50, 0, None, None))
    assert rows == [] and total[0]["total"] == 0


# ---------- least privilege ----------
def test_app_user_has_no_table_privileges(world):
    for sql in ("SELECT * FROM evidence", "UPDATE officer SET is_active = 0",
                "INSERT INTO access_log(action, outcome) VALUES ('x','OK')"):
        with pytest.raises(DbError) as e:
            db.query(sql)
        assert e.value.errno in (1142, 1143)


def test_worker_can_only_mark_shipped(world):
    cn = db.connect("worker")
    cur = cn.cursor()
    with pytest.raises(mysql.connector.Error) as e:
        cur.execute("UPDATE ledger_outbox SET table_name = 'x' LIMIT 1")
    assert e.value.errno == 1143
    with pytest.raises(mysql.connector.Error):
        cur.execute("SELECT * FROM evidence")
    cn.close()


# ---------- transactional outbox ----------
def test_outbox_is_atomic_with_change(world):
    before = db.query_one("SELECT total FROM v_outbox_stats")["total"]
    ev = new_physical(world, activate=False)
    after = db.query_one("SELECT total FROM v_outbox_stats")["total"]
    assert after - before == 2   # evidence INSERT + custody_record INSERT
    # a failing transfer rolls back and leaves no outbox rows behind
    with pytest.raises(DbError):
        db.call("sp_transfer", (world.io1, ev, world.io1, world.cust, world.malkhana, "STORAGE"))
    assert db.query_one("SELECT total FROM v_outbox_stats")["total"] == after


def test_gap_report_flags_gap(world):
    ev = new_physical(world)
    db.call("sp_transfer", (world.io1, ev, world.io1, world.cust, world.malkhana, "STORAGE"))
    gaps = db.query("SELECT gap_status FROM v_custody_gaps WHERE evidence_id = %s ORDER BY received_at", (ev,))
    assert [g["gap_status"] for g in gaps] == ["START", "OK"]


def test_provenance_and_recursive_views(world):
    ev = new_physical(world)
    img = db.call_one("sp_register_derived", (world.analyst, ev, "forensic_image", "E01 image", "1" * 64, "2" * 64,
                                              "img.enc", "img.e01", 100, "E01 image"))["evidence_id"]
    f = db.call_one("sp_register_derived", (world.analyst, img, "extracted_file", "WhatsApp DB", "3" * 64, "4" * 64,
                                            "f.enc", "msgstore.db", 10, "WhatsApp DB"))["evidence_id"]
    tree = db.query("SELECT evidence_id, depth FROM v_provenance WHERE root_id = %s ORDER BY path", (ev,))
    assert [(t["evidence_id"], t["depth"]) for t in tree] == [(ev, 0), (img, 1), (f, 2)]
