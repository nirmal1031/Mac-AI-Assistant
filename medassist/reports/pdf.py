"""Render a report (from builder.build_report) as a PDF, entirely on this Mac.

Uses macOS's Arial Unicode font when available so names in any script print correctly;
elsewhere (e.g. Linux CI) it falls back to the PDF core font and replaces characters that
font can't show. Trend charts are drawn with PDF lines, so no plotting library is needed.
"""

from pathlib import Path

from fpdf import FPDF
from fpdf.enums import XPos, YPos

FONT_DIR = Path("/System/Library/Fonts/Supplemental")
UNICODE_FONT = FONT_DIR / "Arial Unicode.ttf"
BOLD_FONT = FONT_DIR / "Arial Bold.ttf"

NOTICE = "Decision support only, not a diagnosis. Confirm every finding clinically."
ROLE_NAMES = {"doctor": "Doctor", "nurse": "Nurse", "allied": "Allied health worker", "admin": "Administrator",
              "system": "System"}
MAX_CHARTS = 8
MAX_VISITS = 25


class MedAssistPDF(FPDF):
    """An A4 PDF with MedAssist's fonts: Arial Unicode on macOS, Latin-1 core fonts elsewhere."""

    def __init__(self, title):
        super().__init__(format="A4")
        self.set_auto_page_break(auto=True, margin=18)
        self.set_margins(15, 15, 15)
        if UNICODE_FONT.exists() and BOLD_FONT.exists():
            self.add_font("Body", "", str(UNICODE_FONT))
            self.add_font("Body", "B", str(BOLD_FONT))
            self.family, self.unicode = "Body", True
        else:
            self.family, self.unicode = "helvetica", False
        self.set_title(title)
        self.set_creator("MedAssist")

    def text_of(self, value):
        text = "" if value is None else str(value)
        if self.unicode:
            return text
        # Core PDF fonts only cover Latin-1.
        text = text.replace("–", "-").replace("—", "-").replace("·", "-").replace("’", "'")
        return text.encode("latin-1", "replace").decode("latin-1")


class _ReportPDF(MedAssistPDF):
    def __init__(self, report):
        super().__init__(report["title"])
        self.report = report

    def header(self):
        self.set_font(self.family, "", 8)
        self.set_text_color(110, 110, 110)
        synthetic = "  |  SYNTHETIC TEST DATA" if self.report["patient"]["synthetic"] else ""
        self.cell(0, 5, self.text_of(f"MedAssist health report  |  {NOTICE}{synthetic}"),
                  new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(2)
        self.set_text_color(0, 0, 0)

    def footer(self):
        self.set_y(-12)
        self.set_font(self.family, "", 8)
        self.set_text_color(110, 110, 110)
        r = self.report
        self.cell(0, 5, self.text_of(f"Generated {r['generated_at'][:16].replace('T', ' ')} UTC by "
                                     f"{r['generated_by']} on this Mac  |  Page {self.page_no()}/{{nb}}"),
                  align="C")
        self.set_text_color(0, 0, 0)

    # --- building blocks -----------------------------------------------------
    def heading(self, text):
        if self.get_y() > self.h - 40:
            self.add_page()
        self.ln(3)
        self.set_font(self.family, "B", 12)
        self.cell(0, 7, self.text_of(text), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_draw_color(180, 180, 180)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.ln(2)
        self.set_font(self.family, "", 9.5)

    def paragraph(self, text, size=9.5, bold=False):
        self.set_font(self.family, "B" if bold else "", size)
        self.multi_cell(0, 5, self.text_of(text), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_font(self.family, "", 9.5)

    def bullets(self, items):
        for item in items:
            self.multi_cell(0, 5, self.text_of(f"•  {item}" if self.unicode else f"-  {item}"),
                            new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    def grid(self, header, rows, widths):
        self.set_font(self.family, "", 8.5)
        with self.table(col_widths=widths, text_align="LEFT", line_height=4.6,
                        headings_style=_headings(self.family)) as table:
            for values in [header, *rows]:
                row = table.row()
                for value in values:
                    row.cell(self.text_of(value))
        self.set_font(self.family, "", 9.5)
        self.ln(1)

    def chart(self, x, y, w, h, trend):
        """A small line chart of one measurement's series, with its range and dates."""
        values = [v for _, v in trend["series"]]
        low, high = min(values), max(values)
        flat = high == low
        if flat:  # draw an unchanged series across the middle, not along the bottom edge
            low, high = low - 1, high + 1
        span = high - low
        self.set_draw_color(200, 200, 200)
        self.rect(x, y, w, h)
        self.set_font(self.family, "B", 8)
        title = f"{trend['name']} ({trend['unit']})" if trend["unit"] else trend["name"]
        self.text(x + 1.5, y + 4, self.text_of(title))
        self.set_font(self.family, "", 7)
        top, bottom, left, right = y + 7, y + h - 6, x + 12, x + w - 3
        if flat:
            self.text(x + 1.5, (top + bottom) / 2 + 1, self.text_of(_fmt(values[0])))
        else:
            self.text(x + 1.5, top + 1.5, self.text_of(_fmt(high)))
            self.text(x + 1.5, bottom + 1, self.text_of(_fmt(low)))
        self.text(left, y + h - 1.5, self.text_of(trend["series"][0][0]))
        self.text(right - 15, y + h - 1.5, self.text_of(trend["series"][-1][0]))
        step = (right - left) / max(len(values) - 1, 1)
        points = [(left + i * step, bottom - (v - low) / span * (bottom - top)) for i, v in enumerate(values)]
        self.set_draw_color(40, 90, 160)
        self.set_line_width(0.4)
        if len(points) > 1:
            self.polyline(points)
        for px, py in points[-1:]:
            self.set_fill_color(40, 90, 160)
            self.ellipse(px - 0.8, py - 0.8, 1.6, 1.6, style="F")
        # Reset colours: tables drawn later would otherwise inherit the chart's fill.
        self.set_fill_color(255, 255, 255)
        self.set_draw_color(0, 0, 0)
        self.set_line_width(0.2)
        self.set_font(self.family, "", 9.5)


def _headings(family):
    from fpdf.fonts import FontFace
    return FontFace(family=family, emphasis="BOLD", fill_color=(235, 240, 248))


def _fmt(value):
    return f"{value:g}" if isinstance(value, (int, float)) else str(value)


def render_pdf(report):
    """Return the report as PDF bytes."""
    pdf = _ReportPDF(report)
    pdf.add_page()
    p = report["patient"]

    pdf.set_font(pdf.family, "B", 16)
    pdf.multi_cell(0, 8, pdf.text_of(report["title"]), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font(pdf.family, "", 9.5)
    pdf.paragraph(f"{p['sex']}, {p['age']} years (born {p['birth_date']})  ·  Period {report['period']['from']} "
                  f"to {report['period']['to']}  ·  Prepared by {report['generated_by']} "
                  f"({ROLE_NAMES.get(report['generated_by_role'], report['generated_by_role'])})")
    if p["synthetic"]:
        pdf.paragraph("Synthetic test record (generated by Synthea): not a real person.", bold=True)
    if p["notes"]:
        pdf.paragraph(f"Record notes: {p['notes']}")

    review = report.get("ai_review")
    if review:
        pdf.heading("AI review of the record")
        pdf.paragraph(f"Generated by the local model ({review.get('model', '')}) on this Mac. {NOTICE}", size=8)
        pdf.paragraph(review["summary"])
        for title, key in (("Trends", "trends"), ("Needs attention", "concerns"),
                           ("Follow-up to consider", "suggested_follow_up"),
                           ("Rehabilitation and exercise to discuss", "rehabilitation_and_exercise")):
            if review.get(key):
                pdf.paragraph(title, bold=True)
                pdf.bullets(review[key])

    pdf.heading("Conditions")
    if report["active_conditions"]:
        pdf.bullets(f"{c['name']} (since {c['since']})" for c in report["active_conditions"])
    else:
        pdf.paragraph("No active conditions recorded.")
    if report["resolved_conditions"]:
        pdf.paragraph("Resolved during the period:", bold=True)
        pdf.bullets(f"{c['name']} ({c['onset']} to {c['resolved']})" for c in report["resolved_conditions"])

    if report["follow_ups"]:
        pdf.heading("Upcoming follow-ups")
        pdf.bullets(f"{f['date']}: {f['title']} ({f['author']})" for f in report["follow_ups"])

    pdf.heading("Measurements")
    if report["vitals"]:
        pdf.grid(["Measurement", "Latest", "Date", "Change", "Range", "Readings"],
                 [[v["name"], f"{_fmt(v['latest'])} {v['unit']}", v["latest_at"],
                   f"{v['change']:+g}" if v["count"] > 1 else "", f"{_fmt(v['min'])}–{_fmt(v['max'])}"
                   if pdf.unicode else f"{_fmt(v['min'])}-{_fmt(v['max'])}", v["count"]]
                  for v in report["vitals"]],
                 (55, 28, 22, 18, 30, 17))
        charted = [v for v in report["vitals"] if v["count"] > 1][:MAX_CHARTS]
        w, h, gap = 88, 38, 4
        for i, trend in enumerate(charted):
            if i % 2 == 0:
                if pdf.get_y() + h > pdf.h - 20:
                    pdf.add_page()
                y = pdf.get_y()
            pdf.chart(pdf.l_margin + (i % 2) * (w + gap), y, w, h, trend)
            if i % 2 == 1 or i == len(charted) - 1:
                pdf.set_y(y + h + gap)
    else:
        pdf.paragraph("No measurements in this period.")

    if report["symptoms"]:
        pdf.heading("Symptom timeline")
        pdf.grid(["Date", "Symptom", "Severity"],
                 [[s["date"], s["description"], s["severity"]] for s in report["symptoms"]], (22, 133, 25))

    pdf.heading("Visits")
    if report["visits"]:
        visits = report["visits"][:MAX_VISITS]
        pdf.grid(["Date", "Type", "Reason"], [[v["date"], v["type"], v["reason"]] for v in visits], (22, 28, 130))
        if len(report["visits"]) > MAX_VISITS:
            pdf.paragraph(f"…and {len(report['visits']) - MAX_VISITS} earlier visits in the period."
                          if pdf.unicode else f"...and {len(report['visits']) - MAX_VISITS} earlier visits.")
    else:
        pdf.paragraph("No visits in this period.")

    if report["notes"]:
        pdf.heading("Clinical notes")
        for n in report["notes"]:
            amended = ", amended" if n["amended"] else ""
            follow = f", follow-up {n['follow_up']}" if n["follow_up"] else ""
            pdf.paragraph(f"{n['date']}  {n['kind']}: {n['title']}", bold=True)
            pdf.paragraph(f"By {n['author']} ({ROLE_NAMES.get(n['role'], n['role'])}{amended}{follow})", size=8)
            pdf.paragraph(n["body"])
            pdf.ln(1)

    if report["assessments"]:
        pdf.heading("Decision-support assessments")
        for a in report["assessments"]:
            pdf.paragraph(f"{a['created_at'][:10]} by {a['created_by']}: {a['presentation']}", bold=True)
            for flag in a["rule_flags"] + a["red_flags"]:
                pdf.paragraph(f"Warning: {flag}", bold=True)
            if a["summary"]:
                pdf.paragraph(a["summary"])
            if a["conditions"]:
                pdf.bullets(f"{c['name']} ({c['likelihood']})"
                            + (" [" + ", ".join(str(n) for n in c["sources"]) + "]" if c["sources"] else "")
                            for c in a["conditions"])
            if a["sources"]:
                pdf.paragraph("Literature:", size=8, bold=True)
                for s in a["sources"]:
                    pdf.paragraph(f"[{s['number']}] {s['title']}  {s['url']}", size=8)
            pdf.ln(1)

    return bytes(pdf.output())
