"""Chain of Custody — interactive network of every recorded hand-over."""
from flask import Blueprint, render_template, request
from flask_login import current_user

from .. import db
from ..auth import login_required_all

bp = Blueprint("custody", __name__, url_prefix="/custody")


@bp.route("/")
@login_required_all
def index():
    items = db.query("SELECT e.evidence_id, e.title, e.fir_no, e.evidence_type, e.status, e.current_holder_name, "
                     "(SELECT COUNT(*) FROM v_chain c WHERE c.evidence_id = e.evidence_id) AS hops "
                     "FROM v_evidence_overview e JOIN v_case_access a ON a.case_id = e.case_id AND a.officer_id = %s "
                     "WHERE e.kind = 'PHYSICAL' ORDER BY e.evidence_id", (current_user.officer_id,))
    officers = db.query("SELECT DISTINCT t.to_officer_id AS officer_id, t.to_name AS full_name FROM v_custody_transfers t "
                        "JOIN v_case_access a ON a.case_id = t.case_id AND a.officer_id = %s ORDER BY 2",
                        (current_user.officer_id,))
    selected = request.args.get("evidence_id", type=int)
    if selected not in {i["evidence_id"] for i in items}:
        selected = items[0]["evidence_id"] if items else None
    return render_template("custody.html", items=items, officers=officers, selected=selected)
