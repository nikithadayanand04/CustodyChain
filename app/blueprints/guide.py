"""Role guide — the demo accounts, one per role, and what each one can see and do.

Replaces the old DBMS Laboratory page in the main navigation (same bookshelf UI). It is open
without signing in so it can be used from the sign-in page during a demonstration."""
from flask import Blueprint, redirect, render_template, session, url_for
from flask_login import current_user, logout_user

from .. import db
from ..audit import log_access
from ..auth import ROLE_LABELS, end_session
from ..ui import menu_for

bp = Blueprint("guide", __name__, url_prefix="/guide")

DEMO_PASSWORD = "Demo@123"   # the password every seeded demo account uses (scripts/seed.py)

# (badge, role, shelf colour, ink, height, what they can SEE, what they can DO)
ACCOUNTS = [
    ("KA-IO-101", "IO", "#2F6F73", "#F4EBD9", 300,
     ["Every FIR registered at their own station, plus cases they lead or are on the team of",
      "Evidence Vault, Chain of Custody and Approvals for those cases"],
     ["Open a case and add officers to the team", "Register evidence (one transaction)",
      "Transfer an item they hold", "Request corrections, and approve them as case lead",
      "Decrypt a file with three key shares", "Submit an item to court"]),
    ("KA-CU-302", "CUSTODIAN", "#C08A3E", "#24180E", 280,
     ["Items handed to them and the cases of those items", "Pending hand-overs waiting for acknowledgement",
      "Chain of Custody of the items they hold or held"],
     ["Acknowledge receipt and record the seal condition", "Transfer an item they hold",
      "Request a correction"]),
    ("KA-AN-201", "ANALYST", "#6B4E8A", "#F4EBD9", 306,
     ["Items sent to the laboratory and the cases of those items", "Forensic reports and CCTV detections"],
     ["Acknowledge and transfer items they hold", "Register derived items such as a disk image",
      "Upload forensic reports and CCTV detections", "Decrypt a file with three key shares"]),
    ("KA-CT-401", "COURT", "#3E6B4A", "#F4EBD9", 286,
     ["Items submitted to their court and the full chain of custody (read-only)",
      "Verify integrity page"],
     ["Acknowledge an item handed to the court", "Run verification on an item",
      "Download the Section 63 certificate", "Decrypt a file with three key shares"]),
    ("KA-AU-501", "AUDITOR", "#7A2E3B", "#F4EBD9", 296,
     ["Every case and item (read-only)", "Audit log of every action, including refused ones",
      "Reports", "Verify integrity for one item or the whole system"],
     ["Run whole-system verification", "Export the audit log and the ledger"]),
    ("KA-ADM-001", "ADMIN", "#3B3F46", "#F4EBD9", 310,
     ["Every case and item", "Administration, Reports and Verify integrity"],
     ["Create jurisdictions, units, officers and vehicles", "Reset passwords and switch officers on or off",
      "Run encrypted backups and scheduled checks", "Approve or reject corrections"]),
    # Second district (Karnataka / Mysuru): same roles, completely separate data.
    ("KA-IO-106", "IO", "#2F5B8A", "#F4EBD9", 292,
     ["Only Mysuru City CEN's FIRs — none of Bengaluru's cases",
      "Shows that jurisdiction → unit → officer partitions the data"],
     ["Everything a Bengaluru IO can do, inside the Mysuru district"]),
    ("KA-CT-403", "COURT", "#4F7A5A", "#F4EBD9", 276,
     ["Only exhibits submitted to the Mysuru court (none yet)",
      "Bengaluru court exhibits stay hidden"],
     ["Acknowledge exhibits and run verification for its own court"]),
]
GROUPS = [("all", "All roles"), ("field", "Field officers"), ("lab", "Lab & court"), ("oversight", "Oversight")]
GROUP_OF = {"IO": "field", "CUSTODIAN": "field", "ANALYST": "lab", "COURT": "lab", "AUDITOR": "oversight", "ADMIN": "oversight"}


def _accounts():
    """Join the static descriptions with the live officer rows (name, unit, cases they can open)."""
    badges = [a[0] for a in ACCOUNTS]
    marks = ",".join(["%s"] * len(badges))
    rows = {r["badge_no"]: r for r in db.query(
        f"SELECT o.officer_id, o.badge_no, o.full_name, o.unit_name, o.district, "
        f"(SELECT COUNT(*) FROM v_case_access a WHERE a.officer_id = o.officer_id) AS cases "
        f"FROM v_officers o WHERE o.badge_no IN ({marks}) AND o.is_active = 1", tuple(badges))}
    out = []
    for i, (badge, role, bc, ink, h, sees, does) in enumerate(ACCOUNTS, 1):
        r = rows.get(badge)
        if not r:
            continue
        out.append({"no": f"{i:02d}", "badge": badge, "role": role, "label": ROLE_LABELS.get(role, role),
                    "name": r["full_name"], "unit": r["unit_name"], "cases": r["cases"], "sees": sees, "does": does,
                    "group": GROUP_OF[role], "bc": bc, "ink": ink, "h": h,
                    "menu": [n[1] for n in sum(menu_for(role), [])], "district": r["district"]})
    return out


@bp.route("/")
def index():
    return render_template("guide.html", accounts=_accounts(), groups=GROUPS, password=DEMO_PASSWORD)


@bp.route("/use/<badge>")
def use(badge):
    """Sign out (if needed) and open the sign-in page with this badge filled in."""
    badge = badge.strip().upper()[:20]
    if badge not in {a[0] for a in ACCOUNTS}:
        return redirect(url_for("guide.index"))
    if current_user.is_authenticated:
        log_access("LOGOUT")
        end_session(current_user.token)
        logout_user()
        session.clear()
    return redirect(url_for("main.login", badge=badge))
