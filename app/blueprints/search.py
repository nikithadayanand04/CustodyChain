"""Forensic search — sp_search_evidence (dynamic SQL with bound parameters)."""
import datetime as dt
import re

from flask import Blueprint, render_template, request
from flask_login import current_user

from .. import db
from ..auth import login_required_all

bp = Blueprint("search", __name__, url_prefix="/search")
TYPES = ["phone", "laptop", "hdd", "usb", "sim", "forensic_image", "extracted_file", "cctv_export", "document"]
STATUSES = ["SEALED_PENDING", "ACTIVE", "IN_COURT", "DISPOSED"]
INTEGRITY = {"VERIFIED": "Verified", "UNVERIFIED": "Not yet verified", "STALE": "Verified > 30 days ago",
             "FAILED": "Failed check", "PHYSICAL": "Physical (no fingerprint)"}
PAGE = 15
ID_RE = re.compile(r"^\s*(?:#|EV-?)0*(\d{1,9})\s*$", re.I)   # "#12" or "EV-0012"


def _date(v):
    try:
        return dt.date.fromisoformat(v) if v else None
    except ValueError:
        return None


def run_search(args, page_size=PAGE):
    page = max(args.get("page", 1, type=int) or 1, 1)
    f = {
        "case": args.get("case", type=int),
        "type": args.get("type") if args.get("type") in TYPES else None,
        "status": args.get("status") if args.get("status") in STATUSES else None,
        "from": _date(args.get("from")), "to": _date(args.get("to")),
        "q": (args.get("q") or "").strip()[:100] or None,
        "sort": (args.get("sort") or "seized_at")[:100], "dir": (args.get("dir") or "DESC")[:100],
        "holder": args.get("holder", type=int),
        "integrity": args.get("integrity") if args.get("integrity") in INTEGRITY else None,
        "page": page,
    }
    m = ID_RE.match(f["q"] or "")
    if m:   # an evidence number (#12, EV-0012): exact match, still filtered by row-level access
        rows = db.query("SELECT v.* FROM v_evidence_overview v JOIN v_case_access a ON a.case_id = v.case_id "
                        "AND a.officer_id = %s WHERE v.evidence_id = %s", (current_user.officer_id, int(m.group(1))))
        return rows, len(rows), f
    rows, total = db.call("sp_search_evidence", (current_user.officer_id, f["case"], f["type"], f["status"],
                                                 f["from"], f["to"], f["q"], f["sort"], f["dir"], page_size,
                                                 (page - 1) * page_size, f["holder"], f["integrity"]))
    total = total[0]["total"]
    return rows, total, f


@bp.route("/")
@login_required_all
def index():
    rows, total, f = run_search(request.args)
    cases = db.query("SELECT c.case_id, c.fir_no, c.title FROM v_cases c JOIN v_case_access a ON a.case_id = c.case_id "
                     "WHERE a.officer_id = %s ORDER BY c.fir_no", (current_user.officer_id,))
    pages = max((total + PAGE - 1) // PAGE, 1)
    searched = any(request.args.get(k) for k in ("q", "case", "type", "status", "from", "to", "integrity"))
    tpl = "partials/search_results.html" if request.headers.get("HX-Request") else "search.html"
    return render_template(tpl, rows=rows, total=total, f=f, pages=pages, cases=cases, types=TYPES,
                           statuses=STATUSES, integrity=INTEGRITY, searched=searched)
