"""Entry experience, sign-in/out, and the Overview ("The Investigation Desk")."""
from urllib.parse import urlparse

from flask import Blueprint, flash, make_response, redirect, render_template, request, session, url_for
from flask_login import current_user, login_user, logout_user

from .. import db, services
from ..audit import log_access
from ..auth import Officer, authenticate, create_session, end_session, login_required_all

bp = Blueprint("main", __name__)


@bp.route("/welcome")
def welcome():
    """Optional cinematic entry screen — shown once per browser, never blocks routine use."""
    from .. import lab                      # schema statistics only — no case data before sign-in
    try:
        cat = lab.catalog()
        stats = {"tables": len(cat["tables"]), "views": len(cat["views"]), "routines": len(cat["routines"]),
                 "triggers": sum(len(t["triggers"]) for t in cat["tables"].values())}
    except lab.LabError:
        stats = None
    resp = make_response(render_template("welcome.html", stats=stats))
    resp.set_cookie("cc_intro", "1", max_age=60 * 60 * 24 * 365, samesite="Lax", httponly=True)
    return resp


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))
    error = None
    badge = request.args.get("badge", "").strip().upper()[:20]
    if request.method == "POST":
        badge = request.form.get("badge", "").strip().upper()[:20]
        password = request.form.get("password", "")
        if not badge or not password:
            error = "Enter your badge number and password."
        else:
            row, error = authenticate(badge, password)
            if row:
                token = create_session(row["officer_id"])
                session.permanent = True
                full = db.query_one("SELECT * FROM v_officers WHERE officer_id = %s", (row["officer_id"],))
                login_user(Officer(full, token))
                nxt = request.args.get("next") or ""
                if not nxt.startswith("/") or urlparse(nxt).netloc or nxt.startswith("//"):
                    nxt = url_for("main.dashboard")
                return redirect(nxt)
    return render_template("login.html", error=error, badge=badge), (401 if error else 200)


@bp.route("/logout", methods=["POST"])
def logout():
    if current_user.is_authenticated:
        log_access("LOGOUT")
        end_session(current_user.token)
    logout_user()
    session.clear()
    flash("You have signed out.", "info")
    return redirect(url_for("main.login"))


PW_RULE = "at least 8 characters, with a capital letter and a digit"


def strong(pw):
    import re
    return len(pw) >= 8 and re.search(r"[A-Z]", pw) and re.search(r"\d", pw)


@bp.route("/profile", methods=["GET", "POST"])
@login_required_all
def profile():
    """FR3 — an officer changes their own password (current password re-checked with bcrypt)."""
    import bcrypt
    from ..bootstrap import hash_password
    if request.method == "POST":
        cur, new, again = (request.form.get(k, "") for k in ("current", "new", "again"))
        row = db.query_one("SELECT password_hash FROM v_officer_auth WHERE officer_id = %s", (current_user.officer_id,))
        if not bcrypt.checkpw(cur.encode(), row["password_hash"].encode()):
            log_access("PASSWORD_CHANGE", outcome="DENIED", detail="wrong current password")
            flash("Your current password is not correct. Nothing was changed.", "danger")
        elif new != again:
            flash("The two new passwords do not match. Type the same password twice.", "danger")
        elif not strong(new):
            flash(f"Choose a stronger password: {PW_RULE}.", "danger")
        else:
            try:
                db.call("sp_change_password", (current_user.officer_id, hash_password(new)))
                log_access("PASSWORD_CHANGE", detail="own password changed")
                flash("Password changed. Use it the next time you sign in.", "success")
                return redirect(url_for("main.profile"))
            except db.DbError as exc:
                flash(exc.msg, "danger")
    me = db.query_one("SELECT * FROM v_officers WHERE officer_id = %s", (current_user.officer_id,))
    recent = db.query("SELECT * FROM v_access_log WHERE officer_id = %s ORDER BY log_id DESC LIMIT 12",
                      (current_user.officer_id,))
    return render_template("profile.html", me=me, recent=recent, rule=PW_RULE)


def _in(ids):
    return ",".join(str(int(i)) for i in ids) or "-1"


@bp.route("/")
@login_required_all
def dashboard():
    me = current_user.officer_id
    role = current_user.role
    cases = services.visible_case_ids()
    ids = _in(cases)
    team = {r["case_id"] for r in db.query("SELECT case_id FROM v_case_team WHERE officer_id = %s", (me,))}
    # featured investigation: the most recently active case — preferring the officer's own
    act = db.query(f"SELECT c.*, a.last_activity, a.events FROM v_cases c LEFT JOIN v_case_activity a ON "
                   f"a.case_id = c.case_id WHERE c.case_id IN ({ids}) AND c.status <> 'CLOSED' "
                   f"ORDER BY a.last_activity DESC")
    featured = next((c for c in act if c["case_id"] in team), act[0] if act else None)
    featured_items = db.query("SELECT evidence_id, evidence_type, kind, title, sha256, status, integrity_status "
                              "FROM v_evidence_overview WHERE case_id = %s AND parent_evidence_id IS NULL "
                              "ORDER BY evidence_id LIMIT 6", (featured["case_id"],)) if featured else []
    metrics = db.query_one(
        f"SELECT (SELECT COUNT(*) FROM v_cases WHERE case_id IN ({ids}) AND status <> 'CLOSED') AS active_cases, "
        f"(SELECT COUNT(*) FROM v_evidence_overview WHERE case_id IN ({ids})) AS evidence, "
        f"(SELECT COUNT(*) FROM v_evidence_overview WHERE case_id IN ({ids}) AND kind = 'DIGITAL' "
        f" AND integrity_status IN ('UNVERIFIED','STALE','FAILED')) AS needs_verification, "
        f"(SELECT COUNT(*) FROM v_current_custody WHERE holder_officer_id = %s) AS holding", (me,))
    notes = services.notifications()
    metrics["pending"] = len([n for n in notes if n["kind"] != "alert"])
    tiles = role_tiles(role, me, metrics)
    reasons = db.query("SELECT reason, COUNT(DISTINCT case_id) AS n FROM v_case_access_reason WHERE officer_id = %s "
                       "GROUP BY reason ORDER BY n DESC", (me,))
    activity = db.query(f"SELECT * FROM v_activity WHERE case_id IN ({ids}) AND at IS NOT NULL "
                        f"ORDER BY at DESC LIMIT 12")
    moves = db.query(f"SELECT * FROM v_custody_transfers WHERE case_id IN ({ids}) ORDER BY received_at DESC LIMIT 14")
    holding = db.query("SELECT c.*, e.title, e.evidence_type, e.fir_no FROM v_current_custody c JOIN "
                       "v_evidence_overview e ON e.evidence_id = c.evidence_id WHERE c.holder_officer_id = %s "
                       "ORDER BY c.received_at DESC LIMIT 6", (me,))
    stack = db.query(f"SELECT t.*, e.title, e.evidence_type, e.fir_no, e.item_no FROM v_custody_transfers t "
                     f"JOIN v_evidence_overview e ON e.evidence_id = t.evidence_id WHERE t.case_id IN ({ids}) "
                     f"ORDER BY t.received_at DESC LIMIT 6")
    oversight = None
    if role in ("ADMIN", "AUDITOR"):
        oversight = {"outbox": db.query_one("SELECT * FROM v_outbox_stats"), "anchor": services.anchor(),
                     "rs": replica_status(),
                     "suspicious": db.query("SELECT * FROM v_suspicious_access WHERE flagged = 1 "
                                            "ORDER BY day DESC LIMIT 4"),
                     "last_system_check": db.query_one("SELECT * FROM v_integrity_checks WHERE scope = 'SYSTEM' "
                                                       "ORDER BY check_id DESC LIMIT 1")}
    return render_template("overview.html", featured=featured, featured_items=featured_items, metrics=metrics,
                           notes=notes, activity=activity, moves=list(reversed(moves)), holding=holding, stack=stack,
                           oversight=oversight, tiles=tiles, reasons=reasons, visible_cases=len(cases))


def role_tiles(role, me, m):
    """The four headline figures on the desk — chosen for what each role actually does."""
    u = url_for
    if role == "ANALYST":
        r = db.query_one(
            "SELECT (SELECT COUNT(*) FROM v_current_custody WHERE holder_officer_id = %s AND purpose = 'ANALYSIS') AS bench, "
            "(SELECT COUNT(*) FROM v_case_access_reason WHERE officer_id = %s AND reason = 'TEAM') AS assigned", (me, me))
        return [(r["bench"], "items on your lab bench now", u("vault.index"), ""),
                (r["assigned"], "cases you are assigned to as analyst", u("cases.index"), ""),
                (m["pending"], "decisions & acknowledgements waiting for you", "#pending", "amber"),
                (m["needs_verification"], "digital files needing a fingerprint check",
                 u("vault.index", integrity="UNVERIFIED"), "red" if m["needs_verification"] else "teal")]
    if role == "CUSTODIAN":
        r = db.query_one(
            "SELECT (SELECT COUNT(*) FROM v_pending_acks WHERE holder_officer_id = %s) AS to_ack, "
            "(SELECT COUNT(*) FROM v_custody_transfers WHERE from_officer_id = %s) AS released", (me, me))
        return [(m["holding"], "items in your malkhana custody now", u("vault.index"), ""),
                (r["to_ack"], "hand-overs awaiting your receipt", "#pending", "amber"),
                (r["released"], "items you have handed on", u("custody.index"), ""),
                (m["evidence"], "evidence records you are accountable for", u("vault.index"), "")]
    if role == "COURT":
        r = db.query_one("SELECT COUNT(*) AS exhibits, COUNT(DISTINCT case_id) AS cases FROM v_court_submissions "
                         "WHERE court_unit_id = %s", (current_user.unit_id,))
        return [(r["exhibits"], "exhibits submitted to your court", u("vault.index"), ""),
                (r["cases"], "cases before your court", u("cases.index"), ""),
                (m["holding"], "exhibits physically with the court", u("vault.index"), ""),
                (m["pending"], "receipts waiting for you", "#pending", "amber")]
    if role == "AUDITOR":
        k = db.query_one("SELECT denied_7d, pending_corrections FROM v_kpis")
        o = db.query_one("SELECT total FROM v_outbox_stats") or {"total": 0}
        f = db.query_one("SELECT COUNT(DISTINCT officer_id) AS n FROM v_suspicious_access WHERE flagged = 1")
        return [(k["denied_7d"], "refused attempts in the last 7 days", u("audit_bp.index", outcome="DENIED"), "red"),
                (f["n"], "officers flagged for repeated refusals", u("audit_bp.index"), "amber"),
                (o["total"] or 0, "changes sealed in the hash-chained ledger", u("verify.index"), "teal"),
                (k["pending_corrections"], "corrections still pending a decision", u("corrections.inbox"), "")]
    if role == "ADMIN":
        r = db.query_one("SELECT (SELECT COUNT(*) FROM v_jurisdictions) AS districts, (SELECT COUNT(*) FROM v_units) AS units, "
                         "(SELECT COUNT(*) FROM v_officers WHERE is_active = 1) AS officers")
        o = db.query_one("SELECT pending FROM v_outbox_stats") or {"pending": 0}
        return [(r["districts"], "districts (jurisdictions)", u("admin.index"), ""),
                (r["units"], "units: stations, malkhanas, labs, courts", u("admin.index"), ""),
                (r["officers"], "active officer accounts", u("admin.index"), ""),
                (o["pending"] or 0, "ledger entries waiting for the worker", u("verify.index"),
                 "amber" if o["pending"] else "teal")]
    return [(m["active_cases"], "active investigations you can see", u("cases.index", status="OPEN"), ""),
            (m["evidence"], "evidence records in your cases", u("vault.index"), ""),
            (m["pending"], "decisions & acknowledgements waiting for you", "#pending", "amber"),
            (m["needs_verification"], "digital files needing a fingerprint check",
             u("vault.index", integrity="UNVERIFIED"), "red" if m["needs_verification"] else "teal")]


def replica_status():
    try:
        hello = db.mongo("app").client.admin.command("hello")
        return {"primary": hello.get("primary"), "hosts": hello.get("hosts", []), "set": hello.get("setName")}
    except Exception:  # shown as "unreachable"
        return None
