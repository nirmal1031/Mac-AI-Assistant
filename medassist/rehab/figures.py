"""Exercise illustrations: stick figures drawn on this Mac, never fetched or generated online.

A pose is described by absolute segment angles in degrees (0 = pointing right, 90 = up,
-90 = down), and forward kinematics turns it into joint positions. Two views:

- "side": the figure is seen from its side; the far arm and leg are drawn lighter.
- "front": the figure faces the viewer, with shoulders and hips apart, for movements to the
  side (side leg raises, lateral raises).

An exercise is drawn as two panels, "Start" and "Finish", at the same scale, with a faint
copy of the start pose and an arrow on the joint that moves. A held position (a stretch, a
plank) is one "Hold" panel. ``render_png`` returns PNG bytes used by both the page and the
PDF chart.
"""

import io
import math
from dataclasses import dataclass, field

from PIL import Image, ImageDraw, ImageFont

# Segment lengths, in units where a standing adult is about 1.0 tall.
TRUNK, NECK, HEAD_R = 0.30, 0.035, 0.062
UPPER_ARM, FOREARM = 0.165, 0.15
THIGH, SHIN, FOOT = 0.245, 0.235, 0.075
SHOULDER_HALF, HIP_HALF = 0.085, 0.055  # front view only
GROUND = 0.015                     # ankle height with the foot flat on the floor
STAND_HIP = (0.0, THIGH + SHIN + GROUND)
SEAT = 0.26                        # chair seat height (about a quarter of standing height)

INK = (38, 58, 92)
FAR = (150, 166, 190)
GHOST = (214, 220, 230)
ARROW = (226, 118, 28)
PROP = (168, 174, 184)
BAND = (96, 160, 110)
PROP_FILL = (236, 238, 242)
LABEL = (90, 98, 112)


def _dir(angle):
    a = math.radians(angle)
    return math.cos(a), math.sin(a)


def _add(p, angle, length):
    dx, dy = _dir(angle)
    return p[0] + dx * length, p[1] + dy * length


def _ik(base, target, a, b, flip):
    """Angles (upper, lower) of a two-segment limb from ``base`` reaching ``target``."""
    dx, dy = target[0] - base[0], target[1] - base[1]
    d = min(max(math.hypot(dx, dy), abs(a - b) + 1e-6), a + b - 1e-6)
    theta = math.atan2(dy, dx)
    phi = math.acos((a * a + d * d - b * b) / (2 * a * d))
    upper = theta - phi if flip else theta + phi
    mid = (base[0] + a * math.cos(upper), base[1] + a * math.sin(upper))
    lower = math.atan2(target[1] - mid[1], target[0] - mid[0])
    return math.degrees(upper), math.degrees(lower)


@dataclass
class Pose:
    """One body position. Arms are (upper arm, forearm) angles, legs (thigh, shin, foot).

    Instead of angles, a hand or ankle can be aimed at a point (``hand_r_at``, ``foot_r_at``);
    the elbow or knee bends to whichever side ``flip_*`` picks. ``fix`` = (joint, x, y) moves
    the whole pose so that joint lands there, e.g. ("ankle_r", 0, 0.015) keeps a foot on the floor.
    ``spine_curve`` bows the back to the left of the line from pelvis to neck, as a share of
    its length: on all fours facing left that is a sag towards the floor, negative a hump.
    ``head_shift`` moves the head, e.g. back for a chin tuck."""
    view: str = "side"
    hip: tuple = STAND_HIP
    trunk: float = 90
    head: float = None          # neck and head direction; defaults to the trunk's
    face: float = None          # side view: which way the nose points; defaults to "forward"
    arm_r: tuple = (-90, -90)
    arm_l: tuple = None         # defaults to arm_r
    leg_r: tuple = (-90, -90, 0)
    leg_l: tuple = None         # defaults to leg_r
    hand_r: str = ""            # "weight" drawn at the hand
    hand_l: str = ""
    hand_r_at: tuple = None
    hand_l_at: tuple = None
    foot_r_at: tuple = None
    foot_l_at: tuple = None
    flip_arm_r: bool = False
    flip_arm_l: bool = False
    flip_leg_r: bool = False
    flip_leg_l: bool = False
    fix: tuple = None
    spine_curve: float = 0.0
    head_shift: tuple = (0.0, 0.0)

    def joints(self):
        if not self.fix:
            return self._joints(self.hip)
        # Move the body so the fixed joint lands on its spot, then place it again from there, so
        # hands and feet aimed at points (a chair, the floor) still reach them.
        name, x, y = self.fix
        where = self._joints(self.hip)[name]
        return self._joints((self.hip[0] + x - where[0], self.hip[1] + y - where[1]))

    def _joints(self, hip):
        """Joint positions: shoulder_r/l, elbow_r/l, hand_r/l, hip_r/l, knee_r/l, ankle_r/l, toe_r/l, head."""
        j = {"pelvis": hip}
        shoulder = _add(hip, self.trunk, TRUNK)
        j["neck"] = shoulder
        head_angle = self.trunk if self.head is None else self.head
        # The middle of the back, where a curved spine bulges most (an arrow target).
        length = math.hypot(shoulder[0] - hip[0], shoulder[1] - hip[1])
        nx, ny = _dir(self.trunk + 90)
        j["back"] = ((hip[0] + shoulder[0]) / 2 + nx * self.spine_curve * length,
                     (hip[1] + shoulder[1]) / 2 + ny * self.spine_curve * length)
        head = _add(_add(shoulder, head_angle, NECK), head_angle, HEAD_R)
        j["head"] = (head[0] + self.head_shift[0], head[1] + self.head_shift[1])
        j["neck_top"] = (j["head"][0] - math.cos(math.radians(head_angle)) * HEAD_R,
                         j["head"][1] - math.sin(math.radians(head_angle)) * HEAD_R)
        j["head_angle"] = head_angle
        if self.view == "front":
            px, py = _dir(self.trunk - 90)
            offsets = {"r": 1, "l": -1}
            for side, sign in offsets.items():
                j[f"shoulder_{side}"] = (shoulder[0] + sign * px * SHOULDER_HALF, shoulder[1] + sign * py * SHOULDER_HALF)
                j[f"hip_{side}"] = (hip[0] + sign * px * HIP_HALF, hip[1] + sign * py * HIP_HALF)
        else:
            for side in ("r", "l"):
                j[f"shoulder_{side}"], j[f"hip_{side}"] = shoulder, hip
        for side in ("r", "l"):
            arm, leg = self._limb("arm", side), self._limb("leg", side)
            upper, fore = arm["angles"]
            if arm["at"]:
                upper, fore = _ik(j[f"shoulder_{side}"], arm["at"], UPPER_ARM, FOREARM, arm["flip"])
            j[f"elbow_{side}"] = _add(j[f"shoulder_{side}"], upper, UPPER_ARM)
            j[f"hand_{side}"] = _add(j[f"elbow_{side}"], fore, FOREARM)
            thigh, shin, foot = leg["angles"]
            if leg["at"]:
                thigh, shin = _ik(j[f"hip_{side}"], leg["at"], THIGH, SHIN, leg["flip"])
            j[f"knee_{side}"] = _add(j[f"hip_{side}"], thigh, THIGH)
            j[f"ankle_{side}"] = _add(j[f"knee_{side}"], shin, SHIN)
            j[f"toe_{side}"] = _add(j[f"ankle_{side}"], foot, FOOT if self.view == "side" else FOOT * 0.6)
        return j

    def _limb(self, kind, side):
        """Angles, target and bend side of one limb. In the side view, a far limb with nothing
        of its own set copies the near one (the far arm or leg is usually hidden behind it)."""
        part = "hand" if kind == "arm" else "foot"
        own = (getattr(self, f"{kind}_{side}"), getattr(self, f"{part}_{side}_at"))
        if side == "l" and own == (None, None):
            side = "r"
        return {"angles": getattr(self, f"{kind}_{side}") or getattr(self, f"{kind}_r"),
                "at": getattr(self, f"{part}_{side}_at"),
                "flip": getattr(self, f"flip_{kind}_{side}")}

    def points(self):
        j = self.joints()
        pts = [v for k, v in j.items() if k not in ("head_angle", "neck_top")]
        x, y = j["head"]
        pts += [(x - HEAD_R, y - HEAD_R), (x + HEAD_R, y + HEAD_R)]
        return pts


@dataclass
class Figure:
    """What an exercise illustration shows."""
    start: Pose
    end: Pose = None            # None: a held position, one "Hold" panel
    moves: tuple = ()           # joints that get an arrow from start to finish, e.g. ("ankle_r",), or
    #                             (joint, dx, dy) to draw that arrow shifted off the body
    props: tuple = ()           # ("floor",), ("chair", x), ("wall", x), ("step", x, w, h), ("ball", x, y, r),
    #                             ("bench", x0, x1, h), ("band", anchor_x, anchor_y, "hand_r"), ("roll", x, y, r)
    floor: bool = True
    labels: tuple = field(default=("Start", "Finish"))


# --- Drawing --------------------------------------------------------------------
SS = 3              # supersampling, for smooth lines
PANEL_W, PANEL_H = 330, 250


def _font(size):
    return ImageFont.load_default(size=size * SS)


def _bounds(figure):
    pts = list(figure.start.points()) + (list(figure.end.points()) if figure.end else [])
    for prop in figure.props:
        kind = prop[0]
        if kind == "chair":
            x = prop[1]
            pts += [(x - 0.2, 0), (x + 0.18, SEAT + 0.30)]
        elif kind == "wall":
            pts += [(prop[1], 0), (prop[1], 1.0)]
        elif kind == "step":
            x, w, h = prop[1:4]
            pts += [(x, 0), (x + w, h)]
        elif kind in ("ball", "roll"):
            x, y, r = prop[1:4]
            pts += [(x - r, y - r), (x + r, y + r)]
        elif kind == "bench":
            x0, x1, h = prop[1:4]
            pts += [(x0, 0), (x1, h)]
        elif kind == "band":
            pts += [(prop[1], prop[2])]
    if figure.floor:
        pts.append((min(p[0] for p in pts), 0.0))
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


class _Canvas:
    def __init__(self, image, bounds, origin_x):
        self.draw = ImageDraw.Draw(image)
        x0, y0, x1, y1 = bounds
        pad, top = 26 * SS, 40 * SS
        avail_w, avail_h = PANEL_W * SS - 2 * pad, PANEL_H * SS - top - pad
        self.scale = min(avail_w / max(x1 - x0, 0.3), avail_h / max(y1 - y0, 0.3))
        used_w, used_h = (x1 - x0) * self.scale, (y1 - y0) * self.scale
        self.ox = origin_x + pad + (avail_w - used_w) / 2 - x0 * self.scale
        self.oy = top + avail_h - (avail_h - used_h) / 2 + y0 * self.scale
        self.panel_x = origin_x

    def xy(self, p):
        return self.ox + p[0] * self.scale, self.oy - p[1] * self.scale

    def line(self, a, b, color, width):
        w = int(width * SS)
        pa, pb = self.xy(a), self.xy(b)
        self.draw.line([pa, pb], fill=color, width=w)
        for p in (pa, pb):  # round ends
            self.draw.ellipse([p[0] - w / 2, p[1] - w / 2, p[0] + w / 2, p[1] + w / 2], fill=color)

    def circle(self, c, r, outline, width, fill=None):
        x, y = self.xy(c)
        rr = r * self.scale
        self.draw.ellipse([x - rr, y - rr, x + rr, y + rr], outline=outline, width=int(width * SS), fill=fill)

    def rect(self, x0, y0, x1, y1, outline, fill):
        a, b = self.xy((x0, y1)), self.xy((x1, y0))
        self.draw.rectangle([a, b], outline=outline, fill=fill, width=int(2 * SS))


def _draw_pose(c, pose, color, far_color, width=7):
    j = pose.joints()
    limbs = [("shoulder", "elbow"), ("elbow", "hand"), ("hip", "knee"), ("knee", "ankle"), ("ankle", "toe")]
    far, near = ("l", "r")
    if pose.view == "side":
        for a, b in limbs:
            c.line(j[f"{a}_{far}"], j[f"{b}_{far}"], far_color, width)
    if pose.spine_curve:
        _curve(c, j["pelvis"], j["neck"], pose.spine_curve, color, width + 1)
    else:
        c.line(j["pelvis"], j["neck"], color, width + 1)
    if pose.view == "front":
        c.line(j["shoulder_l"], j["shoulder_r"], color, width)
        c.line(j["hip_l"], j["hip_r"], color, width)
        sides = ("l", "r")
    else:
        sides = (near,)
    for side in sides:
        for a, b in limbs:
            c.line(j[f"{a}_{side}"], j[f"{b}_{side}"], color, width)
    c.line(j["neck"], j["neck_top"], color, width)
    c.circle(j["head"], HEAD_R, color, width * 0.8, fill=(255, 255, 255))
    if pose.view == "side":  # a short nose tick shows which way the person faces
        face = pose.face if pose.face is not None else j["head_angle"] - 90
        c.line(_add(j["head"], face, HEAD_R * 0.75), _add(j["head"], face, HEAD_R * 1.35), color, width * 0.7)
    for side in ("r", "l"):
        item = getattr(pose, f"hand_{side}")
        if item == "weight" and (pose.view == "front" or side == near):
            h = j[f"hand_{side}"]
            c.line(_add(h, 0, -0.03), _add(h, 0, 0.03), color, width * 1.6)


def _curve(c, a, b, bulge, color, width):
    """A bowed line from a to b; ``bulge`` is the sideways offset as a share of the length."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    nx, ny = -dy / length, dx / length
    ctrl = ((a[0] + b[0]) / 2 + nx * bulge * length * 2, (a[1] + b[1]) / 2 + ny * bulge * length * 2)
    pts = [c.xy(((1 - t) ** 2 * a[0] + 2 * (1 - t) * t * ctrl[0] + t ** 2 * b[0],
                 (1 - t) ** 2 * a[1] + 2 * (1 - t) * t * ctrl[1] + t ** 2 * b[1])) for t in [i / 20 for i in range(21)]]
    w = int(width * SS)
    c.draw.line(pts, fill=color, width=w, joint="curve")
    for p in (pts[0], pts[-1]):
        c.draw.ellipse([p[0] - w / 2, p[1] - w / 2, p[0] + w / 2, p[1] + w / 2], fill=color)


def _draw_props(c, figure, bounds):
    for prop in figure.props:
        kind = prop[0]
        if kind == "chair":
            x = prop[1]
            c.line((x - 0.17, SEAT), (x + 0.12, SEAT), PROP, 6)
            c.line((x - 0.15, SEAT), (x - 0.15, 0.0), PROP, 5)
            c.line((x + 0.10, SEAT), (x + 0.10, 0.0), PROP, 5)
            c.line((x - 0.17, SEAT), (x - 0.17, SEAT + 0.30), PROP, 5)
        elif kind == "wall":
            c.line((prop[1], 0.0), (prop[1], 1.02), PROP, 7)
        elif kind == "step":
            x, w, h = prop[1:4]
            c.rect(x, 0, x + w, h, PROP, PROP_FILL)
        elif kind == "bench":
            x0, x1, h = prop[1:4]
            c.rect(x0, h - 0.04, x1, h, PROP, PROP_FILL)
            c.line((x0 + 0.04, h - 0.04), (x0 + 0.04, 0), PROP, 5)
            c.line((x1 - 0.04, h - 0.04), (x1 - 0.04, 0), PROP, 5)
        elif kind in ("ball", "roll"):
            x, y, r = prop[1:4]
            c.circle((x, y), r, PROP, 2.5, fill=PROP_FILL)
    if figure.floor:
        x0, _, x1, _ = bounds
        c.line((x0 - 0.08, -0.008), (x1 + 0.08, -0.008), PROP, 3)


def _draw_bands(c, figure, pose):
    j = pose.joints()
    for prop in figure.props:
        if prop[0] == "band":
            c.line((prop[1], prop[2]), j[prop[3]], BAND, 3)
            c.circle((prop[1], prop[2]), 0.012, PROP, 2, fill=PROP)


def _arrowhead(c, tail, tip):
    ang = math.atan2(tip[1] - tail[1], tip[0] - tail[0])
    size = 11 * SS
    c.draw.polygon([(tip[0] + math.cos(ang) * 3 * SS, tip[1] + math.sin(ang) * 3 * SS),
                    (tip[0] - math.cos(ang - 0.45) * size, tip[1] - math.sin(ang - 0.45) * size),
                    (tip[0] - math.cos(ang + 0.45) * size, tip[1] - math.sin(ang + 0.45) * size)], fill=ARROW)


def _arrow(c, a, b):
    """A curved arrow from a to b, bending away from the body; a short straight one for small moves."""
    pa, pb = c.xy(a), c.xy(b)
    dx, dy = pb[0] - pa[0], pb[1] - pa[1]
    dist = math.hypot(dx, dy)
    if dist < 1:
        return
    short = 34 * SS
    if dist < short:  # a small move (a chin tuck, a pelvic tilt): stretch the arrow so it's visible
        ux, uy = dx / dist, dy / dist
        mx, my = (pa[0] + pb[0]) / 2, (pa[1] + pb[1]) / 2
        tail, tip = (mx - ux * short / 2, my - uy * short / 2), (mx + ux * short / 2, my + uy * short / 2)
        c.draw.line([tail, tip], fill=ARROW, width=int(3.5 * SS))
        _arrowhead(c, tail, tip)
        return
    nx, ny = -dy / dist, dx / dist
    ctrl = ((pa[0] + pb[0]) / 2 + nx * dist * 0.28, (pa[1] + pb[1]) / 2 + ny * dist * 0.28)
    pts = []
    for i in range(25):
        t = i / 24
        pts.append(((1 - t) ** 2 * pa[0] + 2 * (1 - t) * t * ctrl[0] + t ** 2 * pb[0],
                    (1 - t) ** 2 * pa[1] + 2 * (1 - t) * t * ctrl[1] + t ** 2 * pb[1]))
    # Stop short of the joint so the arrowhead doesn't cover it.
    pts = pts[2:-2]
    c.draw.line(pts, fill=ARROW, width=int(3.5 * SS), joint="curve")
    _arrowhead(c, pts[-2], pts[-1])


def render_png(figure, scale=1):
    """PNG bytes of the exercise's illustration: Start and Finish panels, or one Hold panel, each
    330 x 250 pixels times ``scale`` (2 for print)."""
    panels = 2 if figure.end else 1
    image = Image.new("RGB", (PANEL_W * SS * panels, PANEL_H * SS), (255, 255, 255))
    bounds = _bounds(figure)
    labels = figure.labels if figure.end else ("Hold",)
    font = _font(17)
    for i in range(panels):
        c = _Canvas(image, bounds, PANEL_W * SS * i)
        _draw_props(c, figure, bounds)
        if i == 1:
            _draw_pose(c, figure.start, GHOST, GHOST)
            pose = figure.end
        else:
            pose = figure.start
        _draw_bands(c, figure, pose)
        _draw_pose(c, pose, INK, FAR)
        if i == 1:
            for move in figure.moves:
                joint, dx, dy = (move, 0.0, 0.0) if isinstance(move, str) else move
                a, b = figure.start.joints()[joint], figure.end.joints()[joint]
                _arrow(c, (a[0] + dx, a[1] + dy), (b[0] + dx, b[1] + dy))
        c.draw.text((c.panel_x + 14 * SS, 10 * SS), labels[i], fill=LABEL, font=font)
        if i == 1:  # a thin divider between the panels
            c.draw.line([(c.panel_x, 18 * SS), (c.panel_x, PANEL_H * SS - 18 * SS)], fill=(225, 228, 234), width=SS)
    out = image.resize((round(PANEL_W * panels * scale), round(PANEL_H * scale)), Image.LANCZOS)
    buffer = io.BytesIO()
    out.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()
