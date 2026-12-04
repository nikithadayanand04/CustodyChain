"""Access logging — every view, transfer, download and every REFUSED attempt."""
from flask import request
from flask_login import current_user

from . import db


def _ip():
    try:
        return request.headers.get("X-Forwarded-For", request.remote_addr or "")[:45]
    except RuntimeError:
        return None


def log_access(action, evidence_id=None, outcome="OK", detail="", officer_id=None):
    """Write one access_log row through sp_log_access.

    IMPORTANT: this always uses its OWN pooled, autocommit connection. A refused
    attempt usually ends with the procedure's EXIT HANDLER doing ROLLBACK — a log
    row written inside that transaction would be rolled back with it and the
    refusal would vanish from the audit trail. So the caller catches the error
    first, and the DENIED entry is written here in a separate transaction.
    """
    if officer_id is None:
        try:
            officer_id = current_user.officer_id if current_user.is_authenticated else None
        except (RuntimeError, AttributeError):
            officer_id = None
    try:
        db.call("sp_log_access", (officer_id, action[:40], evidence_id, outcome, (detail or "")[:500], _ip()))
    except db.DbError:
        pass  # logging must never break the request it describes
