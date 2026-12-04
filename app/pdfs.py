"""PDF exports: chain-of-custody report and BSA Section 63(4) certificate.
Both print the external ledger anchor (seq + head hash) as text and as a QR code."""
import datetime as dt
import io

import qrcode
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

AMBER = colors.HexColor("#F5B700")
NAVY = colors.HexColor("#0B1220")
GREY = colors.HexColor("#5B6475")

styles = getSampleStyleSheet()
H1 = ParagraphStyle("h1", parent=styles["Heading1"], fontName="Helvetica-Bold", fontSize=16, textColor=NAVY,
                    spaceAfter=4)
H2 = ParagraphStyle("h2", parent=styles["Heading2"], fontName="Helvetica-Bold", fontSize=11.5, textColor=NAVY,
                    spaceBefore=10, spaceAfter=4)
BODY = ParagraphStyle("body", parent=styles["BodyText"], fontName="Helvetica", fontSize=9, leading=12)
SMALL = ParagraphStyle("small", parent=BODY, fontSize=7.5, leading=9.5, textColor=GREY)
MONO = ParagraphStyle("mono", parent=BODY, fontName="Courier", fontSize=7.5, leading=9.5)


def _qr(text, size=32 * mm):
    img = qrcode.make(text, box_size=6, border=1)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return Image(buf, width=size, height=size)


def anchor_text(anchor, evidence_id=None):
    if not anchor:
        return "CUSTODYCHAIN-ANCHOR none"
    s = f"CUSTODYCHAIN-ANCHOR seq={anchor['seq']} head={anchor['head_hash']}"
    return s + (f" ev={evidence_id}" if evidence_id else "")


def _anchor_block(anchor, evidence_id):
    if anchor:
        txt = (f"<b>Ledger anchor</b> — block <b>{anchor['seq']}</b>, anchored {anchor.get('ts', '')}<br/>"
               f"<font face='Courier' size='7.5'>{anchor['head_hash']}</font><br/>"
               "<font size='7.5' color='#5B6475'>Verify independently: python tools/verify_offline.py ledger.json "
               f"anchors.jsonl --anchor {anchor['seq']}:{anchor['head_hash'][:12]}…</font>")
    else:
        txt = "<b>Ledger anchor</b> — not yet anchored (ledger worker not running)."
    t = Table([[_qr(anchor_text(anchor, evidence_id)), Paragraph(txt, BODY)]], colWidths=[36 * mm, None])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("BOX", (0, 0), (-1, -1), 0.8, AMBER),
                           ("LEFTPADDING", (0, 0), (-1, -1), 6), ("TOPPADDING", (0, 0), (-1, -1), 6)]))
    return t


def _grid(rows, widths, header=True):
    t = Table(rows, colWidths=widths, repeatRows=1 if header else 0)
    style = [("FONT", (0, 0), (-1, -1), "Helvetica", 8), ("VALIGN", (0, 0), (-1, -1), "TOP"),
             ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#C9CED8")),
             ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F4F6FA")])]
    if header:
        style += [("BACKGROUND", (0, 0), (-1, 0), NAVY), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                  ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8)]
    t.setStyle(TableStyle(style))
    return t


def _f(v):
    if v is None:
        return "—"
    if isinstance(v, dt.datetime):
        return v.strftime("%d-%m-%Y %H:%M:%S")
    return str(v)


def _doc(buf, title):
    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(AMBER)
        canvas.rect(0, A4[1] - 6, A4[0], 6, stroke=0, fill=1)
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(GREY)
        canvas.drawString(15 * mm, 10 * mm, f"CustodyChain · {title} · tamper-evident record · page {doc.page}")
        canvas.drawRightString(A4[0] - 15 * mm, 10 * mm, dt.datetime.now().strftime("Generated %d-%m-%Y %H:%M"))
        canvas.restoreState()
    return SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=16 * mm,
                             bottomMargin=18 * mm, title=title, author="CustodyChain"), footer


def chain_of_custody_pdf(ev, chain, witnesses, provenance, submissions, corrections, anchor, user):
    buf = io.BytesIO()
    doc, footer = _doc(buf, f"Chain of custody — item #{ev['evidence_id']}")
    s = [Paragraph(f"Chain of Custody — Evidence #{ev['evidence_id']}", H1),
         Paragraph(f"{ev['fir_no']} · {ev['case_title']}", BODY), Spacer(1, 6)]
    s.append(_grid([
        ["Kind / type", f"{ev['kind']} / {ev['evidence_type']}", "Status", ev["status"]],
        ["Description", Paragraph(ev["description"], BODY), "Seized by", ev["seized_by_name"]],
        ["Seized at", _f(ev["seized_at"]), "Place", Paragraph(ev["seizure_place"], BODY)],
        ["eSakshya ID", _f(ev["sakshya_id"]), "Malkhana barcode", _f(ev["malkhana_barcode"])],
    ], [28 * mm, 62 * mm, 30 * mm, 60 * mm], header=False))
    if ev["sha256"]:
        s += [Paragraph("Hashes", H2), Paragraph(f"SHA-256 (file): <font face='Courier'>{ev['sha256']}</font>", BODY),
              Paragraph(f"SHA-256 (encrypted at rest): <font face='Courier'>{ev['enc_sha256']}</font>", BODY)]
    if chain:
        s.append(Paragraph("Custody chain", H2))
        rows = [["#", "Holder", "Unit", "Purpose", "Received", "Released"]]
        for c in chain:
            rows.append([c["hop"], Paragraph(f"{c['holder_name']}<br/><font size=7>{c['holder_badge']}</font>", BODY),
                         Paragraph(c["unit_name"], BODY), c["purpose"], _f(c["received_at"]), _f(c["released_at"])])
        s.append(_grid(rows, [8 * mm, 42 * mm, 44 * mm, 20 * mm, 33 * mm, 33 * mm]))
    if witnesses:
        s.append(Paragraph("Seizure witnesses", H2))
        s.append(_grid([["Witness", "Badge", "Signed at"]] +
                       [[w["full_name"], w["badge_no"], _f(w["signed_at"])] for w in witnesses],
                       [70 * mm, 40 * mm, 70 * mm]))
    if len(provenance) > 1:
        s.append(Paragraph("Provenance (derived items)", H2))
        s.append(_grid([["Item", "Type", "Depth", "SHA-256"]] +
                       [[f"#{p['evidence_id']}", p["evidence_type"], p["depth"],
                         Paragraph(p["sha256"] or "physical item", MONO)] for p in provenance],
                       [18 * mm, 30 * mm, 14 * mm, 118 * mm]))
    approved = [c for c in corrections if c["status"] == "APPROVED"]
    if approved:
        s.append(Paragraph("Approved corrections (original entries are never edited)", H2))
        s.append(_grid([["#", "Field", "Old → new", "Reason", "Approved by"]] +
                       [[c["correction_id"], f"{c['target_table']}.{c['field_name']}",
                         Paragraph(f"{c['old_value']} → {c['new_value']}", BODY), Paragraph(c["reason"], BODY),
                         c["approved_by_name"]] for c in approved],
                       [10 * mm, 38 * mm, 50 * mm, 50 * mm, 32 * mm]))
    if submissions:
        s.append(Paragraph("Court submissions", H2))
        s.append(_grid([["Court", "Submitted", "Certificate SHA-256", "Anchor"]] +
                       [[Paragraph(x["court_name"], BODY), _f(x["submitted_at"]),
                         Paragraph(x["certificate_sha256"], MONO), f"seq {x['ledger_seq']}"] for x in submissions],
                       [45 * mm, 32 * mm, 80 * mm, 23 * mm]))
    s += [Spacer(1, 10), _anchor_block(anchor, ev["evidence_id"]), Spacer(1, 6),
          Paragraph(f"Exported by {user.full_name} ({user.badge_no}). This record is tamper-evident: any later change "
                    "to the database records is detected by comparing them with the hash-chained ledger and the anchor "
                    "above.", SMALL)]
    doc.build(s, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


def section63_certificate(ev, court, user, anchor):
    """Certificate under Section 63(4) of the Bharatiya Sakshya Adhiniyam, 2023 (electronic records)."""
    buf = io.BytesIO()
    doc, footer = _doc(buf, f"Section 63(4) BSA certificate — item #{ev['evidence_id']}")
    s = [Paragraph("Certificate under Section 63(4)(c), Bharatiya Sakshya Adhiniyam, 2023", H1),
         Paragraph(f"To: {court['unit_name']}", BODY), Spacer(1, 4),
         Paragraph("Part A — to be filled by the party producing the electronic record", H2),
         Paragraph(f"I, <b>{user.full_name}</b> ({user.designation}, badge {user.badge_no}, {user.unit_name}), "
                   f"produce the electronic record described below in case <b>{ev['fir_no']}</b> "
                   f"(“{ev['case_title']}”) and state as follows:", BODY), Spacer(1, 4)]
    s.append(_grid([
        ["Item", f"#{ev['evidence_id']} — {ev['evidence_type']} ({ev['kind']})"],
        ["Description", Paragraph(ev["description"], BODY)],
        ["Obtained from / at", Paragraph(f"{ev['seizure_place']} on {_f(ev['seized_at'])}", BODY)],
        ["File", ev["file_name"] or "physical item (see chain of custody)"],
        ["Hash algorithm", "SHA-256"],
        ["Hash value", Paragraph(ev["sha256"] or "n/a — physical device; see derived forensic image", MONO)],
    ], [38 * mm, 142 * mm], header=False))
    s += [Spacer(1, 6), Paragraph(
        "1. The record was produced by a computer/device in regular use and was lawfully obtained during "
        "investigation. 2. The hash value above was computed at the time of seizure/acquisition and has been "
        "preserved in an append-only, hash-chained ledger. 3. To the best of my knowledge and belief the "
        "information is accurate and the record has not been altered since acquisition.", BODY),
        Spacer(1, 18),
        _grid([["Signature (producing officer)", "Date / place"], ["\n\n", f"{dt.date.today():%d-%m-%Y}, Bengaluru"]],
              [90 * mm, 90 * mm]),
        Paragraph("Part B — to be filled by the expert (forensic analyst), where applicable", H2),
        _grid([["Expert name & designation", "Signature", "Date"], ["\n\n", "", ""]], [80 * mm, 60 * mm, 40 * mm]),
        Spacer(1, 10), _anchor_block(anchor, ev["evidence_id"]), Spacer(1, 6),
        Paragraph("The anchor above fixes the state of the custody ledger at the time this certificate was issued. "
                  "The court can verify it independently of the police systems with the offline verifier.", SMALL)]
    doc.build(s, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()
