"""Corrections inbox: request (maker) and approve/reject (checker = lead officer)."""
from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user

from .. import db
from ..audit import log_access
from ..auth import login_required_all, roles

bp = Blueprint("corrections", __name__, url_prefix="/corrections")


@bp.route("/")
@login_required_all
def inbox():
    """Pending / approved / rejected requests on the cases this officer can see. Approve and
    reject buttons appear only where the backend would allow them (case lead or ADMIN, never
    the requester) — and sp_decide_correction enforces the same rules again."""
    me = current_user.officer_id
    tab = request.args.get("tab") if request.args.get("tab") in ("PENDING", "APPROVED", "REJECTED", "MINE") else "PENDING"
    base = ("SELECT v.*, c.lead_officer_id, c.fir_no FROM v_corrections v JOIN v_cases c ON c.case_id = v.case_id "
            "JOIN v_case_access a ON a.case_id = v.case_id AND a.officer_id = %s")
    if tab == "MINE":
        rows = db.query(base + " WHERE v.requested_by = %s ORDER BY v.created_at DESC", (me, me))
    else:
        rows = db.query(base + " WHERE v.status = %s ORDER BY COALESCE(v.decided_at, v.created_at) DESC", (me, tab))
    counts = {r["status"]: r["n"] for r in db.query(
        "SELECT v.status, COUNT(*) AS n FROM v_corrections v JOIN v_case_access a ON a.case_id = v.case_id AND "
        "a.officer_id = %s GROUP BY v.status", (me,))}
    counts["MINE"] = db.query_one("SELECT COUNT(*) AS n FROM v_corrections WHERE requested_by = %s", (me,))["n"]
    for r in rows:
        r["can_decide"] = (r["status"] == "PENDING" and r["requested_by"] != me and
                           (current_user.role == "ADMIN" or (current_user.role == "IO" and r["lead_officer_id"] == me)))
    return render_template("corrections.html", rows=rows, tab=tab, counts=counts)


@bp.route("/request", methods=["POST"])
@roles("IO", "ANALYST", "CUSTODIAN")
def request_correction():
    f = request.form
    back = f.get("back") or url_for("corrections.inbox")
    if not back.startswith("/"):
        back = url_for("corrections.inbox")
    try:
        db.call("sp_request_correction", (current_user.officer_id, f.get("target_table"), f.get("target_id", type=int),
                                          f.get("field_name"), (f.get("new_value") or "")[:500],
                                          (f.get("reason") or "")[:500]))
        log_access("CORRECTION_REQUEST", detail=f"{f.get('target_table')} {f.get('target_id')}.{f.get('field_name')}")
        flash("Correction requested. The case's lead officer must approve it before it is shown.", "success")
    except db.DbError as exc:
        log_access("CORRECTION_REQUEST", outcome="DENIED", detail=exc.msg)
        flash(exc.msg, "danger")
    return redirect(back)


@bp.route("/<int:correction_id>/decide", methods=["POST"])
@roles("IO", "ADMIN")
def decide(correction_id):
    approve = request.form.get("decision") == "approve"
    try:
        db.call("sp_decide_correction", (current_user.officer_id, correction_id, approve))
        log_access("CORRECTION_DECIDE", detail=f"#{correction_id} {'approved' if approve else 'rejected'}")
        flash(f"Correction #{correction_id} {'approved' if approve else 'rejected'}.", "success")
    except db.DbError as exc:
        log_access("CORRECTION_DECIDE", outcome="DENIED", detail=exc.msg)
        flash(exc.msg, "danger")
    return redirect(url_for("corrections.inbox"))
