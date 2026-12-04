"""CustodyChain — Flask application factory."""
import datetime as dt

from flask import Flask, render_template, request
from flask_wtf.csrf import CSRFError, CSRFProtect

from . import config

csrf = CSRFProtect()


def create_app(testing=False):
    app = Flask(__name__, static_folder="static", template_folder="templates")
    app.config.update(
        SECRET_KEY=config.SECRET_KEY,
        MAX_CONTENT_LENGTH=config.MAX_UPLOAD_BYTES + 1024 * 1024,   # file cap + form fields
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=config.env("COOKIE_SECURE", "0") == "1",
        SESSION_COOKIE_NAME="cc_session",
        REMEMBER_COOKIE_HTTPONLY=True,
        PERMANENT_SESSION_LIFETIME=dt.timedelta(minutes=config.SESSION_IDLE_MINUTES),
        WTF_CSRF_TIME_LIMIT=None,           # token lives as long as the (15-minute idle) session
        WTF_CSRF_HEADERS=["X-CSRFToken"],
        TESTING=testing,
    )
    csrf.init_app(app)

    from .auth import init_auth
    init_auth(app)

    from .blueprints import (admin, api, audit_bp, cases, corrections, custody, evidence, guide, lab_bp, main,
                             reports, search, vault, verify)
    for bp in (main.bp, cases.bp, vault.bp, evidence.bp, custody.bp, search.bp, verify.bp, reports.bp, corrections.bp,
               audit_bp.bp, admin.bp, guide.bp, lab_bp.bp, lab_bp.api, api.bp):
        app.register_blueprint(bp)
    csrf.exempt(api.transport_ping)          # vehicles authenticate with an API key, not a session

    from .ui import register_filters
    register_filters(app)

    @app.after_request
    def security_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data: blob: https://tile.openstreetmap.org; style-src 'self' 'unsafe-inline'; "
            "script-src 'self' 'unsafe-inline' 'unsafe-eval'; connect-src 'self'; font-src 'self'; "
            "frame-ancestors 'none'")
        return resp

    def wants_json():
        return request.path.startswith("/api/") or request.accept_mimetypes.best == "application/json"

    @app.errorhandler(CSRFError)
    def csrf_error(e):
        from .audit import log_access
        log_access("CSRF_REJECTED", outcome="DENIED", detail=f"{request.method} {request.path}")
        msg = "Your form expired or was submitted from another site. Reload the page and try again."
        if wants_json():
            return {"ok": False, "error": msg}, 400
        return render_template("error.html", code=400, title="Form expired", message=msg), 400

    @app.errorhandler(403)
    def forbidden(e):
        msg = getattr(e, "description", None) or "Your role does not allow this page."
        if wants_json():
            return {"ok": False, "error": msg}, 403
        return render_template("error.html", code=403, title="Access denied", message=msg), 403

    @app.errorhandler(404)
    def not_found(e):
        msg = "That page or record does not exist. Check the link, or search for the item."
        if wants_json():
            return {"ok": False, "error": msg}, 404
        return render_template("error.html", code=404, title="Not found", message=msg), 404

    @app.errorhandler(413)
    def too_large(e):
        msg = "The file is larger than the 100 MB limit. Split the export or compress it, then upload again."
        if wants_json():
            return {"ok": False, "error": msg}, 413
        return render_template("error.html", code=413, title="File too large", message=msg), 413

    @app.errorhandler(500)
    def server_error(e):
        msg = "Something went wrong on the server. Nothing was saved. Try again; if it repeats, tell the administrator."
        if wants_json():
            return {"ok": False, "error": msg}, 500
        return render_template("error.html", code=500, title="Server error", message=msg), 500

    return app
