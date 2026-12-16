"""Deterministic caption planning. No speech recognition or network access."""

import re
import subprocess

import numpy as np

from style import clean


def read_text(text):
    text = clean(" ".join(text.split()))
    if not text or not text.isascii() or "/" in text:
        raise ValueError(
            "Use nonempty basic Latin text without '/' (reserved for line breaks)"
        )
    return text.split()


def distribute(text, clock):
    """Allocate more time to longer words and punctuation pauses."""
    words = read_text(text)
    weights = [len(w) ** 0.65 + int(w.endswith((".", "!", "?", ","))) for w in words]
    edges = np.cumsum([0, *weights])
    times = np.interp(edges / edges[-1], np.linspace(0, 1, len(clock)), clock)
    return [(w, float(a), float(b)) for w, a, b in zip(words, times, times[1:])]


def estimate(source, text, duration):
    # 20 ms RMS windows. Compress loud peaks and give quiet stretches little weight.
    audio = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-i",
            str(source.resolve()),
            "-map",
            "0:a:0",
            "-af",
            "aresample=8000:async=1:first_pts=0",
            "-ac",
            "1",
            "-ar",
            "8000",
            "-f",
            "f32le",
            "-",
        ]
    )
    samples = np.frombuffer(audio, dtype="<f4")[: int(duration * 8000)]
    frames = samples[: len(samples) // 160 * 160].reshape(-1, 160)
    if not len(frames) or not frames.any():
        raise ValueError(
            "Cannot estimate timing from silent audio. Supply timed captions."
        )
    rms = np.sqrt(np.mean(frames**2, axis=1))
    floor, peak = np.percentile(rms, [15, 95])
    active = np.flatnonzero(rms > min(peak * 0.4, floor * 2 + peak * 0.05))
    if not len(active):
        active = np.arange(len(rms))
    energy = rms[active[0] : active[-1] + 1]
    mass = np.cumsum(np.r_[0, np.clip(energy / max(peak, 1e-8), 0.01, 1)])
    clock = np.interp(
        np.linspace(0, mass[-1], len(mass)),
        mass,
        (active[0] + np.arange(len(mass))) * 0.02,
    )
    return distribute(text, clock)


def subtitles(text, duration):
    def seconds(stamp):
        h, m, s = stamp.replace(",", ".").split(":")
        return int(h) * 3600 + int(m) * 60 + float(s)

    last = 0
    for i, block in enumerate(re.split(r"\n[ \t]*\n+", text.strip()), 1):
        lines = block.splitlines()
        if lines[0].strip().isdigit():
            lines.pop(0)
        if not lines or "-->" not in lines[0]:
            raise ValueError(f"Missing SRT timestamp in block {i}")
        start, stop = map(seconds, lines[0].split("-->"))
        if not last <= start < stop <= duration + 0.05:
            raise ValueError(f"Overlapping or out-of-range SRT block {i}")
        last = stop
        yield distribute(
            re.sub(r"<[^>]+>", "", " ".join(lines[1:])), [start, min(stop, duration)]
        )


def plan(groups, duration, lead=0):
    cues = []
    for words in groups:
        i = 0
        while i < len(words):
            start = max(0, words[i][1] - lead)
            rows, offsets = [], []
            while i < len(words):
                word, begin, end = words[i]
                if not rows or len(rows[-1]) + len(word) >= 12:
                    if len(rows) == 3:
                        break
                    rows.append(word)
                    offsets.append(max(0, begin - lead - start))
                else:
                    rows[-1] += " " + word
                i += 1
                if (
                    i == len(words)
                    or words[i][1] - end >= 0.38
                    or word.endswith((".", "!", "?"))
                ):
                    break
                if end - start >= 1.45 or sum(len(row.split()) for row in rows) >= 5:
                    break
            stop = min(duration, end + (0.40 if lead else 0))
            if i < len(words):
                stop = min(stop, words[i][1] - lead)
            life = stop - start
            effect = "type"
            if life < 0.5:
                effect = "track"
            elif cues and len(rows) == 1:
                effect = "pop" if len(cues) % 2 else "track"
            elif cues and len(rows) == 3 and offsets[1] + 0.45 < life:
                effect = "fold"
            cue = {
                "text": "/".join(rows),
                "effect": effect,
                "start": round(start, 4),
                "stop": round(stop, 4),
            }
            if effect in ("type", "fold"):
                cue["starts"] = [round(t, 4) for t in offsets]
                if effect == "type":
                    cue["intro"] = round(min(life * 0.8, offsets[-1] + 0.32), 4)
            cues.append(cue)
    return cues
