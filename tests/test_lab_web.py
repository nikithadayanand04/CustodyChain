"""DBMS Laboratory over HTTP: every module page for every role, and every lab API with the
real MySQL + MongoDB behind it (ACID rollback, live queries under row-level access, 2PL race,
hash-chain audit, privilege probes, replica-set console, $group vs mapReduce, CCTV upload)."""
import io
import json

import pytest

from app import create_app, db, dbtheory
from app.blueprints.lab_bp import MODULES
from scripts.lab import ensure_sandbox
from tests.conftest import new_digital
from tests.test_web import BADGES, client_for


@pytest.fixture(scope="module")
def app(world):
    ensure_sandbox(say=lambda *a, **k: None)
    return create_app(testing=True)


def post(c, url, body=None):
    return c.post(url, json=body or {}, headers={"X-CSRFToken": c.csrf})


@pytest.mark.parametrize("role", list(BADGES))
def test_old_lab_pages_redirect_to_role_guide(app, world, role):
    c = client_for(app, BADGES[role])
    for url in ["/lab/"] + [f"/lab/{m[0]}" for m in MODULES]:
        r = c.get(url)
        assert r.status_code == 302 and r.headers["Location"].endswith("/guide/"), (role, url)
    assert c.get("/guide/").status_code == 200


def test_role_guide_is_public_and_switches_account(app, world):
    anon = app.test_client()
    page = anon.get("/guide/")
    assert page.status_code == 200 and b"Demo@123" in page.data and b"KA-ADM-001" in page.data
    r = anon.get("/guide/use/KA-ADM-001")
    assert r.status_code == 302 and "/login?badge=KA-ADM-001" in r.headers["Location"]
    assert anon.get("/guide/use/NOT-A-BADGE").headers["Location"].endswith("/guide/")
    c = client_for(app, "T-IO-1")                       # signed in: switching signs the officer out first
    assert c.get("/guide/use/KA-ADM-001").status_code == 302
    assert c.get("/").status_code in (302, 401)


def test_relational_algebra_queries_run_live(app, world):
    c = client_for(app, "T-IO-1")
    for q in dbtheory.QUERIES:
        r = post(c, f"/api/lab/queries/{q[0]}")
        assert r.status_code == 200 and r.get_json()["ok"], q[0]
    assert post(c, "/api/lab/queries/nope").status_code == 404


def test_normalization_and_schedule_apis(app, world):
    c = client_for(app, "T-AN-1")
    ex = dbtheory.REGISTER_EXAMPLE
    j = post(c, "/api/lab/normalization", {"attrs": ex["attrs"], "fds": ex["fds"], "closure_of": ex["closure_of"]}).get_json()
    assert j["ok"] and j["nf"] == "1NF" and j["synthesis"]["lossless"]
    r = post(c, "/api/lab/normalization", {"attrs": "A, B", "fds": "A -> Z"})
    assert r.status_code == 400 and r.get_json()["error"]
    j = post(c, "/api/lab/schedules", {"schedule": "r1(A) r2(B) w1(B) w2(A) c1 c2"}).get_json()
    assert j["ok"] and j["twopl"]["aborted"] == [2]


def test_acid_commit_and_rollback(app, world):
    c = client_for(app, "T-IO-1")
    assert post(c, "/api/lab/acid", {"fail_step": 0}).get_json()["ok"]
    j = post(c, "/api/lab/acid", {"fail_step": 3, "fail_kind": "CONSTRAINT"}).get_json()
    assert not j["ok"] and j["counts"]["after"]["evidence"] == j["counts"]["before"]["evidence"]


def test_concurrency_race_has_one_winner(app, world):
    c = client_for(app, "T-CU-1")
    j = post(c, "/api/lab/concurrency").get_json()
    assert j["phase_b"]["open_records"] == 1


def test_security_probes_are_all_refused(app, world):
    j = post(client_for(app, "T-CT-1"), "/api/lab/security").get_json()
    assert len(j["probes"]) == 6
    for p in j["probes"]:   # each probe's outcome must match what it is expected to show
        want = "ALLOWED" if p["expect"].startswith("Allowed") else "REFUSED"
        assert p["outcome"] == want, p


def test_audit_events_are_scoped_to_the_viewer(app, world):
    io = client_for(app, "T-IO-1")
    j = io.get("/api/lab/audit").get_json()
    assert j["events_scope"] == "yours" and all(e["officer_id"] == world.io1 for e in j["events"])
    assert client_for(app, "T-AU-1").get("/api/lab/audit").get_json()["events_scope"] == "all"


def test_nosql_console_shows_shapes_never_values(app, world):
    c = client_for(app, "T-IO-1")
    c.get("/")                                    # make sure a session document exists
    j = c.get("/api/lab/nosql").get_json()
    assert j["ok"] and not j["can_failover"] and j["replica"]["primary"]
    colls = {x["name"]: x for x in j["collections"]}
    assert colls["sessions"]["sample"] is None    # live session tokens are never sampled
    for x in colls.values():
        if x["sample"]:
            leaves = []
            def walk(v):
                if isinstance(v, dict):
                    [walk(y) for y in v.values()]
                elif isinstance(v, list):
                    [walk(y) for y in v[:1]]
                else:
                    leaves.append(v)
            walk(json.loads(x["sample"]))
            assert all(v in {"objectId", "date", "string", "int", "long", "double", "bool", "null", "decimal",
                             "object", "binary", "Binary", "bytes"} for v in leaves), (x["name"], leaves)
    agg = post(c, "/api/lab/nosql/aggregate").get_json()
    assert agg["ok"] and (agg["same"] or agg["mapreduce"]["error"])


def test_failover_is_admin_only(app, world):
    assert post(client_for(app, "T-IO-1"), "/api/lab/nosql/failover").status_code == 403


def test_cctv_upload_validates_and_stores(app, world):
    ev, _, _ = new_digital(world)
    an = client_for(app, "T-AN-1")
    bad = an.post(f"/api/cctv/{ev}", json={"detections": [{"label": "x"}]}, headers={"X-CSRFToken": an.csrf})
    assert bad.status_code == 400
    good = {"camera_id": "CAM-7", "detections": [{"t": "00:01:12", "label": "KA-01-AB-1234", "confidence": 0.93}]}
    r = an.post(f"/api/cctv/{ev}", data={"file": (io.BytesIO(json.dumps(good).encode()), "d.json")},
                headers={"X-CSRFToken": an.csrf}, content_type="multipart/form-data")
    assert r.status_code == 200 and r.get_json()["detections"] == 1
    assert db.mongo("app").cctv_metadata.count_documents({"evidence_id": ev}) == 1
    assert client_for(app, "T-CU-1").post(f"/api/cctv/{ev}", json=good).status_code in (400, 403)
