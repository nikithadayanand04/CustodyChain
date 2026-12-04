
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

