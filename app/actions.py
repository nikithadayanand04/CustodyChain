"""Write-side use cases shared by the HTML pages and the JSON API.

Every function calls a permission-checking stored procedure. When the database
refuses (SIGNAL / constraint), the error is caught here and the DENIED attempt is
logged by log_access() in a SEPARATE transaction (see app/audit.py for why).
"""
import datetime as dt
import io
import json
from pathlib import Path

from flask_login import current_user

from . import config, crypto, db, services
from .audit import log_access
from .auth import verify_password_of


class ActionError(Exception):
    def __init__(self, msg, status=400):
        super().__init__(msg)
        self.msg = msg
        self.status = status


def _refused(action, exc, evidence_id=None):
    log_access(action, evidence_id=evidence_id, outcome="DENIED", detail=exc.msg)
    return ActionError(exc.msg, 403 if "Permission" in exc.msg or "holder" in exc.msg else 400)


def _encrypt_upload(fs):
    name, err = services.check_upload(fs)
    if err:
        raise ActionError(err)
    enc = crypto.encrypt_stream(fs.stream)
    if enc["size"] > config.MAX_UPLOAD_BYTES:
        (config.EVIDENCE_STORE / enc["storage_uri"]).unlink(missing_ok=True)
        raise ActionError(f"The file is larger than the {config.MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit.", 413)
    if enc["size"] == 0:
        (config.EVIDENCE_STORE / enc["storage_uri"]).unlink(missing_ok=True)
        raise ActionError("The uploaded file is empty. Choose the exported file again.")
    enc["file_name"] = name
    return enc


def _holders(holders):
    holders = [int(h) for h in holders if str(h).strip()]
    if len(holders) != 5 or len(set(holders)) != 5:
        raise ActionError("Choose five different officers to hold the key shares.")
    return holders


def _split(enc, holders):
    """Split the key 3-of-5 BEFORE any database write (the share reference is the file name,
    not the evidence number), so registration can be a single transaction."""
    names = {o["officer_id"]: o["full_name"] for o in services.officers()}
    shares = []
    for (idx, share), holder in zip(crypto.split_key(enc["key"], crypto.share_ref(enc["storage_uri"])), holders):
        shares.append({"index": idx, "holder_id": holder, "holder_name": names.get(holder, f"#{holder}"),
                       "share": share, "hash": crypto.share_hash(share)})
    return shares


def _public(shares):
    return [{k: v for k, v in s.items() if k != "hash"} for s in shares]


def _issue_shares(evidence_id, enc, holders):
    """Derived items: store the share hashes after the (single-statement) insert."""
    shares = _split(enc, _holders(holders))
    for s in shares:
        db.call("sp_add_key_share", (current_user.officer_id, evidence_id, s["index"], s["holder_id"], s["hash"]))
    return _public(shares)


def _parse_dt(value):
    if not value:
        return None
    try:
        return dt.datetime.fromisoformat(str(value).replace("T", " ")[:19])
    except ValueError:
        raise ActionError("The seizure date and time is not valid.") from None


def register_evidence(form, fs=None):
    """The guided registration. Everything after the file encryption is ONE database
    transaction (sp_register_evidence): evidence, first custody record, seal record,
    witness signature, activation and key-share hashes — all or nothing."""
    actor = current_user.officer_id
    kind = form.get("kind", "PHYSICAL")
    if kind not in ("PHYSICAL", "DIGITAL"):
        raise ActionError("Choose physical or digital evidence.")
    getlist = form.getlist if hasattr(form, "getlist") else (lambda k: form.get(k, []))
    witness = verify_password_of((form.get("witness_badge") or "").strip().upper(), form.get("witness_password") or "")
    if not witness:
        log_access("REGISTER", outcome="DENIED", detail="witness signature refused")
        raise ActionError("The witness badge or password is wrong. The second officer must sign with their own "
                          "credentials.", 403)
    enc, shares = None, []
    has_file = fs is not None and getattr(fs, "filename", "")
    if kind == "DIGITAL":
        if not has_file:
            raise ActionError("A digital item needs its file. Upload it in stage 3.")
        holders = _holders(getlist("holders"))
        enc = _encrypt_upload(fs)
        client_sha = (form.get("client_sha256") or "").lower() or None
        if client_sha and client_sha != enc["sha256"]:
            (config.EVIDENCE_STORE / enc["storage_uri"]).unlink(missing_ok=True)
            log_access("REGISTER", outcome="DENIED", detail="client/server SHA-256 mismatch")
            raise ActionError("The file changed during upload (browser and server hashes differ). Upload it again.")
        shares = _split(enc, holders)
    share_json = json.dumps([{"index": s["index"], "holder": s["holder_id"], "hash": s["hash"]} for s in shares]) \
        if shares else None
    try:
        ev = db.call_one("sp_register_evidence", (
            actor, int(form.get("case_id") or 0), kind, form.get("evidence_type"),
            (form.get("title") or "").strip()[:120], (form.get("description") or "").strip()[:500],
            (form.get("seizure_place") or "").strip()[:200], _parse_dt(form.get("seized_at")),
            (form.get("sakshya_id") or "").strip()[:16] or None, (form.get("malkhana_barcode") or "").strip()[:32] or None,
            enc and enc["sha256"], enc and enc["enc_sha256"], enc and enc["storage_uri"], enc and enc["file_name"],
            enc and enc["size"], (form.get("seal_no") or "").strip()[:40] or None,
            (form.get("packaging") or "").strip()[:120] or None, (form.get("condition_note") or "").strip()[:300] or None,
            witness["officer_id"], share_json))["evidence_id"]
    except (db.DbError, ValueError) as exc:
        if enc:   # the transaction rolled back; remove the orphan encrypted file too
            (config.EVIDENCE_STORE / enc["storage_uri"]).unlink(missing_ok=True)
        if isinstance(exc, ValueError):
            raise ActionError("Choose the investigation for this evidence.") from None
        if exc.errno == 1062:
            exc.msg = "That eSakshya ID, Malkhana barcode or seal number is already registered to another item."
        raise _refused("REGISTER", exc)
    log_access("REGISTER", evidence_id=ev, detail=f"{kind.lower()} {form.get('evidence_type')} witnessed by "
                                                  f"{witness['badge_no']} (one transaction)")
    return {"evidence_id": ev, "kind": kind, "sha256": enc and enc["sha256"], "file_size": enc and enc["size"],
            "file_name": enc and enc["file_name"], "hash_match": bool(enc) and
            (form.get("client_sha256") or "").lower() == enc["sha256"],
            "witness": witness["full_name"], "shares": _public(shares)}


def acknowledge(custody_id, seal_intact, note):
    rec = db.query_one("SELECT * FROM v_chain WHERE custody_id = %s", (custody_id,))
    if not rec:
        raise ActionError("That custody record does not exist.", 404)
    services.evidence_or_403(rec["evidence_id"], "ACKNOWLEDGE")
    try:
        db.call("sp_acknowledge_custody", (current_user.officer_id, custody_id, bool(seal_intact), (note or "")[:300]))
    except db.DbError as exc:
        raise _refused("ACKNOWLEDGE", exc, rec["evidence_id"])
    log_access("ACKNOWLEDGE", evidence_id=rec["evidence_id"],
               detail=f"custody #{custody_id}; seal {'intact' if seal_intact else 'NOT intact'}")
    return {"custody_id": custody_id, "evidence_id": rec["evidence_id"]}


def verify_item(evidence_id):
    """Runs the real checks for one item (ledger chain, anchors, row snapshots, re-hash of the
    stored encrypted file, custody chain) and records the outcome in integrity_check."""
    from . import integrity
    services.evidence_or_403(evidence_id, "VERIFY")
    report = integrity.verify(evidence_id)
    passed = sum(1 for s in report["steps"] if s["ok"])
    fails = "; ".join(f["message"] for s in report["steps"] for f in s["failures"][:1])[:480]
    try:
        row = db.call_one("sp_record_integrity_check", (
            current_user.officer_id, evidence_id, "PASS" if report["ok"] else "FAIL", passed, len(report["steps"]),
            report["head"]["seq"] if report["head"] else None, fails or "all checks passed"))
    except db.DbError as exc:
        raise _refused("VERIFY", exc, evidence_id)
    log_access("VERIFY", evidence_id=evidence_id, detail="passed" if report["ok"] else "FAILED")
    report["check_id"] = row["check_id"]
    return report


def create_case(form):
    sections = ",".join(form.getlist("sections")) if hasattr(form, "getlist") else form.get("sections", "")
    try:
        lead = int(form.get("lead_officer_id") or current_user.officer_id)
        registered = dt.date.fromisoformat(form.get("registered_on") or dt.date.today().isoformat())
        row = db.call_one("sp_create_case", (current_user.officer_id, current_user.unit_id,
                                             (form.get("fir_no") or "").strip()[:30],
                                             (form.get("title") or "").strip()[:200], registered, lead, sections,
                                             (form.get("summary") or "").strip()[:600]))
    except ValueError:
        raise ActionError("Check the registration date and lead officer.") from None
    except db.DbError as exc:
        if exc.errno == 1062:
            exc.msg = "That FIR number already exists at your station."
        raise _refused("CASE_CREATE", exc)
    log_access("CASE_CREATE", detail=f"case {row['case_id']} {form.get('fir_no')}")
    return row


def witness_and_activate(evidence_id, badge, password):
    ev = services.evidence_or_403(evidence_id, "WITNESS")
    witness = verify_password_of(badge.strip().upper(), password)
    if not witness:
        log_access("WITNESS", evidence_id=evidence_id, outcome="DENIED", detail=f"bad signature for {badge[:20]}")
        raise ActionError("The witness badge or password is wrong. The second officer must sign with their own "
                          "credentials.", 403)
    try:
        db.call("sp_add_witness", (witness["officer_id"], evidence_id))
        db.call("sp_activate_evidence", (current_user.officer_id, evidence_id))
        children = db.query("SELECT evidence_id FROM v_evidence_overview WHERE parent_evidence_id = %s "
                            "AND status = 'SEALED_PENDING'", (evidence_id,))
        for c in children:
            db.call("sp_add_witness", (witness["officer_id"], c["evidence_id"]))
            db.call("sp_activate_evidence", (current_user.officer_id, c["evidence_id"]))
    except db.DbError as exc:
        raise _refused("WITNESS", exc, evidence_id)
    log_access("WITNESS", evidence_id=evidence_id, detail=f"signed by {witness['badge_no']}; item activated")
    return {"evidence_id": evidence_id, "witness": witness["full_name"], "status": "ACTIVE",
            "previous_status": ev["status"]}


def transfer(evidence_id, to_officer, to_unit, purpose):
    services.evidence_or_403(evidence_id, "TRANSFER")
    me = current_user.officer_id
    try:
        to_officer, to_unit = int(to_officer), int(to_unit)
    except (TypeError, ValueError):
        raise ActionError("Choose the receiving officer and unit.")
    try:
        row = db.call_one("sp_transfer", (me, evidence_id, me, to_officer, to_unit, purpose))
    except db.DbError as exc:
        raise _refused("TRANSFER", exc, evidence_id)
    to = db.query_one("SELECT full_name, badge_no FROM v_officers WHERE officer_id = %s", (to_officer,))
    log_access("TRANSFER", evidence_id=evidence_id, detail=f"to {to['badge_no']} for {purpose}")
    return {"custody_id": row["custody_id"], "to_name": to["full_name"]}


def register_derived(parent_id, form, fs):
    services.evidence_or_403(parent_id, "DERIVE")
    enc = _encrypt_upload(fs)
    holders = _holders(form.getlist("holders"))
    try:
        ev = db.call_one("sp_register_derived", (current_user.officer_id, parent_id, form.get("evidence_type"),
                                                 (form.get("description") or "").strip()[:500], enc["sha256"],
                                                 enc["enc_sha256"], enc["storage_uri"], enc["file_name"],
                                                 enc["size"], (form.get("title") or "").strip()[:120]))["evidence_id"]
    except db.DbError as exc:
        (config.EVIDENCE_STORE / enc["storage_uri"]).unlink(missing_ok=True)
        raise _refused("DERIVE", exc, parent_id)
    shares = _issue_shares(ev, enc, holders)
    log_access("DERIVE", evidence_id=ev, detail=f"{form.get('evidence_type')} from #{parent_id}")
    return {"evidence_id": ev, "sha256": enc["sha256"], "shares": shares,
            "hash_match": (form.get("client_sha256") or "").lower() == enc["sha256"]}


def decrypt(evidence_id, shares):
    ev = services.evidence_or_403(evidence_id, "DOWNLOAD")
    if ev["kind"] != "DIGITAL":
        raise ActionError("Only digital items have an encrypted file.")
    if current_user.role not in ("IO", "ANALYST", "COURT"):
        log_access("DOWNLOAD", evidence_id=evidence_id, outcome="DENIED", detail=f"role {current_user.role}")
        raise ActionError("Only investigating officers, analysts and court officers may decrypt files.", 403)
    ref = crypto.share_ref(ev["storage_uri"])
    shares = [s.strip() for s in shares if s and s.strip()]
    if len(shares) < 3:
        raise ActionError("Enter three key shares from three different holders.")
    recorded = {r["share_index"]: r for r in db.query("SELECT * FROM v_key_shares WHERE evidence_id = %s",
                                                      (evidence_id,))}
    for pos, s in enumerate(shares[:3], 1):
        try:
            idx, _, _ = crypto.parse_share(s, evidence_id, ref)
        except crypto.ShareError as exc:
            log_access("DOWNLOAD", evidence_id=evidence_id, outcome="DENIED", detail=f"malformed share {pos}")
            raise ActionError(f"Share {pos}: {exc}") from None
        rec = recorded.get(idx)
        if not rec or rec["share_hash"] != crypto.share_hash(s):
            log_access("DOWNLOAD", evidence_id=evidence_id, outcome="DENIED", detail=f"share {idx} hash mismatch")
            raise ActionError(f"Share {pos} (holder #{idx}) does not match the hash recorded at seizure. "
                              "Ask that holder to re-read their share slip.", 403)
    try:
        key = crypto.combine_shares(shares[:3], evidence_id, ref=ref)
        data = crypto.decrypt_file(ev["storage_uri"], key)
    except (crypto.ShareError, ValueError) as exc:
        log_access("DOWNLOAD", evidence_id=evidence_id, outcome="DENIED", detail="decryption failed")
        raise ActionError(f"Decryption failed: the shares are valid but the file did not authenticate ({exc}). "
                          "Run Verify on this item.") from None
    finally:
        key = None  # noqa: F841 — the key lives only in this request's memory
    if services.sha256_bytes(data) != ev["sha256"]:
        log_access("DOWNLOAD", evidence_id=evidence_id, outcome="DENIED", detail="plaintext hash mismatch")
        raise ActionError("The decrypted file does not match its recorded SHA-256. Run Verify on this item.")
    used = sorted(crypto.parse_share(s, evidence_id, ref)[0] for s in shares[:3])
    log_access("DOWNLOAD", evidence_id=evidence_id, detail=f"decrypted with shares {used}")
    return io.BytesIO(data), ev["file_name"] or f"evidence-{evidence_id}.bin"


def submit_to_court(evidence_id, court_unit, signed_fs=None):
    from .pdfs import section63_certificate
    ev = services.evidence_or_403(evidence_id, "COURT_SUBMIT")
    anchor = services.anchor()
    if not anchor:
        raise ActionError("The ledger worker has not anchored the ledger yet. Start it (make worker) and retry.", 409)
    court = db.query_one("SELECT * FROM v_units WHERE unit_id = %s AND unit_type = 'court'", (court_unit,))
    if not court:
        raise ActionError("Choose a court as the destination.")
    cert_dir = Path(config.EVIDENCE_STORE) / "certificates"
    cert_dir.mkdir(parents=True, exist_ok=True)
    if signed_fs and signed_fs.filename:
        if not signed_fs.filename.lower().endswith(".pdf"):
            raise ActionError("The signed certificate must be a PDF.")
        pdf = signed_fs.read()
        if not pdf.startswith(b"%PDF"):
            raise ActionError("That file is not a valid PDF.")
    else:
        pdf = section63_certificate(ev, court, current_user, anchor)
    sha = services.sha256_bytes(pdf)
    (cert_dir / f"{sha}.pdf").write_bytes(pdf)
    try:
        row = db.call_one("sp_submit_to_court", (current_user.officer_id, evidence_id, court_unit, sha,
                                                 anchor["seq"], anchor["head_hash"]))
    except db.DbError as exc:
        raise _refused("COURT_SUBMIT", exc, evidence_id)
    log_access("COURT_SUBMIT", evidence_id=evidence_id, detail=f"to {court['unit_name']}; anchor seq {anchor['seq']}")
    return {"submission_id": row["submission_id"], "certificate_sha256": sha, "anchor": anchor}


TOOL_TEMPLATES = {
    "Cellebrite": {"device": {"model": "", "imei": "", "os": ""}, "extraction": "Advanced Logical",
                   "artefacts": {"chats": 0, "call_logs": 0, "images": 0}, "keyword_hits": []},
    "Autopsy": {"data_source": "", "ingest_modules": ["Hash Lookup", "Keyword Search"],
                "results": {"web_history": 0, "emails": 0, "deleted_files": 0}},
    "FTK": {"case_name": "", "evidence_items": 1, "bookmarks": [], "known_file_filter": "NSRL"},
    "custom": {"script": "", "summary": ""},
}


def upload_report(evidence_id, form, fs):
    ev = services.evidence_or_403(evidence_id, "REPORT")
    tool = form.get("tool")
    if tool not in TOOL_TEMPLATES:
        raise ActionError("Choose the forensic tool that produced the report.")
    try:
        findings = json.loads(form.get("findings") or "{}")
        if not isinstance(findings, dict):
            raise ValueError
    except ValueError:
        raise ActionError("Findings must be a JSON object, e.g. {\"chats\": 12}. Fix the JSON and submit again.")
    form = form.copy()
    form["evidence_type"] = "document"
    form["description"] = f"{tool} {form.get('tool_version', '')} lab report on item #{evidence_id}"
    form["title"] = f"{tool} lab report"
    derived = register_derived(evidence_id, form, fs)
    cur = db.query_one("SELECT custody_id FROM v_current_custody WHERE evidence_id = %s", (evidence_id,))
    doc = {"evidence_id": int(evidence_id), "report_evidence_id": derived["evidence_id"],
           "custody_id": cur["custody_id"] if cur else None, "tool": tool,
           "tool_version": (form.get("tool_version") or "").strip()[:40] or "unspecified",
           "analyst_id": current_user.officer_id, "report_sha256": derived["sha256"],
           "created_at": dt.datetime.now(dt.timezone.utc), "findings": findings}
    db.mongo("app").forensic_reports.insert_one(doc)
    log_access("REPORT", evidence_id=evidence_id, detail=f"{tool} report #{derived['evidence_id']}")
    derived["case_id"] = ev["case_id"]
    return derived
