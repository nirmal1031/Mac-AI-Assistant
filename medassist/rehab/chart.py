"""The patient's exercise chart as a PDF, made on this Mac.

One card per exercise (picture on the left; what it's for, how to do it, how much, how to
progress and what to take care with on the right), then when to stop and get help, the
review dates and a weekly tick chart. Pictures are the library's drawings or the clinician's
own photo; an exercise with neither gets a card without a picture.
"""

import io

from fpdf.enums import XPos, YPos
from PIL import Image, ImageOps

from medassist.patients.db import age_on
from medassist.rehab import library
from medassist.rehab.plan import dose
from medassist.reports.pdf import ROLE_NAMES, MedAssistPDF

PICTURE_W = 80          # mm; a two-panel drawing is 80 x 30 mm
TEXT_X = 15 + PICTURE_W + 6
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
ACCENT = (38, 58, 92)
BODY_SIZE, LINE = 9.5, 4.6   # card text: font size (pt) and line height (mm)


def photo_png(data, max_px=1200):
    """A clinician's photo as an upright PNG no bigger than ``max_px``; None if it isn't an image."""
    try:
        image = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
        image = image.convert("RGB")
    except Exception:  # any unreadable or unsupported file: print the card without it
        return None
    image.thumbnail((max_px, max_px))
    out = io.BytesIO()
    image.save(out, format="PNG", optimize=True)
    return out.getvalue()


class _ChartPDF(MedAssistPDF):
    def __init__(self, patient, plan, prepared_by):
        super().__init__("Exercise plan")
        self.patient, self.plan, self.prepared_by = patient, plan, prepared_by

    def header(self):
        self.set_font(self.family, "", 8)
        self.set_text_color(110, 110, 110)
        synthetic = "  |  SYNTHETIC TEST DATA" if self.patient["is_synthetic"] else ""
        self.cell(0, 5, self.text_of(f"Exercise plan for {self.patient['first_name']} {self.patient['last_name']}"
                                     f"{synthetic}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(2)
        self.set_text_color(0, 0, 0)

    def footer(self):
        self.set_y(-12)
        self.set_font(self.family, "", 8)
        self.set_text_color(110, 110, 110)
        self.cell(0, 5, self.text_of(f"Prepared by {self.prepared_by['name']} "
                                     f"({ROLE_NAMES.get(self.prepared_by['role'], self.prepared_by['role'])})  |  "
                                     f"Page {self.page_no()}/{{nb}}"), align="C")
        self.set_text_color(0, 0, 0)

    # --- building blocks -----------------------------------------------------
    def heading(self, text):
        self.ln(3)
        self.set_font(self.family, "B", 12)
        self.set_text_color(*ACCENT)
        self.cell(0, 7, self.text_of(text), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_text_color(0, 0, 0)

    def bullets(self, items, x=None, w=0, size=10):
        self.set_font(self.family, "", size)
        for item in items:
            if x is not None:
                self.set_x(x)
            self.multi_cell(w, 5, self.text_of(f"•  {item}" if self.unicode else f"-  {item}"), align="L",
                            new_x=XPos.LEFT if x is not None else XPos.LMARGIN, new_y=YPos.NEXT)

    def field(self, label, text, w):
        """A bold label and its text in the right-hand column of a card."""
        self.set_x(TEXT_X)
        self.set_font(self.family, "B", 9.5)
        self.set_text_color(*ACCENT)
        self.cell(w, LINE, self.text_of(label), new_x=XPos.LEFT, new_y=YPos.NEXT)
        self.set_text_color(0, 0, 0)
        self.set_font(self.family, "", BODY_SIZE)
        self.multi_cell(w, LINE, self.text_of(text), align="L", new_x=XPos.LEFT, new_y=YPos.NEXT)

    def text_height(self, text, w):
        self.set_font(self.family, "", BODY_SIZE)
        return self.multi_cell(w, LINE, self.text_of(text), align="L", dry_run=True, output="HEIGHT")


def _card_fields(ex):
    steps = "\n".join(f"{n}. {step}" for n, step in enumerate(ex["instructions"], 1))
    fields = [("What it's for", ex["purpose"]), ("How to do it", steps), ("How much", dose(ex))]
    if ex["progression"]:
        fields.append(("Making it harder", ex["progression"]))
    if ex["cautions"]:
        fields.append(("Take care", "\n".join(ex["cautions"])))
    return fields


def _picture(ex, photos):
    """(PNG bytes, width mm, height mm) for an exercise's picture, or None."""
    png = photos.get(ex.get("photo_id")) if ex.get("photo_id") else None
    if png is None and ex.get("library_id") in library.BY_ID:
        png = library.picture(ex["library_id"], 2)
    if png is None:
        return None
    width, height = Image.open(io.BytesIO(png)).size
    w = PICTURE_W if width / height > 1.6 else PICTURE_W * 0.55   # one panel drawings and photos narrower
    h = w * height / width
    if h > 70:
        w, h = w * 70 / h, 70
    return png, w, h


def render_chart(patient, plan, prepared_by, photos=None):
    """Return the chart as PDF bytes.

    ``patient`` is the database row, ``prepared_by`` {"name", "role"} of the approving clinician,
    and ``photos`` maps a plan's photo ids to image bytes (the clinician's own photos)."""
    photos = {pid: png for pid, png in ((pid, photo_png(data)) for pid, data in (photos or {}).items()) if png}
    pdf = _ChartPDF(patient, plan, prepared_by)
    pdf.add_page()
    right_w = pdf.w - pdf.r_margin - TEXT_X

    pdf.set_font(pdf.family, "B", 18)
    pdf.set_text_color(*ACCENT)
    pdf.cell(0, 10, pdf.text_of("Your exercise plan"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_text_color(0, 0, 0)
    pdf.set_font(pdf.family, "", 10)
    born = patient["birth_date"]
    reviews = ", ".join(plan["review_dates"]) or "as arranged"
    pdf.multi_cell(0, 5, pdf.text_of(
        f"For {patient['first_name']} {patient['last_name']} (born {born}, {age_on(born)} years)\n"
        f"From {plan['start_date']} for {plan['weeks']} weeks. Reviews: {reviews}.\n"
        f"Prepared by {prepared_by['name']}."), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    if plan["goals"]:
        pdf.heading("Your goals")
        pdf.bullets(plan["goals"])

    pdf.heading("Your exercises")
    for n, ex in enumerate(plan["exercises"], 1):
        picture = _picture(ex, photos)
        fields = _card_fields(ex)
        text_h = 7 + sum(LINE + pdf.text_height(text, right_w) for _, text in fields)
        need = max(text_h, 7 + (picture[2] if picture else 0)) + 6
        if pdf.get_y() + need > pdf.page_break_trigger:
            pdf.add_page()
        top = pdf.get_y() + 1
        pdf.set_draw_color(205, 212, 224)
        pdf.line(pdf.l_margin, top - 1, pdf.w - pdf.r_margin, top - 1)
        pdf.set_draw_color(0, 0, 0)
        pdf.set_xy(pdf.l_margin, top + 1)
        pdf.set_font(pdf.family, "B", 12.5)
        pdf.cell(0, 7, pdf.text_of(f"{n}. {ex['name']}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        body = pdf.get_y()
        if picture:
            png, w, h = picture
            pdf.image(io.BytesIO(png), x=pdf.l_margin, y=body + 1, w=w, h=h)
        else:
            pdf.set_xy(pdf.l_margin, body + 1)
            pdf.set_font(pdf.family, "", 8.5)
            pdf.set_text_color(130, 130, 130)
            pdf.multi_cell(PICTURE_W, 4.5, pdf.text_of("Your clinician will show you this exercise."),
                           new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            pdf.set_text_color(0, 0, 0)
        pdf.set_y(body)
        for label, text in fields:
            pdf.field(label, text, right_w)
        pdf.set_y(max(pdf.get_y(), body + 1 + (picture[2] if picture else 10)) + 4)

    if pdf.get_y() + 40 > pdf.page_break_trigger:
        pdf.add_page()
    pdf.heading("Stop and contact your clinician or a doctor if you have")
    pdf.bullets(plan["stop_signs"])
    pdf.set_font(pdf.family, "", 9)
    pdf.multi_cell(0, 5, pdf.text_of("In an emergency, call emergency services."),
                   new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    # A week of ticks: one row per exercise.
    rows = len(plan["exercises"])
    if pdf.get_y() + 30 + 8 * rows > pdf.page_break_trigger:
        pdf.add_page()
    pdf.heading("Weekly tick chart")
    pdf.set_font(pdf.family, "", 9)
    pdf.multi_cell(0, 5, pdf.text_of("Tick each day you do the exercise. Bring it to your reviews."),
                   new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    name_w = pdf.w - pdf.l_margin - pdf.r_margin - 7 * 13
    pdf.set_font(pdf.family, "B", 9)
    pdf.set_fill_color(235, 240, 248)
    pdf.cell(name_w, 7, pdf.text_of("Exercise"), border=1, fill=True)
    for day in DAYS:
        pdf.cell(13, 7, day, border=1, align="C", fill=True)
    pdf.ln()
    pdf.set_font(pdf.family, "", 9)
    for n, ex in enumerate(plan["exercises"], 1):
        label = f"{n}. {ex['name']}"
        while pdf.get_string_width(pdf.text_of(label)) > name_w - 3 and len(label) > 8:
            label = label[:-2].rstrip() + "…" if pdf.unicode else label[:-4].rstrip() + "..."
        pdf.cell(name_w, 8, pdf.text_of(label), border=1)
        for _ in DAYS:
            pdf.cell(13, 8, "", border=1)
        pdf.ln()
    pdf.set_fill_color(255, 255, 255)
    if plan.get("model"):
        pdf.ln(3)
        pdf.set_font(pdf.family, "", 7.5)
        pdf.set_text_color(120, 120, 120)
        pdf.multi_cell(0, 4, pdf.text_of("Drafted with the help of a local AI model on your clinician's computer, "
                                         "then reviewed and approved by your clinician."),
                       new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.set_text_color(0, 0, 0)
    return bytes(pdf.output())
