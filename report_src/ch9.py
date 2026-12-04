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
