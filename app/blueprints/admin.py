"""Administration: officers, units, jurisdictions, transport vehicles."""
import hashlib
import re
import secrets

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from flask_login import current_user

from .. import db, services
from ..audit import log_access
from ..auth import ROLE_LABELS, roles
from ..bootstrap import hash_password

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.route("/")
@roles("ADMIN")
def index():
    from .. import backup, scheduler
    sched = scheduler.status()
    for b in sched["backups"]:
        b["files"] = backup.check(b) if b["result"] == "OK" else {}
    return render_template("admin.html", officers=db.query("SELECT * FROM v_officers WHERE badge_no NOT LIKE 'LAB-%%' "
                                                           "ORDER BY role, full_name"), sched=sched,
                           units=services.units(), jurisdictions=db.query("SELECT * FROM v_jurisdictions"),
                           vehicles=db.query("SELECT vehicle_id, reg_no, unit_id FROM v_vehicle_keys"),
                           roles=ROLE_LABELS, new_key=session.pop("new_vehicle_key", None))


def _run(proc, args, ok_msg, action):
    try:
        db.call(proc, args)
        log_access(action, detail=ok_msg)
        flash(ok_msg, "success")
    except db.DbError as exc:
        msg = exc.msg
        if exc.errno == 1062:
            msg = "That record already exists (duplicate badge, unit name, jurisdiction or registration)."
        log_access(action, outcome="DENIED", detail=msg)
        flash(msg, "danger")


@bp.route("/officers", methods=["POST"])
@roles("ADMIN")
def create_officer():
    f = request.form
    pw = f.get("password", "")
    if len(pw) < 8 or not re.search(r"[A-Z]", pw) or not re.search(r"\d", pw):
        flash("Password must be at least 8 characters with an upper-case letter and a digit.", "danger")
        return redirect(url_for("admin.index"))
    _run("sp_create_officer", (current_user.officer_id, f.get("badge_no", "").strip().upper()[:20],
                               f.get("full_name", "").strip()[:120], f.get("designation", "").strip()[:80],
                               f.get("role"), f.get("unit_id", type=int), hash_password(pw)),
         f"Officer {f.get('badge_no', '').upper()} created.", "ADMIN_OFFICER")
    return redirect(url_for("admin.index"))


@bp.route("/officers/<int:officer_id>/active", methods=["POST"])
@roles("ADMIN")
def toggle_officer(officer_id):
    active = request.form.get("active") == "1"
    _run("sp_set_officer_active", (current_user.officer_id, officer_id, active),
         f"Officer #{officer_id} {'activated / unlocked' if active else 'deactivated'}.", "ADMIN_OFFICER")
    return redirect(url_for("admin.index"))


@bp.route("/officers/<int:officer_id>/password", methods=["POST"])
@roles("ADMIN")
def reset_password(officer_id):
    pw = request.form.get("password", "")
    if len(pw) < 8 or not re.search(r"[A-Z]", pw) or not re.search(r"\d", pw):
        flash("Password must be at least 8 characters with an upper-case letter and a digit.", "danger")
        return redirect(url_for("admin.index"))
    _run("sp_reset_password", (current_user.officer_id, officer_id, hash_password(pw)),
         f"Password reset for officer #{officer_id}. Their failed-login counter was cleared.", "ADMIN_PASSWORD")
    return redirect(url_for("admin.index"))


@bp.route("/backup", methods=["POST"])
@roles("ADMIN")
def run_backup():
    from .. import backup
    try:
        r = backup.run(current_user.officer_id, "MANUAL")
    except (db.DbError, RuntimeError) as exc:
        flash(getattr(exc, "msg", str(exc)), "danger")
        return redirect(url_for("admin.index") + "#backups")
    log_access("BACKUP", outcome="OK" if r["ok"] else "DENIED", detail=f"backup #{r['backup_id']}")
    if r["ok"]:
        flash(f"Backup #{r['backup_id']} written and encrypted ({r['bytes'] // 1024} KB in {r['ms']} ms).", "success")
    else:
        flash(f"Backup #{r['backup_id']} FAILED and was recorded: {r['error']}", "danger")
    return redirect(url_for("admin.index") + "#backups")


@bp.route("/verify-now", methods=["POST"])
@roles("ADMIN")
def verify_now():
    from .. import integrity
    report = integrity.verify(None)
    passed = sum(1 for s in report["steps"] if s["ok"])
    fails = "; ".join(f["message"] for s in report["steps"] for f in s["failures"][:1])[:480]
    db.call("sp_record_integrity_check", (current_user.officer_id, None, "PASS" if report["ok"] else "FAIL", passed,
                                          len(report["steps"]), report["head"]["seq"] if report["head"] else None,
                                          "manual · " + (fails or "all checks passed")))
    log_access("VERIFY", detail="whole system: " + ("passed" if report["ok"] else "FAILED"))
    flash("Whole-system verification " + ("passed — all checks." if report["ok"] else "FAILED: " + fails),
          "success" if report["ok"] else "danger")
    return redirect(url_for("admin.index") + "#backups")


@bp.route("/units", methods=["POST"])
@roles("ADMIN")
def create_unit():
    f = request.form
    _run("sp_create_unit", (current_user.officer_id, f.get("jurisdiction_id", type=int), f.get("unit_name", "")[:120],
                            f.get("unit_type")), f"Unit '{f.get('unit_name')}' created.", "ADMIN_UNIT")
    return redirect(url_for("admin.index"))


@bp.route("/jurisdictions", methods=["POST"])
@roles("ADMIN")
def create_jurisdiction():
    f = request.form
    _run("sp_create_jurisdiction", (current_user.officer_id, f.get("state", "")[:60], f.get("district", "")[:60]),
         f"Jurisdiction {f.get('district')}, {f.get('state')} created.", "ADMIN_JURIS")
    return redirect(url_for("admin.index"))


@bp.route("/vehicles", methods=["POST"])
@roles("ADMIN")
def create_vehicle():
    key = "veh_" + secrets.token_urlsafe(24)
    reg = request.form.get("reg_no", "").strip().upper()[:20]
    try:
        db.call("sp_register_vehicle", (current_user.officer_id, reg, request.form.get("unit_id", type=int),
                                        hashlib.sha256(key.encode()).hexdigest()))
        session["new_vehicle_key"] = {"reg_no": reg, "key": key}   # shown once, never stored
        log_access("ADMIN_VEHICLE", detail=f"registered {reg}")
    except db.DbError as exc:
        flash(exc.msg if exc.errno != 1062 else "That vehicle is already registered.", "danger")
    return redirect(url_for("admin.index") + "#vehicles")
