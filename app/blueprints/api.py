"""JSON REST endpoints (session-authenticated, CSRF via X-CSRFToken header),
plus /api/transport which vehicles call with a per-vehicle API key."""
import datetime as dt
import hashlib

from flask import Blueprint, jsonify, request
from flask_login import current_user

from .. import actions, db, integrity, services
from ..audit import log_access
from ..auth import login_required_all, roles
from ..transport import BucketFull, record_ping

bp = Blueprint("api", __name__, url_prefix="/api")


def _err(exc):
    return jsonify(ok=False, error=exc.msg), exc.status


@bp.route("/seizure", methods=["POST"])
@roles("IO")
def seizure():
    """Guided registration — one atomic database transaction (sp_register_evidence)."""
    try:
        return jsonify(ok=True, **actions.register_evidence(request.form, request.files.get("file")))
    except actions.ActionError as exc:
        return _err(exc)


@bp.route("/cases")
@login_required_all
def cases_lookup():
    """Case search for the registration wizard (IO: only cases on which they serve)."""
    q = (request.args.get("q") or "").strip()[:60]
    sql = ("SELECT c.case_id, c.fir_no, c.title, c.status, c.lead_name, c.evidence_count, c.registered_on, c.sections "
           "FROM v_cases c JOIN v_case_team t ON t.case_id = c.case_id AND t.officer_id = %s "
           "WHERE c.status <> 'CLOSED'")
    params = [current_user.officer_id]
    if q:
        sql += " AND (c.fir_no LIKE CONCAT('%%', %s, '%%') OR c.title LIKE CONCAT('%%', %s, '%%'))"
        params += [q, q]
    rows = db.query(sql + " ORDER BY c.registered_on DESC LIMIT 20", tuple(params))
    return jsonify(cases=[{k: integrity.normalize(v) for k, v in r.items()} for r in rows])


@bp.route("/evidence/<int:evidence_id>/verify", methods=["POST"])
@login_required_all
def verify_item(evidence_id):
    try:
        return jsonify(actions.verify_item(evidence_id))
    except actions.ActionError as exc:
        return _err(exc)


@bp.route("/custody/<int:custody_id>/ack", methods=["POST"])
@login_required_all
def acknowledge(custody_id):
    body = request.get_json(silent=True) or request.form
    try:
        return jsonify(ok=True, **actions.acknowledge(custody_id, str(body.get("seal_intact", "1")) in ("1", "true", "True"),
                                                     body.get("note", "")))
    except actions.ActionError as exc:
        return _err(exc)


@bp.route("/custody/network")
@login_required_all
def custody_network():
    """Every hand-over the officer may see (edges) and the officers involved (nodes)."""
    a = request.args
    sql = ("SELECT t.* FROM v_custody_transfers t JOIN v_case_access x ON x.case_id = t.case_id AND x.officer_id = %s "
           "WHERE 1=1")
    params = [current_user.officer_id]
    if a.get("officer", type=int):
        sql += " AND (t.from_officer_id = %s OR t.to_officer_id = %s)"
        params += [a.get("officer", type=int)] * 2
    if a.get("from"):
        sql += " AND t.received_at >= %s"
        params.append(a["from"][:10])
    if a.get("to"):
        sql += " AND t.received_at < %s + INTERVAL 1 DAY"
        params.append(a["to"][:10])
    edges = db.query(sql + " ORDER BY t.received_at", tuple(params))
    ids = {e["from_officer_id"] for e in edges} | {e["to_officer_id"] for e in edges}
    nodes = db.query("SELECT officer_id, full_name, role, badge_no, unit_name FROM v_officers WHERE officer_id IN (%s)"
                     % (",".join(str(i) for i in ids) or "-1")) if ids else []
    return jsonify(nodes=nodes, edges=[{k: integrity.normalize(v) for k, v in e.items()} for e in edges],
                   count=len(edges))


@bp.route("/notifications")
@login_required_all
def notifications():
    notes = services.notifications()
    return jsonify(count=len(notes), items=[{**n, "at": integrity.normalize(n["at"])} for n in notes[:20]])


@bp.route("/seizure/<int:evidence_id>/witness", methods=["POST"])
@roles("IO")
def witness(evidence_id):
    body = request.get_json(silent=True) or request.form
    try:
        return jsonify(ok=True, **actions.witness_and_activate(evidence_id, body.get("badge", ""),
                                                                body.get("password", "")))
    except actions.ActionError as exc:
        return _err(exc)


@bp.route("/derived/<int:evidence_id>", methods=["POST"])
@roles("ANALYST")
def derived(evidence_id):
    try:
        return jsonify(ok=True, **actions.register_derived(evidence_id, request.form, request.files.get("file")))
    except actions.ActionError as exc:
        return _err(exc)


@bp.route("/report/<int:evidence_id>", methods=["POST"])
@roles("ANALYST")
def report(evidence_id):
    try:
        return jsonify(ok=True, **actions.upload_report(evidence_id, request.form, request.files.get("file")))
    except actions.ActionError as exc:
        return _err(exc)


@bp.route("/cctv/<int:evidence_id>", methods=["POST"])
@roles("ANALYST", "IO")
def cctv_upload(evidence_id):
    """CCTV analytics output (JSON) for an exported clip → MongoDB cctv_metadata (schema-validated)."""
    import datetime as dt
    import json
    from pymongo.errors import WriteError
    ev = services.evidence_or_403(evidence_id, "CCTV")
    if ev["evidence_type"] not in ("cctv_export", "extracted_file", "forensic_image"):
        return jsonify(ok=False, error="Detections can only be attached to a CCTV export or extracted video file."), 400
    fs = request.files.get("file")
    try:
        body = json.loads(fs.read(5 * 1024 * 1024).decode("utf-8")) if fs else (request.get_json(silent=True) or {})
    except (ValueError, UnicodeDecodeError):
        return jsonify(ok=False, error="That file is not valid JSON. Export the detections as JSON and try again."), 400
    dets = body.get("detections") if isinstance(body, dict) else None
    if not isinstance(dets, list) or not dets:
        return jsonify(ok=False, error='The JSON needs a "detections" list, e.g. [{"t": "00:01:12", "label": "KA-01-AB-1234", '
                                       '"confidence": 0.93}].'), 400
    clean = []
    for d in dets[:5000]:
        if not isinstance(d, dict) or "t" not in d or "label" not in d:
            return jsonify(ok=False, error='Every detection needs at least "t" (time in the clip) and "label".'), 400
        c = {k: v for k, v in d.items() if isinstance(k, str) and not k.startswith("$")}
        c["t"], c["label"] = str(d["t"])[:20], str(d["label"])[:80]
        if c.get("confidence") is not None:
            try:
                c["confidence"] = float(c["confidence"])
            except (TypeError, ValueError):
                c.pop("confidence")
        clean.append(c)
    doc = {"evidence_id": evidence_id, "camera_id": str(body.get("camera_id") or "unknown")[:60],
           "location": (str(body["location"])[:200] if body.get("location") else None),
           "source": str(body.get("source") or "unspecified")[:80], "uploaded_by": current_user.officer_id,
           "uploaded_at": dt.datetime.now(dt.timezone.utc), "detections": clean}
    try:
        res = db.mongo("app").cctv_metadata.insert_one(doc)
    except WriteError as exc:
        return jsonify(ok=False, error="MongoDB rejected the document (schema validator): " + str(exc)[:200]), 400
    log_access("CCTV_UPLOAD", evidence_id=evidence_id, detail=f"{len(clean)} detections from camera {doc['camera_id']}")
    return jsonify(ok=True, id=str(res.inserted_id), detections=len(clean))


@bp.route("/transfer", methods=["POST"])
@login_required_all
def transfer():
    body = request.get_json(silent=True) or request.form
    try:
        ev = int(body.get("evidence_id"))
    except (TypeError, ValueError):
        return jsonify(ok=False, error="Missing evidence_id."), 400
    try:
        r = actions.transfer(ev, body.get("to_officer_id"), body.get("to_unit_id"), body.get("purpose"))
        return jsonify(ok=True, **r)
    except actions.ActionError as exc:
        return _err(exc)


@bp.route("/chain/<int:evidence_id>")
@login_required_all
def chain(evidence_id):
    services.evidence_or_403(evidence_id)
    rows = services.chain(evidence_id)
    gaps = services.gaps(evidence_id)
    log_access("API_CHAIN", evidence_id=evidence_id)
    return jsonify(ok=True, evidence_id=evidence_id, chain=[{
        "custody_id": r["custody_id"], "hop": r["hop"], "holder": r["holder_name"], "badge": r["holder_badge"],
        "holder_id": r["holder_officer_id"], "role": r["holder_role"],
        "unit": r["unit_name"], "purpose": r["purpose"], "previous": r["prev_holder_name"],
        "received_at": integrity.normalize(r["received_at"]), "released_at": integrity.normalize(r["released_at"]),
        "acknowledged_at": integrity.normalize(r["acknowledged_at"]), "seal_intact": r["ack_seal_intact"],
        "ack_note": r["ack_note"],
        "gap_status": gaps.get(r["custody_id"], {}).get("gap_status")} for r in rows])


@bp.route("/search")
@login_required_all
def search():
    from .search import run_search
    rows, total, _ = run_search(request.args)
    return jsonify(ok=True, total=total, rows=[{k: integrity.normalize(v) for k, v in r.items()} for r in rows])


@bp.route("/palette")
@login_required_all
def palette():
    """Ctrl+K command palette: pages + matching evidence + cases."""
    from ..ui import nav_items, oversight_items
    from flask import url_for
    q = (request.args.get("q") or "").strip()[:100]
    items = [{"kind": "page", "label": label, "icon": bi, "url": url_for(ep)}
             for ep, label, _sprite, bi, _roles in nav_items() + oversight_items()
             if not q or q.lower() in label.lower()]
    if q:
        num = q.lstrip("#")
        if num.isdigit():
            ev = db.query_one("SELECT evidence_id, case_id, description FROM v_evidence_overview WHERE evidence_id = %s",
                              (int(num),))
            if ev and services.can_view_case(ev["case_id"]):
                items.insert(0, {"kind": "evidence", "label": f"#{ev['evidence_id']} · {ev['description']}",
                                 "icon": "box", "url": url_for("evidence.detail", evidence_id=ev["evidence_id"])})
        rows, _ = db.call("sp_search_evidence", (current_user.officer_id, None, None, None, None, None, q,
                                                 "seized_at", "DESC", 6, 0, None, None))
        for r in rows:
            items.append({"kind": "evidence", "label": f"#{r['evidence_id']} · {r['description']}",
                          "sub": r["fir_no"], "icon": "box",
                          "url": url_for("evidence.detail", evidence_id=r["evidence_id"])})
        if current_user.role in ("IO", "ADMIN", "AUDITOR"):
            for c in db.query("SELECT c.case_id, c.fir_no, c.title FROM v_cases c JOIN v_case_access a ON "
                              "a.case_id = c.case_id WHERE a.officer_id = %s AND (c.title LIKE CONCAT('%%', %s, '%%') "
                              "OR c.fir_no LIKE CONCAT('%%', %s, '%%')) LIMIT 4", (current_user.officer_id, q, q)):
                items.append({"kind": "case", "label": f"{c['fir_no']} · {c['title']}", "icon": "folder2",
                              "url": url_for("cases.detail", case_id=c["case_id"])})
    return jsonify(items=items[:14])


@bp.route("/verify/<int:evidence_id>")
@roles("COURT", "AUDITOR", "ADMIN")
def verify_one(evidence_id):
    services.evidence_or_403(evidence_id, "VERIFY")
    report = integrity.verify(evidence_id)
    log_access("VERIFY", evidence_id=evidence_id, detail="passed" if report["ok"] else "FAILED")
    return jsonify(report)


@bp.route("/verify")
@roles("COURT", "AUDITOR", "ADMIN")
def verify_all():
    report = integrity.verify(None)
    log_access("VERIFY", detail="whole system: " + ("passed" if report["ok"] else "FAILED"))
    return jsonify(report)


# ---------- transport ----------
@bp.route("/transport", methods=["POST"])
def transport_ping():
    """GPS ping from a transport vehicle. Header: X-API-Key. Body: {custody_id, lat, lng, t?, seal_intact}."""
    key = request.headers.get("X-API-Key", "")
    vehicle = db.query_one("SELECT * FROM v_vehicle_keys WHERE api_key_hash = %s",
                           (hashlib.sha256(key.encode()).hexdigest(),)) if key else None
    if not vehicle:
        log_access("TRANSPORT_PING", outcome="DENIED", detail="bad or missing API key")
        return jsonify(ok=False, error="Unknown vehicle API key."), 401
    body = request.get_json(silent=True) or {}
    try:
        custody_id = int(body["custody_id"])
        lat, lng = float(body["lat"]), float(body["lng"])
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        return jsonify(ok=False, error="Body needs custody_id, lat and lng (decimal degrees)."), 400
    rec = db.query_one("SELECT * FROM v_current_custody WHERE custody_id = %s", (custody_id,))
    if not rec or rec["purpose"] != "TRANSPORT":
        log_access("TRANSPORT_PING", outcome="DENIED", detail=f"{vehicle['reg_no']}: custody {custody_id} not in transit")
        return jsonify(ok=False, error="That custody record is not an open TRANSPORT leg."), 409
    t = body.get("t")
    try:
        ts = dt.datetime.fromisoformat(t.replace("Z", "+00:00")) if t else dt.datetime.now(dt.timezone.utc)
    except ValueError:
        return jsonify(ok=False, error="t must be an ISO-8601 timestamp."), 400
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=dt.timezone.utc)
    seal = bool(body.get("seal_intact", True))
    try:
        record_ping(custody_id, rec["evidence_id"], vehicle["reg_no"], lat, lng, ts, seal)
    except BucketFull as exc:
        return jsonify(ok=False, error=str(exc)), 429
    if not seal:
        log_access("SEAL_BROKEN", evidence_id=rec["evidence_id"], outcome="OK",
                   detail=f"{vehicle['reg_no']} reported a broken seal at {lat:.5f},{lng:.5f}")
    return jsonify(ok=True)


@bp.route("/transport/<int:evidence_id>")
@login_required_all
def transport_track(evidence_id):
    services.evidence_or_403(evidence_id)
    legs = {}
    for b in db.mongo("app").transport_buckets.find({"evidence_id": evidence_id}).sort([("custody_id", 1),
                                                                                        ("hour", 1)]):
        leg = legs.setdefault(b["custody_id"], {"custody_id": b["custody_id"], "vehicle": b.get("vehicle"),
                                               "points": [], "seal_broken": False})
        leg["seal_broken"] = leg["seal_broken"] or b.get("seal_broken", False)
        for p in b["points"]:
            lng, lat = p["loc"]["coordinates"]
            leg["points"].append({"t": p["t"].isoformat(), "lat": lat, "lng": lng, "seal": p["seal_intact"]})
    for leg in legs.values():
        leg["points"].sort(key=lambda p: p["t"])
    return jsonify(ok=True, legs=list(legs.values()))
