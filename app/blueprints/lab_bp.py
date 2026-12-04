"""DBMS Laboratory engine endpoints (JSON, all logged). The Lab pages were retired from the website
(they redirect to the Role guide); the endpoints stay for the automated tests and demo scripts."""
import time

from flask import Blueprint, abort, jsonify, redirect, render_template, request, url_for
from flask_login import current_user
from pymongo.errors import PyMongoError

from .. import config, db, dbtheory, integrity, lab, nosql_lab
from ..audit import log_access
from ..auth import ROLE_LABELS, login_required_all, roles

bp = Blueprint("lab", __name__, url_prefix="/lab")

# (slug, number, title, blurb, syllabus unit)
MODULES = [
    ("acid", "01", "ACID transactions", "Save one evidence item as a single transaction. Make one step fail and "
     "see that nothing is saved at all.", "Unit IV"),
    ("schema", "02", "ER diagram & tables", "The ER diagram of our database. Click a table to see its primary key, "
     "foreign keys and rules.", "Units I–II"),
    ("queries", "03", "SQL queries", "Five everyday questions about our data, each answered by one SQL query that "
     "runs live.", "Units II–III"),
    ("normalization", "04", "Normalization", "Start from the old paper register, find the problems, and split it "
     "into clean tables (1NF → 2NF → 3NF).", "Unit III"),
    ("concurrency", "05", "Two officers, one item", "Two officers try to transfer the same item at the same moment. "
     "The database lets only one of them succeed.", "Unit IV"),
    ("nosql", "06", "MongoDB (NoSQL)", "Our MongoDB copies on three servers, the collections we store there, and "
     "a simple count query.", "Unit V"),
    ("security", "07", "Database security", "Who is allowed to do what — and proof that the database itself "
     "refuses anything not allowed.", "Security"),
]
SLUGS = {m[0]: m for m in MODULES}

# The bookshelf on /lab/: (slug) -> (shelf group, spine colour, ink colour, height px)
SHELF = {
    "acid": ("tx", "#2F6F73", "#F4EBD9", 296), "schema": ("design", "#C08A3E", "#24180E", 276),
    "queries": ("design", "#6B4E8A", "#F4EBD9", 304), "normalization": ("design", "#3E6B4A", "#F4EBD9", 284),
    "concurrency": ("tx", "#7A2E3B", "#F4EBD9", 288), "nosql": ("nosql", "#5E8C4F", "#F4EBD9", 310),
    "security": ("trust", "#3B3F46", "#F4EBD9", 296),
}
SHELF_GROUPS = [("all", "All modules"), ("design", "Design & queries"), ("tx", "Transactions"),
                ("nosql", "NoSQL"), ("trust", "Security")]

# What each role may do in the web application (enforced by @roles and inside the procedures).
PERMISSIONS = [
    ("Register evidence (sp_register_evidence)", {"IO"}),
    ("Transfer an item you hold (sp_transfer)", {"IO", "ANALYST", "CUSTODIAN", "COURT"}),
    ("Acknowledge a hand-over to you (sp_acknowledge_custody)", {"IO", "ANALYST", "CUSTODIAN", "COURT"}),
    ("Register derivatives & lab reports (sp_register_derived)", {"ANALYST"}),
    ("Request a correction (sp_request_correction)", {"IO", "ANALYST", "CUSTODIAN"}),
    ("Approve / reject corrections — case lead only (sp_decide_correction)", {"IO", "ADMIN"}),
    ("Decrypt a file with 3 key shares", {"IO", "ANALYST", "COURT"}),
    ("Submit to court (sp_submit_to_court)", {"IO"}),
    ("Verify an item you can see (sp_record_integrity_check)", set(ROLE_LABELS)),
    ("Whole-system verification page", {"COURT", "AUDITOR", "ADMIN"}),
    ("Audit log & ledger export", {"AUDITOR"}),
    ("Officers, units, vehicles (sp_create_officer …)", {"ADMIN"}),
]


@bp.route("/")
def index():
    """The DBMS Laboratory pages were retired from the website; old links go to the Role guide."""
    return redirect(url_for("guide.index"))


@bp.route("/<slug>")
def module(slug):
    return redirect(url_for("guide.index"))


api = Blueprint("lab_api", __name__, url_prefix="/api/lab")


def _err(exc, code=409):
    return jsonify(ok=False, error=str(exc)), code


@api.route("/catalog")
@login_required_all
def catalog():
    try:
        return jsonify(lab.catalog())
    except lab.LabError as exc:
        return _err(exc)


@api.route("/acid", methods=["POST"])
@login_required_all
def acid():
    body = request.get_json(silent=True) or {}
    try:
        r = lab.acid(current_user.officer_id, body.get("fail_step", 0), body.get("fail_kind", "SIGNAL"))
    except lab.LabError as exc:
        return _err(exc)
    log_access("LAB_ACID", detail=f"fail_step={r['fail_step']} {r['fail_kind']} -> {'COMMIT' if r['ok'] else 'ROLLBACK'}")
    return jsonify(r)


@api.route("/indexing", methods=["POST"])
@login_required_all
def indexing():
    body = request.get_json(silent=True) or {}
    try:
        r = lab.index_compare(body.get("officer_id", 42))
    except db.DbError as exc:
        return _err(exc.msg)
    log_access("LAB_INDEX", detail=f"officer_id={r['officer_id']}")
    return jsonify(r)


@api.route("/concurrency", methods=["POST"])
@login_required_all
def concurrency():
    try:
        r = lab.concurrency(current_user.officer_id)
    except (lab.LabError, db.DbError) as exc:
        return _err(getattr(exc, "msg", exc))
    log_access("LAB_CONCURRENCY", detail=f"race final holder {r['phase_b']['final_holder']}")
    return jsonify(r)


@api.route("/audit")
@login_required_all
def audit():
    r = lab.audit_chain()
    if not current_user.has("AUDITOR", "ADMIN"):      # others see only their own access-log rows
        r["events"] = db.query("SELECT log_id, officer_id, full_name, action, evidence_id, outcome, at FROM v_access_log "
                               "WHERE officer_id = %s ORDER BY log_id DESC LIMIT 12", (current_user.officer_id,))
        r["events_scope"] = "yours"
    else:
        r["events_scope"] = "all"
    return jsonify(r)


@api.route("/verify", methods=["POST"])
@login_required_all
def verify():
    report = integrity.verify(None)
    passed = sum(1 for s in report["steps"] if s["ok"])
    db.call("sp_record_integrity_check", (current_user.officer_id, None, "PASS" if report["ok"] else "FAIL", passed,
                                          len(report["steps"]), report["head"]["seq"] if report["head"] else None,
                                          "DBMS Laboratory system verification"))
    log_access("VERIFY", detail="lab: whole system " + ("passed" if report["ok"] else "FAILED"))
    return jsonify(report)


@api.route("/security", methods=["POST"])
@login_required_all
def security():
    r = lab.security_probes(current_user.officer_id)
    log_access("LAB_SECURITY", detail=f"{len(r)} privilege probes")
    return jsonify(probes=r, database=config.MYSQL_DB)


@api.route("/queries/<slug>", methods=["POST"])
@login_required_all
def run_query(slug):
    q = dbtheory.QUERY_SLUGS.get(slug)
    if not q:
        return _err("Unknown query.", 404)
    t0 = time.perf_counter()
    try:
        rows = db.query(q[4], {"me": current_user.officer_id})
    except db.DbError as exc:
        return _err(exc.msg)
    ms = round(1000 * (time.perf_counter() - t0), 2)
    log_access("LAB_QUERY", detail=f"{slug}: {len(rows)} rows")
    cols = list(rows[0].keys()) if rows else []
    return jsonify(ok=True, slug=slug, columns=cols, ms=ms, total=len(rows),
                   rows=[[_cell(r[c]) for c in cols] for r in rows[:200]])


def _cell(v):
    if v is None or isinstance(v, (int, float, str, bool)):
        return v
    return str(v)


@api.route("/normalization", methods=["POST"])
@login_required_all
def normalization():
    body = request.get_json(silent=True) or {}
    try:
        r = dbtheory.analyse(body.get("attrs", ""), body.get("fds", ""), body.get("closure_of", ""))
    except dbtheory.TheoryError as exc:
        return _err(exc, 400)
    log_access("LAB_NORMAL", detail=f"{len(r['attrs'])} attrs, {len(r['fds'])} FDs -> {r['nf']}")
    return jsonify(ok=True, **r)


@api.route("/schedules", methods=["POST"])
@login_required_all
def schedules():
    body = request.get_json(silent=True) or {}
    try:
        r = dbtheory.analyse_schedule(body.get("schedule", ""))
    except dbtheory.TheoryError as exc:
        return _err(exc, 400)
    log_access("LAB_SCHEDULE", detail=f"{len(r['ops'])} ops, serializable={r['serializable']}")
    return jsonify(ok=True, **r)


@api.route("/nosql")
@login_required_all
def nosql():
    try:
        return jsonify(ok=True, replica=nosql_lab.replica(), collections=nosql_lab.collections(),
                       can_failover=current_user.has("ADMIN"))
    except PyMongoError as exc:
        return _err(f"MongoDB did not answer: {exc}"[:300], 503)


@api.route("/nosql/aggregate", methods=["POST"])
@login_required_all
def nosql_aggregate():
    try:
        r = nosql_lab.aggregate_compare()
    except PyMongoError as exc:
        return _err(str(exc)[:300], 503)
    log_access("LAB_NOSQL", detail=f"$group vs mapReduce on {r['documents']} ledger documents")
    return jsonify(ok=True, **r)


@api.route("/nosql/failover", methods=["POST"])
@roles("ADMIN")
def nosql_failover():
    try:
        r = nosql_lab.step_down()
    except (RuntimeError, PyMongoError) as exc:
        return _err(str(exc)[:300])
    log_access("LAB_FAILOVER", detail=f"primary {r['old_primary']} -> {r['new_primary']} in {r['seconds']}s")
    return jsonify(**r)
