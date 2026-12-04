"""Phase 4: Flask app — auth, lockout, RBAC (403 + DENIED log), CSRF, APIs, encryption, PDFs."""
import hashlib
import io
import os
import re

import pytest

os.environ.setdefault("LEDGER_GAP_GRACE", "0.5")

from app import create_app, crypto, db  # noqa: E402
from tests.conftest import PW, new_digital, new_physical, root_exec  # noqa: E402
from worker import ledger_worker  # noqa: E402

TOKEN_RE = re.compile(r'name="csrf-token" content="([^"]+)"')


@pytest.fixture(scope="module")
def app(world):
    a = create_app(testing=True)
    return a


def client_for(app, badge, password=PW):
    c = app.test_client()
    page = c.get("/login").get_data(as_text=True)
    token = TOKEN_RE.search(page).group(1)
    r = c.post("/login", data={"badge": badge, "password": password, "csrf_token": token})
    c.csrf = token
    c.login_status = r.status_code
    if r.status_code == 302:
        c.csrf = TOKEN_RE.search(c.get("/").get_data(as_text=True)).group(1)
    return c


def last_log(action_prefix=None):
    sql = "SELECT * FROM v_access_log"
    params = ()
    if action_prefix:
        sql += " WHERE action LIKE CONCAT(%s, '%%')"
        params = (action_prefix,)
    return db.query_one(sql + " ORDER BY log_id DESC LIMIT 1", params)


# ---------- authentication ----------
def test_login_success_and_logout(app, world):
    c = client_for(app, "T-IO-1")
    assert c.login_status == 302
    assert c.get("/").status_code == 200
    r = c.post("/logout", data={"csrf_token": c.csrf})
    assert r.status_code == 302
    assert c.get("/").status_code == 302   # back to login


def test_wrong_password_and_lockout(app, world):
    for i in range(5):
        c = client_for(app, "T-CU-2", "wrong-password")
        assert c.login_status == 401
    assert last_log("LOGIN")["outcome"] == "DENIED"
    # now even the right password is refused for 15 minutes
    c = client_for(app, "T-CU-2", PW)
    assert c.login_status == 401
    row = db.query_one("SELECT is_locked FROM v_officer_auth WHERE badge_no = 'T-CU-2'")
    assert row["is_locked"] == 1
    # an administrator can unlock
    admin = client_for(app, "KA-ADM-001")
    oid = db.query_one("SELECT officer_id FROM v_officers WHERE badge_no = 'T-CU-2'")["officer_id"]
    admin.post(f"/admin/officers/{oid}/active", data={"active": "1", "csrf_token": admin.csrf})
    assert client_for(app, "T-CU-2", PW).login_status == 302


def test_session_cookie_flags(app, world):
    c = app.test_client()
    page = c.get("/login").get_data(as_text=True)
    r = c.post("/login", data={"badge": "T-IO-1", "password": PW, "csrf_token": TOKEN_RE.search(page).group(1)})
    cookie = [h for h in r.headers.getlist("Set-Cookie") if h.startswith("cc_session=")][0]
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie


def test_idle_session_expires(app, world):
    import datetime as dt
    c = client_for(app, "T-IO-1")
    db.mongo("app").sessions.update_many({}, {"$set": {"expires_at": dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=1)}})
    r = c.get("/cases/")
    assert r.status_code == 302 and "/login" in r.headers["Location"]
    c.set_cookie("cc_intro", "1")
    assert "/login" in c.get("/").headers["Location"]       # "/" shows the intro only on a first visit


def test_first_visit_sees_intro(app, world):
    r = app.test_client().get("/")
    assert r.status_code == 302 and r.headers["Location"].endswith("/welcome")
    assert app.test_client().get("/welcome").status_code == 200


# ---------- CSRF ----------
def test_csrf_rejected(app, world):
    c = client_for(app, "T-IO-1")
    r = c.post("/api/transfer", json={"evidence_id": 1, "to_officer_id": 2, "to_unit_id": 1, "purpose": "STORAGE"})
    assert r.status_code == 400 and "expired" in r.get_json()["error"]
    r = c.post("/logout", data={})
    assert r.status_code == 400
    assert last_log("CSRF")["outcome"] == "DENIED"


# ---------- RBAC ----------
PAGES = {
    # every role has the workspace pages (row-level access decides WHAT they see); role-gated pages below
    "/": None, "/cases/": None, "/vault/": None, "/custody/": None, "/corrections/": None, "/guide/": None,
    "/profile": None, "/seizure/new": ("IO",), "/search/": None, "/verify/": ("COURT", "AUDITOR", "ADMIN"),
    "/reports/": ("AUDITOR", "ADMIN"), "/audit/": ("AUDITOR",), "/admin/": ("ADMIN",),
}
BADGES = {"IO": "T-IO-1", "ANALYST": "T-AN-1", "CUSTODIAN": "T-CU-1", "COURT": "T-CT-1", "ADMIN": "KA-ADM-001",
          "AUDITOR": "T-AU-1"}


@pytest.mark.parametrize("role", list(BADGES))
def test_role_page_access(app, world, role):
    c = client_for(app, BADGES[role])
    for path, allowed in PAGES.items():
        r = c.get(path)
        if allowed is None or role in allowed:
            assert r.status_code == 200, (role, path, r.status_code)
        else:
            assert r.status_code == 403, (role, path)
            log = last_log("PAGE")
            assert log["outcome"] == "DENIED" and log["badge_no"] == BADGES[role]


def test_evidence_outside_case_is_403_and_logged(app, world):
    ev = new_physical(world)
    c = client_for(app, "T-IO-3")       # IO not on the case team
    assert c.get(f"/evidence/{ev}").status_code == 403
    log = last_log("VIEW")
    assert log["outcome"] == "DENIED" and log["evidence_id"] == ev
    assert c.get(f"/api/chain/{ev}").status_code == 403
    assert client_for(app, "T-IO-1").get(f"/evidence/{ev}").status_code == 200


# ---------- transfer API ----------
def test_transfer_api_success_and_refusal(app, world):
    ev = new_physical(world)
    io2 = client_for(app, "T-IO-2")
    r = io2.post("/api/transfer", json={"evidence_id": ev, "to_officer_id": world.cust, "to_unit_id": world.malkhana,
                                        "purpose": "STORAGE"}, headers={"X-CSRFToken": io2.csrf})
    assert r.status_code == 403 and "current holder" in r.get_json()["error"]
    log = last_log("TRANSFER")
    assert log["outcome"] == "DENIED" and log["evidence_id"] == ev   # logged outside the rolled-back transaction
    io1 = client_for(app, "T-IO-1")
    r = io1.post("/api/transfer", json={"evidence_id": ev, "to_officer_id": world.cust, "to_unit_id": world.malkhana,
                                        "purpose": "STORAGE"}, headers={"X-CSRFToken": io1.csrf})
    assert r.status_code == 200 and r.get_json()["ok"]
    chain = io1.get(f"/api/chain/{ev}").get_json()["chain"]
    assert [x["purpose"] for x in chain] == ["SEIZURE", "STORAGE"]
    assert "Officer T-CU-1" in io1.get(f"/evidence/{ev}/timeline").get_data(as_text=True)


# ---------- seizure wizard API, witness, shares, decrypt ----------
def _reg(c, extra, file=None):
    data = {**extra, **({"file": file} if file else {})}
    return c.post("/api/seizure", data=data, headers={"X-CSRFToken": c.csrf}, content_type="multipart/form-data")


def test_seizure_api_digital_one_transaction_and_decrypt(app, world):
    data = os.urandom(50_000)
    sha = hashlib.sha256(data).hexdigest()
    io1 = client_for(app, "T-IO-1")
    form = {"case_id": world.case, "kind": "DIGITAL", "evidence_type": "cctv_export", "title": "Shop CCTV export",
            "description": "Shop CCTV export, camera 2", "seizure_place": "Commercial Street", "client_sha256": sha,
            "holders": [world.io1, world.io2, world.cust, world.analyst, world.auditor]}
    before = db.query_one("SELECT COUNT(*) AS n FROM v_evidence_overview")["n"]
    # the witness signs inside the same request: a wrong password or the seizing officer is refused
    # and NOTHING is written (no evidence row, no custody row)
    r = _reg(io1, {**form, "witness_badge": "T-IO-2", "witness_password": "nope"}, (io.BytesIO(data), "clip.mp4"))
    assert r.status_code == 403
    r = _reg(io1, {**form, "witness_badge": "T-IO-1", "witness_password": PW}, (io.BytesIO(data), "clip.mp4"))
    assert r.status_code in (400, 403)
    assert db.query_one("SELECT COUNT(*) AS n FROM v_evidence_overview")["n"] == before
    r = _reg(io1, {**form, "witness_badge": "T-IO-2", "witness_password": PW}, (io.BytesIO(data), "clip.mp4"))
    j = r.get_json()
    assert r.status_code == 200 and j["ok"] and j["sha256"] == sha and j["hash_match"]
    ev, shares = j["evidence_id"], [s["share"] for s in j["shares"]]
    assert len(shares) == 5
    row = db.query_one("SELECT status, item_no FROM v_evidence_overview WHERE evidence_id = %s", (ev,))
    assert row["status"] == "ACTIVE" and row["item_no"] >= 1                  # witnessed + activated atomically
    # a digital file is held as an encrypted object + key shares, not as a physical custody chain
    assert root_exec("SELECT COUNT(*) AS n FROM custody_record WHERE evidence_id = %s", (ev,))[0]["n"] == 0
    stored = {r["share_hash"] for r in db.query("SELECT share_hash FROM v_key_shares WHERE evidence_id = %s", (ev,))}
    assert stored == {crypto.share_hash(s) for s in shares}            # only hashes stored
    # decrypt: two shares are not enough, a tampered share is refused, three good shares return the file
    r = io1.post(f"/evidence/{ev}/decrypt", data={"share": shares[:2], "csrf_token": io1.csrf})
    assert r.status_code == 302
    bad = shares[2][:-1] + ("0" if shares[2][-1] != "0" else "1")
    r = io1.post(f"/evidence/{ev}/decrypt", data={"share": [shares[0], shares[1], bad], "csrf_token": io1.csrf})
    assert r.status_code == 302 and last_log("DOWNLOAD")["outcome"] == "DENIED"
    r = io1.post(f"/evidence/{ev}/decrypt", data={"share": [shares[4], shares[1], shares[3]], "csrf_token": io1.csrf})
    assert r.status_code == 200 and r.data == data
    assert last_log("DOWNLOAD")["outcome"] == "OK"


def test_seizure_api_physical_needs_no_file_or_hash(app, world):
    io1 = client_for(app, "T-IO-1")
    r = _reg(io1, {"case_id": world.case, "kind": "PHYSICAL", "evidence_type": "phone", "title": "Seized handset",
                   "description": "Handset of accused, sealed", "seizure_place": "Indiranagar", "seal_no": "SEAL-T-001",
                   "packaging": "Sealed evidence bag", "condition_note": "Screen cracked",
                   "witness_badge": "T-IO-2", "witness_password": PW})
    j = r.get_json()
    assert r.status_code == 200, j
    assert j["ok"] and j["sha256"] is None and j["shares"] == []
    ev = j["evidence_id"]
    assert root_exec("SELECT COUNT(*) AS n FROM custody_record WHERE evidence_id = %s", (ev,))[0]["n"] == 1
    assert root_exec("SELECT seal_no FROM physical_seal WHERE evidence_id = %s", (ev,))[0]["seal_no"] == "SEAL-T-001"
    # a physical item never gets a SHA-256
    assert root_exec("SELECT sha256 FROM evidence WHERE evidence_id = %s", (ev,))[0]["sha256"] is None
    # the same seal number cannot be used twice (UNIQUE), and the refusal says so
    r = _reg(io1, {"case_id": world.case, "kind": "PHYSICAL", "evidence_type": "phone", "title": "Another handset",
                   "description": "Second handset", "seizure_place": "Indiranagar", "seal_no": "SEAL-T-001",
                   "packaging": "Bag", "condition_note": "Intact", "witness_badge": "T-IO-2", "witness_password": PW})
    assert r.status_code >= 400 and "already registered" in r.get_json()["error"]


def test_upload_whitelist_and_hash_mismatch(app, world):
    io1 = client_for(app, "T-IO-1")
    base = {"case_id": world.case, "kind": "DIGITAL", "evidence_type": "document", "title": "Doc", "description": "x" * 10,
            "seizure_place": "Somewhere", "holders": [world.io1, world.io2, world.cust, world.analyst, world.auditor],
            "witness_badge": "T-IO-2", "witness_password": PW}
    r = _reg(io1, base, (io.BytesIO(b"MZ..."), "payload.exe"))
    assert r.status_code == 400 and "not accepted" in r.get_json()["error"]
    r = _reg(io1, {**base, "client_sha256": "0" * 64}, (io.BytesIO(b"hello"), "a.txt"))
    assert r.status_code == 400 and "hashes differ" in r.get_json()["error"]


def test_derived_and_report_api(app, world):
    ev = new_physical(world)
    an = client_for(app, "T-AN-1")
    holders = [world.io1, world.io2, world.cust, world.analyst, world.auditor]
    r = an.post(f"/api/derived/{ev}", data={"evidence_type": "forensic_image", "description": "E01 image", "holders": holders,
                                            "file": (io.BytesIO(b"EVF" + os.urandom(1000)), "img.e01")},
                headers={"X-CSRFToken": an.csrf}, content_type="multipart/form-data")
    assert r.get_json()["ok"]
    r = an.post(f"/api/report/{ev}", data={"tool": "Autopsy", "tool_version": "4.21", "findings": '{"results": {"emails": 3}}',
                                           "holders": holders, "file": (io.BytesIO(b"%PDF-1.4 report"), "r.pdf")},
                headers={"X-CSRFToken": an.csrf}, content_type="multipart/form-data")
    assert r.get_json()["ok"]
    rep = db.mongo("app").forensic_reports.find_one({"evidence_id": ev})
    assert rep["tool"] == "Autopsy" and rep["findings"]["results"]["emails"] == 3
    r = an.post(f"/api/report/{ev}", data={"tool": "Autopsy", "findings": "{not json", "holders": holders,
                                           "file": (io.BytesIO(b"x"), "r.txt")},
                headers={"X-CSRFToken": an.csrf}, content_type="multipart/form-data")
    assert r.status_code == 400
    # an IO cannot use the analyst-only endpoint
    io1 = client_for(app, "T-IO-1")
    assert io1.post(f"/api/derived/{ev}", data={}, headers={"X-CSRFToken": io1.csrf}).status_code == 403


# ---------- search / palette ----------
def test_search_api_and_injection(app, world):
    new_physical(world, desc="Searchable Pixel 7")
    c = client_for(app, "T-IO-1")
    j = c.get("/api/search?q=Pixel").get_json()
    assert j["total"] >= 1
    j = c.get("/api/search", query_string={"q": "' OR 1=1 -- ", "sort": "x; DROP TABLE evidence"}).get_json()
    assert j["total"] == 0
    assert c.get("/search/?q=Pixel&type=phone").status_code == 200
    assert c.get("/api/palette?q=Pixel").get_json()["items"]


# ---------- transport ----------
def test_transport_api_key_and_bucket(app, world):
    admin = client_for(app, "KA-ADM-001")
    admin.post("/admin/vehicles", data={"reg_no": "KA-01-T-0001", "unit_id": world.cyber_unit, "csrf_token": admin.csrf})
    with admin.session_transaction() as s:
        key = s.get("new_vehicle_key", {}).get("key")
    if key is None:  # the page consumed it — read it from the rendered admin page
        page = admin.get("/admin/").get_data(as_text=True)
        key = re.search(r'class="share-code">(veh_[^<]+)<', page).group(1)
    ev = new_physical(world)
    db.call("sp_transfer", (world.io1, ev, world.io1, world.io2, world.cyber_unit, "TRANSPORT"))
    cust = db.query_one("SELECT custody_id FROM v_current_custody WHERE evidence_id = %s", (ev,))["custody_id"]
    c = app.test_client()
    assert c.post("/api/transport", json={"custody_id": cust, "lat": 12.97, "lng": 77.59},
                  headers={"X-API-Key": "wrong"}).status_code == 401
    for i in range(3):
        r = c.post("/api/transport", json={"custody_id": cust, "lat": 12.97 + i / 1000, "lng": 77.59,
                                           "t": f"2026-10-01T10:0{i}:00Z", "seal_intact": i < 2},
                   headers={"X-API-Key": key})
        assert r.status_code == 200, r.get_json()
    b = db.mongo("app").transport_buckets.find_one({"custody_id": cust})
    assert b["count"] == 3 and b["seal_broken"] is True and len(b["points"]) == 3
    io1 = client_for(app, "T-IO-1")
    legs = io1.get(f"/api/transport/{ev}").get_json()["legs"]
    assert len(legs[0]["points"]) == 3
    # a closed / non-transport leg is refused
    db.call("sp_transfer", (world.io2, ev, world.io2, world.cust, world.malkhana, "STORAGE"))
    assert c.post("/api/transport", json={"custody_id": cust, "lat": 12.9, "lng": 77.5},
                  headers={"X-API-Key": key}).status_code == 409


# ---------- court + PDFs + verify API ----------
def test_court_submission_pdfs_and_verify_api(app, world):
    ev = new_physical(world)
    ledger_worker.drain()
    io1 = client_for(app, "T-IO-1")
    r = io1.post(f"/evidence/{ev}/court", data={"court_unit_id": world.court, "csrf_token": io1.csrf})
    assert r.status_code == 302
    sub = db.query_one("SELECT * FROM v_court_submissions WHERE evidence_id = %s", (ev,))
    assert sub and sub["ledger_seq"] > 0 and len(sub["ledger_head_hash"]) == 64
    pdf = io1.get(f"/submissions/{sub['submission_id']}/certificate.pdf")
    assert pdf.status_code == 200 and pdf.data.startswith(b"%PDF")
    assert hashlib.sha256(pdf.data).hexdigest() == sub["certificate_sha256"]
    coc = io1.get(f"/evidence/{ev}/custody.pdf")
    assert coc.status_code == 200 and coc.data.startswith(b"%PDF")
    ledger_worker.drain()
    au = client_for(app, "T-AU-1")
    rep = au.get(f"/api/verify/{ev}").get_json()
    assert rep["ok"], [s for s in rep["steps"] if not s["ok"]]
    assert io1.get(f"/api/verify/{ev}").status_code == 403


def test_audit_csv_and_ledger_export(app, world):
    au = client_for(app, "T-AU-1")
    r = au.get("/audit/export.csv?outcome=DENIED")
    assert r.status_code == 200 and r.data.startswith(b"log_id,at,")
    assert all(b"DENIED" in line for line in r.data.splitlines()[1:] if line)
    j = au.get("/audit/ledger.json")
    assert j.status_code == 200 and isinstance(j.get_json(), list)


def test_corrections_flow_via_pages(app, world):
    ev = new_physical(world)
    io2 = client_for(app, "T-IO-2")
    io2.post("/corrections/request", data={"target_table": "evidence", "target_id": ev, "field_name": "description",
                                           "new_value": "Seized phone (black)", "reason": "Colour missing from entry",
                                           "csrf_token": io2.csrf})
    corr = db.query_one("SELECT * FROM v_corrections WHERE target_id = %s AND target_table = 'evidence'", (ev,))
    assert corr["status"] == "PENDING"
    io2.post(f"/corrections/{corr['correction_id']}/decide", data={"decision": "approve", "csrf_token": io2.csrf})
    assert db.query_one("SELECT status FROM v_corrections WHERE correction_id = %s", (corr["correction_id"],))[
        "status"] == "PENDING"
    io1 = client_for(app, "T-IO-1")
    io1.post(f"/corrections/{corr['correction_id']}/decide", data={"decision": "approve", "csrf_token": io1.csrf})
    assert db.query_one("SELECT status FROM v_corrections WHERE correction_id = %s", (corr["correction_id"],))[
        "status"] == "APPROVED"
    page = io1.get(f"/evidence/{ev}").get_data(as_text=True)
    assert "Seized phone (black)" in page


def test_security_headers_and_404(app, world):
    c = client_for(app, "T-IO-1")
    r = c.get("/")
    assert r.headers["X-Frame-Options"] == "DENY" and "default-src 'self'" in r.headers["Content-Security-Policy"]
    assert c.get("/evidence/999999").status_code == 404


def test_template_autoescape(app, world):
    ev = db.call_one("sp_register_seizure", (world.io1, world.case, "PHYSICAL", "phone", "<script>alert(1)</script>",
                                             "<img src=x onerror=alert(2)>", None, None, None, None, None, None, None,
                                             None))["evidence_id"]
    page = client_for(app, "T-IO-1").get(f"/evidence/{ev}").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in page and "&lt;script&gt;" in page
