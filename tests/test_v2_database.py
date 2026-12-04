"""v2 database additions: item numbers, password procedures, append-only backups, the
one-transaction registration, CCTV metadata and access-anomaly scoring."""
import datetime as dt

import pytest

from app import anomaly, backup, config, db, scheduler
from app.bootstrap import hash_password
from tests.conftest import PW, new_physical, root_exec


# ---------- item_no: composite candidate key {case_id, item_no} ----------
def test_item_numbers_count_up_per_case(world):
    a, b = new_physical(world), new_physical(world)
    na, nb = (db.query_one("SELECT item_no FROM v_evidence_overview WHERE evidence_id = %s", (e,))["item_no"] for e in (a, b))
    assert nb == na + 1 and na >= 1


def test_item_number_is_frozen_and_unique(world):
    ev, other = new_physical(world), new_physical(world)
    n = db.query_one("SELECT item_no FROM v_evidence_overview WHERE evidence_id = %s", (ev,))["item_no"]
    with pytest.raises(Exception) as exc:      # identity columns are frozen by trigger — even for root
        root_exec("UPDATE evidence SET item_no = %s WHERE evidence_id = %s", (n, other))
    assert "frozen" in str(exc.value)
    idx = root_exec("SELECT GROUP_CONCAT(column_name ORDER BY seq_in_index) AS cols FROM information_schema.statistics "
                    "WHERE table_schema = DATABASE() AND table_name = 'evidence' AND index_name = 'uq_ev_case_item'")
    assert idx[0]["cols"] == "case_id,item_no"   # the safety net under the trigger's MAX()+1


# ---------- sp_register_evidence: all or nothing ----------
def _register(w, actor, witness, seal, kind="PHYSICAL"):
    return db.call_one("sp_register_evidence", (
        actor, w.case, kind, "phone", "Test handset", "Handset of accused", "Jayanagar", None, None, None,
        None, None, None, None, None, seal, "Sealed pouch", "Intact", witness, None))


def test_register_evidence_is_atomic(world):
    before = root_exec("SELECT (SELECT COUNT(*) FROM evidence) e, (SELECT COUNT(*) FROM custody_record) c, "
                       "(SELECT COUNT(*) FROM physical_seal) s")[0]
    with pytest.raises(db.DbError) as exc:
        _register(world, world.io1, world.io1, "SEAL-ATOM-1")            # self-witness → refused
    assert "witness" in exc.value.msg
    ev = _register(world, world.io1, world.io2, "SEAL-ATOM-1")["evidence_id"]
    with pytest.raises(db.DbError):
        _register(world, world.io1, world.io2, "SEAL-ATOM-1")            # duplicate seal → whole call rolled back
    after = root_exec("SELECT (SELECT COUNT(*) FROM evidence) e, (SELECT COUNT(*) FROM custody_record) c, "
                      "(SELECT COUNT(*) FROM physical_seal) s")[0]
    assert (after["e"] - before["e"], after["c"] - before["c"], after["s"] - before["s"]) == (1, 1, 1)
    row = db.query_one("SELECT status, sha256 FROM v_evidence_overview WHERE evidence_id = %s", (ev,))
    assert row["status"] == "ACTIVE" and row["sha256"] is None            # physical: sealed, never hashed


def test_register_evidence_refuses_non_member_and_wrong_role(world):
    with pytest.raises(db.DbError) as exc:
        _register(world, world.io3, world.io2, "SEAL-NM-1")
    assert "not assigned" in exc.value.msg
    with pytest.raises(db.DbError):
        _register(world, world.cust, world.io2, "SEAL-NM-2")


# ---------- passwords ----------
def test_change_password_only_bcrypt(world):
    with pytest.raises(db.DbError) as exc:
        db.call("sp_change_password", (world.io2, "plain-text"))
    assert "bcrypt" in exc.value.msg
    db.call("sp_change_password", (world.io2, hash_password(PW, 4)))


def test_reset_password_admin_only_and_unlocks(world):
    for _ in range(5):
        db.call("sp_record_login", (world.cust2, False))
    assert db.query_one("SELECT locked_until FROM v_officer_auth WHERE officer_id = %s", (world.cust2,))["locked_until"]
    with pytest.raises(db.DbError):
        db.call("sp_reset_password", (world.io1, world.cust2, hash_password(PW, 4)))     # not an admin
    with pytest.raises(db.DbError) as exc:
        db.call("sp_reset_password", (world.admin, world.admin, hash_password(PW, 4)))   # not for yourself
    assert "profile" in exc.value.msg
    db.call("sp_reset_password", (world.admin, world.cust2, hash_password(PW, 4)))
    row = db.query_one("SELECT failed_attempts, locked_until FROM v_officer_auth WHERE officer_id = %s", (world.cust2,))
    assert row["failed_attempts"] == 0 and row["locked_until"] is None


# ---------- backups ----------
def test_backup_roundtrip_and_append_only(world):
    r = backup.run(world.admin)
    assert r["ok"], r
    raw = backup.open_backup(config.BACKUP_DIR / r["mysql_file"])     # AES-GCM opened, gunzipped
    assert b"CREATE TABLE `evidence`" in raw
    row = db.query_one("SELECT * FROM v_backups WHERE backup_id = %s", (r["backup_id"],))
    assert row["result"] == "OK" and backup.check(row) == {"mysql": True, "mongo": True}
    for sql in ("UPDATE backup_run SET result = 'FAILED'", "DELETE FROM backup_run"):
        with pytest.raises(Exception) as exc:
            root_exec(sql)
        assert "append-only" in str(exc.value)
    with pytest.raises(db.DbError):          # an IO cannot record a backup
        db.call("sp_record_backup", (world.io1, "MANUAL", "OK", None, None, None, None, 0, 0, "x"))


def test_scheduler_next_runs_are_in_the_future():
    now = dt.datetime(2026, 5, 1, 23, 59)
    runs = scheduler.next_runs(now)
    assert set(runs) == {"verify", "backup"} and all(t > now for t in runs.values())


# ---------- CCTV metadata (MongoDB, schema-validated) ----------
def test_cctv_validator_rejects_bad_documents(world):
    from pymongo.errors import WriteError
    coll = db.mongo("app").cctv_metadata
    with pytest.raises(WriteError):
        coll.insert_one({"evidence_id": "not-a-number", "detections": []})
    coll.insert_one({"evidence_id": 1, "camera_id": "CAM-1", "source": "test", "uploaded_by": world.io1,
                     "uploaded_at": dt.datetime.now(dt.timezone.utc),
                     "detections": [{"t": "00:00:01", "label": "KA-01-AB-1234", "confidence": 0.9}]})


# ---------- anomaly scoring ----------
def test_anomaly_scoring_is_explained(world):
    r = anomaly.score()
    if not r["ok"]:                            # too little history: says so instead of guessing
        assert r["rows"] < r["min_rows"] and r["flags"] == []
        return
    for f in r["flags"]:
        assert f["reason"] and f["score"] < 0.1
