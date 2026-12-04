"""Seed realistic — but entirely fictional — Bengaluru cybercrime data.

Everything after the very first ADMIN goes through the stored procedures (as the
least-privilege app user), so the outbox, the hash-chained ledger and the anchors
file are populated exactly as in real use. Historical times are produced with
MySQL's session variable `SET timestamp = …`, which makes NOW(3) inside the
procedures return that moment.

    python scripts/setup.py && python scripts/seed.py

Writes seed_output/demo_shares.json (key shares for the demo decryption — demo
data only; in real use shares are never stored) and seed_output/vehicles.json.
"""
import datetime as dt
import hashlib
import io
import json
import os
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("LEDGER_GAP_GRACE", "0.5")

from app import config, crypto, db  # noqa: E402
from app.bootstrap import bootstrap_admin, hash_password  # noqa: E402
from app.pdfs import section63_certificate  # noqa: E402
from app.transport import record_ping  # noqa: E402
from worker import ledger_worker  # noqa: E402

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
NOW = dt.datetime.now(IST).replace(second=0, microsecond=0)
PASSWORD = "Demo@123"
OUT = ROOT / "seed_output" if not config.USER_SUFFIX else config.ANCHORS_PATH.parent / "seed_output"
rnd = random.Random(2026)

# Approximate road waypoints (lat, lng) between the fictional units' locations.
PLACES = {
    "cen": (12.9784, 77.6010),        # Infantry Road area
    "malkhana": (12.9594, 77.5737),   # Mysore Road area
    "fsl": (12.9217, 77.6181),        # Madiwala
    "court": (12.9766, 77.5770),      # City Civil Court area
    "koramangala": (12.9352, 77.6245),
    "hsr": (12.9116, 77.6474),
}
ROUTES = {
    ("cen", "malkhana"): [(12.9784, 77.6010), (12.9752, 77.5978), (12.9718, 77.5949), (12.9690, 77.5880),
                          (12.9658, 77.5823), (12.9622, 77.5781), (12.9594, 77.5737)],
    ("malkhana", "fsl"): [(12.9594, 77.5737), (12.9555, 77.5800), (12.9490, 77.5870), (12.9420, 77.5960),
                          (12.9365, 77.6040), (12.9300, 77.6110), (12.9217, 77.6181)],
    ("fsl", "malkhana"): None, ("malkhana", "court"): [(12.9594, 77.5737), (12.9650, 77.5745), (12.9705, 77.5752),
                                                      (12.9766, 77.5770)],
    ("koramangala", "malkhana"): [(12.9352, 77.6245), (12.9405, 77.6150), (12.9460, 77.6020), (12.9510, 77.5900),
                                  (12.9560, 77.5800), (12.9594, 77.5737)],
    ("hsr", "malkhana"): [(12.9116, 77.6474), (12.9200, 77.6350), (12.9300, 77.6200), (12.9420, 77.6000),
                          (12.9520, 77.5850), (12.9594, 77.5737)],
}
ROUTES[("fsl", "malkhana")] = list(reversed(ROUTES[("malkhana", "fsl")]))


class Seeder:
    def __init__(self):
        self.cn = db.connect("app")
        self.shares = {}
        self.o = {}
        self.u = {}

    # ---------- plumbing ----------
    def at(self, when):
        self.cn.cursor().execute("SET timestamp = %s", (when.timestamp(),))

    def call(self, proc, args, when=None):
        if when:
            self.at(when)
        return db.call(proc, args, cn=self.cn)

    def one(self, proc, args, when=None):
        r = self.call(proc, args, when)
        return r[0][0] if r and r[0] else None

    def log(self, officer, action, ev, outcome, detail, when, ip="10.20.4.17"):
        self.call("sp_log_access", (officer, action, ev, outcome, detail, ip), when)

    # ---------- reference data ----------
    def bootstrap(self):
        boot = bootstrap_admin(password=PASSWORD)
        self.admin = boot["admin_id"]
        self.o["admin"] = self.admin
        j = boot["jurisdiction_id"]
        self.u["cen"] = boot["unit_id"]
        t = NOW - dt.timedelta(days=120)
        for key, name, typ in [("koramangala", "Koramangala Police Station", "station"),
                               ("hsr", "HSR Layout Police Station", "station"),
                               ("malkhana", "Central Malkhana, Bengaluru City", "malkhana"),
                               ("fsl", "State Forensic Science Laboratory, Madiwala", "fsl"),
                               ("cidlab", "Cyber Forensic Lab, CID Karnataka", "fsl"),
                               ("court", "City Civil & Sessions Court, Bengaluru", "court")]:
            self.u[key] = self.one("sp_create_unit", (self.admin, j, name, typ), t)["unit_id"]
        root = db.connect("root")
        root.cursor().executemany(
            "INSERT INTO legal_section(section_code, act, title) VALUES (%s, %s, %s)", [
                ("IT_ACT-43", "IT_ACT", "Penalty for damage to computer, computer system"),
                ("IT_ACT-66", "IT_ACT", "Computer related offences"),
                ("IT_ACT-66C", "IT_ACT", "Identity theft"),
                ("IT_ACT-66D", "IT_ACT", "Cheating by personation using computer resource"),
                ("IT_ACT-66E", "IT_ACT", "Violation of privacy"),
                ("IT_ACT-67", "IT_ACT", "Publishing obscene material in electronic form"),
                ("IT_ACT-67A", "IT_ACT", "Publishing sexually explicit material in electronic form"),
                ("IT_ACT-72", "IT_ACT", "Breach of confidentiality and privacy"),
                ("BNS-61", "BNS", "Criminal conspiracy"),
                ("BNS-77", "BNS", "Voyeurism"),
                ("BNS-303", "BNS", "Theft"),
                ("BNS-308", "BNS", "Extortion"),
                ("BNS-316", "BNS", "Criminal breach of trust"),
                ("BNS-318", "BNS", "Cheating"),
                ("BNS-319", "BNS", "Cheating by personation"),
                ("BNS-351", "BNS", "Criminal intimidation"),
                ("BNSS-94", "BNSS", "Summons to produce document or other thing"),
                ("BNSS-105", "BNSS", "Recording of search and seizure through audio-video electronic means"),
                ("BNSS-185", "BNSS", "Search by police officer"),
                ("BSA-63", "BSA", "Admissibility of electronic records"),
            ])
        root.close()
        h = hash_password(PASSWORD)
        people = [
            ("arjun", "KA-IO-101", "Insp. Arjun Hegde", "Inspector", "IO", "cen"),
            ("meera", "KA-IO-102", "SI Meera Nair", "Sub-Inspector", "IO", "cen"),
            ("rohan", "KA-IO-103", "PSI Rohan Kulkarni", "Police Sub-Inspector", "IO", "koramangala"),
            ("fathima", "KA-IO-104", "SI Fathima Begum", "Sub-Inspector", "IO", "hsr"),
            ("naveen", "KA-IO-105", "HC Naveen Kumar", "Head Constable", "IO", "cen"),
            ("sneha", "KA-AN-201", "Dr. Sneha Iyer", "Scientific Officer (Cyber)", "ANALYST", "fsl"),
            ("vikram", "KA-AN-202", "Vikram Shetty", "Forensic Analyst", "ANALYST", "cidlab"),
            ("manju", "KA-CU-301", "HC Manjunath Gowda", "Malkhana In-charge", "CUSTODIAN", "malkhana"),
            ("lakshmi", "KA-CU-302", "ASI Lakshmi Devi", "Assistant Sub-Inspector", "CUSTODIAN", "malkhana"),
            ("radha", "KA-CT-401", "Smt. Radha Krishnan", "Bench Clerk", "COURT", "court"),
            ("prakash", "KA-CT-402", "Sri Prakash Murthy", "Property Clerk", "COURT", "court"),
            ("ananya", "KA-AU-501", "Ananya Bhat", "Internal Auditor", "AUDITOR", "cen"),
            ("suresh", "KA-AU-502", "Suresh Patil", "Vigilance Officer", "AUDITOR", "cen"),
            ("kiran", "KA-ADM-002", "Kiran Joshi", "System Administrator", "ADMIN", "cen"),
        ]
        for key, badge, name, desig, role, unit in people:
            self.o[key] = self.one("sp_create_officer", (self.admin, badge, name, desig, role, self.u[unit], h), t)[
                "officer_id"]
        self.vehicles = []
        for reg, unit in [("KA-01-G-4521", "cen"), ("KA-05-G-1187", "malkhana")]:
            key = "veh_demo_" + hashlib.sha256(reg.encode()).hexdigest()[:24]
            self.call("sp_register_vehicle", (self.admin, reg, self.u[unit], hashlib.sha256(key.encode()).hexdigest()), t)
            self.vehicles.append({"reg_no": reg, "api_key": key})

    # ---------- a second district ----------
    MYSURU_PEOPLE = [
        ("deepa", "KA-IO-106", "Insp. Deepa Ramesh", "Inspector", "IO", "mys_cen"),
        ("harish", "KA-IO-107", "SI Harish Shenoy", "Sub-Inspector", "IO", "mys_cen"),
        ("usha", "KA-CT-403", "Smt. Usha Prasad", "Bench Clerk", "COURT", "mys_court"),
    ]

    def mysuru(self, when=None):
        """Jurisdiction #2 (Karnataka / Mysuru) with its own police unit, court, officers and one FIR.
        It shows that the hierarchy jurisdiction -> unit -> officer really partitions the data: Bengaluru
        officers never see Mysuru's case, and Mysuru's officers never see Bengaluru's."""
        t = when or NOW - dt.timedelta(days=100)
        j = self.one("sp_create_jurisdiction", (self.admin, "Karnataka", "Mysuru"), t)["jurisdiction_id"]
        for key, name, typ in [("mys_cen", "Mysuru City CEN Police Station", "cyber_cell"),
                               ("mys_court", "Principal District & Sessions Court, Mysuru", "court")]:
            self.u[key] = self.one("sp_create_unit", (self.admin, j, name, typ), t)["unit_id"]
        h = hash_password(PASSWORD)
        for key, badge, name, desig, role, unit in self.MYSURU_PEOPLE:
            self.o[key] = self.one("sp_create_officer", (self.admin, badge, name, desig, role, self.u[unit], h), t)[
                "officer_id"]
        c = self.case("mys_cen", "MYS-CEN-19/2026", "Fake KYC-update calls draining pensioners' bank accounts", 9,
                      "deepa", "harish", "vikram", "IT_ACT-66C,IT_ACT-66D,BNS-319",
                      "Callers posing as bank staff asked pensioners in Kuvempunagar to 'update KYC' through a "
                      "screen-sharing app, then emptied their accounts.")
        ph = self.physical(c, "phone", "Samsung Galaxy M14 (black) of accused caller, IMEI 35xxxxxxxxxx902",
                           "Rented room, Kuvempunagar, Mysuru", c["t"], barcode="MYS-2026-000191")
        sim = self.physical(c, "sim", "Vi SIM used for the calls, ICCID ending 7740", "Rented room, Kuvempunagar, Mysuru",
                            c["t"] + dt.timedelta(minutes=6), barcode="MYS-2026-000192")
        return c, (ph, sim)

    # ---------- evidence helpers ----------
    def holders(self, case):
        return [case["lead"], case["member"], self.o["manju"], case.get("analyst", self.o["sneha"]), self.o["ananya"]]

    PACKAGING = {"phone": "Faraday bag inside a sealed evidence pouch", "sim": "Anti-static sleeve in a sealed envelope",
                 "laptop": "Sealed carton with tamper-evident tape", "hdd": "Anti-static bag in a sealed carton",
                 "usb": "Anti-static sleeve in a sealed envelope", "cctv_dvr": "Sealed carton with tamper-evident tape"}

    def physical(self, case, typ, desc, place, when, sakshya=None, barcode=None, witness=None, activate=True):
        if activate:   # the real path: ONE transaction — evidence, seal, first custody record, witness, activation
            self.seal_no = getattr(self, "seal_no", 0) + 1
            title = desc.split(",")[0].split(";")[0].strip()[:120]
            return self.one("sp_register_evidence", (
                case["lead"], case["id"], "PHYSICAL", typ, title, desc, place, when, sakshya, barcode,
                None, None, None, None, None, f"SEAL/{case['fir'].replace('/', '-')}/{self.seal_no:03d}",
                self.PACKAGING.get(typ, "Sealed evidence bag signed by both officers"),
                "As seized; photographed before sealing", witness or case["member"], None),
                when + dt.timedelta(minutes=20))["evidence_id"]
        ev = self.one("sp_register_seizure", (case["lead"], case["id"], "PHYSICAL", typ, desc, place, sakshya, barcode,
                                              None, None, None, None, None, None), when)["evidence_id"]
        if activate:
            self.call("sp_add_witness", (witness or case["member"], ev), when + dt.timedelta(minutes=18))
            self.call("sp_activate_evidence", (case["lead"], ev), when + dt.timedelta(minutes=22))
        return ev

    def _enc(self, data, ev_hint=None):
        return crypto.encrypt_bytes(data)

    def _issue(self, ev, creator, key, holders):
        out = []
        for (i, share), hol in zip(crypto.split_key(key, ev), holders):
            self.call("sp_add_key_share", (creator, ev, i, hol, crypto.share_hash(share)))
            out.append(share)
        self.shares[str(ev)] = out

    def digital(self, case, typ, desc, place, when, data, fname, parent=None):
        enc = self._enc(data)
        ev = self.one("sp_register_seizure", (case["lead"], case["id"], "DIGITAL", typ, desc, place, None, None,
                                              enc["sha256"], enc["enc_sha256"], enc["storage_uri"], fname, enc["size"],
                                              parent), when)["evidence_id"]
        self._issue(ev, case["lead"], enc["key"], self.holders(case))
        self.call("sp_add_witness", (case["member"], ev), when + dt.timedelta(minutes=10))
        self.call("sp_activate_evidence", (case["lead"], ev), when + dt.timedelta(minutes=12))
        return ev

    def derive(self, case, analyst, parent, typ, desc, when, data, fname, title=None):
        enc = self._enc(data)
        ev = self.one("sp_register_derived", (analyst, parent, typ, desc, enc["sha256"], enc["enc_sha256"],
                                              enc["storage_uri"], fname, enc["size"], title or desc[:120]),
                      when)["evidence_id"]
        self._issue(ev, analyst, enc["key"], self.holders(case))
        return ev, enc

    def report(self, case, analyst, ev, tool, version, findings, when):
        pdf = fake_pdf(f"{tool} {version} examination report", [f"Item #{ev}", f"Case {case['fir']}",
                                                                 json.dumps(findings)[:400]])
        rep, enc = self.derive(case, analyst, ev, "document", f"{tool} {version} lab report on item #{ev}", when, pdf,
                               f"{tool.lower()}-report-item{ev}.pdf")
        cur = db.query_one("SELECT custody_id FROM v_current_custody WHERE evidence_id = %s", (ev,), cn=self.cn)
        db.mongo("app").forensic_reports.insert_one({
            "evidence_id": ev, "report_evidence_id": rep, "custody_id": cur["custody_id"] if cur else None,
            "tool": tool, "tool_version": version, "analyst_id": analyst, "report_sha256": enc["sha256"],
            "created_at": when.astimezone(dt.timezone.utc), "findings": findings})
        self.log(analyst, "REPORT", ev, "OK", f"{tool} report #{rep}", when + dt.timedelta(minutes=2))
        return rep

    def transfer(self, ev, frm, to, unit, purpose, when):
        self.call("sp_transfer", (frm, ev, frm, to, self.u[unit], purpose), when)
        self.log(frm, "TRANSFER", ev, "OK", f"to officer {to} for {purpose}", when)

    def drive(self, ev, frm, route, when, minutes=40, seal_break_at=None, vehicle=0, then=None):
        """frm hands the item to the driver (TRANSPORT leg), GPS pings along the route, then hand-over `then`."""
        driver = self.o["naveen"] if frm != self.o["naveen"] else self.o["arjun"]
        self.transfer(ev, frm, driver, "cen", "TRANSPORT", when)
        cust = db.query_one("SELECT custody_id FROM v_current_custody WHERE evidence_id = %s", (ev,), cn=self.cn)
        pts = interpolate(ROUTES[route], max(minutes // 2, 8))
        step = minutes / max(len(pts) - 1, 1)
        for i, (lat, lng) in enumerate(pts):
            seal = not (seal_break_at is not None and i >= seal_break_at)
            record_ping(cust["custody_id"], ev, self.vehicles[vehicle]["reg_no"], lat, lng,
                        when + dt.timedelta(minutes=1 + i * step), seal)
        if seal_break_at is not None:
            self.log(None, "SEAL_BROKEN", ev, "OK",
                     f"{self.vehicles[vehicle]['reg_no']} reported a broken seal en route", when + dt.timedelta(minutes=minutes * .6))
        arrive = when + dt.timedelta(minutes=minutes + 4)
        if then:
            to, unit, purpose = then
            self.transfer(ev, driver, to, unit, purpose, arrive)
        return arrive, driver

    def court(self, case, ev, when):
        ledger_worker.drain()
        anchor = json.loads(config.ANCHORS_PATH.read_text().strip().splitlines()[-1])
        ev_row = db.query_one("SELECT * FROM v_evidence_overview WHERE evidence_id = %s", (ev,), cn=self.cn)
        court = db.query_one("SELECT * FROM v_units WHERE unit_id = %s", (self.u["court"],), cn=self.cn)
        lead = db.query_one("SELECT * FROM v_officers WHERE officer_id = %s", (case["lead"],), cn=self.cn)
        pdf = section63_certificate(ev_row, court, type("U", (), lead), anchor)
        sha = hashlib.sha256(pdf).hexdigest()
        d = config.EVIDENCE_STORE / "certificates"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{sha}.pdf").write_bytes(pdf)
        self.call("sp_submit_to_court", (case["lead"], ev, self.u["court"], sha, anchor["seq"], anchor["head_hash"]), when)
        self.log(case["lead"], "COURT_SUBMIT", ev, "OK", f"anchor seq {anchor['seq']}", when)

    def case(self, unit, fir, title, days_ago, lead, member, analyst, sections, summary=None):
        when = (NOW - dt.timedelta(days=days_ago)).replace(hour=rnd.randint(9, 12), minute=rnd.randint(0, 59))
        cid = self.one("sp_create_case", (self.o[lead], self.u[unit], fir, title, when.date(), self.o[lead], sections,
                                          summary), when)["case_id"]
        self.call("sp_assign_officer", (self.o[lead], cid, self.o[member], "MEMBER"), when)
        self.call("sp_assign_officer", (self.o[lead], cid, self.o[analyst], "ANALYST"), when)
        return {"id": cid, "fir": fir, "lead": self.o[lead], "member": self.o[member], "analyst": self.o[analyst],
                "t": when + dt.timedelta(hours=3)}


# ---------- fake but well-formed file contents ----------
def fake_bytes(header, size):
    return header + bytes(rnd.getrandbits(8) for _ in range(size))


def fake_pdf(title, lines):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(60, 790, title)
    c.setFont("Helvetica", 9)
    for i, line in enumerate(lines):
        c.drawString(60, 760 - i * 14, line[:110])
    c.drawString(60, 80, "Fictional demonstration document — CustodyChain seed data.")
    c.save()
    return buf.getvalue()


def interpolate(waypoints, n):
    out = []
    segs = len(waypoints) - 1
    for i in range(n):
        f = i / (n - 1) * segs
        k = min(int(f), segs - 1)
        r = f - k
        (a1, b1), (a2, b2) = waypoints[k], waypoints[k + 1]
        out.append((a1 + (a2 - a1) * r + rnd.uniform(-0.0003, 0.0003), b1 + (b2 - b1) * r + rnd.uniform(-0.0003, 0.0003)))
    return out


def H(hours=0, minutes=0, days=0):
    return dt.timedelta(days=days, hours=hours, minutes=minutes)


def main():
    s = Seeder()
    s.bootstrap()
    o, u = s.o, s.u
    print("reference data, units, 15 officers, 2 vehicles")

    # ----- Case 1: UPI collect-request fraud — full journey to court -----
    c = s.case("cen", "CEN-112/2026", "UPI collect-request fraud targeting senior citizens", 84, "arjun", "meera", "sneha",
               "IT_ACT-66C,IT_ACT-66D,BNS-318,BNS-319")
    t = c["t"]
    phone = s.physical(c, "phone", "Redmi Note 12 (grey), IMEI 86xxxxxxxxxx417, recovered from accused; screen cracked",
                       "Accused residence, Yeshwanthpur 3rd Cross", t, sakshya="ESK7Q2M9X4B1C8D3", barcode="MLK-2026-004417")
    sim = s.physical(c, "sim", "Airtel SIM, ICCID ending 5521, from the Redmi phone tray", "Yeshwanthpur 3rd Cross",
                     t + H(minutes=5), barcode="MLK-2026-004418")
    lap = s.physical(c, "laptop", "Lenovo IdeaPad Slim 3, S/N PF3XXXX9, used to run mule accounts",
                     "Accused residence, Yeshwanthpur 3rd Cross", t + H(minutes=12), barcode="MLK-2026-004419")
    stmt = s.digital(c, "document", "Bank statement of mule account (PDF from bank nodal officer)", "Email from bank nodal officer",
                     t + H(hours=5), fake_pdf("Statement of account — mule account", ["Collect requests: 214", "Total debited: ₹38,61,200"]),
                     "mule-account-statement.pdf")
    a, drv = s.drive(phone, c["lead"], ("cen", "malkhana"), t + H(hours=3), then=(o["manju"], "malkhana", "STORAGE"))
    for ev in (sim, lap):
        s.transfer(ev, c["lead"], o["manju"], "malkhana", "STORAGE", a + H(minutes=10))
    a, _ = s.drive(phone, o["manju"], ("malkhana", "fsl"), a + H(days=2), then=(o["sneha"], "fsl", "ANALYSIS"))
    img, _ = s.derive(c, o["sneha"], phone, "forensic_image", "Full file-system extraction of Redmi Note 12 (E01)", a + H(days=1),
                      fake_bytes(b"EVF\x09\x0d\x0a\xff\x00", 180_000), "redmi-note12-ffs.e01")
    wa, _ = s.derive(c, o["sneha"], img, "extracted_file", "WhatsApp msgstore.db with UPI collect-request chats",
                     a + H(days=1, hours=4), fake_bytes(b"SQLite format 3\x00", 40_000), "msgstore.db")
    s.report(c, o["sneha"], phone, "Cellebrite", "UFED 7.62", {
        "device": {"model": "Redmi Note 12", "imei": "86xxxxxxxxxx417", "os": "Android 13"},
        "extraction": "Full File System", "artefacts": {"chats": 1840, "call_logs": 612, "images": 2301},
        "keyword_hits": ["collect request", "PM Kisan", "KYC update"]}, a + H(days=3))
    a, _ = s.drive(phone, o["sneha"], ("fsl", "malkhana"), a + H(days=4), then=(o["manju"], "malkhana", "STORAGE"))
    s.court(c, phone, a + H(days=6))
    s.court(c, img, a + H(days=6, minutes=20))
    s.transfer(phone, o["manju"], o["radha"], "court", "COURT", a + H(days=7))
    cid = s.one("sp_request_correction", (c["member"], "evidence", phone, "seizure_place",
                                          "Accused residence, Yeshwanthpur 4th Cross",
                                          "Panchnama says 4th Cross; typed as 3rd Cross at registration"), t + H(days=1))
    s.call("sp_decide_correction", (c["lead"], cid["correction_id"], True), t + H(days=1, hours=2))
    print(f"case 1: items {phone},{sim},{lap},{stmt},{img},{wa} — submitted to court")

    # ----- Case 2: sextortion — transport leg with a broken seal -----
    c = s.case("cen", "CEN-118/2026", "Sextortion via WhatsApp video call", 61, "meera", "arjun", "sneha",
               "IT_ACT-66E,IT_ACT-67A,BNS-308,BNS-77")
    t = c["t"]
    ip = s.physical(c, "phone", "iPhone 13 (blue) of complainant, consent seizure, passcode provided",
                    "Complainant's office, Bellandur", t, barcode="MLK-2026-004502")
    a, _ = s.drive(ip, c["lead"], ("cen", "malkhana"), t + H(hours=2), seal_break_at=9, then=(o["lakshmi"], "malkhana", "STORAGE"))
    a, _ = s.drive(ip, o["lakshmi"], ("malkhana", "fsl"), a + H(days=1), vehicle=1, then=(o["sneha"], "fsl", "ANALYSIS"))
    img2, _ = s.derive(c, o["sneha"], ip, "forensic_image", "Advanced logical extraction of iPhone 13", a + H(hours=20),
                       fake_bytes(b"EVF\x09\x0d\x0a\xff\x00", 150_000), "iphone13-adv-logical.e01")
    chat, _ = s.derive(c, o["sneha"], img2, "extracted_file", "WhatsApp chat export with extortion demands (HTML)",
                       a + H(days=1, hours=2), b"<html><body>Chat export (fictional)</body></html>" + fake_bytes(b"", 8_000),
                       "chat-export.html.zip")
    s.report(c, o["sneha"], ip, "Cellebrite", "UFED 7.62", {
        "device": {"model": "iPhone 13", "imei": "35xxxxxxxxxx902", "os": "iOS 17.4"},
        "extraction": "Advanced Logical", "artefacts": {"chats": 412, "call_logs": 77, "images": 980},
        "keyword_hits": ["pay or video goes viral", "UPI ID"]}, a + H(days=2))
    s.court(c, img2, a + H(days=5))
    cid = s.one("sp_request_correction", (c["member"], "evidence", ip, "description", "iPhone 13 mini (blue)",
                                          "Model may be the mini variant"), t + H(days=3))
    s.call("sp_decide_correction", (c["lead"], cid["correction_id"], False), t + H(days=3, hours=1))
    print(f"case 2: items {ip},{img2},{chat} — seal-break leg recorded")

    # ----- Case 3: phishing SMS -----
    c = s.case("cen", "CEN-121/2026", "Phishing SMS impersonating BESCOM electricity disconnection", 47, "arjun", "meera",
               "vikram", "IT_ACT-66C,IT_ACT-66D,BNS-318")
    t = c["t"]
    lap3 = s.physical(c, "laptop", "Dell Latitude 5420 hosting phishing kit, S/N 7HXXXX3", "Co-working space, HSR Sector 1",
                      t, sakshya="ESK3F8N1P6R2T9W4", barcode="MLK-2026-004633")
    a, _ = s.drive(lap3, c["lead"], ("cen", "malkhana"), t + H(hours=2), then=(o["manju"], "malkhana", "STORAGE"))
    a, _ = s.drive(lap3, o["manju"], ("malkhana", "fsl"), a + H(days=3), then=(o["vikram"], "cidlab", "ANALYSIS"))
    img3, _ = s.derive(c, o["vikram"], lap3, "forensic_image", "Bit-stream image of 512 GB NVMe (write-blocked)",
                       a + H(days=1), fake_bytes(b"EVF\x09\x0d\x0a\xff\x00", 200_000), "dell5420-nvme.e01")
    kit, _ = s.derive(c, o["vikram"], img3, "extracted_file", "Phishing kit archive with BESCOM look-alike pages",
                      a + H(days=1, hours=6), fake_bytes(b"PK\x03\x04", 30_000), "bescom-kit.zip")
    s.report(c, o["vikram"], lap3, "Autopsy", "4.21.0", {
        "data_source": "dell5420-nvme.e01", "ingest_modules": ["Hash Lookup", "Keyword Search", "Web Artifacts"],
        "results": {"web_history": 3412, "emails": 58, "deleted_files": 911},
        "notable": ["sms-gateway API keys", "bescom-bill-update[.]in"]}, a + H(days=2))
    a, _ = s.drive(lap3, o["vikram"], ("fsl", "malkhana"), a + H(days=4), then=(o["manju"], "malkhana", "STORAGE"))
    cr = db.query_one("SELECT custody_id FROM v_chain WHERE evidence_id = %s AND purpose = 'ANALYSIS'", (lap3,), cn=s.cn)
    s.call("sp_request_correction", (o["manju"], "custody_record", cr["custody_id"], "received_at",
                                     (a - H(days=4, minutes=30)).strftime("%Y-%m-%d %H:%M:%S"),
                                     "Lab receipt slip shows an earlier time than the system entry"), a + H(hours=2))
    print(f"case 3: items {lap3},{img3},{kit} — pending correction")

    # ----- Case 4: data theft — job still at the lab -----
    c = s.case("cen", "CEN-97/2026", "Theft of client database by departing employee, Whitefield IT firm", 30, "meera",
               "arjun", "vikram", "IT_ACT-43,IT_ACT-66,IT_ACT-72,BNS-316")
    t = c["t"]
    hdd = s.physical(c, "hdd", "Seagate 2 TB external HDD, S/N NAXXXX71, found in employee's bag", "Employer premises, Whitefield",
                     t, barcode="MLK-2026-004701")
    usb = s.physical(c, "usb", "SanDisk 64 GB USB drive (red)", "Employer premises, Whitefield", t + H(minutes=8),
                     barcode="MLK-2026-004702")
    a, _ = s.drive(hdd, c["lead"], ("cen", "malkhana"), t + H(hours=2), then=(o["lakshmi"], "malkhana", "STORAGE"))
    s.transfer(usb, c["lead"], o["lakshmi"], "malkhana", "STORAGE", a + H(minutes=10))
    a, _ = s.drive(hdd, o["lakshmi"], ("malkhana", "fsl"), a + H(days=2), vehicle=1, then=(o["vikram"], "cidlab", "ANALYSIS"))
    img4, _ = s.derive(c, o["vikram"], hdd, "forensic_image", "Image of Seagate 2 TB (partial — bad sectors noted)",
                       a + H(days=2), fake_bytes(b"EVF\x09\x0d\x0a\xff\x00", 160_000), "seagate-2tb.e01")
    s.report(c, o["vikram"], hdd, "FTK", "Imager 4.7 / FTK 8.0", {
        "case_name": "CEN-97/2026", "evidence_items": 1, "known_file_filter": "NSRL",
        "bookmarks": ["client_master_2026.xlsx", "crm_export.csv"]}, a + H(days=3))
    print(f"case 4: items {hdd},{usb},{img4} — HDD still at lab")

    # ----- Case 5: task-based job scam — item IN TRANSIT right now -----
    c = s.case("cen", "CEN-130/2026", "Task-based part-time job scam on Telegram", 6, "arjun", "naveen", "sneha",
               "IT_ACT-66D,BNS-318,BNS-61")
    t = c["t"]
    ph5 = s.physical(c, "phone", "Samsung Galaxy A34 of accused (black), IMEI 35xxxxxxxxxx118", "Bus stand, Majestic",
                     t, barcode="MLK-2026-004810")
    shots = s.digital(c, "document", "Screenshots of Telegram task group shared by complainant", "Complainant's email",
                      t + H(hours=1), fake_bytes(b"\x89PNG\r\n\x1a\n", 60_000), "telegram-tasks.png")
    leg_start = NOW - H(minutes=24)
    s.transfer(ph5, c["lead"], o["naveen"], "cen", "TRANSPORT", leg_start)
    cust5 = db.query_one("SELECT custody_id FROM v_current_custody WHERE evidence_id = %s", (ph5,), cn=s.cn)
    for i, (lat, lng) in enumerate(interpolate(ROUTES[("cen", "malkhana")], 10)[:7]):
        record_ping(cust5["custody_id"], ph5, s.vehicles[0]["reg_no"], lat, lng, leg_start + H(minutes=1 + i * 3))
    print(f"case 5: items {ph5},{shots} — phone in transit (custody {cust5['custody_id']})")

    # ----- Case 6: SIM swap — one item still sealed, awaiting witness -----
    c = s.case("koramangala", "KRM-245/2026", "SIM-swap takeover of bank account", 12, "rohan", "fathima", "sneha",
               "IT_ACT-66C,BNS-319")
    t = c["t"]
    sim6 = s.physical(c, "sim", "Jio SIM issued on forged ID, ICCID ending 0093", "Mobile store, Koramangala 5th Block", t,
                      barcode="MLK-2026-004902")
    ph6 = s.physical(c, "phone", "Nokia 105 feature phone used for OTP interception", "Mobile store, Koramangala 5th Block",
                     NOW - H(hours=3), activate=False)
    s.drive(sim6, c["lead"], ("koramangala", "malkhana"), t + H(hours=2), then=(o["manju"], "malkhana", "STORAGE"))
    print(f"case 6: items {sim6},{ph6} — #{ph6} sealed, awaiting witness")

    # ----- Case 7: loan-app harassment -----
    c = s.case("hsr", "HSR-188/2026", "Illegal loan app harassment with morphed images", 40, "fathima", "rohan", "vikram",
               "IT_ACT-66E,IT_ACT-67,BNS-308,BNS-351")
    t = c["t"]
    ph7 = s.physical(c, "phone", "Vivo Y21 (blue) of victim, consent seizure", "Victim's residence, HSR Sector 6", t,
                     barcode="MLK-2026-004955")
    a, _ = s.drive(ph7, c["lead"], ("hsr", "malkhana"), t + H(hours=3), then=(o["lakshmi"], "malkhana", "STORAGE"))
    a, _ = s.drive(ph7, o["lakshmi"], ("malkhana", "fsl"), a + H(days=1), vehicle=1, then=(o["vikram"], "cidlab", "ANALYSIS"))
    img7, _ = s.derive(c, o["vikram"], ph7, "forensic_image", "Logical extraction of Vivo Y21", a + H(hours=18),
                       fake_bytes(b"EVF\x09\x0d\x0a\xff\x00", 120_000), "vivo-y21-logical.e01")
    apk, _ = s.derive(c, o["vikram"], img7, "extracted_file", "Loan app APK with contact-harvesting permissions",
                      a + H(days=1), fake_bytes(b"PK\x03\x04", 25_000), "quickcash-loan.apk.zip")
    s.report(c, o["vikram"], ph7, "custom", "apk-perm-scan 1.3", {
        "script": "apk-perm-scan", "summary": "READ_CONTACTS, READ_SMS, CAMERA abused; C2 at 3 domains",
        "c2_domains": 3, "permissions_flagged": 7}, a + H(days=2))
    s.transfer(ph7, o["vikram"], o["lakshmi"], "malkhana", "STORAGE", a + H(days=3))
    s.call("sp_request_correction", (o["vikram"], "evidence", apk, "description",
                                     "Loan app APK (QuickCash v2.1) with contact-harvesting permissions",
                                     "Version number identified after decompilation"), a + H(days=2, hours=3))
    print(f"case 7: items {ph7},{img7},{apk} — pending correction")

    # ----- Case 8: crypto Ponzi -----
    c = s.case("cen", "CEN-141/2026", "Crypto investment Ponzi run through Telegram channels", 22, "arjun", "meera",
               "sneha", "IT_ACT-66D,BNS-318,BNS-61,BNS-316")
    t = c["t"]
    lap8 = s.physical(c, "laptop", "MacBook Air M2 of promoter, FileVault enabled", "Promoter's flat, Hebbal", t,
                      barcode="MLK-2026-005011")
    usb8 = s.physical(c, "usb", "Ledger Nano S hardware wallet", "Promoter's flat, Hebbal", t + H(minutes=6),
                      barcode="MLK-2026-005012")
    cctv = s.digital(c, "cctv_export", "Apartment lobby CCTV export showing promoter on the seizure date", "Apartment security office",
                     t + H(hours=2), fake_bytes(b"\x00\x00\x00\x18ftypmp42", 220_000), "lobby-cam2.mp4")
    a, _ = s.drive(lap8, c["lead"], ("cen", "malkhana"), t + H(hours=3), then=(o["manju"], "malkhana", "STORAGE"))
    s.transfer(usb8, c["lead"], o["manju"], "malkhana", "STORAGE", a + H(minutes=5))
    print(f"case 8: items {lap8},{usb8},{cctv}")

    # ----- Case 9: Instagram takeover — in court -----
    c = s.case("koramangala", "KRM-260/2026", "Instagram account takeover and extortion of influencer", 35, "rohan",
               "fathima", "sneha", "IT_ACT-66C,BNS-308")
    t = c["t"]
    ph9 = s.physical(c, "phone", "OnePlus Nord CE 3 of accused", "PG accommodation, Koramangala 8th Block", t,
                     barcode="MLK-2026-005100")
    a, _ = s.drive(ph9, c["lead"], ("koramangala", "malkhana"), t + H(hours=2), then=(o["manju"], "malkhana", "STORAGE"))
    a, _ = s.drive(ph9, o["manju"], ("malkhana", "fsl"), a + H(days=2), then=(o["sneha"], "fsl", "ANALYSIS"))
    img9, _ = s.derive(c, o["sneha"], ph9, "forensic_image", "Full file-system extraction of OnePlus Nord CE 3",
                       a + H(days=1), fake_bytes(b"EVF\x09\x0d\x0a\xff\x00", 140_000), "oneplus-ffs.e01")
    a, _ = s.drive(ph9, o["sneha"], ("fsl", "malkhana"), a + H(days=3), then=(o["manju"], "malkhana", "STORAGE"))
    s.court(c, ph9, a + H(days=2))
    a2, _ = s.drive(ph9, o["manju"], ("malkhana", "court"), a + H(days=3), minutes=20, then=(o["prakash"], "court", "COURT"))
    cid = s.one("sp_request_correction", (c["member"], "evidence", ph9, "malkhana_barcode", "MLK-2026-005101",
                                          "Barcode label on bag reads 005101"), t + H(days=1))
    s.call("sp_decide_correction", (c["lead"], cid["correction_id"], True), t + H(days=1, hours=5))
    print(f"case 9: items {ph9},{img9} — in court")

    # ----- Case 10: marketplace impersonation fraud -----
    c = s.case("hsr", "HSR-201/2026", "Online marketplace fraud by fake army officer", 16, "fathima", "rohan", "sneha",
               "IT_ACT-66D,BNS-319")
    t = c["t"]
    ph10 = s.physical(c, "phone", "Realme C55 used by accused, two SIM slots", "Rented room, Bommanahalli", t,
                      barcode="MLK-2026-005230")
    doc10 = s.digital(c, "document", "Marketplace listing and chat screenshots (PDF)", "Complainant", t + H(hours=1),
                      fake_pdf("Marketplace listing evidence", ["Listing: Royal Enfield Classic 350", "Advance paid: ₹45,000"]),
                      "listing-evidence.pdf")
    s.drive(ph10, c["lead"], ("hsr", "malkhana"), t + H(hours=4), then=(o["lakshmi"], "malkhana", "STORAGE"))
    print(f"case 10: items {ph10},{doc10}")

    # ----- refused attempts & ordinary access, spread over recent days -----
    for d in range(14, 0, -1):
        day = NOW - H(days=d, hours=rnd.randint(1, 8))
        for _ in range(rnd.randint(2, 5)):
            s.log(rnd.choice([o["arjun"], o["meera"], o["sneha"], o["manju"], o["ananya"]]), "VIEW",
                  rnd.choice([phone, ip, lap3, hdd, ph7, lap8]), "OK", "", day + H(minutes=rnd.randint(0, 300)))
    burst = NOW - H(days=2, hours=4)
    for i, ev in enumerate([phone, ip, lap3, hdd]):
        s.log(o["rohan"], "VIEW", ev, "DENIED", "IO has no access to case (not on case team)", burst + H(minutes=i * 3))
    try:
        s.call("sp_transfer", (o["suresh"], phone, o["suresh"], o["manju"], u["malkhana"], "STORAGE"), NOW - H(days=1, hours=2))
    except db.DbError as exc:
        # logged in a separate transaction, exactly like the web app does
        s.log(o["suresh"], "TRANSFER", phone, "DENIED", exc.msg, NOW - H(days=1, hours=2))
    try:
        s.call("sp_transfer", (o["meera"], lap8, o["meera"], o["lakshmi"], u["malkhana"], "STORAGE"), NOW - H(days=3))
    except db.DbError as exc:
        s.log(o["meera"], "TRANSFER", lap8, "DENIED", exc.msg, NOW - H(days=3))
    for i in range(3):
        s.call("sp_record_login", (o["vikram"], False), NOW - H(days=4, minutes=-i))
        s.log(o["vikram"], "LOGIN", None, "DENIED", "wrong password", NOW - H(days=4, minutes=-i), ip="10.20.9.44")
    s.call("sp_record_login", (o["vikram"], True), NOW - H(days=4, minutes=-5))
    s.log(None, "LOGIN", None, "DENIED", "unknown badge 'KA-IO-999'", NOW - H(days=1, hours=7), ip="10.20.9.81")
    s.log(o["fathima"], "PAGE audit_bp.index", None, "DENIED", "IO tried GET /audit/", NOW - H(hours=30))

    # added last so the Bengaluru item numbers used by the demo scripts (#1, #2, #20, #23) never shift
    _, (m1, m2) = s.mysuru()
    print(f"district 2 (Mysuru): 2 units, 3 officers, case MYS-CEN-19/2026 with items {m1},{m2}")
    s.cn.cursor().execute("SET timestamp = DEFAULT")
    s.cn.close()
    n = ledger_worker.drain()
    OUT.mkdir(exist_ok=True)
    (OUT / "demo_shares.json").write_text(json.dumps(s.shares, indent=1))
    (OUT / "vehicles.json").write_text(json.dumps({"vehicles": s.vehicles, "in_transit": {
        "evidence_id": ph5, "custody_id": cust5["custody_id"]}}, indent=1))
    stats = db.query_one("SELECT * FROM v_kpis")
    print(f"ledger: {n} blocks shipped; anchors in {config.ANCHORS_PATH.relative_to(ROOT)}")
    print(f"done — {stats['evidence_items']} evidence items, {stats['open_cases']} open cases, "
          f"{stats['court_submissions']} court submissions. All seed logins use password {PASSWORD}")


if __name__ == "__main__":
    main()
