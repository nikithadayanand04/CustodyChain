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

