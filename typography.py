"""Caption compositor. Positions are in a 1080-wide portrait frame, y down.
The strip begins at y=648. The original footage and audio remain outside this renderer.
"""

import functools as ft
import math
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

cv2.setNumThreads(2)
import itertools
from pathlib import Path

MAIN = str(Path(__file__).resolve().parent / "assets" / "THEBOLDFONT-FREEVERSION.ttf")
DISPLAY = "/usr/share/fonts/truetype/msttcorefonts/Verdana_Bold.ttf"


def fonts(main=None, display=None):
    if main is None and not Path(MAIN).is_file():
        print("Using DejaVu Sans Bold. Supply --font for the original lettering.")
        main = "DejaVuSans-Bold.ttf"
    main = str(main or MAIN)
    display = str(display or (DISPLAY if Path(DISPLAY).is_file() else main))
    for path in (main, display):
        try:
            face(path)
        except OSError as exc:
            raise ValueError(
                f"Cannot load {path}. Supply a TrueType font with --font or --box-font."
            ) from exc
    return main, display


W = 1080
Y0 = 648
H = 972
WHITE = (255, 255, 255)
RED = (255, 32, 0)
YELLOW = (255, 249, 0)
GREEN = "gradient"
clip = lambda x: min(1.0, max(0.0, x))


def smooth(t):
    u = clip(t)
    return u * u * (3 - 2 * u)


def ramp(t, keys):
    if t <= keys[0][0]:
        return keys[0][1]
    for (a, u), (b, v) in itertools.pairwise(keys):
        if t < b:
            return u + (v - u) * (t - a) / (b - a)
    return keys[-1][1]


def pop(t):
    return ramp(
        t,
        [
            (0, 0.54),
            (0.040, 0.557),
            (0.072, 0.58),
            (0.088, 0.61),
            (0.103, 0.785),
            (0.12, 0.887),
            (0.136, 0.94),
            (0.153, 0.968),
            (0.17, 0.986),
            (0.2, 1),
        ],
    )


@ft.lru_cache(None)
def face(path):
    return ImageFont.truetype(path, 544)


@ft.lru_cache(None)
def letter(path, c):
    f = face(path)
    x1, y1, x2, y2 = f.getbbox(c, anchor="ls")
    im = Image.new("L", (x2 - x1 + 12, y2 - y1 + 12))
    ImageDraw.Draw(im).text((6 - x1, 6 - y1), c, font=f, fill=255, anchor="ls")
    l, t, r, b = im.getbbox()
    return (
        np.array(im)[t - 3 : b + 3, l - 3 : r + 3].copy(),
        l + x1 - 9,
        (t + y1 - 9) + 200,
    )


@ft.lru_cache(None)
def advance(path, s):
    return face(path).getlength(s)


@ft.lru_cache(None)
def shape(string, size, tracking, font):
    # Preserve pair kerning and align lines on ink rather than on outer bearings.
    extent = []
    data = []
    prev = ""
    x = 0
    for c in string:
        if prev:
            x += (advance(font, prev + c) - advance(font, c)) * size / 400 + tracking
        if c != " ":
            a, bx, by = letter(font, c)
            origin = x + bx * size / 400
            extent.extend(
                [origin + 3 * size / 400, origin + (a.shape[1] - 3) * size / 400]
            )
            data.append((origin, by * size / 400, a))
        else:
            data.append(None)
        prev = c
    st = min(extent)
    return [(d[0] - st, d[1], d[2]) if d else None for d in data], max(extent) - st


@ft.lru_cache(None)
def stamp(alpha):
    return np.round(np.arange(256) * alpha / 255).astype(np.uint8)


# Rasterize moving letters at twice the output size. All final motion is
# expressed by these matrices, including the horizontal fold in the gradient.
@dataclass
class Cue:
    start: float
    stop: float
    text: str
    x: float = 468
    y: float = 1190
    size: float = 82
    effect: str = "type"
    color: object = WHITE
    lead: float = 1.355
    tracking: float = 0
    angle: float = 0
    intro: float = 0.45
    outro: float = 0.26
    exit: str = "auto"
    drift: float = 0
    grow: float = 0
    left: bool = False
    accent: str = ""
    accent_color: object = YELLOW
    shadow: str = "soft"
    starts: tuple = ()
    fold: float = 0.32
    font: str = MAIN
    fly: float = 0

    def __post_init__(self):
        self.lines = self.text.split("/")
        self.layout = [
            shape(s, self.size, self.tracking, self.font) for s in self.lines
        ]
        self.width = max(w for char, w in self.layout)
        self.steps = len(self.text) - 1
        self.word_count = len(self.text.replace("/", " ").split())
        self.words = []
        self.colored = set()
        w = -1
        for i, c in enumerate(self.text):
            if c not in "/ " and (not i or self.text[i - 1] in "/ "):
                w += 1
            self.words.append(w)
        if self.accent:
            for term in self.accent.split("|"):
                k = self.text.index(term)
                self.colored.update(range(k, k + len(term)))
        self.cs = math.cos(math.radians(self.angle))
        self.sn = math.sin(math.radians(self.angle))

    def glyphs(self, t):
        age = t - self.start
        life = self.stop - self.start
        rem = life - age
        if age < 0 or rem <= 0:
            return
        fx = self.effect
        ex = self.exit
        if ex == "auto":
            ex = {
                "type": "type",
                "word": "word",
                "fold": "fold",
                "wave": "wave",
                "track": "snap",
                "slide": "snap",
            }.get(fx, "fade")
        q = clip(age / life)
        cx = self.x + self.drift * (q - 0.5)
        cy = self.y
        sc = 1 + self.grow * q
        op = 1
        out = rem / self.outro if self.outro > 0 else 1.0
        if fx == "pop":
            sc *= pop(age * 0.20 / self.intro)
            op *= clip(age / (self.intro * 0.265))
        elif fx == "fade":
            op *= clip(age / self.intro)
        elif fx == "track":
            op *= clip(age / (self.intro * 0.53))
        if ex == "fade":
            op *= clip(out)
        if ex == "pop":
            op *= clip(out * 1.6)
            sc *= 0.60 + 0.4 * smooth(out)
        if op <= 0:
            return
        ix = 0
        for j, (s, (glyphs, width)) in enumerate(zip(self.lines, self.layout)):
            ly = (j - (len(self.lines) - 1) * 0.5) * self.size * self.lead
            line_scale = 1.0
            dy = 0.0
            dx = 0.0
            if fx == "slide":
                p = age / self.intro - 0.17 * j
                dx = -133 * (1 - clip(p)) ** 2.3
            if fx == "type" and j == 0:
                ease = 1 - clip(age / (min(life * 0.64, 0.79)))
                dx = -self.fly * ease**2.5
            if fx == "track":
                u = clip(age / self.intro - 0.045 * j)
                line_scale = ramp(
                    u,
                    [
                        (0, 0.34),
                        (0.22, 0.43),
                        (0.48, 0.55),
                        (0.69, 0.78),
                        (0.88, 0.969),
                        (1, 1),
                    ],
                )

            if fx == "fold":
                # The accent unfolds out of the gap between two white lines.
                fadein = self.starts[1] if self.starts else self.intro * 0.53
                fi = clip((age - fadein) / self.fold)
                fo = clip((rem - self.outro * 0.56) / (self.outro * 0.44))
                unfold = min(fi, fo)
                gcount = len(self.lines) - 2
                if j == 0:
                    dy = (1 - unfold) * self.size * self.lead * gcount
                elif j <= gcount:
                    dy = (1 - unfold) * self.size * self.lead * (gcount - j + 0.49)
            for i, gl in enumerate(glyphs):
                k = ix + i
                frac = k / max(1, self.steps)
                if not gl:
                    continue
                xoff, yoff, bitmap = gl
                w = self.words[k]
                alpha = op
                xs = ys = sc

                ink = self.accent_color if k in self.colored else self.color
                gx = xoff - (0 if self.left else width / 2)
                gy = ly
                if fx == "type":
                    delay = frac * max(0, self.intro - 0.066)
                    if self.starts:
                        delay = self.starts[j] + (i / max(1, len(s) - 1)) * max(
                            0.03,
                            min(
                                0.028 * (len(s) - 1),
                                self.intro - self.starts[j] - 0.062,
                            ),
                        )
                    alpha *= clip((age - delay) / 0.064)
                    # The first, moving row is slightly more tightly tracked as it enters.
                    if not j and self.fly:
                        gx -= i * 3 * clip(1 - age / 0.86)
                elif fx == "slide":
                    alpha *= clip((p + 0.06) / 0.68)
                elif fx == "word":
                    delay = (
                        self.starts[w]
                        if self.starts
                        else (w / max(1, self.word_count - 1)) * (self.intro - 0.17)
                    )
                    alpha *= clip((age - delay) / 0.17)
                elif fx == "track":
                    xs = ys = sc * line_scale
                    # Open letter spacing contracts as each capital grows in place.
                    gx += ((i - (len(s) - 1) * 0.5) * self.size * 0.025) * (
                        1 - line_scale
                    )
                    gx += (1 - line_scale) * bitmap.shape[1] * self.size / 800.0
                    alpha *= clip(age / (self.intro * 0.50) - 0.29 * frac)
                elif fx == "wave":
                    u = clip((age - frac * (self.intro - 0.20)) / 0.2)
                    z = clip((rem - (1 - frac) * (self.outro - 0.20)) / 0.20)
                    alpha *= u * z
                    gy -= self.size * 0.62 * (1 - min(u, z))
                elif fx == "fold":
                    if j == 0 or j == len(self.lines) - 1:
                        if j == 0:
                            delay = self.starts[0] if self.starts else 0
                            part = i / max(1, len(s) - 1)
                        else:
                            delay = (
                                self.starts[-1] if self.starts else self.intro * 0.43
                            )
                            part = i / max(1, len(s) - 1)
                        span = min(0.29, 0.018 * len(s))
                        alpha *= clip((age - delay - span * part) / 0.11)
                        fade = 0.29 if j == 0 else 0.0
                        alpha *= clip((out - (0.17 * (1 - part) + fade)) / 0.20)
                    else:
                        if unfold < 0.012:
                            continue
                        ink = GREEN
                        ys *= unfold
                        alpha *= clip(unfold * 4)
                        gx -= i * self.size * 0.024
                if ex == "type":
                    alpha *= clip(
                        (rem - (1 - frac) * max(0, self.outro - 0.068)) / 0.068
                    )
                    if j == 0:
                        gx += 13 * max(0, 1 - out) ** 1.6
                elif ex == "word":
                    alpha *= clip(
                        (
                            rem
                            - (1 - w / max(1, self.word_count - 1))
                            * max(0, self.outro - 0.19)
                        )
                        / 0.19
                    )
                if alpha < 0.003 or min(xs, ys) <= 0:
                    continue
                gx = (gx + dx) * sc
                gy = (gy + dy) * sc + yoff * ys
                x = cx + self.cs * gx - self.sn * gy
                y = cy + self.sn * gx + self.cs * gy - Y0
                u = xs * self.size / 400
                v = ys * self.size / 400
                yield (
                    bitmap,
                    x,
                    y,
                    self.cs * u,
                    -self.sn * v,
                    self.sn * u,
                    self.cs * v,
                    round(255 * alpha),
                    ink,
                )
            ix += len(s) + 1

    def raster(self, t):
        cmds = list(self.glyphs(t))
        if not cmds:
            return None
        all_boxes = []
        for bm, x, y, xx, xy, yx, yy, opacity, c in cmds:
            bh, bw = bm.shape
            l = math.floor(2 * (x + min(0, xx * bw) + min(0, xy * bh))) - 1
            r = math.ceil(2 * (x + max(0, xx * bw) + max(0, xy * bh))) + 1
            tp = math.floor(2 * (y + min(0, yx * bw) + min(0, yy * bh))) - 1
            b = math.ceil(2 * (y + max(0, yx * bw) + max(0, yy * bh))) + 1
            all_boxes.append((l, tp, r, b))
        left = min(b[0] for b in all_boxes) // 2
        top = min(b[1] for b in all_boxes) // 2
        width = max(b[2] for b in all_boxes) // 2 + 1 - left
        height = max(b[3] for b in all_boxes) // 2 + 1 - top
        masks = {}
        for (bm, x, y, xx, xy, yx, yy, opacity, ink), (l, a, r, b) in zip(
            cmds, all_boxes
        ):
            if ink not in masks:
                masks[ink] = np.zeros((height * 2, width * 2), np.uint8)
            region = masks[ink][a - 2 * top : b - 2 * top, l - 2 * left : r - 2 * left]
            mat = np.array([[2 * xx, 2 * xy, 2 * x - l], [2 * yx, 2 * yy, 2 * y - a]])
            pix = cv2.warpAffine(bm, mat, (r - l, b - a), flags=cv2.INTER_LINEAR)
            if opacity != 255:
                cv2.LUT(pix, stamp(opacity), dst=pix)
            cv2.max(region, pix, dst=region)
        return (
            left,
            top,
            {
                c: cv2.resize(mask, (width, height), interpolation=cv2.INTER_AREA)
                for c, mask in masks.items()
            },
            self.shadow,
        )


def shade(mask, kind):
    # Pair a diffuse shadow with the short offset edges used on emphasis cards.
    if kind == "none":
        return np.zeros_like(mask)

    def halo(radius, sigma, strength):
        small = cv2.resize(
            mask, (mask.shape[1] // 2, mask.shape[0] // 2), interpolation=cv2.INTER_AREA
        )
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (radius + 1, radius + 1))
        blur = cv2.GaussianBlur(cv2.dilate(small, kernel), (0, 0), sigma / 2)
        return cv2.resize(
            cv2.convertScaleAbs(blur, alpha=strength), (mask.shape[1], mask.shape[0])
        )

    if kind == "soft":
        broad = halo(6, 8, 1.07)
        return np.roll(broad, 2, axis=0)
    if kind == "hard":
        broad = halo(4, 7, 0.72)
        edge = np.roll(mask, (7, 7), axis=(0, 1))
    elif kind == "pop":
        broad = halo(4, 7, 0.76)
        edge = np.roll(mask, 4, axis=0)
    elif kind == "light":
        broad = halo(6, 7, 0.98)
        edge = cv2.GaussianBlur(np.roll(mask, (4, 3), axis=(0, 1)), (0, 0), 2.3)
    else:
        return halo(6, 8, 1.01)
    return cv2.max(broad, edge)


def blend(frame, layer):
    if layer is None:
        return
    x, y, masks, shadow = layer
    mask = next(iter(masks.values())).copy()
    for alpha in masks.values():
        cv2.max(mask, alpha, dst=mask)
    pad = 34
    h, w = mask.shape
    padded = cv2.copyMakeBorder(mask, pad, pad, pad, pad, cv2.BORDER_CONSTANT)
    sh = shade(padded, shadow)
    x0 = max(0, x - pad)
    y0 = max(0, y - pad)
    x1 = min(W, x + w + pad)
    y1 = min(H, y + h + pad)
    if x0 >= x1 or y0 >= y1:
        return
    part = frame[y0:y1, x0:x1]
    plane = sh[y0 - y + pad : y1 - y + pad, x0 - x + pad : x1 - x + pad]
    inv = 255 - plane
    for i in range(4):
        part[:, :, i] = cv2.multiply(part[:, :, i], inv, scale=1 / 255)
    part[:, :, 3] = cv2.add(part[:, :, 3], plane)
    x0 = max(x, 0)
    y0 = max(y, 0)
    x1 = min(W, x + w)
    y1 = min(H, y + h)
    if x0 >= x1 or y0 >= y1:
        return
    part = frame[y0:y1, x0:x1]
    for c, m in masks.items():
        if c == GREEN:
            lx, ty, ww, hh = cv2.boundingRect(m)
            grad = np.clip(
                (np.arange(w, dtype=np.float32)[None, :] - lx) / max(1, ww) * 1.07
                + (1.0 - (np.arange(h, dtype=np.float32)[:, None] - ty) / max(1, hh))
                * 0.52
                - 0.07,
                0.0,
                1.0,
            )
            lut = np.array([92, 197, 128], np.float32) + grad[:, :, None] * np.array(
                [18, -39, 79], np.float32
            )
            color = lut[y0 - y : y1 - y, x0 - x : x1 - x].astype(np.uint8)
        else:
            color = c
        alpha = m[y0 - y : y1 - y, x0 - x : x1 - x]
        inv = 255 - alpha
        for i in range(3):
            val = color[:, :, i] if c == GREEN else float(color[i])
            part[:, :, i] = cv2.add(
                cv2.multiply(part[:, :, i], inv, scale=1 / 255),
                cv2.multiply(alpha, val, scale=1 / 255),
            )
        part[:, :, 3] = cv2.add(cv2.multiply(part[:, :, 3], inv, scale=1 / 255), alpha)


def straighten(pixels):
    x, y, w, h = cv2.boundingRect(pixels[:, :, 3])
    if not w:
        return pixels
    region = pixels[y : y + h, x : x + w]
    for i in range(3):
        region[:, :, i] = cv2.divide(region[:, :, i], region[:, :, 3], scale=255)
    return pixels
