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
