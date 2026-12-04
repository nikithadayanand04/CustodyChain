"""Read-side helpers shared by pages and APIs (everything reads v_* views)."""
import hashlib
from pathlib import Path

from flask import abort
from flask_login import current_user
from werkzeug.utils import secure_filename

from . import config, db
from .audit import log_access
from .integrity import latest_anchor

PURPOSE_ROLE = {"STORAGE": "CUSTODIAN", "ANALYSIS": "ANALYST", "COURT": "COURT", "TRANSPORT": None}


def can_view_case(case_id, officer_id=None):
    oid = officer_id or current_user.officer_id
    return db.query_one("SELECT 1 AS ok FROM v_case_access WHERE officer_id = %s AND case_id = %s",
                        (oid, case_id)) is not None


def visible_case_ids(officer_id=None):
    oid = officer_id or current_user.officer_id
    return [r["case_id"] for r in db.query("SELECT case_id FROM v_case_access WHERE officer_id = %s", (oid,))]


def evidence_or_403(evidence_id, action="VIEW"):
    ev = db.query_one("SELECT * FROM v_evidence_overview WHERE evidence_id = %s", (evidence_id,))
    if not ev:
        abort(404)
    if not can_view_case(ev["case_id"]):
        log_access(action, evidence_id=evidence_id, outcome="DENIED",
                   detail=f"{current_user.role} has no access to case {ev['case_id']}")
        abort(403, description="You are not on this item's case team, so its records are hidden. "
                               "Ask the case's lead officer to add you if you need access.")
    return ev


def case_or_403(case_id):
    c = db.query_one("SELECT * FROM v_cases WHERE case_id = %s", (case_id,))
    if not c:
        abort(404)
    if not can_view_case(case_id):
        log_access("VIEW_CASE", outcome="DENIED", detail=f"case {case_id}")
        abort(403, description="You are not on this case team. Ask the lead officer to add you.")
    return c


def corrections_for(table, target_ids):
    if not target_ids:
        return []
    marks = ",".join(["%s"] * len(target_ids))
    return db.query(f"SELECT * FROM v_corrections WHERE target_table = %s AND target_id IN ({marks}) "
                    "ORDER BY created_at", (table, *target_ids))


def overlay(row, corrections, id_field):
    """Return {field: (corrected_value, correction)} for APPROVED corrections.
    The original row is never edited — the approved correction is shown on top of it."""
    out = {}
    for c in corrections:
        if c["status"] == "APPROVED" and c["target_id"] == row[id_field]:
            out[c["field_name"]] = (c["new_value"], c)
    return out


def chain(evidence_id):
    return db.query("SELECT * FROM v_chain WHERE evidence_id = %s ORDER BY hop", (evidence_id,))


def gaps(evidence_id):
    return {g["custody_id"]: g for g in
            db.query("SELECT * FROM v_custody_gaps WHERE evidence_id = %s", (evidence_id,))}


def provenance(evidence_id):
    root = db.query_one("SELECT root_id FROM v_provenance WHERE evidence_id = %s", (evidence_id,))
    if not root:
        return []
    return db.query("SELECT * FROM v_provenance WHERE root_id = %s ORDER BY path", (root["root_id"],))


def tree_from_rows(rows):
    nodes = {r["evidence_id"]: dict(r, children=[]) for r in rows}
    roots = []
    for r in rows:
        parent = nodes.get(r["parent_evidence_id"])
        (parent["children"] if parent else roots).append(nodes[r["evidence_id"]])
    return roots


def officers(role=None, active=True):
    sql, params = "SELECT * FROM v_officers WHERE is_active = %s", [1 if active else 0]
    if role:
        sql += " AND role = %s"
        params.append(role)
    return db.query(sql + " ORDER BY role, full_name", tuple(params))


def units(unit_type=None):
    if unit_type:
        return db.query("SELECT * FROM v_units WHERE unit_type = %s ORDER BY unit_name", (unit_type,))
    return db.query("SELECT * FROM v_units ORDER BY unit_type, unit_name")


def anchor():
    return latest_anchor(config.ANCHORS_PATH)


def allowed_file(name):
    return "." in name and name.rsplit(".", 1)[1].lower() in config.ALLOWED_EXTENSIONS


def check_upload(fs):
    """Validate an uploaded FileStorage; returns (safe_name, error)."""
    if not fs or not fs.filename:
        return None, "Choose a file to upload."
    name = secure_filename(fs.filename) or "upload.bin"
    if not allowed_file(name):
        return None, ("That file type is not accepted. Allowed: "
                      + ", ".join(sorted(config.ALLOWED_EXTENSIONS)) + ".")
    return name, None


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def store_path(uri):
    p = (Path(config.EVIDENCE_STORE) / uri).resolve()
    if Path(config.EVIDENCE_STORE).resolve() not in p.parents:
        abort(404)
    return p


def evid(evidence_id):
    """Display form of an evidence number: EV-0042."""
    return f"EV-{int(evidence_id):04d}"


def notifications(officer_id=None, role=None):
    """Things that genuinely need this officer's attention — every entry comes from a view."""
    from flask import url_for
    oid = officer_id or current_user.officer_id
    role = role or current_user.role
    out = []
    for r in db.query("SELECT * FROM v_pending_acks WHERE holder_officer_id = %s ORDER BY received_at", (oid,)):
        out.append({"kind": "ack", "title": f"Acknowledge receipt of {evid(r['evidence_id'])}",
                    "text": f"{r['title']} — handed to you for {r['purpose'].lower()}", "at": r["received_at"],
                    "url": url_for("evidence.detail", evidence_id=r["evidence_id"]) + "#custody"})
    if role in ("IO", "ADMIN"):
        sql = ("SELECT v.* FROM v_corrections v JOIN v_cases c ON c.case_id = v.case_id WHERE v.status = 'PENDING' "
               "AND v.requested_by <> %s" + ("" if role == "ADMIN" else " AND c.lead_officer_id = %s"))
        for r in db.query(sql + " ORDER BY v.created_at", (oid,) if role == "ADMIN" else (oid, oid)):
            out.append({"kind": "decide", "title": f"Decide correction #{r['correction_id']}",
                        "text": f"{r['target_table']} #{r['target_id']} · {r['field_name']} — {r['requested_by_name']}",
                        "at": r["created_at"], "url": url_for("corrections.inbox")})
    for r in db.query("SELECT evidence_id, title, seized_at FROM v_evidence_overview WHERE status = 'SEALED_PENDING' "
                      "AND seized_by = %s", (oid,)):
        out.append({"kind": "witness", "title": f"{evid(r['evidence_id'])} awaits a witness signature",
                    "text": r["title"], "at": r["seized_at"],
                    "url": url_for("evidence.detail", evidence_id=r["evidence_id"]) + "#witness"})
    ids = ",".join(str(i) for i in visible_case_ids(oid)) or "-1"
    for r in db.query(f"SELECT i.*, e.title FROM v_integrity_checks i JOIN v_evidence_overview e ON e.evidence_id = "
                      f"i.evidence_id WHERE i.result = 'FAIL' AND e.case_id IN ({ids}) AND i.check_id = (SELECT "
                      f"MAX(check_id) FROM v_integrity_checks x WHERE x.evidence_id = i.evidence_id)"):
        out.append({"kind": "alert", "title": f"Integrity check FAILED for {evid(r['evidence_id'])}",
                    "text": r["detail"] or r["title"], "at": r["checked_at"],
                    "url": url_for("evidence.detail", evidence_id=r["evidence_id"]) + "#fingerprint"})
    if role in ("ADMIN", "AUDITOR"):
        for r in db.query("SELECT * FROM v_access_log WHERE action = 'SEAL_BROKEN' AND at >= NOW() - INTERVAL 7 DAY "
                          "ORDER BY at DESC LIMIT 5"):
            out.append({"kind": "alert", "title": f"Broken seal reported on {evid(r['evidence_id'])}",
                        "text": r["detail"], "at": r["at"],
                        "url": url_for("evidence.detail", evidence_id=r["evidence_id"]) + "#transport"})
    return out
