"""Authentication (bcrypt + lockout), server-side sessions in MongoDB, and RBAC."""
import datetime as dt
import secrets
from functools import wraps

import bcrypt
from flask import abort, flash, redirect, request, session, url_for
from flask_login import LoginManager, UserMixin, current_user

from . import config, db
from .audit import log_access

login_manager = LoginManager()

ROLE_LABELS = {"IO": "Investigating Officer", "ANALYST": "Forensic Analyst", "CUSTODIAN": "Malkhana Custodian",
               "COURT": "Court Officer", "ADMIN": "Administrator", "AUDITOR": "Auditor"}


class Officer(UserMixin):
    def __init__(self, row, token):
        self.row = row
        self.token = token
        self.officer_id = row["officer_id"]
        self.role = row["role"]
        self.full_name = row["full_name"]
        self.badge_no = row["badge_no"]
        self.unit_id = row["unit_id"]
        self.unit_name = row.get("unit_name")
        self.designation = row.get("designation")
        self.unit_type = row.get("unit_type")
        self.district = row.get("district")
        self.state = row.get("state")

    def get_id(self):
        return self.token

    @property
    def role_label(self):
        return ROLE_LABELS.get(self.role, self.role)

    @property
    def initials(self):
        parts = [p for p in self.full_name.replace(".", " ").split() if p[0].isupper()]
        return "".join(p[0] for p in parts[-2:]) or self.full_name[:2].upper()

    def has(self, *roles):
        return self.role in roles


def _now():
    return dt.datetime.now(dt.timezone.utc)


def create_session(officer_id):
    token = secrets.token_urlsafe(32)
    db.mongo("app").sessions.insert_one({
        "_id": token, "officer_id": officer_id, "created_at": _now(),
        "expires_at": _now() + dt.timedelta(minutes=config.SESSION_IDLE_MINUTES),
        "ip": request.remote_addr})
    return token


def end_session(token):
    if token:
        db.mongo("app").sessions.delete_one({"_id": token})


@login_manager.user_loader
def load_user(token):
    # Idle timeout: the session document expires 15 minutes after the last request
    # (TTL index removes it); every request slides the expiry forward.
    doc = db.mongo("app").sessions.find_one_and_update(
        {"_id": token, "expires_at": {"$gt": _now()}},
        {"$set": {"expires_at": _now() + dt.timedelta(minutes=config.SESSION_IDLE_MINUTES)}})
    if not doc:
        session["expired"] = True
        return None
    row = db.query_one("SELECT * FROM v_officers WHERE officer_id = %s AND is_active = 1", (doc["officer_id"],))
    return Officer(row, token) if row else None


@login_manager.unauthorized_handler
def unauthorized():
    if request.path.startswith("/api/"):
        return {"ok": False, "error": "Your session has ended. Sign in again."}, 401
    if request.path == "/" and not request.cookies.get("cc_intro"):
        return redirect(url_for("main.welcome"))      # first visit: the entry experience, once
    if session.pop("expired", False):
        flash("Your session ended after 15 minutes of inactivity. Sign in again to continue.", "warning")
    return redirect(url_for("main.login", next=request.full_path if request.method == "GET" else None))


def authenticate(badge, password):
    """Returns (officer_row, error_message). Implements lockout and logs every failure."""
    row = db.query_one("SELECT * FROM v_officer_auth WHERE badge_no = %s", (badge,))
    generic = "Badge number or password is incorrect. Check both and try again."
    if not row:
        log_access("LOGIN", outcome="DENIED", detail=f"unknown badge {badge[:20]!r}", officer_id=None)
        return None, generic
    if not row["is_active"]:
        log_access("LOGIN", outcome="DENIED", detail="inactive account", officer_id=row["officer_id"])
        return None, "This account is deactivated. Contact the unit administrator."
    if row["is_locked"]:
        log_access("LOGIN", outcome="DENIED", detail="account locked", officer_id=row["officer_id"])
        until = row["locked_until"].strftime("%H:%M")
        return None, (f"Too many failed attempts — this account is locked until {until}. "
                      "Wait 15 minutes or ask an administrator to unlock it.")
    if not bcrypt.checkpw(password.encode(), row["password_hash"].encode()):
        db.call("sp_record_login", (row["officer_id"], False))
        log_access("LOGIN", outcome="DENIED", detail="wrong password", officer_id=row["officer_id"])
        left = config.LOCKOUT_FAILURES - (row["failed_attempts"] + 1)
        if left <= 0:
            return None, "Too many failed attempts — the account is now locked for 15 minutes."
        return None, f"{generic} {left} attempt{'s' if left != 1 else ''} left before a 15-minute lock."
    db.call("sp_record_login", (row["officer_id"], True))
    log_access("LOGIN", detail="signed in", officer_id=row["officer_id"])
    return row, None


def verify_password_of(badge, password):
    """Second-officer signature check (witness). Returns the officer row or None."""
    row = db.query_one("SELECT * FROM v_officer_auth WHERE badge_no = %s AND is_active = 1", (badge,))
    if row and not row["is_locked"] and bcrypt.checkpw(password.encode(), row["password_hash"].encode()):
        return row
    if row:
        db.call("sp_record_login", (row["officer_id"], False))
    return None


def roles(*allowed):
    """Page-level RBAC. A refused visit returns 403 and writes a DENIED access_log row."""
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            if not current_user.is_authenticated:
                return login_manager.unauthorized()
            if current_user.role not in allowed:
                log_access(f"PAGE {request.endpoint}"[:40], evidence_id=kw.get("evidence_id"), outcome="DENIED",
                           detail=f"{current_user.role} tried {request.method} {request.path}")
                abort(403, description=f"This page is for {', '.join(ROLE_LABELS[r] for r in allowed)} "
                                       f"accounts. Your role is {current_user.role_label}. "
                                       "If you need access, ask your lead officer or the administrator.")
            return fn(*a, **kw)
        return wrapper
    return deco


def login_required_all(fn):
    return roles(*ROLE_LABELS)(fn)


def init_auth(app):
    login_manager.init_app(app)
    login_manager.session_protection = "strong"
