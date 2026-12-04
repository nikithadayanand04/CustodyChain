"""Phase 3: canonical JSON, outbox -> ledger worker, anchors, Verify and the offline verifier."""
import datetime as dt
import decimal
import json
import os

import pytest

os.environ.setdefault("LEDGER_GAP_GRACE", "0.5")

from app import config, crypto, db, integrity  # noqa: E402
from demos import tamper_lib  # noqa: E402
from tests.conftest import make_world, new_digital, new_physical, rebuild  # noqa: E402
from tools.verify_offline import verify_files  # noqa: E402
from worker import ledger_worker  # noqa: E402

quiet = lambda *a, **k: None  # noqa: E731


# ---------- canonical_json ----------
def test_canonical_json_sorted_and_compact():
    assert integrity.canonical_json({"b": 1, "a": [1, {"d": None, "c": True}]}) == \
        '{"a":[1,{"c":true,"d":null}],"b":1}'


@pytest.mark.parametrize("value", [
    dt.datetime(2026, 1, 5, 10, 22, 1, 123456), "2026-01-05 10:22:01.123000", "2026-01-05 10:22:01.123",
    "2026-01-05T10:22:01.123", "2026-01-05T10:22:01.1234"])
def test_canonical_datetime_forms_agree(value):
    assert integrity.canonical_json({"t": value}) == '{"t":"2026-01-05T10:22:01.123"}'


def test_canonical_misc_types():
    assert integrity.normalize(decimal.Decimal("12.50")) == "12.50"
    assert integrity.normalize(dt.date(2026, 3, 1)) == "2026-03-01"
    assert integrity.normalize("2026-03-01") == "2026-03-01"
    assert integrity.normalize(b"\x01\xff") == "01ff"
    assert integrity.normalize("Ravi's phone, 'quoted' ₹") == "Ravi's phone, 'quoted' ₹"
    aware = dt.datetime(2026, 1, 5, 15, 52, 1, 123000, tzinfo=dt.timezone(dt.timedelta(hours=5, minutes=30)))
    assert integrity.normalize(aware) == "2026-01-05T10:22:01.123"


def test_canonical_round_trip_through_json_and_mysql_format():
    row = {"seized_at": dt.datetime(2026, 2, 1, 9, 0, 0, 5000), "n": 7, "s": "x", "none": None}
    once = integrity.canonical_json(row)
    again = integrity.canonical_json(json.loads(once))
    assert once == again
    mysql_style = {"seized_at": "2026-02-01 09:00:00.005000", "n": 7, "s": "x", "none": None}
    assert integrity.canonical_json(mysql_style) == once


def test_entry_hash_changes_with_any_field():
    e = integrity.make_entry(1, "2026-01-01 00:00:00", "evidence", "INSERT", "1", {"a": 1}, integrity.GENESIS)
    for field, val in (("row", {"a": 2}), ("table", "x"), ("op", "UPDATE"), ("pk", "2"), ("seq", 2)):
        f = dict(e, **{field: val})
        assert integrity.entry_hash(f) != e["hash"]


# ---------- crypto ----------
def test_aes_gcm_round_trip_and_tamper(tmp_path):
    data = os.urandom(3 * 1024 * 1024 + 17)
    enc = crypto.encrypt_bytes(data, tmp_path)
    assert enc["sha256"] == __import__("hashlib").sha256(data).hexdigest()
    assert crypto.decrypt_file(enc["storage_uri"], enc["key"], tmp_path) == data
    assert integrity.sha256_file(tmp_path / enc["storage_uri"]) == enc["enc_sha256"]
    tamper_lib.flip_byte_in_file(tmp_path / enc["storage_uri"], 100)
    with pytest.raises(ValueError):
        crypto.decrypt_file(enc["storage_uri"], enc["key"], tmp_path)


def test_shamir_3_of_5():
    import itertools
    key = os.urandom(32)
    shares = [s for _, s in crypto.split_key(key, 42)]
    assert len(shares) == 5
    for combo in itertools.combinations(shares, 3):
        assert crypto.combine_shares(list(combo), 42) == key
    with pytest.raises(crypto.ShareError):
        crypto.combine_shares(shares[:2], 42)
    with pytest.raises(crypto.ShareError):
        crypto.combine_shares([shares[0], shares[0], shares[1]], 42)   # duplicates don't count
    with pytest.raises(crypto.ShareError):
        crypto.combine_shares(shares[:3], 43)                          # share for another item
    # two genuine shares + one forged share give a WRONG key (caught by share_hash / GCM tag)
    forged = shares[2][:-4] + "abcd"
    assert crypto.combine_shares([shares[0], shares[1], forged], 42) != key


# ---------- worker + verify ----------
@pytest.fixture()
def fresh():
    rebuild()
    w = make_world()
    w.phys = new_physical(w)
    db.call("sp_transfer", (w.io1, w.phys, w.io1, w.cust, w.malkhana, "STORAGE"))
    w.dig, w.enc, w.shares = new_digital(w)
    ledger_worker.drain()
    return w


def failing(report):
    return {s["name"]: s for s in report["steps"] if not s["ok"]}


def test_worker_ships_everything_and_verify_passes(fresh):
    led = db.mongo("auditor").ledger
    total = db.query_one("SELECT total, pending FROM v_outbox_stats")
    assert int(total["pending"]) == 0
    assert led.count_documents({}) == total["total"]
    anchor = integrity.latest_anchor(config.ANCHORS_PATH)
    head = led.find_one(sort=[("seq", -1)])
    assert anchor["seq"] == head["seq"] and anchor["head_hash"] == head["hash"]
    report = integrity.verify()
    assert report["ok"], failing(report)
    single = integrity.verify(fresh.phys)
    assert single["ok"] and single["blocks"]


def test_app_user_cannot_touch_ledger(fresh):
    from pymongo.errors import OperationFailure
    with pytest.raises(OperationFailure):
        db.mongo("app").ledger.find_one()
    with pytest.raises(OperationFailure):
        db.mongo("ledger").ledger.update_one({}, {"$set": {"hash": "0" * 64}})   # append-only role
    with pytest.raises(OperationFailure):
        db.mongo("ledger").ledger.delete_one({})


def test_worker_crash_mid_batch_is_idempotent(fresh):
    for _ in range(3):
        db.call("sp_log_access", (fresh.io1, "VIEW", fresh.phys, "OK", "x", "127.0.0.1"))
    new_physical(fresh, desc="crash test item")   # 4 outbox rows: evidence, custody, witness, evidence(update)
    with pytest.raises(RuntimeError):
        ledger_worker.ship_once(crash_after_append=2)
    pending = db.query_one("SELECT pending FROM v_outbox_stats")["pending"]
    assert int(pending) == 3      # block 1 acknowledged; block 2 appended but not acknowledged; 3-4 pending
    ledger_worker.drain()
    led = db.mongo("auditor").ledger
    stats = db.query_one("SELECT total, pending FROM v_outbox_stats")
    assert int(stats["pending"]) == 0 and led.count_documents({}) == stats["total"]
    assert len(led.distinct("seq")) == stats["total"]
    assert integrity.verify()["ok"]


def test_verify_detects_direct_mysql_edit(fresh):
    rec = db.query_one("SELECT custody_id FROM v_current_custody WHERE evidence_id = %s", (fresh.phys,))
    tamper_lib.mysql_direct_update("custody_record", "holder_officer_id = %s", "custody_id = %s",
                                   (fresh.io3, rec["custody_id"]), say=quiet)
    ledger_worker.drain()
    report = integrity.verify(fresh.phys)
    bad = failing(report)
    assert list(bad) == ["MySQL rows match their latest ledger snapshot"]
    f = bad["MySQL rows match their latest ledger snapshot"]["failures"][0]
    assert (f["table"], f["pk"], f["field"]) == ("custody_record", str(rec["custody_id"]), "holder_officer_id")
    assert f["expected"] == fresh.cust and f["found"] == fresh.io3 and f["seq"]
    # the triggers are back afterwards
    with pytest.raises(Exception):
        tamper_lib.root_mysql().cursor().execute("DELETE FROM custody_record LIMIT 1")


def test_verify_detects_consistent_ledger_rewrite_via_anchor(fresh):
    rec = db.query_one("SELECT custody_id FROM v_current_custody WHERE evidence_id = %s", (fresh.phys,))
    tamper_lib.mysql_direct_update("custody_record", "holder_officer_id = %s", "custody_id = %s",
                                   (fresh.io3, rec["custody_id"]), say=quiet)
    seq = tamper_lib.ledger_rewrite_consistently("custody_record", rec["custody_id"], "holder_officer_id",
                                                 fresh.io3, say=quiet)
    report = integrity.verify(fresh.phys)
    bad = failing(report)
    assert list(bad) == ["Ledger matches the external anchors"]
    assert any(f["seq"] >= seq for f in bad["Ledger matches the external anchors"]["failures"])


def test_verify_detects_naive_ledger_edit(fresh):
    seq = tamper_lib.ledger_naive_edit("evidence", fresh.phys, "description", "something else")
    bad = failing(integrity.verify())
    assert "Ledger hash chain is internally consistent" in bad
    assert bad["Ledger hash chain is internally consistent"]["failures"][0]["seq"] == seq


def test_verify_detects_modified_encrypted_file(fresh):
    tamper_lib.flip_byte_in_file(config.EVIDENCE_STORE / fresh.enc["storage_uri"])
    bad = failing(integrity.verify(fresh.dig))
    assert list(bad) == ["Encrypted files match their recorded hashes"]


def test_verify_detects_custody_gap_and_row_insert(fresh):
    rec = db.query_one("SELECT custody_id FROM v_current_custody WHERE evidence_id = %s", (fresh.phys,))
    tamper_lib.mysql_direct_update("custody_record", "received_at = received_at + INTERVAL 2 HOUR",
                                   "custody_id = %s", (rec["custody_id"],), say=quiet)
    bad = failing(integrity.verify(fresh.phys))
    assert "Custody chains have no gaps or branches" in bad
    assert "MySQL rows match their latest ledger snapshot" in bad


def test_offline_verifier(fresh, tmp_path):
    from tools.export_ledger import export
    out = tmp_path / "ledger.json"
    export(out)
    r = verify_files(out, config.ANCHORS_PATH)
    assert r["ok"] and r["blocks"] > 0
    head = integrity.latest_anchor(config.ANCHORS_PATH)
    assert verify_files(out, config.ANCHORS_PATH, (head["seq"], head["head_hash"]))["ok"]
    assert not verify_files(out, config.ANCHORS_PATH, (head["seq"], "f" * 64))["ok"]
    # a consistent rewrite of the exported file is still caught by the anchors
    entries = json.loads(out.read_text())
    entries[2]["row"]["status"] = "DISPOSED"
    prev = entries[1]["hash"]
    for e in entries[2:]:
        e["prev_hash"] = prev
        e["hash"] = integrity.entry_hash(e)
        prev = e["hash"]
    out.write_text(json.dumps(entries))
    r = verify_files(out, config.ANCHORS_PATH)
    assert not r["ok"] and r["anchor_failures"] and not r["chain_failures"]
