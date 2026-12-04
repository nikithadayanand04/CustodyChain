"""Template helpers: hash fingerprints, identicons, navigation, formatting."""
import datetime as dt

from flask import request
from flask_login import current_user
from markupsafe import Markup, escape

# Every page the menus can link to: endpoint -> (sprite icon id, bootstrap icon for the palette).
PAGES = {
    "main.dashboard": ("i-desk", "compass"), "cases.index": ("i-dossier", "folder2-open"),
    "vault.index": ("i-vault", "safe2"), "evidence.seizure_wizard": ("i-register", "plus-square"),
    "custody.index": ("i-chain", "diagram-3"), "corrections.inbox": ("i-approve", "check2-square"),
    "guide.index": ("i-lab", "people"), "search.index": ("i-search", "search"),
    "verify.index": ("i-shield", "shield-check"), "reports.index": ("i-reports", "bar-chart-line"),
    "audit_bp.index": ("i-audit", "journal-text"), "admin.index": ("i-admin", "gear"),
}

# One menu per role: (main bar, "More" dropdown), each a list of (endpoint, label in that role's words).
# Pages are ordered by what that role does most; a page a role cannot use is simply not offered.
# The server still enforces every rule (roles() decorators + v_case_access) — the menu only reflects it.
ROLE_MENUS = {
    "IO": ([("main.dashboard", "My desk"), ("cases.index", "My investigations"),
            ("evidence.seizure_wizard", "Register evidence"), ("vault.index", "Evidence vault"),
            ("custody.index", "Chain of custody"), ("corrections.inbox", "Approvals")],
           [("search.index", "Forensic search"), ("guide.index", "Role guide")]),
    "ANALYST": ([("main.dashboard", "Lab desk"), ("vault.index", "Lab exhibits"),
                 ("cases.index", "Assigned cases"), ("custody.index", "Chain of custody"),
                 ("corrections.inbox", "Corrections")],
                [("search.index", "Forensic search"), ("guide.index", "Role guide")]),
    "CUSTODIAN": ([("main.dashboard", "Malkhana desk"), ("vault.index", "Malkhana stock"),
                   ("custody.index", "Transfers"), ("corrections.inbox", "Corrections")],
                  [("cases.index", "Cases"), ("search.index", "Forensic search"), ("guide.index", "Role guide")]),
    "COURT": ([("main.dashboard", "Court desk"), ("cases.index", "Cases before court"),
               ("vault.index", "Exhibits"), ("verify.index", "Verify integrity")],
              [("custody.index", "Chain of custody"), ("guide.index", "Role guide")]),
    "AUDITOR": ([("main.dashboard", "Audit desk"), ("audit_bp.index", "Audit log"),
                 ("verify.index", "Verify integrity"), ("reports.index", "Reports"), ("cases.index", "All cases")],
                [("vault.index", "Evidence vault"), ("custody.index", "Chain of custody"),
                 ("corrections.inbox", "Corrections"), ("search.index", "Forensic search"),
                 ("guide.index", "Role guide")]),
    "ADMIN": ([("main.dashboard", "Admin desk"), ("admin.index", "Administration"), ("reports.index", "Reports"),
               ("verify.index", "Verify integrity"), ("cases.index", "All cases"), ("corrections.inbox", "Approvals")],
              [("vault.index", "Evidence vault"), ("custody.index", "Chain of custody"),
               ("search.index", "Forensic search"), ("guide.index", "Role guide")]),
}

# What each role is for and what the database lets it do — shown in the role banner and on the desk.
ROLE_INFO = {
    "IO": {"tone": "#2B5BD7", "desk": "Investigation Desk",
           "purpose": "Registers seized evidence, leads investigations and hands items on.",
           "can": ["Register evidence (one atomic transaction)", "Transfer items you hold",
                   "Decide corrections on your cases"],
           "cannot": ["Verify integrity", "See the audit log", "Administer users"]},
    "ANALYST": {"tone": "#6E5480", "desk": "Forensic Lab Desk",
                "purpose": "Examines items at the forensic lab, makes forensic copies and writes reports.",
                "can": ["Derive forensic images and extracted files", "Upload forensic reports",
                        "Request corrections"],
                "cannot": ["Register seizures", "Submit to court", "Decide corrections"]},
    "CUSTODIAN": {"tone": "#4E6F6A", "desk": "Malkhana Desk",
                  "purpose": "Keeps the evidence store (malkhana): receives, stores and releases sealed items.",
                  "can": ["Acknowledge receipt of items", "Transfer items you hold", "Request corrections"],
                  "cannot": ["Register seizures", "Change custody history", "Verify integrity"]},
    "COURT": {"tone": "#A12F6E", "desk": "Court Desk",
              "purpose": "Receives exhibits submitted to this court and checks they were not tampered with.",
              "can": ["See items submitted to your court", "Acknowledge and hold exhibits",
                      "Verify integrity of an exhibit"],
              "cannot": ["Register or edit evidence", "See cases not before your court"]},
    "AUDITOR": {"tone": "#8A6A1F", "desk": "Audit Desk",
                "purpose": "Independent oversight: reads everything, changes nothing.",
                "can": ["Read every case (read-only)", "Audit log incl. refused attempts", "Run system verification"],
                "cannot": ["Change any record", "Administer users"]},
    "ADMIN": {"tone": "#3B3F46", "desk": "Administration Desk",
              "purpose": "Runs the system: districts, units, officers, backups and scheduled checks.",
              "can": ["Create jurisdictions, units and officers", "Backups and scheduler", "Approve corrections"],
              "cannot": ["Register seizures", "Read the audit log (separation of duties)"]},
}

# Why an officer can see a case — the branches of the v_case_access_reason view.
ACCESS_REASONS = {
    "ALL_CASES": ("Oversight role", "ADMIN and AUDITOR see every case"),
    "STATION": ("Your station's FIRs", "every FIR registered at your own police unit"),
    "LEAD": ("You lead it", "you are the case's lead officer"),
    "TEAM": ("Assigned to you", "you are on the case team (case_assignment)"),
    "CUSTODY": ("You held its evidence", "an item passed through your hands in the custody chain"),
    "COURT": ("Before your court", "its evidence was submitted to your court"),
}


def _menu(items, role):
    return [(ep, label, PAGES[ep][0], PAGES[ep][1], (role,)) for ep, label in items]


def menu_for(role):
    """(main bar, More dropdown) for a role, in the (endpoint, label, sprite, bi, roles) shape templates use."""
    main, more = ROLE_MENUS.get(role, ([], []))
    return _menu(main, role), _menu(more, role)
INTEGRITY_LABEL = {"VERIFIED": ("Verified", "ok"), "UNVERIFIED": ("Not yet verified", "muted"),
                   "STALE": ("Re-verify (30+ days)", "warn"), "FAILED": ("Integrity FAILED", "bad"),
                   "PHYSICAL": ("Sealed physical item", "seal")}
TYPE_LABEL = {"phone": "Mobile phone", "laptop": "Laptop", "hdd": "Hard disk", "usb": "USB drive", "sim": "SIM card",
              "forensic_image": "Forensic image", "extracted_file": "Extracted file", "cctv_export": "CCTV export",
              "document": "Document"}

STATUS_CLASS = {"SEALED_PENDING": "sealed", "ACTIVE": "active", "IN_COURT": "court", "DISPOSED": "muted",
                "OPEN": "active", "UNDER_TRIAL": "court", "CLOSED": "muted",
                "PENDING": "sealed", "APPROVED": "active", "REJECTED": "danger", "OK": "active", "DENIED": "danger"}
PURPOSE_ICON = {"SEIZURE": "hand-index-thumb", "STORAGE": "archive", "TRANSPORT": "truck", "ANALYSIS": "cpu",
                "COURT": "bank"}
TYPE_ICON = {"phone": "phone", "laptop": "laptop", "hdd": "device-hdd", "usb": "usb-drive", "sim": "sim",
             "forensic_image": "disc", "extracted_file": "file-earmark-binary", "cctv_export": "camera-video",
             "document": "file-earmark-text"}


def fingerprint_cells(h):
    """16 colours derived from a SHA-256: each cell uses 4 hex digits (hue + lightness)."""
    if not h:
        return []
    cells = []
    for i in range(16):
        chunk = h[i * 4:(i + 1) * 4]
        hue = int(chunk[:3], 16) * 360 // 4096
        light = 42 + int(chunk[3], 16) * 2
        cells.append(f"hsl({hue} 72% {light}%)")
    return cells


def identicon_svg(h, size=40):
    """5x5 mirrored identicon from a hash (GitHub-style, original drawing)."""
    if not h:
        return Markup("")
    hue = int(h[:3], 16) * 360 // 4096
    bits = bin(int(h[3:18], 16))[2:].zfill(60)
    cell = size / 5
    rects = []
    for row in range(5):
        for col in range(3):
            if bits[row * 3 + col] == "1":
                for c in {col, 4 - col}:
                    rects.append(f'<rect x="{c * cell:.1f}" y="{row * cell:.1f}" width="{cell:.1f}" '
                                 f'height="{cell:.1f}" rx="1.5"/>')
    return Markup(f'<svg class="identicon" viewBox="0 0 {size} {size}" width="{size}" height="{size}" '
                  f'aria-hidden="true"><rect width="{size}" height="{size}" rx="8" fill="hsl({hue} 40% 14%)"/>'
                  f'<g fill="hsl({hue} 80% 60%)">{"".join(rects)}</g></svg>')


def fmt_dt(v, fmt="%d %b %Y, %H:%M"):
    if not v:
        return "—"
    if isinstance(v, str):
        try:
            v = dt.datetime.fromisoformat(v.replace("Z", ""))
        except ValueError:
            return v
    return v.strftime(fmt)


def fmt_size(n):
    if n is None:
        return "—"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def duration(a, b=None):
    if not a:
        return "—"
    b = b or dt.datetime.now()
    secs = int((b - a).total_seconds())
    if secs < 3600:
        return f"{max(secs // 60, 0)} min"
    if secs < 86400:
        return f"{secs // 3600} h {secs % 3600 // 60} min"
    return f"{secs // 86400} d {secs % 86400 // 3600} h"


def status_badge(status):
    cls = STATUS_CLASS.get(status, "muted")
    label = (status or "").replace("_", " ").title()
    return Markup(f'<span class="cc-badge cc-badge-{cls}">{escape(label)}</span>')


def nav_items():
    return menu_for(current_user.role)[0] if current_user.is_authenticated else []


def oversight_items():
    return menu_for(current_user.role)[1] if current_user.is_authenticated else []


def role_info():
    return ROLE_INFO.get(current_user.role, {}) if current_user.is_authenticated else {}


def evid(evidence_id):
    return f"EV-{int(evidence_id):04d}" if evidence_id is not None else "—"


def glyph_svg(h, size=96, cls="glyph"):
    """The CustodyChain fingerprint: 8 concentric rings, each split into 4 arcs whose
    length and offset come from successive bytes of the SHA-256. Different hashes give
    visibly different ridge patterns; the same hash always gives the same pattern."""
    if not h:
        return Markup("")
    import math
    b = bytes.fromhex(h)
    c = size / 2
    hue = int(h[:3], 16) * 360 // 4096
    paths = []
    for ring in range(8):
        r = size * (0.12 + ring * 0.047)
        for seg in range(4):
            k = (ring * 4 + seg) % 32
            start = (b[k] / 255) * 360 + seg * 90
            sweep = 25 + (b[(k + 7) % 32] / 255) * 55
            a0, a1 = math.radians(start), math.radians(start + sweep)
            x0, y0 = c + r * math.cos(a0), c + r * math.sin(a0)
            x1, y1 = c + r * math.cos(a1), c + r * math.sin(a1)
            paths.append(f'<path d="M{x0:.1f} {y0:.1f}A{r:.1f} {r:.1f} 0 0 1 {x1:.1f} {y1:.1f}" '
                         f'style="--i:{ring * 4 + seg}"/>')
    return Markup(f'<svg class="{cls}" viewBox="0 0 {size} {size}" width="{size}" height="{size}" role="img" '
                  f'aria-label="Fingerprint of hash {h[:8]}"><circle cx="{c}" cy="{c}" r="{size * 0.05:.1f}" '
                  f'class="glyph-core"/><g style="--h:{hue}">{"".join(paths)}</g></svg>')


def findings_value(v):
    """Readable text for one polymorphic findings value (dict -> 'k v · k v', list -> comma list)."""
    if isinstance(v, dict):
        return " · ".join(f"{k.replace('_', ' ')} {findings_value(x)}" for k, x in v.items())
    if isinstance(v, (list, tuple)):
        return ", ".join(findings_value(x) for x in v) or "—"
    return str(v)


def merge_page(args, page):
    from urllib.parse import urlencode
    d = dict(args)
    d["page"] = page
    return urlencode(d)


def register_filters(app):
    app.jinja_env.filters.update(fp_cells=fingerprint_cells, identicon=identicon_svg, dt=fmt_dt, size=fmt_size,
                                 status=status_badge, duration=duration, merge_page=merge_page,
                                 findings=findings_value, evid=evid, glyph=glyph_svg)
    app.jinja_env.globals.update(nav_items=nav_items, oversight_items=oversight_items, role_info=role_info,
                                 ACCESS_REASONS=ACCESS_REASONS, PURPOSE_ICON=PURPOSE_ICON,
                                 TYPE_ICON=TYPE_ICON, TYPE_LABEL=TYPE_LABEL, INTEGRITY_LABEL=INTEGRITY_LABEL,
                                 now=dt.datetime.now,
                                 cos=lambda d: __import__('math').cos(__import__('math').radians(d)),
                                 sin=lambda d: __import__('math').sin(__import__('math').radians(d)))

    @app.context_processor
    def inject():
        return {"current_path": request.path}
