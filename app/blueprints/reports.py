"""Reports (charts) for auditors and administrators — all from analytical views."""
import datetime as dt

from flask import Blueprint, jsonify, render_template

from .. import db
from ..auth import login_required_all, roles

bp = Blueprint("reports", __name__, url_prefix="/reports")


@bp.route("/")
@roles("AUDITOR", "ADMIN")
def index():
    return render_template(
        "reports.html",
        turnaround=db.query("SELECT * FROM v_lab_turnaround ORDER BY slowest_rank LIMIT 12"),
        custodians=db.query("SELECT * FROM v_items_per_custodian ORDER BY items_now DESC, items_ever DESC"),
        suspicious=db.query("SELECT * FROM v_suspicious_access ORDER BY denied_count DESC, day DESC LIMIT 12"),
        gaps=db.query("SELECT g.*, e.description FROM v_custody_gaps g JOIN v_evidence_overview e "
                      "ON e.evidence_id = g.evidence_id WHERE g.gap_status NOT IN ('START','OK')"),
        outbox=db.query("SELECT * FROM v_pending_outbox ORDER BY outbox_id LIMIT 20"),
        stats=db.query_one("SELECT * FROM v_outbox_stats"))


@bp.route("/data.json")
@login_required_all
def data():
    """Chart series for the dashboard and reports page."""
    since = dt.date.today() - dt.timedelta(days=60)
    events = db.query("SELECT day, purpose, events FROM v_custody_events_daily WHERE day >= %s ORDER BY day", (since,))
    denied = db.query("SELECT day, denied FROM v_denied_daily WHERE day >= %s ORDER BY day", (since,))
    lab = db.query("SELECT lab, ROUND(AVG(hours_at_lab), 1) AS avg_h, COUNT(*) AS jobs FROM v_lab_turnaround GROUP BY lab")
    days = sorted({str(e["day"]) for e in events} | {str(d["day"]) for d in denied})
    purposes = ["SEIZURE", "STORAGE", "TRANSPORT", "ANALYSIS", "COURT"]
    series = {p: [0] * len(days) for p in purposes}
    for e in events:
        series[e["purpose"]][days.index(str(e["day"]))] += int(e["events"])
    den = [0] * len(days)
    for d in denied:
        den[days.index(str(d["day"]))] = int(d["denied"])
    return jsonify(days=days, events=series, denied=den,
                   lab=[{"lab": r["lab"], "avg_h": float(r["avg_h"] or 0), "jobs": r["jobs"]} for r in lab])
