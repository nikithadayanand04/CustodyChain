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

