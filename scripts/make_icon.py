"""Draw MedAssist's app icon: a doctor wearing a stethoscope, on a rounded square.

Drawn with Pillow (no image service), at 4x and scaled down for smooth edges. Writes
medassist/ui/assets/icon.png (the browser tab icon) and, on macOS, assets/MedAssist.icns
(the app's Dock and Finder icon, used by build_app.py). Run: python scripts/make_icon.py
"""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
PNG = ROOT / "medassist" / "ui" / "assets" / "icon.png"
ICNS = ROOT / "assets" / "MedAssist.icns"

S = 4                     # supersampling
N = 1024 * S              # canvas
INSET = 100 * S           # macOS icons leave a margin around the rounded square
RADIUS = 185 * S
TOP, BOTTOM = (43, 181, 201), (21, 92, 180)     # teal to blue
COAT, SHIRT, LAPEL, NECK = (255, 255, 255), (16, 56, 110), (205, 225, 240), (226, 238, 248)
TUBE, METAL = (14, 36, 72), (214, 222, 232)


def px(*values):
    return [v * S for v in values]


def bezier(points, steps=60):
    """Points along a cubic Bezier curve, for smooth tubing."""
    (x0, y0), (x1, y1), (x2, y2), (x3, y3) = points
    out = []
    for i in range(steps + 1):
        t = i / steps
        a, b, c, e = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t ** 2, t ** 3
        out.append((a * x0 + b * x1 + c * x2 + e * x3, a * y0 + b * y1 + c * y2 + e * y3))
    return out


def background():
    gradient = Image.new("RGB", (N, N))
    draw = ImageDraw.Draw(gradient)
    for y in range(N):
        t = min(max((y - INSET) / (N - 2 * INSET), 0), 1)
        draw.line([(0, y), (N, y)], fill=tuple(round(a + (b - a) * t) for a, b in zip(TOP, BOTTOM)))
    mask = Image.new("L", (N, N), 0)
    ImageDraw.Draw(mask).rounded_rectangle([INSET, INSET, N - INSET, N - INSET], RADIUS, fill=255)
    return gradient, mask


def doctor(mask):
    layer = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    # White coat: shoulders running off the bottom of the square.
    d.rounded_rectangle(px(232, 596, 792, 1180), 230 * S, fill=COAT)
    # Shirt and collar in the coat's V-neck.
    d.polygon(px(446, 606, 578, 606, 512, 770), fill=SHIRT)
    d.polygon(px(446, 606, 476, 606, 512, 704, 486, 718), fill=LAPEL)
    d.polygon(px(578, 606, 548, 606, 512, 704, 538, 718), fill=LAPEL)
    d.line(px(512, 770, 512, 924), fill=LAPEL, width=6 * S)                  # coat opening
    # Neck (lightly shaded, so it doesn't merge with the head) and a round head.
    d.rounded_rectangle(px(474, 500, 550, 614), 26 * S, fill=NECK)
    d.ellipse(px(396, 290, 628, 522), fill=COAT)
    # Stethoscope: tubes from both sides of the neck join into one, down to the chest piece.
    tube = 22 * S
    for points in (((454, 600), (414, 700), (440, 808), (512, 836)),
                   ((570, 600), (610, 700), (584, 808), (512, 836)),
                   ((512, 836), (548, 910), (672, 906), (668, 782))):
        # A run of overlapping discs draws a smooth, round-ended stroke (lines notch at joins).
        r = tube // 2
        for x, y in bezier(points, steps=400):
            d.ellipse([x * S - r, y * S - r, x * S + r, y * S + r], fill=TUBE)
    d.ellipse(px(616, 680, 720, 784), fill=METAL, outline=TUBE, width=14 * S)  # chest piece
    d.ellipse(px(646, 710, 690, 754), fill=TUBE)
    # Red cross on the coat pocket.
    d.rounded_rectangle(px(316, 772, 404, 800), 6 * S, fill=(226, 59, 59))
    d.rounded_rectangle(px(346, 742, 374, 830), 6 * S, fill=(226, 59, 59))
    layer.putalpha(Image.composite(layer.getchannel("A"), Image.new("L", (N, N), 0), mask))
    return layer


def draw_icon():
    gradient, mask = background()
    shadow = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle([INSET, INSET + 12 * S, N - INSET, N - INSET + 12 * S], RADIUS,
                                             fill=(0, 0, 0, 90))
    icon = shadow.filter(ImageFilter.GaussianBlur(18 * S))
    icon.paste(gradient, (0, 0), mask)
    icon.alpha_composite(doctor(mask))
    return icon.resize((1024, 1024), Image.LANCZOS)


def write_icns(icon):
    with tempfile.TemporaryDirectory() as tmp:
        iconset = Path(tmp) / "MedAssist.iconset"
        iconset.mkdir()
        for size in (16, 32, 128, 256, 512):
            icon.resize((size, size), Image.LANCZOS).save(iconset / f"icon_{size}x{size}.png")
            icon.resize((size * 2, size * 2), Image.LANCZOS).save(iconset / f"icon_{size}x{size}@2x.png")
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(ICNS)], check=True)


if __name__ == "__main__":
    image = draw_icon()
    PNG.parent.mkdir(parents=True, exist_ok=True)
    image.save(PNG, optimize=True)
    print(f"wrote {PNG.relative_to(ROOT)}")
    if sys.platform == "darwin" and shutil.which("iconutil"):
        ICNS.parent.mkdir(exist_ok=True)
        write_icns(image)
        print(f"wrote {ICNS.relative_to(ROOT)}")
