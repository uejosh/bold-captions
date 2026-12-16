"""Turn a short, editable list of phrases into the saved motion presets."""

import json
import math
import re

import cv2
import numpy as np

from typography import GREEN, RED, WHITE, Y0, YELLOW, Cue, H, W, blend, clip

COLORS = {"white": WHITE, "yellow": YELLOW, "red": RED, "gradient": GREEN}
PRESETS = {
    "type": {"x": 470, "y": 1203, "size": 87, "fly": 145, "intro": 0.63, "outro": 0.33},
    "track": {
        "x": 478,
        "y": 1176,
        "size": 87,
        "shadow": "light",
        "intro": 0.155,
        "outro": 0.115,
        "tracking": -1.5,
    },
    "pop": {
        "x": 462,
        "y": 1200,
        "size": 105,
        "shadow": "pop",
        "color": "yellow",
        "intro": 0.20,
        "outro": 0.35,
        "tracking": -1.2,
        "grow": 0.043,
    },
    "word": {
        "x": 500,
        "y": 895,
        "size": 82,
        "shadow": "light",
        "color": "yellow",
        "intro": 0.55,
        "outro": 0.48,
        "tracking": -1.2,
        "drift": -90,
    },
    "fold": {
        "x": 466,
        "y": 1166,
        "size": 90,
        "shadow": "glow",
        "intro": 0.50,
        "outro": 0.44,
        "tracking": -1.0,
        "lead": 1.46,
        "fold": 0.27,
    },
    "slide": {
        "x": 144,
        "y": 1183,
        "size": 87,
        "left": True,
        "lead": 1.26,
        "intro": 0.55,
        "outro": 0.31,
        "exit": "type",
        "tracking": -1,
    },
    "wave": {
        "x": 495,
        "y": 912,
        "size": 69,
        "tracking": 7.4,
        "lead": 1.30,
        "shadow": "hard",
        "intro": 0.62,
        "outro": 0.56,
    },
    "box": {
        "x": 495,
        "y": 1101,
        "size": 65,
        "color": "red",
        "tracking": 7.3,
        "shadow": "glow",
        "intro": 0.55,
        "outro": 0.64,
    },
    "fade": {
        "x": 470,
        "y": 1203,
        "size": 90,
        "shadow": "soft",
        "intro": 0.25,
        "outro": 0.25,
    },
}


def clean(text):
    return (
        text.upper()
        .replace("’", "'")
        .replace("‘", "'")
        .replace("“", '"')
        .replace("”", '"')
        .replace("…", "...")
        .replace("–", "-")
        .replace("—", "-")
    )


def tokens(text):
    return re.findall("[A-Z0-9]+(?:'[A-Z0-9]+)*", clean(text))


def load_words(path):
    if path is None:
        return None
    words = json.loads(path.read_text(encoding="utf-8-sig"))
    if not words:
        raise ValueError("The timing file contains no words")
    last = -1.0
    for i, (w, t, u) in enumerate(words):
        if not (
            tokens(w) == [clean(w)] and 0 <= t <= u and t >= last and math.isfinite(u)
        ):
            raise ValueError(f"Check word {i + 1} and its timestamps")
        last = t
    return words


def timeline(spec, words, duration, main_font, box_font):
    if not isinstance(spec, list) or not spec:
        raise ValueError("Expected a nonempty JSON array of cues")
    spans = []
    k = 0
    for i, c in enumerate(spec):
        text = clean(c["text"])
        if any(ord(ch) < 32 or ord(ch) > 126 or ch in r"\{}~" for ch in text):
            raise ValueError(
                f"Unsupported glyph in {text!r}. Check the font coverage before adapting."
            )
        parts = text.split("/")
        if any(not s.strip() for s in parts):
            raise ValueError(f"Empty line in cue {i + 1}")
        units = tokens(text)
        if not units:
            raise ValueError(f"No words in cue {i + 1}")
        chunk = words[k : k + len(units)] if words else []
        if words and [clean(w) for w, _, _ in chunk] != units:
            raise ValueError(
                f"Cue {i + 1} at word {k + 1} should match {[w for w, _, _ in chunk]}. Got {units}."
            )
        spans.append(chunk)
        k += len(units)
    if words and k != len(words):
        raise ValueError(f"Missing words from position {k + 1}")
    cues = []
    for i, (entry, span) in enumerate(zip(spec, spans)):
        p = entry.copy()
        text = "/".join(s.strip() for s in clean(p.pop("text")).split("/"))
        kind = p.pop("effect", "type")
        opts = PRESETS[kind] | p
        if "font" in opts:
            raise ValueError("Font selection is part of the style preset.")
        if kind == "box":
            if "/" in text:
                raise ValueError("Use one line inside the animated outline.")
            opts["font"] = box_font
        else:
            opts["font"] = main_font
        if "accent" in opts:
            opts["accent"] = clean(opts["accent"])
        for key in ("accent_color", "color"):
            if key in opts:
                opts[key] = COLORS[opts[key]]
        if span:
            opts.setdefault("start", round(max(0, span[0][1] - 0.16), 3))
            stop = min(duration, span[-1][2] + 0.40)
            if i + 1 < len(spec):
                stop = min(stop, spec[i + 1].get("start", spans[i + 1][0][1] - 0.16))
            opts.setdefault("stop", round(stop, 4))
        elif "start" not in opts or "stop" not in opts:
            raise ValueError("Supply --words or explicit start and stop in seconds.")
        start, stop = opts["start"], opts["stop"]
        if not (0 <= start < stop and start < duration and stop <= duration + 0.25):
            raise ValueError(
                f"Check cue {i + 1} timing {start}-{stop}, clip {duration:g}s"
            )
        if span and (span[0][1] >= stop or span[-1][2] <= start):
            raise ValueError(f"Cue {i + 1} misses its audio")
        life = stop - start
        if "outro" not in p:
            opts["outro"] = min(opts["outro"], life * 0.28)
        if "intro" not in p:
            opts["intro"] = min(opts["intro"], life * 0.53)
        if kind == "fold" and not (3 <= len(text.split("/")) <= 4):
            raise ValueError("A fold needs three or four lines.")
        if kind == "fold" and (opts["outro"] <= 0 or opts["fold"] <= 0):
            raise ValueError("Use positive fold and outro durations.")
        if span and "starts" not in p and kind in ("type", "word", "fold"):
            indices = np.cumsum([0] + [len(tokens(s)) for s in text.split("/")[:-1]])
            if kind == "word":
                if len(text.replace("/", " ").split()) != len(span):
                    raise ValueError(
                        "Word fades need one space-separated token per spoken word."
                    )
                indices = range(len(span))
            if kind == "fold":
                indices = [indices[0], indices[1], indices[-1]]
            delay = [round(max(0, span[j][1] - 0.16 - start), 3) for j in indices]
            if delay[-1] > life - 0.22:
                print(
                    f"Review the last line of cue {i + 1}. It has little time to settle."
                )
            opts["starts"] = delay
            if kind == "type" and "intro" not in p:
                opts["intro"] = max(0.10, min(life - 0.12, delay[-1] + 0.32))
        if opts.get("starts"):
            count = {
                "type": len(text.split("/")),
                "word": len(text.replace("/", " ").split()),
                "fold": 3,
            }.get(kind)
            if count != len(opts["starts"]) or any(
                not 0 <= d < life for d in opts["starts"]
            ):
                raise ValueError(
                    f"Check starts for cue {i + 1}, expected {count} offsets in [0, {life:g})"
                )
        if opts["intro"] <= 0 or opts["outro"] < 0 or not 0 < opts["size"] <= 450:
            raise ValueError(f"Check sizes and durations for cue {i + 1}")
        if opts.get("exit", "auto") not in (
            "auto",
            "fade",
            "word",
            "type",
            "pop",
            "snap",
        ):
            raise ValueError(f"Unknown exit for cue {i + 1}")
        if opts.get("shadow", "soft") not in (
            "soft",
            "light",
            "pop",
            "hard",
            "glow",
            "none",
        ):
            raise ValueError(f"Unknown shadow for cue {i + 1}")
        opts["effect"] = "fade" if kind == "box" else kind
        cue = Cue(text=text, **opts)
        if "size" not in p:
            x = cue.x
            limit = min(
                832,
                (990 - x if cue.left else 2 * min(x - 45, 1000 - x)) - abs(cue.drift),
            )
            if kind == "box":
                limit -= 100
            while cue.width * (1 + abs(cue.grow)) > limit and cue.size > 40:
                opts["size"] = max(
                    40, math.floor(cue.size * limit / (cue.width * (1 + abs(cue.grow))))
                )
                cue = Cue(text=text, **opts)
            if cue.size < 66 and kind != "box":
                print(f"Consider rewrapping cue {i + 1} at {cue.size}px")
        if kind == "type" and "fly" not in p:
            cue.fly = max(
                0, min(cue.fly, cue.x - (0 if cue.left else cue.layout[0][1] / 2) - 14)
            )
        cue.box = kind == "box"
        cues.append(cue)
    print(
        f"Prepared {len(cues)} cues, {k} words"
        + (" verified against word timings." if words else ".")
    )
    return cues


def outline(c, t):
    # Same clockwise draw and erase as the red BELIEVE insert.
    a, b = c.start - 0.005, c.stop + 0.01
    e = clip((t - a) / min(0.60, (b - a) * 0.38))
    s = clip((t - (b - min(0.64, (b - a) * 0.38))) / min(0.62, (b - a) * 0.37))
    if s >= e:
        return
    w, h, r = int(c.width + 86), round(c.size + 73), 26
    edge = []
    for x, y, angle in [
        (w - r, r, -90),
        (w - r, h - r, 0),
        (r, h - r, 90),
        (r, r, 180),
    ]:
        for v in np.linspace(angle, angle + 90, 40):
            edge.append(
                [x + r * math.cos(math.radians(v)), y + r * math.sin(math.radians(v))]
            )
    edge = np.array([[r, 0]] + edge)
    arclen = np.r_[0, np.cumsum(np.linalg.norm(np.diff(edge, axis=0), axis=1))]
    p = np.linspace(s * arclen[-1], e * arclen[-1], 800)
    pts = np.stack([np.interp(p, arclen, v) for v in edge.T], axis=1) + 8
    mask = np.zeros(((h + 16) * 2, (w + 16) * 2), np.uint8)
    cv2.polylines(mask, [np.rint(pts * 2).astype(np.int32)], False, 255, 9, cv2.LINE_AA)
    mask = cv2.resize(mask, (w + 16, h + 16), interpolation=cv2.INTER_AREA)
    return (
        round(c.x) - w // 2 - 8,
        round(c.y) - 3 - h // 2 - Y0 - 8,
        {WHITE: mask},
        "glow",
    )


def layers(cues, t):
    for i, c in enumerate(cues, 1):
        if c.start <= t < c.stop:
            layer = c.raster(t)
            if layer:
                yield i, layer
    for i, c in enumerate(cues, 1):
        if c.box and c.start - 0.005 < t < c.stop + 0.01:
            line = outline(c, t)
            if line:
                yield i, line


def render(cues, t):
    buf = np.zeros((H, W, 4), np.uint8)
    for _, layer in layers(cues, t):
        blend(buf, layer)
    return buf
