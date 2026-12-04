"""Audit log (filter + CSV export) and ledger export for offline verification."""
import csv
import io
import json

from flask import Blueprint, Response, render_template, request

from .. import db, integrity
from ..audit import log_access
from ..auth import roles

bp = Blueprint("audit_bp", __name__, url_prefix="/audit")
PAGE = 50


def _filtered(args, limit=PAGE, offset=0):
    sql, params = "SELECT * FROM v_access_log WHERE 1=1", []
    if args.get("outcome") in ("OK", "DENIED"):
        sql += " AND outcome = %s"
        params.append(args["outcome"])
    if args.get("officer"):
        sql += " AND (badge_no = %s OR full_name LIKE CONCAT('%%', %s, '%%'))"
        params += [args["officer"][:60], args["officer"][:60]]
    if args.get("action"):
        sql += " AND action LIKE CONCAT(%s, '%%')"
        params.append(args["action"][:40])
    if args.get("evidence_id", type=int):
        sql += " AND evidence_id = %s"
        params.append(args.get("evidence_id", type=int))
    if args.get("from"):
        sql += " AND at >= %s"
        params.append(args["from"][:10])
    if args.get("to"):
        sql += " AND at < %s + INTERVAL 1 DAY"
        params.append(args["to"][:10])
    total = db.query_one(sql.replace("SELECT *", "SELECT COUNT(*) AS n", 1), tuple(params))["n"]
    sql += " ORDER BY at DESC, log_id DESC"
    if limit:
        sql += " LIMIT %s OFFSET %s"
        params += [limit, offset]
    return db.query(sql, tuple(params)), total


@bp.route("/")
@roles("AUDITOR")
def index():
    page = max(request.args.get("page", 1, type=int), 1)
    rows, total = _filtered(request.args, PAGE, (page - 1) * PAGE)
    tpl = "partials/audit_rows.html" if request.headers.get("HX-Request") else "audit.html"
    return render_template(tpl, rows=rows, total=total, page=page, pages=max((total + PAGE - 1) // PAGE, 1),
                           args=request.args)


@bp.route("/anomalies")
@roles("AUDITOR")
def anomalies():
    """htmx partial: IsolationForest over v_access_daily — an assistive signal, computed on demand."""
    from .. import anomaly
    result = anomaly.score()
    log_access("ANOMALY_SCORE", detail=f"{result.get('flagged', 0)} of {result['rows']} officer-days flagged")
    return render_template("partials/anomalies.html", a=result)


@bp.route("/export.csv")
@roles("AUDITOR")
def export_csv():
    rows, _ = _filtered(request.args, limit=None)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["log_id", "at", "badge_no", "officer", "role", "action", "evidence_id", "outcome", "detail", "ip"])
    for r in rows:
        w.writerow([r["log_id"], r["at"], r["badge_no"], r["full_name"], r["role"], r["action"], r["evidence_id"],
                    r["outcome"], r["detail"], r["ip"]])
    log_access("EXPORT_CSV", detail=f"{len(rows)} audit rows")
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=custodychain-audit.csv"})


@bp.route("/ledger.json")
@roles("AUDITOR")
def export_ledger():
    entries = integrity.load_ledger(db.mongo("auditor"))
    log_access("EXPORT_LEDGER", detail=f"{len(entries)} blocks")
    return Response(json.dumps(entries, indent=1, ensure_ascii=False), mimetype="application/json",
                    headers={"Content-Disposition": "attachment; filename=custodychain-ledger.json"})
