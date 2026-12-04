"""Evidence detail, seizure wizard, derived evidence, forensic reports, decryption, court and PDFs."""
import io

from flask import Blueprint, abort, flash, redirect, render_template, request, send_file, url_for
from flask_login import current_user

from .. import actions, db, services
from ..audit import log_access
from ..auth import login_required_all, roles

bp = Blueprint("evidence", __name__)


def _detail_context(evidence_id):
    ev = services.evidence_or_403(evidence_id)
    chain = services.chain(evidence_id)
    gaps = services.gaps(evidence_id)
    custody_ids = [c["custody_id"] for c in chain]
    corr = services.corrections_for("evidence", [evidence_id]) + services.corrections_for("custody_record", custody_ids)
    ev_fix = services.overlay(ev, corr, "evidence_id")
    chain_fix = {c["custody_id"]: services.overlay(c, corr, "custody_id") for c in chain}
    return dict(ev=ev, chain=chain, gaps=gaps, corrections=corr, ev_fix=ev_fix, chain_fix=chain_fix)


@bp.route("/evidence/<int:evidence_id>")
@login_required_all
def detail(evidence_id):
    ctx = _detail_context(evidence_id)
    ev = ctx["ev"]
    log_access("VIEW", evidence_id=evidence_id)
    prov = services.tree_from_rows(services.provenance(evidence_id))
    witnesses = db.query("SELECT * FROM v_witnesses WHERE evidence_id = %s", (evidence_id,))
    shares = db.query("SELECT evidence_id, share_index, holder_officer_id, holder_name FROM v_key_shares "
                      "WHERE evidence_id = %s ORDER BY share_index", (evidence_id,))
    submissions = db.query("SELECT * FROM v_court_submissions WHERE evidence_id = %s ORDER BY submitted_at",
                           (evidence_id,))
    reports = list(db.mongo("app").forensic_reports.find({"evidence_id": evidence_id}, {"_id": 0})
                   .sort("created_at", -1))
    show_access = current_user.role in ("AUDITOR", "ADMIN", "IO", "COURT")
    access = db.query("SELECT * FROM v_access_log WHERE evidence_id = %s ORDER BY at DESC LIMIT 50",
                      (evidence_id,)) if show_access else []
    is_holder = ev["current_holder_id"] == current_user.officer_id
    checks = db.query("SELECT * FROM v_integrity_checks WHERE evidence_id = %s ORDER BY check_id DESC LIMIT 8",
                      (evidence_id,))
    my_ack = db.query_one("SELECT * FROM v_pending_acks WHERE evidence_id = %s AND holder_officer_id = %s",
                          (evidence_id, current_user.officer_id))
    activity = db.query("SELECT * FROM v_activity WHERE evidence_id = %s AND at IS NOT NULL ORDER BY at DESC LIMIT 40",
                        (evidence_id,))
    receivers = services.officers() if is_holder else []
    cctv = list(db.mongo("app").cctv_metadata.find({"evidence_id": evidence_id}, {"_id": 0}).sort("uploaded_at", -1))
    # NoSQL aggregation: $unwind the detection arrays and $group by label
    cctv_labels = list(db.mongo("app").cctv_metadata.aggregate([
        {"$match": {"evidence_id": evidence_id}}, {"$unwind": "$detections"},
        {"$group": {"_id": "$detections.label", "n": {"$sum": 1}, "first": {"$min": "$detections.t"},
                    "best": {"$max": "$detections.confidence"}}},
        {"$sort": {"n": -1}}, {"$limit": 12}])) if cctv else []
    return render_template(
        "evidence_detail.html", prov=prov, witnesses=witnesses, shares=shares, submissions=submissions,
        reports=reports, access=access, show_access=show_access, is_holder=is_holder, receivers=receivers,
        checks=checks, my_ack=my_ack, activity=activity, cctv=cctv, cctv_labels=cctv_labels,
        units=services.units() if is_holder else [], courts=services.units("court"),
        is_member=ev["case_id"] in services.visible_case_ids() and current_user.role == "IO",
        tool_templates=actions.TOOL_TEMPLATES, **ctx)


@bp.route("/evidence/<int:evidence_id>/timeline")
@login_required_all
def timeline(evidence_id):
    """htmx partial — re-rendered after a transfer to append the new block."""
    return render_template("partials/timeline.html", **_detail_context(evidence_id))


# ---------- seizure wizard ----------
@bp.route("/seizure/new")
@roles("IO")
def seizure_wizard():
    from .. import config, integrity
    my_cases = db.query("SELECT c.case_id, c.fir_no, c.title, c.status, c.lead_name, c.evidence_count, c.sections "
                        "FROM v_cases c JOIN v_case_team t ON t.case_id = c.case_id AND t.officer_id = %s "
                        "WHERE c.status <> 'CLOSED' ORDER BY c.registered_on DESC LIMIT 20", (current_user.officer_id,))
    holders = [o for o in services.officers() if not o["badge_no"].startswith("LAB-")]
    return render_template("seizure_wizard.html", cases=my_cases, holders=holders,
                           cases_json=[{k: integrity.normalize(v) for k, v in c.items()} for c in my_cases],
                           accept=",".join("." + e for e in sorted(config.ALLOWED_EXTENSIONS)),
                           max_mb=config.MAX_UPLOAD_BYTES // (1024 * 1024),
                           preselect=request.args.get("case_id", type=int))


# ---------- derived evidence (ANALYST) ----------
@bp.route("/evidence/<int:evidence_id>/derive", methods=["GET", "POST"])
@roles("ANALYST")
def derive(evidence_id):
    ev = services.evidence_or_403(evidence_id, "DERIVE")
    return render_template("derive.html", ev=ev, holders=services.officers())


@bp.route("/evidence/<int:evidence_id>/report", methods=["GET"])
@roles("ANALYST")
def report_form(evidence_id):
    ev = services.evidence_or_403(evidence_id, "REPORT")
    return render_template("report_upload.html", ev=ev, holders=services.officers(),
                           tool_templates=actions.TOOL_TEMPLATES)


# ---------- decryption (3 of 5 shares) ----------
@bp.route("/evidence/<int:evidence_id>/decrypt", methods=["POST"])
@roles("IO", "ANALYST", "COURT")
def decrypt(evidence_id):
    try:
        data, name = actions.decrypt(evidence_id, request.form.getlist("share"))
    except actions.ActionError as exc:
        flash(exc.msg, "danger")
        return redirect(url_for("evidence.detail", evidence_id=evidence_id) + "#decrypt")
    return send_file(data, as_attachment=True, download_name=name, max_age=0)


# ---------- court ----------
@bp.route("/evidence/<int:evidence_id>/court", methods=["POST"])
@roles("IO")
def court_submit(evidence_id):
    try:
        r = actions.submit_to_court(evidence_id, request.form.get("court_unit_id", type=int),
                                    request.files.get("certificate"))
        flash(f"Submitted to court. Certificate SHA-256 {r['certificate_sha256'][:16]}… anchored at ledger block "
              f"{r['anchor']['seq']}.", "success")
    except actions.ActionError as exc:
        flash(exc.msg, "danger")
    return redirect(url_for("evidence.detail", evidence_id=evidence_id) + "#court")


@bp.route("/submissions/<int:submission_id>/certificate.pdf")
@login_required_all
def certificate(submission_id):
    s = db.query_one("SELECT * FROM v_court_submissions WHERE submission_id = %s", (submission_id,))
    if not s:
        abort(404)
    services.evidence_or_403(s["evidence_id"], "CERTIFICATE")
    path = services.store_path(f"certificates/{s['certificate_sha256']}.pdf")
    if not path.exists():
        abort(404)
    log_access("CERTIFICATE", evidence_id=s["evidence_id"], detail=f"submission {submission_id}")
    return send_file(path, mimetype="application/pdf", download_name=f"section63-certificate-{submission_id}.pdf")


@bp.route("/evidence/<int:evidence_id>/custody.pdf")
@login_required_all
def custody_pdf(evidence_id):
    from ..pdfs import chain_of_custody_pdf
    ctx = _detail_context(evidence_id)
    witnesses = db.query("SELECT * FROM v_witnesses WHERE evidence_id = %s", (evidence_id,))
    prov = services.provenance(evidence_id)
    subs = db.query("SELECT * FROM v_court_submissions WHERE evidence_id = %s", (evidence_id,))
    pdf = chain_of_custody_pdf(ctx["ev"], ctx["chain"], witnesses, prov, subs, ctx["corrections"],
                               services.anchor(), current_user)
    log_access("EXPORT_PDF", evidence_id=evidence_id)
    return send_file(io.BytesIO(pdf), mimetype="application/pdf",
                     download_name=f"chain-of-custody-{evidence_id}.pdf")
