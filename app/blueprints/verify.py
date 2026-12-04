"""Verify integrity page (the animation calls /api/verify[/<id>])."""
from flask import Blueprint, render_template, request
from flask_login import current_user

from .. import db, services
from ..auth import roles

bp = Blueprint("verify", __name__, url_prefix="/verify")


@bp.route("/")
@roles("COURT", "AUDITOR", "ADMIN")
def index():
    if current_user.role == "COURT":
        items = db.query("SELECT DISTINCT e.evidence_id, e.description, e.fir_no FROM v_court_submissions s JOIN "
                         "v_evidence_overview e ON e.evidence_id = s.evidence_id WHERE s.court_unit_id = %s "
                         "ORDER BY e.evidence_id", (current_user.unit_id,))
    else:
        items = db.query("SELECT evidence_id, description, fir_no FROM v_evidence_overview ORDER BY evidence_id")
    return render_template("verify.html", items=items, preselect=request.args.get("evidence_id", type=int),
                           anchor=services.anchor())
