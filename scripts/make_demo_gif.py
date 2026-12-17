"""Draw docs/demo.gif. Everything in it is synthetic: shapes, waveform and findings.

Usage: python scripts/make_demo_gif.py   (needs Pillow)
"""

from __future__ import annotations

import math
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).parent.parent / "docs" / "demo.gif"
W, H, SCALE = 920, 500, 2
DURATION = 38.0
SWEEP, SYNC = 88, 16  # frames

PAGE, PANEL, RAISED, LINE = "#101112", "#191919", "#26272a", "#303134"
INK, INK2, INK3 = "#efefef", "#a9a9a9", "#6f7276"
RISK, SOUND, SHOT = "#e76624", "#00a888", "#4a4c50"
TONE = {"high": "#dc3c3d", "medium": "#fbb315", "pass": "#0aac23"}

FINDINGS = [  # shown when the playhead reaches `at`
    (1.8, "00:01.8", "HOOK CONTRAST OK", "Turns on \u201cbut\u201d", "pass"),
    (3.1, "00:03.1", "VALUE ON TIME", "First number inside 4 s", "pass"),
    (4.2, "00:04.2", "DEAD AIR 0.6s", "Ripple-delete the gap", "medium"),
    (14.0, "00:14.0", "RE-HOOK NEEDED", "Tease the result here", "medium"),
    (21.4, "00:21.4", "STATIC HOLD 4.1s", "Cut away or push in", "high"),
    (37.4, "whole clip", "-14.1 LUFS PASS", "Target is -14 LUFS", "pass"),
]
CUTS = [
    0, 2.0, 3.6, 6.1, 8.4, 10.2, 12.8, 14.9, 17.0, 19.3, 21.4, 25.5, 27.6, 29.4, 32.0, 34.1, 36.2,
    DURATION,
]
BARS = [  # (title, final score, time it starts to fill, time it is done)
    ("Hook structure", 96, 0.3, 5),
    ("Speed to value", 100, 2, 6),
    ("Lock-in, re-hooks", 64, 5, 28),
    ("Visual pacing", 71, 0.5, 36),
    ("Dead air", 82, 1, 36),
    ("Pace and clarity", 90, 1, 34),
]
FINAL = 82
SCENES = ["#2b5d8a", "#8a5a2b", "#2f6f62", "#7a3f56", "#55608f", "#6d6a35"]

FONT_FILES = {
    "display": ["bahnschrift.ttf", "DIN Alternate Bold.ttf", "DejaVuSans-Bold.ttf"],
    "body": ["segoeui.ttf", "HelveticaNeue.ttc", "DejaVuSans.ttf"],
    "mono": ["CascadiaMono.ttf", "Menlo.ttc", "DejaVuSansMono.ttf"],
}
_cache: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}


def font(kind: str, size: int) -> ImageFont.FreeTypeFont:
    if (kind, size) not in _cache:
        for name in FONT_FILES[kind]:
            try:
                face = ImageFont.truetype(name, size * SCALE)
            except OSError:
                continue
            if name == "bahnschrift.ttf":
                face.set_variation_by_name("SemiBold")
            _cache[kind, size] = face
            break
        else:
            raise SystemExit(f"no font found for {kind}: tried {', '.join(FONT_FILES[kind])}")
    return _cache[kind, size]


class Canvas:
    """Draw in 1x coordinates on a 2x image, which is scaled down at the end."""

    def __init__(self) -> None:
        self.image = Image.new("RGB", (W * SCALE, H * SCALE), PAGE)
        self.draw = ImageDraw.Draw(self.image)

    @staticmethod
    def up(points):
        return [(x * SCALE, y * SCALE) for x, y in points]

    def box(self, x0, y0, x1, y1, fill, radius=0, outline=None):
        self.draw.rounded_rectangle(
            [v * SCALE for v in (x0, y0, x1, y1)], radius * SCALE, fill, outline, SCALE
        )

    def line(self, points, fill, width=1.0):
        self.draw.line(self.up(points), fill, round(width * SCALE), joint="curve")

    def poly(self, points, fill):
        self.draw.polygon(self.up(points), fill)

    def text(self, x, y, text, kind, size, fill=INK, anchor="la"):
        self.draw.text((x * SCALE, y * SCALE), text, fill, font(kind, size), anchor)


def ease(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


def mix(a: str, b: str, t: float) -> str:
    pairs = zip((a[1:3], a[3:5], a[5:]), (b[1:3], b[3:5], b[5:]))
    return "#" + "".join(f"{round(int(p, 16) * (1 - t) + int(q, 16) * t):02x}" for p, q in pairs)


def icon(c: Canvas, x, y, tone):
    color = TONE[tone]
    if tone == "high":
        c.poly([(x, y - 5), (x + 5, y + 4), (x - 5, y + 4)], color)
    elif tone == "medium":
        c.poly([(x, y - 5), (x + 5, y), (x, y + 5), (x - 5, y)], color)
    else:
        c.line([(x - 4, y), (x - 1, y + 4), (x + 5, y - 4)], color, 2)


TX0, TX1 = 112, 900  # timeline track


def tx(t: float) -> float:
    return TX0 + (TX1 - TX0) * t / DURATION


def waveform() -> list[float]:
    rng = random.Random(7)
    out = []
    for i in range(int((TX1 - TX0) / 3)):
        t = i * 3 / (TX1 - TX0) * DURATION
        level = 0.45 + 0.3 * abs(math.sin(t * 2.3)) + 0.25 * rng.random()
        if 4.2 <= t <= 4.8:
            level = 0.03
        out.append(level * (0.6 if math.sin(t * 5.1) < -0.75 else 1))
    return out


WAVE = waveform()


def risk(t: float) -> float:
    value = 0.09 + 0.42 * math.exp(-t / 1.8)
    for at, end, peak in ((4.2, 4.8, 0.36), (14.0, 17.0, 0.36), (21.4, 25.5, 0.55)):
        if t >= at:
            fade = 1 if t <= end else math.exp(-(t - end) / 1.1)
            value += peak * min(1, (t - at) / 0.35) * fade
    return min(value, 0.95)


def draw_scene(c: Canvas, now: float) -> None:
    """A vertical preview made of moving shapes; the picture freezes during the static hold."""
    x0, y0, x1, y1 = 20, 58, 158, 303
    index = max(i for i, cut in enumerate(CUTS[:-1]) if cut <= now)
    base = SCENES[index % len(SCENES)]
    t = 21.4 if 21.4 <= now < 25.5 else now
    c.box(x0, y0, x1, y1, mix(base, "#000000", 0.45), 5)
    cx, cy = 89 + 26 * math.sin(t * 1.4 + index), 172 + 30 * math.cos(t * 1.1 + index * 2)
    kind = index % 3
    if kind == 0:
        for r, shade in ((44, 0.0), (28, 0.35)):
            c.draw.ellipse([(v) * SCALE for v in (cx - r, cy - r, cx + r, cy + r)],
                           mix(base, "#ffffff", shade))
    elif kind == 1:
        for k in range(4):
            top = 110 + k * 36 + 10 * math.sin(t * 2 + k)
            c.box(36 + k * 6, top, 36 + 60 + 24 * abs(math.sin(t + k)), top + 20,
                  mix(base, "#ffffff", 0.12 * k), 3)
    else:
        a = t * 0.9
        points = [(cx + 46 * math.cos(a + k * 2.094), cy + 46 * math.sin(a + k * 2.094))
                  for k in range(3)]
        c.poly(points, mix(base, "#ffffff", 0.3))
    c.box(36, 82, 142, 102, "#0d0d0d", 3)
    c.text(89, 92, "OFF BY 22 DEGREES", "display", 10, INK, "mm")
    c.text(89, 291, f"00:{now:04.1f}", "mono", 10, INK, "mm")


def frame(now: float, sync: float) -> Image.Image:
    c = Canvas()
    done = now >= DURATION

    c.text(20, 15, "framehook", "display", 19)
    c.text(124, 20, "oven-test.mp4   38.0 s   1080\u00d71920", "body", 12, INK2)
    status = "Syncing markers" if done else "Scanning"
    if sync >= 1:
        status = "Markers synced to Premiere"
    c.text(900, 20, status, "body", 12, INK if done else INK2, "ra")

    draw_scene(c, min(now, DURATION - 0.01))

    # Score and categories
    c.box(170, 58, 508, 303, PANEL, 5)
    score = round(FINAL * (0.55 * ease(now / 8) + 0.45 * min(1, now / DURATION)))
    c.text(186, 70, "Retention readiness", "body", 12, INK2)
    c.text(183, 86, str(score), "display", 66)
    width = c.draw.textlength(str(score), font("display", 66)) / SCALE
    c.text(190 + width, 131, "/100", "display", 15, INK2)
    if done:
        icon(c, 322, 126, "pass")
        c.text(334, 126, "Ready, 3 fixes to make", "display", 14, INK, "lm")
    for i, (title, value, start, end) in enumerate(BARS):
        y = 170 + i * 21
        filled = value * ease((now - start) / (end - start))
        c.text(186, y, title, "body", 11, INK2, "lm")
        c.box(300, y - 2.5, 460, y + 2.5, RAISED, 2)
        if filled > 3:
            c.box(300, y - 2.5, 300 + 160 * filled / 100, y + 2.5, INK, 2)
        c.text(492, y, str(round(filled)), "mono", 11, INK, "rm")

    # Findings
    c.box(520, 58, 900, 303, PANEL, 5)
    for i, (at, stamp, label, fix, tone) in enumerate(FINDINGS):
        age = (now - at) / 1.0
        if age < 0:
            continue
        y, fade = 68 + i * 38.5, ease(age)
        fresh = max(0.0, 1 - age / 3) if not done else 0
        c.box(527, y - 3, 893, y + 33, mix(PANEL, "#34363a", fresh), 3)
        icon(c, 542 - 8 * (1 - fade), y + 10, tone)
        c.text(558, y + 9, stamp, "mono", 11, mix(PANEL, INK2, fade), "lm")
        c.text(640, y + 9, label, "display", 14, mix(PANEL, INK, fade), "lm")
        c.text(640, y + 25, fix, "body", 11, mix(PANEL, INK2, fade), "lm")

    # Timeline
    c.box(20, 315, 900, 484, PANEL, 5)
    rows = {"Premiere": 349, "Shots": 375, "Audio": 409, "Drop-off risk": 454}
    for name, y in rows.items():
        c.text(32, y, name, "body", 11, INK2, "lm")
    for y in (333, 362, 388, 430):
        c.line([(20, y), (900, y)], LINE, 1)
    c.line([(TX0 - 8, 315), (TX0 - 8, 484)], LINE, 1)
    for second in range(0, 38, 5):
        c.line([(tx(second), 326), (tx(second), 333)], INK3, 1)
        c.text(tx(second) + 4, 323, f"00:{second:02d}", "mono", 9, INK2, "lm")

    for a, b in zip(CUTS, CUTS[1:]):
        seen = now >= a
        c.box(tx(a) + 1, 367, tx(b) - 1, 383, SHOT if seen else RAISED, 2)
        if a == 21.4 and seen:
            x = tx(a) + 4
            while x < tx(b) - 9:
                c.line([(x, 382), (x + 7, 368)], TONE["high"], 1.5)
                x += 7
    for i, level in enumerate(WAVE):
        x = TX0 + i * 3
        half = 1 + 15 * level
        c.box(x, 409 - half, x + 1.6, 409 + half, SOUND if x <= tx(now) else "#1f3f3a")

    points = [(tx(i * DURATION / 260), 480 - 44 * risk(i * DURATION / 260)) for i in range(261)]
    seen = [p for p in points if p[0] <= tx(now)]
    if len(seen) > 1:
        c.poly([(TX0, 484), *seen, (seen[-1][0], 484)], "#3b2419")
        c.line(seen, RISK, 2)

    # Markers land on the Premiere lane once the scan is finished.
    pins = [f for f in FINDINGS if f[4] != "pass"]
    for i, (at, _, label, _, tone) in enumerate(pins):
        drop = ease(sync * 1.9 - i * 0.28)
        if drop <= 0:
            continue
        x, y = tx(at), 349 - 14 * (1 - drop)
        c.poly([(x - 5, y - 8), (x + 5, y - 8), (x + 5, y + 2), (x, y + 8), (x - 5, y + 2)],
               mix(PANEL, TONE[tone], drop))
        c.text(x + 10, y, label, "display", 11, mix(PANEL, INK, drop), "lm")

    x = tx(min(now, DURATION))
    c.line([(x, 316), (x, 484)], INK, 1)
    c.poly([(x - 5, 315), (x + 5, 315), (x, 322)], INK)
    return c.image.resize((W, H), Image.LANCZOS)


def main() -> None:
    frames = [frame(DURATION * i / (SWEEP - 1), 0) for i in range(SWEEP)]
    frames += [frame(DURATION, (i + 1) / SYNC) for i in range(SYNC)]
    delays = [70] * (len(frames) - 1) + [2600]

    # One palette for every frame stops colours flickering. Key colours and their blends with the
    # panel are reserved, or the quantiser would merge the status hues.
    sample = Image.new("RGB", (W, H * 3))
    for i, index in enumerate((20, 58, len(frames) - 1)):
        sample.paste(frames[index], (0, H * i))
    keys = [*TONE.values(), RISK, SOUND, INK, INK2, PAGE, PANEL, RAISED, LINE, SHOT]
    reserved = [mix(PANEL, k, t) for k in TONE.values() for t in (0.35, 0.7)] + keys
    colors = sample.quantize(160, method=Image.Quantize.MEDIANCUT).getpalette()[: 160 * 3]
    for color in reserved:
        colors += [int(color[i : i + 2], 16) for i in (1, 3, 5)]
    palette = Image.new("P", (1, 1))
    palette.putpalette(colors + colors[:3] * (256 - len(colors) // 3))
    paletted = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f in frames]
    OUT.parent.mkdir(exist_ok=True)
    paletted[0].save(
        OUT, save_all=True, append_images=paletted[1:], duration=delays, loop=0, optimize=True
    )
    print(f"{OUT}: {len(frames)} frames, {OUT.stat().st_size / 1e6:.2f} MB")


if __name__ == "__main__":
    main()
