"""Build the CustodyChain final report PDF: Times New Roman 12 pt, 1.5 line spacing, justified."""
import json, os, sys
from PIL import Image
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm
from reportlab.lib import colors
from reportlab.lib.enums import TA_JUSTIFY, TA_CENTER, TA_LEFT
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import (BaseDocTemplate, PageTemplate, Frame, Paragraph, Spacer, Table, TableStyle,
                                Image as RLImage, PageBreak, KeepTogether, Flowable, CondPageBreak)
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = sys.argv[1]
SHOTS = "/Users/nikitha/Desktop/DBMS/screenshots/"
STATE = os.path.join(HERE, "pages.json")

# ---- fonts: real Times New Roman from macOS ----
FD = "/System/Library/Fonts/Supplemental/"
pdfmetrics.registerFont(TTFont("TNR", FD + "Times New Roman.ttf"))
pdfmetrics.registerFont(TTFont("TNR-B", FD + "Times New Roman Bold.ttf"))
pdfmetrics.registerFont(TTFont("TNR-I", FD + "Times New Roman Italic.ttf"))
pdfmetrics.registerFont(TTFont("TNR-BI", FD + "Times New Roman Bold Italic.ttf"))
from reportlab.lib.fonts import addMapping
addMapping("TNR", 0, 0, "TNR"); addMapping("TNR", 1, 0, "TNR-B"); addMapping("TNR", 0, 1, "TNR-I"); addMapping("TNR", 1, 1, "TNR-BI")

SZ, LEAD = 12, 18          # 12 pt, 1.5 line spacing
body = ParagraphStyle("body", fontName="TNR", fontSize=SZ, leading=LEAD, alignment=TA_JUSTIFY, spaceAfter=8)
bullet = ParagraphStyle("bullet", parent=body, leftIndent=18, bulletIndent=4, spaceAfter=4, bulletFontName="TNR")
center = ParagraphStyle("center", parent=body, alignment=TA_CENTER, spaceAfter=4)
h1 = ParagraphStyle("h1", fontName="TNR-B", fontSize=16, leading=24, alignment=TA_CENTER, spaceBefore=0, spaceAfter=12, keepWithNext=1)
h2 = ParagraphStyle("h2", fontName="TNR-B", fontSize=14, leading=21, alignment=TA_LEFT, spaceBefore=8, spaceAfter=6, keepWithNext=1)
cap = ParagraphStyle("cap", fontName="TNR-B", fontSize=SZ, leading=LEAD, alignment=TA_CENTER, spaceBefore=4, spaceAfter=10)
tcapst = ParagraphStyle("tcap", parent=cap, keepWithNext=1)
cell = ParagraphStyle("cell", fontName="TNR", fontSize=SZ, leading=LEAD, alignment=TA_LEFT)
cellb = ParagraphStyle("cellb", parent=cell, fontName="TNR-B")
mono = ParagraphStyle("mono", parent=body, alignment=TA_LEFT, fontName="TNR-I", fontSize=12, leading=18, leftIndent=12)

PREV = json.load(open(STATE)) if os.path.exists(STATE) else {}
PAGES = {}

class Mark(Flowable):
    """Zero-size flowable that records the page it lands on (for contents and figure lists)."""
    def __init__(self, key): super().__init__(); self.key = key; self.keepWithNext = 1
    def wrap(self, *a): return (0, 0)
    def draw(self): PAGES[self.key] = self.canv.getPageNumber()

def label(key):
    """Printed page label for a recorded key, from the previous pass."""
    p, start = PREV.get(key), PREV.get("_body")
    if not p or not start: return "–"
    return str(p - start + 1) if p >= start else roman(p - 2)

def roman(n):
    vals = [(10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")]; s = ""
    for v, r in vals:
        while n >= v: s += r; n -= v
    return s

def P(t, st=body): return Paragraph(t, st)
def B(items): return [Paragraph(t, bullet, bulletText="•") for t in items]
def H1(t, key, newpage=False): return ([PageBreak()] if newpage else []) + [Mark(key), P(t, h1)]
def H2(t): return P(t, h2)

def table(rows, widths, head=True):
    data = [[Paragraph(str(c), cellb if (head and i == 0) else cell) for c in r] for i, r in enumerate(rows)]
    t = Table(data, colWidths=widths, repeatRows=1 if head else 0)
    st = [("GRID", (0, 0), (-1, -1), 0.6, colors.black), ("VALIGN", (0, 0), (-1, -1), "TOP"),
          ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5)]
    if head: st.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E6E6E6")))
    t.setStyle(TableStyle(st)); return t

def tcap(text, key, split=False): return [Mark(key), P(text, cap if split else tcapst)]

def trim(path, pad=12):
    """Cut the white page margins off a diagram so it can be drawn larger."""
    from PIL import ImageChops
    im = Image.open(path).convert("RGB")
    g = ImageChops.difference(im, Image.new("RGB", im.size, (255, 255, 255))).convert("L").point(lambda v: 255 if v > 30 else 0)
    box = g.getbbox()
    if not box: return path
    box = (max(0, box[0] - pad), max(0, box[1] - pad), min(im.width, box[2] + pad), min(im.height, box[3] + pad))
    fn = os.path.join(HERE, "trim_" + os.path.basename(path).replace("/", "_"))
    im.crop(box).save(fn); return fn

def img(path, maxw, maxh, crop_h=None):
    if not crop_h and not path.startswith(SHOTS): path = trim(path)
    if crop_h:
        im = Image.open(path)
        if im.height > crop_h:
            fn = os.path.join(HERE, "crop_" + os.path.basename(path))
            im.crop((0, 0, im.width, crop_h)).save(fn); path = fn
    w, h = Image.open(path).size
    s = min(maxw / w, maxh / h)
    return RLImage(path, w * s, h * s)

sub = ParagraphStyle("sub", parent=cell, alignment=TA_CENTER)
def fig_grid(items, ncols, cw, ch, text, key):
    """items: (path, sublabel, crop_h). Lays images out in a grid with one caption."""
    cells = [[img(pth, cw - 6, ch, crop), P(lab, sub)] for pth, lab, crop in items]
    rows = [cells[i:i + ncols] for i in range(0, len(cells), ncols)]
    if len(rows[-1]) < ncols: rows[-1] += [""] * (ncols - len(rows[-1]))
    t = Table(rows, colWidths=[cw] * ncols)
    t.setStyle(TableStyle([("ALIGN", (0, 0), (-1, -1), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
                           ("LEFTPADDING", (0, 0), (-1, -1), 2), ("RIGHTPADDING", (0, 0), (-1, -1), 2)]))
    return [KeepTogether([t, Mark(key), P(text, cap)])]

def fig(path, text, key, maxh=15 * cm, crop_h=None, rotate=False):
    im = img(path, TW, maxh, crop_h)
    return [KeepTogether([im, Mark(key), P(text, cap)])]

TW = A4[0] - 5.5 * cm   # text width (3 cm left, 2.5 cm right)


# ---------------- content (RVCE DBMS report format 2025-26) ----------------
S = []
NP = PageBreak
big = lambda sz, bold=True, italic=False, lead=None: ParagraphStyle(
    f"c{sz}{bold}{italic}", parent=center, fontName="TNR-BI" if bold and italic else "TNR-B" if bold else "TNR-I" if italic else "TNR",
    fontSize=sz, leading=lead or sz * 1.5)
logo = os.path.join(HERE, "img/01.png")
TITLE = "CUSTODYCHAIN: TAMPER-EVIDENT DIGITAL EVIDENCE CHAIN-OF-CUSTODY SYSTEM USING MYSQL AND MONGODB"

# Cover page
S += [P("RV COLLEGE OF ENGINEERING<super>®</super>, BENGALURU-560059", big(18)),
      P("(Autonomous Institution Affiliated to VTU, Belagavi)", big(14, False)),
      P("DEPARTMENT OF COMPUTER SCIENCE AND ENGINEERING", big(14)), Spacer(1, 8),
      img(logo, 3.2 * cm, 3.2 * cm), Spacer(1, 12),
      P(TITLE, big(18)), Spacer(1, 6),
      P("Mini-Project Report", big(14)), Spacer(1, 4), P("Submitted by", big(14, False, True))]
mst = big(14, False, lead=21)
mem = Table([[P("NIKITHA DAYANAND", mst), P("1RV25CS415", mst)],
             [P("PAVITRA VINODKUMAR BHOVI", mst), P("1RV24CS187", mst)],
             [P("BINA C KRISHNA", mst), P("1RV25CS331", mst)]], colWidths=[9 * cm, 4.5 * cm])
S += [mem, Spacer(1, 8), P("in partial fulfillment for the requirement of 5th Semester", center),
      P("<b>DATABASE MANAGEMENT SYSTEMS (CD252IA)</b>", center), Spacer(1, 6),
      P("Under the Guidance of", big(14, False, lead=14)),
      P("Rahul Sajjan, Department of Computer Science and Engineering, RVCE", big(14, False, lead=14)), Spacer(1, 12),
      P("Academic Year 2025 – 2026", big(14)), NP()]

# Certificate
S += [P("RV COLLEGE OF ENGINEERING<super>®</super>, BENGALURU-560059", big(16)),
      P("(Autonomous Institution Affiliated to VTU, Belagavi)", center),
      P("<b>DEPARTMENT OF COMPUTER SCIENCE AND ENGINEERING</b>", center), Spacer(1, 6),
      img(logo, 3 * cm, 3 * cm), Spacer(1, 8), P("CERTIFICATE", h1),
      P("Certified that the project work titled ‘CustodyChain: Tamper-Evident Digital Evidence Chain-of-Custody System "
        "using MySQL and MongoDB’ is carried out by Nikitha Dayanand (1RV25CS415), Pavitra Vinodkumar Bhovi (1RV24CS187) "
        "and Bina C Krishna (1RV25CS331), who are bonafide students of R. V. College of Engineering, Bengaluru, in partial "
        "fulfillment of the curriculum requirement of 5th Semester Database Management Systems (CD252IA) Laboratory Mini "
        "Project during the academic year 2025–2026. It is certified that all corrections/suggestions indicated for the "
        "Internal Assessment have been incorporated in the report. The report has been approved as it satisfies the "
        "academic requirements in all respect of laboratory mini-project work prescribed by the institution."),
      Spacer(1, 40)]
S += [Table([[P("Signature of Faculty In-charge<br/>Dept. of CSE, RVCE", center), P("Head of the Department<br/>Dept. of CSE, RVCE", center)]],
            colWidths=[TW / 2, TW / 2]), Spacer(1, 30), P("<b>External Examination</b>", center),
      Table([[P("Name of Examiners<br/>1. ______________________<br/>2. ______________________", cell),
              P("Signature with Date<br/>1. ______________________<br/>2. ______________________", cell)]], colWidths=[TW / 2, TW / 2]),
      NP()]

# Acknowledgement
S += H1("ACKNOWLEDGEMENT", "ack")
S += [P("We thank the Principal, Dr. K. N. Subramanya, and the Head of the Department of Computer Science and "
        "Engineering, R. V. College of Engineering, Bengaluru, for providing the facilities needed for this mini-project."),
      P("We thank our guide, Rahul Sajjan, for his regular reviews and clear guidance on ER modelling, normalization, "
        "transactions, concurrency control and the use of SQL and NoSQL databases together."),
      P("We also thank the laboratory staff and our classmates for their feedback during testing and demonstration."),
      Spacer(1, 30), P("Nikitha Dayanand<br/>Pavitra Vinodkumar Bhovi<br/>Bina C Krishna",
                       ParagraphStyle("sig", parent=body, alignment=2)), NP()]

# Abstract
S += H1("ABSTRACT", "abs")
S += [P("When police seize a phone, a hard disk or a sealed weapon, they have to be able to prove later that nobody "
        "changed it between the seizure and the trial. Today that proof usually rests on a paper register, and a paper "
        "register, like an ordinary database, can be edited without leaving any trace. In this project we built "
        "<b>CustodyChain</b>, a <b>tamper-evident</b> chain-of-custody system for digital and physical evidence, using "
        "Flask, <b>MySQL 8</b> and a <b>three-server MongoDB replica set</b>."),
      P("MySQL holds the structured records, such as cases, officers, evidence, seals, witnesses, custody hand-overs, "
        "corrections and court submissions, in tables normalized to 3NF. Every change goes through a stored procedure "
        "inside a transaction. Triggers keep the history append-only, a UNIQUE constraint allows only one current holder "
        "per item, and a row lock keeps two simultaneous transfers from clashing. Each part of the system connects with a "
        "database role that has only the rights it needs."),
      P("MongoDB holds the data whose shape varies or that arrives in bulk: GPS points during transport, forensic "
        "reports, CCTV detections and a SHA-256 hash-chained ledger. Every MySQL change is copied into this ledger, so if "
        "anyone later changes the data outside the application, the system detects it and points to the exact table and "
        "row."),
      P("The prototype also includes a Role guide that lists one demonstration account for each role and shows what that "
        "role can see and do. All 126 automated tests pass, and our tamper, race and failover demonstrations behave as expected."),
      P("<b>Keywords:</b> chain of custody, tamper-evident, MySQL, MongoDB, transactions, triggers, normalization, "
        "hash chain."), NP()]

# Contents and figures
TOC = [("Acknowledgement", "ack"), ("Abstract", "abs"), ("Table of Contents", "toc"), ("List of Figures and Tables", "lof"),
       ("1. Introduction", "c1"), ("      1.1 Objective", "c11"), ("      1.2 Scope", "c12"),
       ("2. Software Requirement Specification", "c2"), ("      2.1 Software Requirements", "c21"),
       ("      2.2 Hardware Requirements", "c22"), ("      2.3 Functional Requirements", "c23"),
       ("      2.4 Non-Functional Requirements", "c24"), ("3. Entity Relationship Diagram", "c3"),
       ("4. Data Flow Diagram", "c4"), ("      4.1 DFD Level 0", "c41"), ("      4.2 DFD Level 1", "c42"), ("      4.3 DFD Level 2", "c43"),
       ("5. Relational Schema and Normalization", "c5"), ("      5.1 Relational Schema", "c51"), ("      5.2 Unnormalized Form and 1NF", "c52"), ("      5.3 Functional Dependencies", "c53"), ("      5.4 Second Normal Form", "c54"), ("      5.5 Third Normal Form", "c55"), ("      5.6 Final Tables and Constraints", "c56"), ("6. NoSQL", "c6"), ("      6.1 Why MongoDB", "c61"), ("      6.2 Replica Set", "c62"), ("      6.3 Data Description", "c63"), ("      6.4 Integration with MySQL", "c64"), ("7. Conclusion", "c7"),
       ("8. References", "c8"), ("9. Appendix: Snapshots", "c9")]
tcell = ParagraphStyle("tcell", parent=cell, leading=14.5)
def ctable(rows, widths):
    t = table(rows, widths)
    for r in t._cellvalues:
        for c in r:
            if isinstance(c, Paragraph): c.style = ParagraphStyle("x", parent=c.style, leading=14.5)
    t.setStyle(TableStyle([("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)])); return t
S += H1("TABLE OF CONTENTS", "toc")
S += [ctable([["Chapter", "Page No."]] + [[t.replace("      ", "&nbsp;" * 6), label(k)] for t, k in TOC], [TW - 3 * cm, 3 * cm]), NP()]

SNAPS = [("00_login.png", "Sign-in page"), ("io_dashboard.png", "Overview page of an investigating officer"),
         ("io_seizure-new.png", "Register Evidence wizard"),
         ("io_evidence-1.png", "Evidence page with custody timeline"), ("io_custody.png", "Chain of Custody network"),
         ("auditor_verify-evidence-id-8.png", "Integrity verification result"), ("io_corrections.png", "Approvals page for corrections"),
         ("auditor_audit.png", "Audit log of every action"), ("io_guide.png", "Role guide with the demo accounts")]
FIGS = [("Figure 3.1", "Entity Relationship diagram of CustodyChain", "f31"),
        ("Figure 4.1", "DFD Level 0 (context diagram)", "f41"), ("Figure 4.2", "DFD Level 1", "f42"),
        ("Figure 4.3", "DFD Level 2: Process 1.0 Login", "f43"), ("Figure 4.4", "DFD Level 2: Process 2.0 Register Evidence", "f44"),
        ("Figure 4.5", "DFD Level 2: Process 3.0 Transfer Custody", "f45"), ("Figure 4.6", "DFD Level 2: Process 4.0 Forensic Report", "f46"),
        ("Figure 4.7", "DFD Level 2: Process 5.0 Verify Integrity", "f47"), ("Figure 4.8", "DFD Level 2: Process 6.0 Audit and Reports", "f48"),
        ("Figure 5.1", "Relational schema", "f51"), ("Figure 5.2", "Unnormalized register to First Normal Form", "f52"),
        ("Figure 5.3", "Functional dependencies of the 1NF tables", "f53"), ("Figure 5.4", "Second Normal Form", "f54"),
        ("Figure 5.5", "Third Normal Form", "f55")] + \
       [(f"Figure 9.{i}", t, f"f9{i}") for i, (_, t) in enumerate(SNAPS, 1)]
TABS = [("Table 2.1", "Software requirements", "t21"), ("Table 2.2", "User roles", "t22"), ("Table 2.3", "Functional modules", "t23"),
        ("Table 3.1", "Entities and their key attributes", "t31"), ("Table 4.1", "Data stores used in the DFDs", "t41"),
        ("Table 5.1", "Functional dependencies of the register", "t51"), ("Table 5.2", "Final tables and constraints", "t52"),
        ("Table 5.3", "Database rules enforced by triggers and constraints", "t53"), ("Table 6.1", "MongoDB collections", "t61"),
        ("Table 6.2", "MySQL compared with MongoDB in this project", "t62")]
S += H1("LIST OF FIGURES AND TABLES", "lof")
S += [ctable([["No.", "Caption", "Page"]] + [[a, b, label(k)] for a, b, k in FIGS + TABS],
            [2.4 * cm, TW - 4.4 * cm, 2 * cm]), NP()]

def sub(t, key): return [Mark(key), H2(t)]


code = ParagraphStyle("code", fontName="Courier", fontSize=9.5, leading=12.5, alignment=TA_LEFT, leftIndent=10,
                      backColor=colors.HexColor("#F2F2F2"), borderPadding=6, spaceBefore=6, spaceAfter=12)
def CODE(t): return P(t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br/>").replace("  ", "&nbsp;&nbsp;"), code)

# ---------------- Chapter 1 ----------------
S += [Mark("_body")] + H1("CHAPTER 1<br/>INTRODUCTION", "c1")
S += [P("In this chapter we explain the problem that led us to this project, describe the system we built, point out "
        "the parts of it that we think are new, and set out our objectives and scope."),
      H2("Background"),
      P("Think of a mobile phone seized in a cyber-crime case. Before it is ever shown in court, it is handled by the "
        "officer who seized it, the custodian of the malkhana (the station's evidence room), the driver who takes it to "
        "the laboratory, the forensic analyst and finally the court staff. Each time it changes hands, someone has to "
        "note who took it, when, where, why and whether the seal was still intact. Put together, these notes are the "
        "<b>chain of custody</b>."),
      P("The chain of custody matters as much as the evidence itself. If there is a gap, or if an entry could have been "
        "changed later, the defence can argue that the phone might have been swapped or tampered with, and the court may "
        "refuse to rely on it. For electronic records, Section 63 of the Bharatiya Sakshya Adhiniyam, 2023 also asks for "
        "a certificate explaining how the record was produced and kept."),
      H2("The existing system"),
      P("Most stations still keep this record in a paper register, and sometimes copy it into a spreadsheet or a simple "
        "web form. While studying how this works, we noticed several problems. Pages get lost or rewritten, and "
        "handwriting is easy to misread. The same station, case and officer details are written out again for every item, "
        "so mistakes creep in. Nothing stops two people from recording the same item as being with them at the same "
        "time. Even when the data is in a normal database, anyone with enough privileges can run an UPDATE or a DELETE, "
        "and the old value simply disappears. Finally, there is no easy way to show a court that a digital file is "
        "exactly the same as on the day it was seized."),
      H2("Our proposed system"),
      P("We built <b>CustodyChain</b>, a web application backed by two databases, which records the whole life of an "
        "evidence item. We want to be honest about what it can and cannot do. No software can stop someone who has full "
        "control of the server from changing data, so we do not call it tamper-proof. What we do claim is that it is "
        "<b>tamper-evident</b>. Every approved change goes through a stored procedure and is copied to a hash-chained "
        "ledger, so if anyone changes data some other way, the system notices and tells you exactly which table and row "
        "were touched."),
      P("<b>MySQL 8</b> holds the structured records: jurisdictions, units, officers, cases, evidence, seals, witnesses, "
        "custody records, corrections and court submissions. The finished database has 21 tables, 35 views, 31 stored "
        "procedures and functions, 43 triggers and 5 database roles. <b>MongoDB</b>, running as a group of three servers "
        "(a replica set), holds the data that does not fit neatly into tables, such as GPS points from transport vehicles, "
        "forensic reports, CCTV detections and the audit ledger. The website itself is written in Python with Flask."),
      H2("What is new in our approach"),
      P("Five ideas make CustodyChain different from an ordinary record-keeping application. The first is the "
        "<b>hash-chained ledger</b>: every change in MySQL is copied to MongoDB as a block whose SHA-256 hash includes "
        "the previous block's hash, so altering any old record breaks the chain at that point. The latest hash is also "
        "saved in a file outside both databases. The second is the <b>transactional outbox</b>: a change and its ledger "
        "event are saved in the same MySQL transaction, so the ledger can never miss a change, even if MongoDB is down "
        "for a while."),
      P("The third is a guarantee of <b>one holder at a time</b>, enforced by a UNIQUE constraint and a row lock, so two "
        "officers can never both transfer the same item. The fourth is <b>3-of-5 key sharing</b>: digital files are "
        "encrypted with AES-256-GCM, and the key is split into five shares held by different officers, any three of whom "
        "can decrypt the file together. The fifth is a <b>Role guide</b>, a page that lists one demonstration account for each "
        "role together with what that role can see and do, so anyone can sign in as a custodian, an analyst or a judge "
        "and see for themselves how role-based access changes the system.")]
S += sub("1.1 Objective", "c11")
S += [P("We set ourselves the following objectives:")]
S += B(["Save every seizure, transfer, acknowledgement, correction and court submission as a single transaction, so a "
        "half-finished record can never be stored.",
        "Keep the custody history append-only. A mistake is fixed by an approved correction, never by editing or deleting "
        "an old row.",
        "Make sure each item has exactly one current holder, even if two transfers are attempted at the same moment.",
        "Keep structured records in a normalized MySQL schema and the semi-structured data in MongoDB, linked by "
        "evidence_id.",
        "Detect tampering by comparing MySQL rows, stored files and the ledger against the hash chain.",
        "Give each of the six roles only the data and actions it actually needs.",
        "Keep the interface simple, with one clear button for each action and messages in plain language."])
S += sub("1.2 Scope", "c12")
S += [P("CustodyChain follows an evidence item from seizure to court and is meant for police stations, cyber cells, "
        "malkhanas, forensic laboratories and courts. It supports six roles: Investigating Officer, Custodian, Forensic "
        "Analyst, Court, Auditor and Admin. Digital files of up to 2 GB are hashed in the browser, hashed again on the "
        "server and stored in encrypted form. Physical items are tracked by seal number, packaging and condition, and they "
        "do not get a file hash. Items in transit are tracked through GPS points sent by a registered vehicle. The project "
        "is a working prototype that runs on one laptop with demonstration data. Running it on a real police network, "
        "HTTPS certificates, hardware key storage and links to national systems such as eSakshya are outside the present "
        "scope, and we list them as future work."), NP()]

# ---------------- Chapter 2 ----------------
S += H1("CHAPTER 2<br/>SOFTWARE REQUIREMENT SPECIFICATION", "c2")
S += [P("A Software Requirement Specification describes what a system has to do and what it needs in order to run. In "
        "this chapter we list the software and hardware we used, the user roles, the functions of each module, and the "
        "quality requirements we aimed for.")]
S += sub("2.1 Software Requirements", "c21")
S += [P("Everything we used is free and open source and runs on the common operating systems. Table 2.1 groups the "
        "software by what it is used for.")]
S += tcap("Table 2.1: Software requirements", "t21")
S += [table([["Category", "Software used", "Purpose"],
             ["Operating system", "macOS, Windows or Linux", "Runs the databases and the web server"],
             ["Relational database", "MySQL 8.0 (InnoDB)", "Cases, evidence, custody and other structured records"],
             ["NoSQL database", "MongoDB 7, three-member replica set", "Ledger, GPS points, reports, CCTV detections"],
             ["Programming language", "Python 3.10", "Web application, ledger worker and scripts"],
             ["Web framework and libraries", "Flask, mysql-connector-python, pymongo, bcrypt, cryptography, ReportLab, APScheduler", "Pages, database access, password hashing, encryption, PDF certificates, scheduled jobs"],
             ["Frontend", "HTML, CSS, JavaScript, Jinja2, htmx, Alpine.js, Leaflet", "Pages, interactive forms and the transport map"],
             ["Tools", "Visual Studio Code, Google Chrome, pytest, Playwright", "Development, demonstration and automated testing"]],
            [3.6 * cm, 5.4 * cm, TW - 9 * cm])]
S += sub("2.2 Hardware Requirements", "c22")
S += [P("For the demonstration, MySQL, the three MongoDB servers, the web server and the ledger worker all run together "
        "on a single laptop. A processor of the Intel Core i5 (8th generation) or Apple M1 class is enough. The laptop "
        "needs at least 8 GB of RAM, although 16 GB makes everything run smoothly, and about 50 GB of free disk space for "
        "the databases, the encrypted evidence files and the backups. Users only need a browser, on a laptop screen of "
        "1366 pixels or wider or on a phone, and a local network if several people connect at once.")]
S += [P("The six user roles are listed in Table 2.2. In the database, the role is stored in officer.role, and it decides "
        "which pages and actions a person can use.")]
S += tcap("Table 2.2: User roles", "t22")
S += [table([["Role", "What the role can do"],
             ["Investigating Officer", "Open cases, register evidence, transfer custody, request corrections, submit to court"],
             ["Custodian", "Acknowledge receipt of items and their seal condition, store and hand over items"],
             ["Forensic Analyst", "Receive items, register derived items, upload forensic reports and CCTV detections"],
             ["Court", "View the chain of custody, run verification and download the certificate (read-only)"],
             ["Auditor", "View the access log and reports, run whole-system verification"],
             ["Admin", "Manage officers, units and vehicles, reset passwords, run backups"]],
            [4.2 * cm, TW - 4.2 * cm])]
S += sub("2.3 Functional Requirements", "c23")
S += [P("We grouped the functions into modules, shown in Table 2.3. Any action that changes data calls exactly one "
        "stored procedure, so the same rules apply whether a request comes from our website or from some other program.")]
S += [CondPageBreak(6 * cm)] + tcap("Table 2.3: Functional modules", "t23", split=True)
S += [table([["Module", "Functionality"],
             ["Login and users", "Sign in with badge number and password (checked against a bcrypt hash). Five wrong tries lock the account for 15 minutes (sp_record_login). Users can change their own password and the admin can reset it."],
             ["Overview", "A summary for the signed-in role: open cases, items currently held, pending acknowledgements, recent activity and alerts."],
             ["Investigations", "Open a case (the FIR number must be unique within a unit), assign officers to the team and change the case status (sp_create_case, sp_assign_officer, sp_set_case_status)."],
             ["Register evidence", "A five-step wizard: choose the case, enter details, add the file and its SHA-256 hash (or the seal for a physical item), add a witness, then review. Everything is saved in one transaction (sp_register_evidence)."],
             ["Evidence page", "The custody timeline, seal and witness, derived items, forensic reports, CCTV detections and transport map of one item."],
             ["Transfer and acknowledge", "Only the current holder can transfer an item (sp_transfer). The receiver then confirms receipt and the seal condition (sp_acknowledge_custody)."],
             ["Transport", "A registered vehicle sends GPS points using a secret key. The points are stored in MongoDB, and a broken seal raises an alert."],
             ["Forensics", "The analyst registers derived items such as a disk image (sp_register_derived) and uploads reports and CCTV detections."],
             ["Corrections", "A mistake is fixed by a correction request (sp_request_correction) that a different officer approves or rejects (sp_decide_correction)."],
             ["Court and verification", "Verify one item or the whole system, submit an item to court (sp_submit_to_court) and download the Section 63 certificate."],
             ["Search, reports and audit", "Search evidence with filters (sp_search_evidence), view ready-made reports and the access log, including refused attempts."],
             ["Role guide", "One demonstration account per role, showing its menu, what it can see and do, and a one-click sign-in."],
             ["Admin", "Create jurisdictions, units, officers and vehicles, and run or view encrypted backups and scheduled checks."]],
            [3.8 * cm, TW - 3.8 * cm])]
S += sub("2.4 Non-Functional Requirements", "c24")
S += [P("Apart from what the system does, we also cared about how well it does it. For <b>security</b>, the website's "
        "own MySQL account may only run stored procedures and read views, passwords are stored as bcrypt hashes, forms "
        "are protected against CSRF, evidence files are encrypted with AES-256-GCM and idle sessions end after 15 minutes. "
        "For <b>integrity</b>, we rely on normalized tables, primary and foreign keys, CHECK and UNIQUE constraints, "
        "append-only triggers and the hash-chained ledger."),
      P("For <b>availability</b>, the MongoDB replica set elects a new primary server on its own if one stops, and the "
        "outbox lets the ledger catch up after any delay. For <b>usability</b>, every action is a single clear button, "
        "transfers, decryption and court submissions ask for confirmation, and error messages say what to do next. For "
        "<b>performance</b>, every foreign key and search column is indexed, and pages open in about a second on a "
        "laptop. Finally, for <b>auditability</b>, every page view, download and refused attempt is written to an "
        "append-only access log."), NP()]

# ---------------- Chapter 3 ----------------
S += H1("CHAPTER 3<br/>ENTITY RELATIONSHIP DIAGRAM", "c3")
S += [P("An Entity Relationship (ER) diagram is a picture of the data a system keeps. It shows the <b>entities</b> we "
        "store information about, their <b>attributes</b>, and the <b>relationships</b> between them, along with how "
        "many of each can be linked (cardinality) and whether taking part is compulsory (participation). We drew the ER "
        "diagram before creating any tables, so that the database would follow the real custody process. Figure 3.1 "
        "shows the ER diagram of CustodyChain in Chen notation.")]
S += fig(os.path.join(HERE, "img/03.png"), "Figure 3.1: Entity Relationship diagram of CustodyChain", "f31", maxh=10.6 * cm)
S += [H2("Entities"),
      P("Table 3.1 lists the main entities in Figure 3.1 with their key attributes. In the diagram, rectangles are strong "
        "entities, the double rectangle is the weak entity KEY_SHARE, ovals are attributes, and key attributes are "
        "underlined.")]
S += [CondPageBreak(2.6 * cm)] + tcap("Table 3.1: Entities and their key attributes", "t31", split=True)
S += [table([["Entity", "Key attribute(s)", "Description"],
             ["JURISDICTION", "jurisdiction_id", "A district of a state"],
             ["UNIT", "unit_id", "A police station, cyber cell, malkhana, laboratory or court"],
             ["OFFICER", "officer_id (badge_no unique)", "A user of the system with one role and one unit"],
             ["CASE_FILE", "case_id (unit + FIR no. unique)", "One investigation, led by one officer"],
             ["EVIDENCE", "evidence_id (case + item no. unique)", "A digital file or physical item; may come from a parent item"],
             ["CUSTODY_RECORD", "custody_id", "One period during which one officer held an item"],
             ["KEY_SHARE (weak)", "evidence_id + share_index", "One of five shares of the item's encryption key"],
             ["CORRECTION", "correction_id", "A requested change, approved by a second officer"],
             ["COURT_SUBMISSION", "submission_id", "Filing of an item in court with its certificate"]],
            [4.4 * cm, 4.6 * cm, TW - 9.0 * cm])]
S += [H2("Relationships"),
      P("Every unit belongs to exactly one jurisdiction, and every officer is posted to one unit. A case is registered at "
        "one unit and led by one officer, while an officer may lead many cases. A case can have many evidence items, but "
        "an item cannot exist without its case, so EVIDENCE takes part totally in this relationship. EVIDENCE is also "
        "related to itself, because a forensic image or extraction points back to the item it was made from."),
      P("Each custody record is one holding period of one item by one officer, and each record points to the record "
        "before it, which is how the chain is formed. The relationship between EVIDENCE and KEY_SHARE is an identifying "
        "relationship, since a key share means nothing without its item. Officers and evidence are also linked "
        "many-to-many, as witnesses and through the access log."),
      P("In the tables, each strong entity has its own primary key, each one-to-many relationship is a foreign key on "
        "the 'many' side (for example evidence.case_id), KEY_SHARE is keyed by item and share number, and each "
        "many-to-many relationship is its own table; Chapter 5 normalizes them."), NP()]

# ---------------- Chapter 4 ----------------
S += H1("CHAPTER 4<br/>DATA FLOW DIAGRAM", "c4")
S += [P("A Data Flow Diagram (DFD) shows how data moves through a system. It uses four symbols: <b>external entities</b> "
        "(the people or systems outside the application), <b>processes</b> (which use or change data), <b>data "
        "stores</b> (where data is kept) and <b>data flows</b> (the arrows between them). We drew three levels. Level 0 "
        "shows the whole system as one process, Level 1 splits it into six main processes, and Level 2 opens up each of "
        "those six processes into its individual steps. Table 4.1 lists the data stores that appear in our DFDs.")]
S += sub("4.1 DFD Level 0", "c41")
S += fig(os.path.join(HERE, "img/04.png"), "Figure 4.1: DFD Level 0 (context diagram)", "f41", maxh=11 * cm)
S += [P("Figure 4.1 shows CustodyChain as a single process surrounded by five external entities. The Investigating "
        "Officer sends in case details, evidence details and transfer requests, and gets back the custody status and any "
        "alerts. The Custodian receives transfer notices and replies with acknowledgements and the seal condition. The "
        "Forensic Analyst receives the items assigned to them and sends back reports and derived items. The Court asks for "
        "verification and receives the result along with the Section 63 certificate. The Admin supplies officer, unit "
        "and vehicle data and receives audit and backup reports. The diagram makes the boundary of the system clear: "
        "nothing outside it can change the stored data directly.")]
S += sub("4.2 DFD Level 1", "c42")
S += fig(os.path.join(HERE, "img/05.png"), "Figure 4.2: DFD Level 1", "f42", maxh=14 * cm)
S += [P("Figure 4.2 splits the system into six processes. Each one matches a page of the prototype and one or more "
        "stored procedures. Process 1.0, Login, checks the badge number and password against D1 and records every "
        "attempt in D7. Process 2.0, Register Evidence, checks the case in D2, hashes and encrypts the file, and saves "
        "the item and its first custody record in D3 and D4 in one transaction. Process 3.0, Transfer Custody, locks the "
        "item, checks that the sender really holds it, closes the current record in D4 and opens a new one for the "
        "receiver."),
      P("Process 4.0, Forensic Report, stores the analyst's report and its hash in D5. Process 5.0, Verify Integrity, "
        "recomputes the ledger hashes in D6 and compares them with the rows in D3 and D4 and with the stored files. "
        "Process 6.0, Audit and Reports, reads D7 and the other stores to produce reports for the auditor and the "
        "admin.")]
S += tcap("Table 4.1: Data stores used in the DFDs", "t41")
S += [table([["Store", "Name", "Kept in", "Contents"],
             ["D1", "Officer", "MySQL", "Officers, roles, units, password hashes"],
             ["D2", "Case", "MySQL", "Cases, legal sections, case team"],
             ["D3", "Evidence", "MySQL", "Items, seals, witnesses, key shares"],
             ["D4", "Custody Record", "MySQL", "Custody chain and acknowledgements"],
             ["D5", "Forensic Report", "MongoDB", "Reports and CCTV detections"],
             ["D6", "Ledger", "MongoDB", "Hash-chained copy of every change"],
             ["D7", "Access Log", "MySQL", "Every action and refused attempt"]],
            [1.6 * cm, 3.4 * cm, 2.6 * cm, TW - 7.6 * cm])]
S += sub("4.3 DFD Level 2", "c43")
S += [P("At Level 2 we break each Level 1 process into its sub-processes. Figures 4.3 to 4.8 show one diagram for each "
        "process, numbered 1.1, 1.2 and so on, so that every step can be traced back to its parent process.")]
L2 = [("1.0 Login", "The admin first adds an officer's details to D1 (1.1). When the officer signs in, the badge number and password are checked against the stored hash (1.2), and the result of every attempt is written to D7 (1.3)."),
      ("2.0 Register Evidence", "The officer enters the case and seizure details (2.1). The system generates the SHA-256 hash and shows it to the officer (2.2), encrypts the file with AES-256 (2.3), and finally saves the evidence record, the first custody record and the ledger entry together (2.4)."),
      ("3.0 Transfer Custody", "The system first checks that the requester is the current holder (3.1). It then closes the old custody record (3.2) and creates the new one (3.3), and these two steps run as one database transaction. Last, it updates the ledger and notifies the receiving custodian (3.4)."),
      ("4.0 Forensic Report", "The analyst's report is received (4.1), its SHA-256 hash is generated (4.2), and the report and hash are saved in D5 (4.3) with a receipt sent back to the analyst."),
      ("5.0 Verify Integrity", "A verification request comes in from the court (5.1). The stored hashes in the ledger are compared with the current data (5.2), and the result is issued along with the certificate (5.3)."),
      ("6.0 Audit and Reports", "The report request is read (6.1), the matching entries are read from the access log in D7 (6.2), and the audit report is prepared for the admin (6.3).")]
capl = ParagraphStyle("capl", parent=cap, alignment=TA_LEFT, spaceBefore=0)
descl = ParagraphStyle("descl", parent=body, alignment=TA_LEFT)
IW = 10.2 * cm   # diagram column; caption and description sit beside it
for k, (name, desc) in enumerate(L2):
    row = Table([[img(os.path.join(HERE, f"dfd2_{k + 6}.png"), IW - 0.3 * cm, 9.4 * cm),
                  [Mark(f"f4{k + 3}"), P(f"Figure 4.{k + 3}: DFD Level 2 for Process {name}", capl), P(desc, descl)]]],
                colWidths=[IW, TW - IW])
    row.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                             ("RIGHTPADDING", (0, 0), (0, 0), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
                             ("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.HexColor("#BBBBBB"))]))
    S += [row]
S += [NP()]

# ---------------- Chapter 5 ----------------
S += H1("CHAPTER 5<br/>RELATIONAL SCHEMA AND NORMALIZATION", "c5")
S += [P("A relational schema lists the tables of a database with their columns, primary keys and foreign keys. "
        "Normalization is the process of splitting a large table into smaller ones, step by step, so that each fact is "
        "stored only once. It removes three kinds of problems, called anomalies. An <b>update anomaly</b> means the same "
        "fact has to be changed in many rows. An <b>insert anomaly</b> means one fact cannot be stored until some other "
        "fact exists. A <b>delete anomaly</b> means that deleting one fact accidentally removes another. We arrived at our "
        "schema by normalizing the old paper seizure register through 1NF, 2NF and 3NF.")]
S += sub("5.1 Relational Schema", "c51")
S += [P("Figure 5.1 shows the final schema. Each box is a table, and each arrow runs from a foreign key to the primary "
        "key it refers to. The schema follows from the ER diagram in Chapter 3 and the normalization steps below.")]
S += fig(os.path.join(HERE, "img/12.png"), "Figure 5.1: Relational schema", "f51", maxh=13 * cm)
S += sub("5.2 Unnormalized Form and First Normal Form", "c52")
S += [P("The paper register puts the station, district, state, case, officer, legal sections, witnesses and custody "
        "history of an item all in one row. It suffers from all three anomalies. An officer's name is repeated on every "
        "row (update anomaly), a case cannot be written down until something is seized (insert anomaly), and removing a "
        "case's last item removes the case too (delete anomaly). Legal sections, witnesses and custody history are also "
        "<b>repeating groups</b>, because one item can have several of each."),
      P("A table is in <b>First Normal Form (1NF)</b> when every column holds a single value and there are no repeating "
        "groups. We moved each repeating group into its own table, carrying the register's key with it, which gave us "
        "REGISTER, CASE_SECTION, WITNESS and CUSTODY (Figure 5.2).")]
S += fig(os.path.join(HERE, "normc_1.png"), "Figure 5.2: Unnormalized register to First Normal Form", "f52", maxh=11 * cm)
S += sub("5.3 Functional Dependencies", "c53")
S += [P("A functional dependency (FD) A → B means that whenever two rows agree on A, they must also agree on B. We found "
        "the FDs in Table 5.1 from the rules of the real process; for example, a badge number always belongs to the same "
        "officer. The key of REGISTER is (station, fir_no, item_no). Figure 5.3 shows the same dependencies as a diagram.")]
S += tcap("Table 5.1: Functional dependencies of the register", "t51")
S += [table([["FD", "Dependency", "Meaning"],
             ["FD1", "station → district", "a station is in one district"],
             ["FD2", "district → state", "a district is in one state"],
             ["FD3", "station, fir_no → case_title, lead_badge", "an FIR number is unique within a station"],
             ["FD4", "station, fir_no, item_no → item_desc, evidence_type, seized_by_badge, seized_at, sha256", "details of one item"],
             ["FD5", "badge → officer_name", "a badge belongs to one officer"],
             ["FD6", "section_code → act, section_title", "a legal section has one title"],
             ["FD7", "station, fir_no, item_no, witness_badge → signed_at", "when a witness signed"],
             ["FD8", "station, fir_no, item_no, received_at → holder_badge, unit, purpose, released_at", "one custody period"]],
            [1.4 * cm, 8 * cm, TW - 9.4 * cm])]
S += fig(os.path.join(HERE, "normc_2.png"), "Figure 5.3: Functional dependencies of the 1NF tables", "f53", maxh=11 * cm)
S += sub("5.4 Second Normal Form", "c54")
S += [P("A table is in <b>Second Normal Form (2NF)</b> when it is already in 1NF and no non-key column depends on just "
        "part of the key, that is, there is no <b>partial dependency</b>. In REGISTER, the district depends only on the "
        "station (FD1), and the case title depends only on (station, fir_no) (FD3). Both of these are only parts of the "
        "full key, so we moved those columns into new UNIT and CASE tables. In the same way, FD6 gave us LEGAL_SECTION, "
        "and witness names moved to OFFICER. CUSTODY was already in 2NF, because all of its columns depend on its whole "
        "key. Figure 5.4 shows the result.")]
S += fig(os.path.join(HERE, "normc_3.png"), "Figure 5.4: Second Normal Form", "f54", maxh=11 * cm)
S += sub("5.5 Third Normal Form", "c55")
S += [P("A table is in <b>Third Normal Form (3NF)</b> when it is in 2NF and no non-key column depends on another non-key "
        "column, so there is no <b>transitive dependency</b>. In UNIT, the state depends on the district, which in turn "
        "depends on the station, so we created a separate JURISDICTION table. We also removed the officer names from CASE, "
        "REGISTER and CUSTODY, because they can always be looked up from the badge number in OFFICER (FD5)."),
      P("Each split keeps the shared column as a key on one side, so joining the tables back gives exactly the original "
        "data. In other words, the decomposition is <b>lossless</b>. Every FD can still be checked within a single table, "
        "so it is also <b>dependency preserving</b>. In each final table every determinant is a candidate key, which means "
        "the tables also meet BCNF. Figure 5.5 shows the 3NF tables.")]
S += fig(os.path.join(HERE, "normc_4.png"), "Figure 5.5: Third Normal Form", "f55", maxh=11 * cm)
S += sub("5.6 Final Tables and Constraints", "c56")
S += [P("In MySQL we replaced the long natural keys with short numeric surrogate keys and kept the natural keys as UNIQUE "
        "constraints, for example UNIQUE(unit_id, fir_no) on case_file and UNIQUE(case_id, item_no) on evidence. Table 5.2 "
        "lists the final tables and their main constraints.")]
S += [CondPageBreak(6 * cm)] + tcap("Table 5.2: Final tables and constraints", "t52", split=True)
S += [table([["Table", "Main columns", "Constraints"],
             ["jurisdiction", "jurisdiction_id, state, district", "PK; UNIQUE(state, district)"],
             ["unit", "unit_id, jurisdiction_id, name, type", "PK; FK → jurisdiction"],
             ["officer", "officer_id, badge_no, name, role, unit_id, password_hash", "PK; UNIQUE(badge_no); FK → unit"],
             ["case_file", "case_id, unit_id, fir_no, title, status, lead_officer_id", "PK; UNIQUE(unit_id, fir_no)"],
             ["legal_section, case_section", "section code, act, title; case and section", "PK; FKs"],
             ["case_assignment", "case_id, officer_id", "PK(case_id, officer_id)"],
             ["evidence", "evidence_id, case_id, item_no, parent_evidence_id, kind, sha256, status", "PK; UNIQUE(case_id, item_no); sha256 only for digital items"],
             ["custody_record", "custody_id, evidence_id, holder, unit, received_at, released_at, prev_custody_id", "Only one open record per item; append-only"],
             ["physical_seal, seizure_witness", "seal number, condition; witness officer", "UNIQUE seal; witness ≠ seizing officer"],
             ["key_share", "evidence_id, share_index, holder_officer_id", "Weak entity; PK(evidence_id, share_index)"],
             ["correction", "field, old and new value, requested_by, approved_by", "CHECK(requested_by ≠ approved_by)"],
             ["court_submission", "evidence_id, certificate hash, ledger position", "FKs"],
             ["access_log, ledger_outbox, transport_vehicle", "audit trail, ledger events, vehicle key hashes", "Append-only"]],
            [3.6 * cm, 6.2 * cm, TW - 9.8 * cm])]
S += [P("As an example, this is a shortened version of how we create the custody_record table. The generated column "
        "open_evidence_id holds the evidence_id only while a record is still open. Because there is a UNIQUE key on it, an "
        "item can have only one open record, and therefore only one current holder.")]
S += [CODE("""CREATE TABLE custody_record (
  custody_id        BIGINT AUTO_INCREMENT PRIMARY KEY,
  evidence_id       BIGINT NOT NULL,
  holder_officer_id INT NOT NULL,
  unit_id           INT NOT NULL,
  purpose           ENUM('SEIZURE','STORAGE','TRANSPORT','ANALYSIS','COURT') NOT NULL,
  received_at       DATETIME(3) NOT NULL,
  released_at       DATETIME(3) NULL,
  prev_custody_id   BIGINT NULL,
  open_evidence_id  BIGINT AS (IF(released_at IS NULL, evidence_id, NULL)) STORED,
  UNIQUE KEY uq_one_open (open_evidence_id),
  CONSTRAINT fk_cr_ev FOREIGN KEY (evidence_id) REFERENCES evidence(evidence_id),
  CONSTRAINT ck_times CHECK (released_at IS NULL OR released_at >= received_at)
) ENGINE=InnoDB;""")]
S += [P("Besides the keys, the database itself enforces the rules in Table 5.3. We did this on purpose, so that the "
        "rules still hold even if the website has a bug.")]
S += tcap("Table 5.3: Database rules enforced by triggers and constraints", "t53")
S += [table([["Rule", "How it is enforced"],
             ["History cannot be edited or deleted", "BEFORE UPDATE and BEFORE DELETE triggers on the custody, seal, witness, key share, access log and other history tables raise an error"],
             ["Only one current holder", "UNIQUE key on the generated column open_evidence_id"],
             ["Item numbers are automatic and fixed", "Trigger trg_ev_item_no sets item_no; trg_ev_before_update refuses changes to identity and hash columns"],
             ["A correction needs a second officer", "CHECK constraint: requested_by must differ from approved_by"],
             ["Every change reaches the ledger", "AFTER INSERT and AFTER UPDATE triggers write an event to ledger_outbox in the same transaction"],
             ["Safe transfers", "sp_transfer locks the item row with SELECT … FOR UPDATE and checks the holder before changing it"]],
            [4.8 * cm, TW - 4.8 * cm]), NP()]

# ---------------- Chapter 6 ----------------
S += H1("CHAPTER 6<br/>NOSQL", "c6")
S += [P("NoSQL databases store data in forms other than fixed tables. MongoDB, which we use, stores <b>documents</b>: "
        "records written in a JSON-like format, where each record can have its own set of fields and can contain lists "
        "and nested objects. Documents are grouped into <b>collections</b>. In this chapter we explain why we chose MongoDB, "
        "how we set it up, what data it holds and how it works together with MySQL.")]
S += sub("6.1 Why MongoDB", "c61")
S += [P("MySQL is clearly the right place for cases, evidence and custody, because that data is structured, closely "
        "related and needs strict rules. Some of our data, however, does not fit well into fixed tables. GPS points arrive "
        "every few seconds while an item is on the move, and storing each one as a row would quickly create a huge table. "
        "Forensic reports have different fields depending on which tool produced them. CCTV output is a long list of "
        "detected objects with times and confidence values. Most importantly, the audit ledger has to live apart from "
        "MySQL, so that a person who changes MySQL cannot also quietly change the record of what happened. Table 6.2 "
        "compares how we use the two databases.")]
S += tcap("Table 6.2: MySQL compared with MongoDB in this project", "t62")
S += [table([["Feature", "MySQL", "MongoDB"],
             ["Data model", "Tables with fixed columns", "Collections of flexible documents"],
             ["Used for", "Cases, officers, evidence, custody, corrections", "Ledger, GPS points, reports, CCTV, sessions"],
             ["Rules", "Keys, CHECK, triggers, stored procedures", "JSON-schema validators, unique indexes"],
             ["Transactions", "Full ACID transactions", "Majority writes on a replica set"],
             ["Query language", "SQL (joins, GROUP BY, views)", "Find and aggregation pipelines ($match, $group)"]],
            [3.2 * cm, 5.8 * cm, TW - 9 * cm])]
S += sub("6.2 Replica Set", "c62")
S += [P("We run MongoDB as a <b>replica set</b> of three servers. One of them, the <b>primary</b>, accepts all writes, "
        "and the other two, the <b>secondaries</b>, keep copying every change from the primary's operation log. Ledger "
        "writes use the “majority” write concern, which means a write is only confirmed once at least two of the three "
        "servers have it, so a ledger block is not lost if one server fails. If the primary stops, the two secondaries "
        "hold an election and one of them takes over. When we tried this, a new primary was elected in 16.4 seconds and "
        "new GPS and ledger writes went through. When the old primary came back, it rejoined as a secondary and caught "
        "up on its own.")]
S += sub("6.3 Data Description", "c63")
S += [P("Table 6.1 lists our collections, what each one stores and its main fields. Every collection has a JSON-schema "
        "validator, so MongoDB rejects any document with a missing or wrongly typed field.")]
S += [CondPageBreak(6 * cm)] + tcap("Table 6.1: MongoDB collections", "t61", split=True)
S += [table([["Collection", "What it stores", "Main fields"],
             ["ledger", "One block for every MySQL change, linked by hashes", "seq, ts, table, op, pk, row, prev_hash, hash"],
             ["transport_buckets", "GPS points of an item in transit; one document per custody period per hour (at most 60 points)", "evidence_id, custody_id, hour, count, points"],
             ["forensic_reports", "Findings of a forensic tool and the report's SHA-256", "evidence_id, tool, tool_version, analyst_id, report_sha256, findings"],
             ["cctv_metadata", "Objects detected in CCTV footage", "evidence_id, camera_id, source, uploaded_by, detections"],
             ["sessions", "Signed-in users; removed automatically after 15 idle minutes", "session id, officer, expires_at (TTL index)"]],
            [3.4 * cm, 6 * cm, TW - 9.4 * cm])]
S += [P("Each ledger block records a sequence number (with a unique index), the MySQL table and primary key it describes, "
        "the operation, a copy of the row, the previous block's hash and its own hash, where "
        "hash = SHA-256(prev_hash + block data). A ledger document is shaped like this:"),
      CODE("""{ "seq": <number>, "ts": <time>, "table": "custody_record", "op": "INSERT",
  "pk": "<primary key>", "row": { ...copy of the MySQL row... },
  "prev_hash": "<64 hex characters>", "hash": "<64 hex characters>" }"""),
      P("For transport, we do not store one document per GPS point. Instead we follow the <i>bucket pattern</i> and group "
        "up to 60 points from the same custody period and hour into a single document. This keeps the number of documents "
        "small and makes it quick to read back the route of one trip, and a 2dsphere index supports the map. In forensic "
        "reports the findings field is left free-form, because every tool reports different values, while in CCTV "
        "metadata the detections field is a list of objects, each with a time, a label and a confidence value. Both keep "
        "the evidence_id so that they can be shown on the item's page."),
      P("As a simple query example, the aggregation below counts the ledger entries for each MySQL table. This is "
        "MongoDB's equivalent of GROUP BY in SQL:"),
      CODE("""db.ledger.aggregate([
  { $group: { _id: "$table", n: { $sum: 1 } } },
  { $sort:  { n: -1 } }
])""")]
S += sub("6.4 Integration with MySQL", "c64")
S += [P("The two databases are tied together in three ways. The first is the <b>transactional outbox</b>. When a stored "
        "procedure changes a MySQL table, a trigger writes an event into the ledger_outbox table within the same "
        "transaction. The ledger worker then reads the unshipped events in order, appends each one to the MongoDB ledger "
        "with the next sequence number and hash, and marks it as shipped. If the worker stops, it simply carries on from "
        "the last shipped event, so nothing is lost and nothing is written twice. This also saves us from needing a "
        "fragile two-phase commit across two different databases."),
      P("The second is a <b>join by evidence_id</b>. The evidence page reads the case, seal and custody chain from MySQL "
        "and the route, reports, CCTV detections and ledger blocks from MongoDB, matching them on evidence_id and "
        "custody_id. The third is <b>verification</b>. To check integrity, the system recomputes every ledger hash, "
        "compares the latest ledger copy of each row with the current MySQL row, and compares the newest hash with the "
        "external anchor. Any difference is reported with its table and row. We tested this by editing a custody record "
        "directly as the MySQL root user. Verification immediately reported that custody_record 5 had been changed, "
        "and named the ledger block that still held the original value."), NP()]

# ---------------- Chapter 7 ----------------
S += H1("CHAPTER 7<br/>CONCLUSION", "c7")
S += [P("With CustodyChain we set out to show that a chain of custody can be made trustworthy by building its rules into "
        "the database itself, instead of relying only on the application. MySQL keeps normalized, append-only records in "
        "which every item has exactly one holder at a time and every change is a complete transaction. MongoDB keeps the "
        "GPS data, forensic reports, CCTV detections and a hash-chained ledger that is filled from MySQL through the "
        "transactional outbox. Working together, they make any unauthorised change visible and traceable to the exact "
        "row, which is what a court needs before it can trust a Section 63 certificate."),
      P("The project gave us a chance to apply almost every topic of the course to a real problem: ER modelling, the "
        "relational model and SQL, normalization up to 3NF, transactions and concurrency control, NoSQL databases and "
        "database security. The prototype works for all six roles, the Role guide shows what each of them can see, "
        "and all 126 automated tests pass. In the future, the ledger hashes could be published to a public timestamping service, "
        "the key shares could be kept in hardware security modules, and the system could run over HTTPS on a real police "
        "network and connect to national systems such as eSakshya."), NP()]
# ---------------- Chapter 8 ----------------
S += H1("CHAPTER 8<br/>REFERENCES", "c8")
refs = ["R. Elmasri and S. B. Navathe, <i>Fundamentals of Database Systems</i>, 7th ed. Boston, MA, USA: Pearson, 2016.",
        "A. Silberschatz, H. F. Korth and S. Sudarshan, <i>Database System Concepts</i>, 7th ed. New York, NY, USA: McGraw-Hill, 2019.",
        "Government of India, <i>The Bharatiya Sakshya Adhiniyam, 2023</i>, Section 63, “Admissibility of electronic records.”",
        "Government of India, <i>The Digital Personal Data Protection Act, 2023</i>.",
        "A. Shamir, “How to share a secret,” <i>Communications of the ACM</i>, vol. 22, no. 11, pp. 612–613, 1979.",
        "Oracle, “MySQL 8.0 Reference Manual.” [Online]. Available: https://dev.mysql.com/doc/refman/8.0/en/",
        "MongoDB Inc., “MongoDB Manual.” [Online]. Available: https://www.mongodb.com/docs/manual/",
        "C. Richardson, <i>Microservices Patterns</i>. Shelter Island, NY, USA: Manning, 2018 (transactional outbox pattern).",
        "OWASP Foundation, “Application Security Verification Standard 4.0.3.” [Online]. Available: https://owasp.org/"]
import re as _re
refs = [r.replace(" Available: http", "<br/>Available: http") for r in refs]
S += [P(f"[{i}] {r}", ParagraphStyle("ref", parent=body, leftIndent=24, firstLineIndent=-24, alignment=TA_JUSTIFY)) for i, r in enumerate(refs, 1)]
S.append(NP())

# ---------------- Chapter 9 ----------------
S += H1("CHAPTER 9<br/>APPENDIX: SNAPSHOTS", "c9")
S += [P("This appendix shows the main screens of the working prototype. Figures 9.1 to 9.6 follow an evidence item from "
        "sign-in to verification, and Figures 9.7 to 9.9 show the approvals, audit and role guide pages.")]
DESC = ["The sign-in page. The officer enters a badge number and password; five wrong tries lock the account for 15 minutes.",
        "The overview page shows the officer's open cases, items held, pending work and recent activity.",
        "The Register Evidence wizard; the item, seal, witness and first custody record are saved in one transaction.",
        "The evidence page shows the custody timeline, seal, witness and ledger status of one item.",
        "The Chain of Custody page draws every hand-over between officers as a network.",
        "The verification page checks the rows, files and ledger and shows the result of each check.",
        "The approvals page lists correction requests; a different officer must approve each one before it takes effect.",
        "The audit log shows every action, including refused attempts, and can be exported for review.",
        "The role guide lists one demonstration account per role, with what it can see and do and a one-click sign-in."]
for i, ((f, t), d) in enumerate(zip(SNAPS, DESC), 1):
    S += [KeepTogether([img(SHOTS + f, TW, 9.2 * cm, 855), Mark(f"f9{i}"), P(f"Figure 9.{i}: {t}", cap)]), P(d)]
# ---------------- page decoration & build ----------------
LM, RM, BI = 3.0 * cm, 2.5 * cm, 1.2 * cm   # left/right margins, border inset from page edge
def deco(canv, doc):
    n = canv.getPageNumber()
    canv.setLineWidth(1.5); canv.rect(BI, BI, A4[0] - 2 * BI, A4[1] - 2 * BI)          # page border
    if n <= 2: return
    start = PREV.get("_body", 10 ** 6)
    lab = str(n - start + 1) if n >= start else roman(n - 2)
    canv.setFont("TNR", 11); canv.drawCentredString(LM + TW / 2, 1.75 * cm, lab)
    if n >= start:
        canv.setFont("TNR-I", 9.5)
        canv.drawString(LM, A4[1] - 2.0 * cm, "CustodyChain: Tamper-Evident Chain-of-Custody System")
        canv.drawRightString(A4[0] - RM, A4[1] - 2.0 * cm, "Dept. of CSE, RVCE, 2025–26")
        canv.setLineWidth(0.4); canv.line(LM, A4[1] - 2.15 * cm, A4[0] - RM, A4[1] - 2.15 * cm)

doc = BaseDocTemplate(OUT, pagesize=A4, leftMargin=LM, rightMargin=RM, topMargin=2.6 * cm, bottomMargin=2.5 * cm,
                      title="CustodyChain Final DBMS Report 2025-26", author="Nikitha Dayanand, Pavitra Vinodkumar Bhovi, Bina C Krishna")
doc.addPageTemplates([PageTemplate(id="p", frames=[Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="f")], onPage=deco)])
doc.build(S)
json.dump(PAGES, open(STATE, "w"))
print("pages:", PAGES.get("_body"), max(PAGES.values()), "changed" if PAGES != PREV else "stable")
