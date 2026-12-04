"""Evidence Vault — gallery / list / detailed views over sp_search_evidence."""
from flask import Blueprint, render_template, request
from flask_login import current_user

from .. import db, services
from ..auth import login_required_all
from .search import INTEGRITY, STATUSES, TYPES, run_search

bp = Blueprint("vault", __name__, url_prefix="/vault")


@bp.route("/")
@login_required_all
def index():
    rows, total, f = run_search(request.args, page_size=24)
    view = request.args.get("view") if request.args.get("view") in ("spotlight", "gallery", "list", "detailed") else "gallery"
    pages = max((total + 23) // 24, 1)
    ctx = dict(rows=rows, total=total, f=f, pages=pages, view=view)
    if request.headers.get("HX-Request"):
        return render_template("partials/vault_items.html", **ctx)
    cases = db.query("SELECT c.case_id, c.fir_no, c.title FROM v_cases c JOIN v_case_access a ON a.case_id = c.case_id "
                     "WHERE a.officer_id = %s ORDER BY c.fir_no", (current_user.officer_id,))
    holders = db.query("SELECT DISTINCT c.holder_officer_id AS officer_id, c.holder_name AS full_name FROM "
                       "v_current_custody c JOIN v_evidence_overview e ON e.evidence_id = c.evidence_id JOIN "
                       "v_case_access a ON a.case_id = e.case_id AND a.officer_id = %s ORDER BY 2",
                       (current_user.officer_id,))
    return render_template("vault.html", cases=cases, holders=holders, types=TYPES, statuses=STATUSES,
                           integrity=INTEGRITY, **ctx)
