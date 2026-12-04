"""Investigations: the dossier directory, opening a new investigation, and the case dossier."""
import datetime as dt

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user

from .. import actions, db, services
from ..audit import log_access
from ..auth import login_required_all, roles

bp = Blueprint("cases", __name__, url_prefix="/cases")
SORTS = {"activity": "COALESCE(a.last_activity, c.registered_on) DESC", "fir": "c.fir_no ASC",
         "registered": "c.registered_on DESC", "evidence": "c.evidence_count DESC", "title": "c.title ASC"}


def _date(v):
    try:
        return dt.date.fromisoformat(v) if v else None
    except ValueError:
        return None


@bp.route("/")
@login_required_all
def index():
    a = request.args
    sql = ("SELECT c.*, a.last_activity, a.events FROM v_cases c JOIN v_case_access x ON x.case_id = c.case_id "
           "AND x.officer_id = %s LEFT JOIN v_case_activity a ON a.case_id = c.case_id WHERE 1=1")
    params = [current_user.officer_id]
    q = (a.get("q") or "").strip()[:80]
    if q:
        sql += " AND (c.fir_no LIKE CONCAT('%%', %s, '%%') OR c.title LIKE CONCAT('%%', %s, '%%') " \
               "OR c.lead_name LIKE CONCAT('%%', %s, '%%') OR c.sections LIKE CONCAT('%%', %s, '%%'))"
        params += [q, q, q, q]
    if a.get("status") in ("OPEN", "UNDER_TRIAL", "CLOSED"):
        sql += " AND c.status = %s"
        params.append(a["status"])
    if _date(a.get("from")):
        sql += " AND c.registered_on >= %s"
        params.append(_date(a["from"]))
    if _date(a.get("to")):
        sql += " AND c.registered_on <= %s"
        params.append(_date(a["to"]))
    sort = a.get("sort") if a.get("sort") in SORTS else "activity"
    rows = db.query(sql + " ORDER BY " + SORTS[sort], tuple(params))
    counts = {r["status"]: r["n"] for r in db.query(
        "SELECT c.status, COUNT(*) AS n FROM v_cases c JOIN v_case_access x ON x.case_id = c.case_id "
        "AND x.officer_id = %s GROUP BY c.status", (current_user.officer_id,))}
    ctx = dict(cases=rows, f={"q": q, "status": a.get("status") or "", "sort": sort, "from": a.get("from") or "",
                              "to": a.get("to") or ""}, counts=counts)
    if request.headers.get("HX-Request"):
        return render_template("partials/case_rows.html", **ctx)
    sections = db.query("SELECT * FROM v_legal_sections ORDER BY act, section_code")
    officers = services.officers("IO")
    return render_template("cases.html", sections=sections, officers=officers, today=dt.date.today(), **ctx)


@bp.route("/new", methods=["POST"])
@roles("IO", "ADMIN")
def create():
    try:
        row = actions.create_case(request.form)
    except actions.ActionError as exc:
        flash(exc.msg, "danger")
        return redirect(url_for("cases.index") + "#open")
    flash("Investigation opened. Add its team and register the first evidence.", "success")
    return redirect(url_for("cases.detail", case_id=row["case_id"]))


@bp.route("/<int:case_id>")
@login_required_all
def detail(case_id):
    case = services.case_or_403(case_id)
    log_access("VIEW_CASE", detail=f"case {case_id}")
    sections = db.query("SELECT * FROM v_case_sections WHERE case_id = %s ORDER BY section_code", (case_id,))
    team = db.query("SELECT * FROM v_case_team WHERE case_id = %s ORDER BY FIELD(role_in_case,'LEAD','MEMBER','ANALYST')",
                    (case_id,))
    evidence = db.query("SELECT * FROM v_evidence_overview WHERE case_id = %s ORDER BY evidence_id", (case_id,))
    prov = db.query("SELECT * FROM v_provenance WHERE case_id = %s ORDER BY root_id, path", (case_id,))
    activity = db.query("SELECT * FROM v_activity WHERE case_id = %s AND at IS NOT NULL ORDER BY at DESC LIMIT 30",
                        (case_id,))
    last = db.query_one("SELECT * FROM v_case_activity WHERE case_id = %s", (case_id,))
    is_member = current_user.role == "IO" and any(t["officer_id"] == current_user.officer_id for t in team)
    on_team = {t["officer_id"] for t in team}
    candidates = [o for o in services.officers() if o["role"] in ("IO", "ANALYST") and o["officer_id"] not in on_team
                  and not o["badge_no"].startswith("LAB-")]
    return render_template("case_detail.html", case=case, sections=sections, team=team, evidence=evidence,
                           trees=services.tree_from_rows(prov), activity=activity, last=last, is_member=is_member,
                           candidates=candidates)


def _case_action(case_id, action, proc, args, ok):
    services.case_or_403(case_id)
    try:
        db.call(proc, (current_user.officer_id, case_id, *args))
    except db.DbError as exc:
        log_access(action, outcome="DENIED", detail=f"case {case_id}: {exc.msg}")
        flash(exc.msg, "danger")
    else:
        log_access(action, detail=f"case {case_id} {' '.join(map(str, args))}")
        flash(ok, "success")
    return redirect(url_for("cases.detail", case_id=case_id))


@bp.route("/<int:case_id>/status", methods=["POST"])
@roles("IO", "ADMIN")
def set_status(case_id):
    status = request.form.get("status")
    if status not in ("OPEN", "UNDER_TRIAL", "CLOSED"):
        flash("Choose a valid case status.", "danger")
        return redirect(url_for("cases.detail", case_id=case_id))
    return _case_action(case_id, "CASE_STATUS", "sp_set_case_status", (status,), "Case status updated.")


@bp.route("/<int:case_id>/team", methods=["POST"])
@roles("IO", "ADMIN")
def assign(case_id):
    try:
        officer = int(request.form.get("officer_id", ""))
    except ValueError:
        flash("Choose an officer to assign.", "danger")
        return redirect(url_for("cases.detail", case_id=case_id))
    role = request.form.get("role_in_case") if request.form.get("role_in_case") in ("MEMBER", "ANALYST") else "MEMBER"
    return _case_action(case_id, "CASE_ASSIGN", "sp_assign_officer", (officer, role), "Team updated.")
