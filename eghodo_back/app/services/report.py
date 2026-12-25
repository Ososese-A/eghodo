"""The snag report, as a PDF to send and as a CSV for a spreadsheet."""

import csv
import io
from pathlib import Path
from xml.sax.saxutils import escape

import shapely
from reportlab.graphics.shapes import Circle, Drawing, String
from reportlab.graphics.shapes import Path as Shape
from reportlab.lib.colors import HexColor, white
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.readers.Reader_base import shape
from app.services import files

WINE, SMOKE, INK, SOFT = HexColor("#542933"), HexColor("#F6F5F3"), HexColor("#2A1A1E"), HexColor("#7A6A6D")
SHADES = {"critical": WINE, "major": HexColor("#A6606F"), "minor": HexColor("#B9A7A2")}
STATUS = {"open": "Open", "fixed": "Fixed, to be checked", "accepted": "Accepted"}
FONTS = Path(__file__).resolve().parents[1] / "fonts"
for name, file in (("Noto", "NotoSans-Regular.ttf"), ("Noto-Bold", "NotoSans-Bold.ttf")):
    pdfmetrics.registerFont(TTFont(name, str(FONTS / file)))

TITLE = ParagraphStyle("title", fontName="Noto-Bold", fontSize=20, leading=25, textColor=WINE)
HEAD = ParagraphStyle(
    "head", fontName="Noto-Bold", fontSize=12, leading=16, textColor=WINE, spaceBefore=8, spaceAfter=4
)
BODY = ParagraphStyle("body", fontName="Noto", fontSize=9, leading=13, textColor=INK)
STRONG = ParagraphStyle("strong", parent=BODY, fontName="Noto-Bold", fontSize=10, leading=14)
QUIET = ParagraphStyle("quiet", parent=BODY, textColor=SOFT, fontSize=8, leading=11)
NUMBER = ParagraphStyle("number", parent=STRONG, textColor=white, alignment=TA_CENTER)


def text(value, style=BODY):
    return Paragraph(escape(str(value)), style)


def make_pdf(account, house, snags, scan=None):
    """`snags` come in the order they are numbered, and the plans use the same numbers."""
    out = io.BytesIO()
    title = f"Snag report: {house['name']}" + (f", {scan['plot']}" if scan and scan["plot"] else "")
    page = SimpleDocTemplate(
        out, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
        title=title, author=account["company"],
    )  # fmt: skip
    story = [text(account["company"], QUIET), text(title, TITLE), Spacer(1, 3 * mm)]
    story += summary_lines(snags, scan)
    for number, storey in enumerate((house.get("plan") or {}).get("storeys", [])):
        here = [
            (index, snag) for index, snag in enumerate(snags, 1) if snag.get("storey") == number and snag.get("place")
        ]
        if here:
            story.append(KeepTogether([text(storey["name"], HEAD), draw_plan(storey, here)]))
    if snags:
        story.append(text("Snags", HEAD))
    story += [KeepTogether(snag_block(index, snag)) for index, snag in enumerate(snags, 1)]

    def foot(canvas, document):
        canvas.setFont("Noto", 7.5)
        canvas.setFillColor(SOFT)
        canvas.drawString(18 * mm, 9 * mm, "Made with Eghodo")
        canvas.drawRightString(A4[0] - 18 * mm, 9 * mm, f"Page {document.page}")

    page.build(story, onFirstPage=foot, onLaterPages=foot)
    return out.getvalue()


def summary_lines(snags, scan):
    counts = {grade: sum(snag["severity"] == grade for snag in snags) for grade in SHADES}
    waiting = sum(snag["status"] == "open" for snag in snags)
    lines = [text(
        f"{len(snags)} snags: {counts['critical']} critical, {counts['major']} major, {counts['minor']} minor. "
        f"{waiting} still open.", STRONG)]  # fmt: skip
    if scan and scan.get("summary"):
        found = scan["summary"]
        lines.append(text(
            f"Checked against the drawing with a tolerance of {found['tolerance_mm']} mm. The scan covers "
            f"{found['scanned']:.0%} of the walls, floors and ceilings. {found['within']:.0%} of the scanned points are "
            f"within the tolerance. What the scan did not cover was not checked."))  # fmt: skip
        if found["not_scanned"]:
            lines.append(text(f"Rooms with surfaces that were not scanned: {', '.join(found['not_scanned'])}."))
        if found.get("unsure"):
            lines.append(text(
                "The scan also fits the drawing in another position. Check one known problem on site before using this report.",
                STRONG))  # fmt: skip
    return lines


def draw_plan(storey, snags):
    walls = shape(storey["walls"])
    x1, y1, x2, y2 = shape(storey["outline"]).bounds
    scale = min(150 * mm / (x2 - x1), 105 * mm / (y2 - y1))
    drawing = Drawing((x2 - x1) * scale + 8, (y2 - y1) * scale + 8)

    def place(x, y):
        return (x - x1) * scale + 4, (y - y1) * scale + 4

    for polygon in shapely.get_parts(walls):
        path = Shape(fillColor=HexColor("#CFC5C1"), strokeColor=None, fillMode=0)
        for ring in (polygon.exterior, *polygon.interiors):
            points = [place(*point[:2]) for point in ring.coords]
            path.moveTo(*points[0])
            for point in points[1:]:
                path.lineTo(*point)
            path.closePath()
        drawing.add(path)
    for room in storey["rooms"]:
        spot = shape(room["polygon"]).representative_point()
        x, y = place(spot.x, spot.y)
        drawing.add(String(x, y, room["name"], fontName="Noto", fontSize=6.5, fillColor=SOFT, textAnchor="middle"))
    for index, snag in snags:
        x, y = place(*snag["place"][:2])
        drawing.add(Circle(x, y, 6.5, fillColor=SHADES[snag["severity"]], strokeColor=white, strokeWidth=1))
        drawing.add(
            String(x, y - 2.4, str(index), fontName="Noto-Bold", fontSize=6.5, fillColor=white, textAnchor="middle")
        )
    return drawing


def snag_block(index, snag):
    where = [snag.get("room_name"), snag["severity"].capitalize(), STATUS[snag["status"]]]
    if snag.get("assignee"):
        where.append(f"For {snag['assignee']}")
    if snag.get("due"):
        where.append(f"By {snag['due']}")
    if snag.get("place"):
        where.append("At {:.2f}, {:.2f} m on the drawing".format(*snag["place"][:2]))
    lines = [text(snag["text"], STRONG), text(" · ".join(filter(None, where)), QUIET)]
    lines += [text(f"{step}. {words}") for step, words in enumerate(snag.get("steps") or [], 1)]
    if snag.get("note") and snag["note"] != snag["text"]:
        lines.append(text(f"Note: {snag['note']}", QUIET))
    pictures = [picture for photo in snag.get("photos", [])[:3] if (picture := small_picture(photo))]
    if pictures:
        lines.append(Table([pictures], hAlign="LEFT", style=[("LEFTPADDING", (0, 0), (0, 0), 0)]))
    table = Table([[text(index, NUMBER), lines]], colWidths=[9 * mm, 165 * mm])
    table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("BACKGROUND", (0, 0), (0, 0), SHADES[snag["severity"]]),
        ("BACKGROUND", (1, 0), (1, 0), SMOKE), ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))  # fmt: skip
    return [table, Spacer(1, 2 * mm)]


def small_picture(photo):
    path = files.root() / photo
    if not path.is_file():
        return None
    picture = Image(str(path))
    scale = min(50 * mm / picture.imageWidth, 40 * mm / picture.imageHeight)
    picture.drawWidth, picture.drawHeight = picture.imageWidth * scale, picture.imageHeight * scale
    return picture


COLUMNS = ("Number", "Snag", "Room", "Floor", "Severity", "Kind", "Millimetres", "Status", "Trade", "Assigned to", "Due",
           "X m", "Y m", "How to fix it")  # fmt: skip


def make_csv(house, snags):
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(COLUMNS)
    storeys = [storey["name"] for storey in (house.get("plan") or {}).get("storeys", [])]
    for index, snag in enumerate(snags, 1):
        place = snag.get("place") or ["", "", ""]
        floor = snag.get("storey")
        writer.writerow([safe(value) for value in (
            index, snag["text"], snag.get("room_name", ""), storeys[floor] if floor is not None and floor < len(storeys) else "",
            snag["severity"], snag["kind"], snag.get("mm") or "", STATUS[snag["status"]], snag.get("trade", ""),
            snag.get("assignee", ""), snag.get("due", ""), place[0], place[1], " ".join(snag.get("steps") or []),
        )])  # fmt: skip
    # The mark at the start tells Excel that the file has letters such as ọ and ₦.
    return "\ufeff" + out.getvalue()


def safe(value):
    """A cell that starts with = or @ would run as a formula in Excel."""
    return f"'{value}" if isinstance(value, str) and value[:1] in "=+-@\t" else value
