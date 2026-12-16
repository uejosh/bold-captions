"""Check or render a Bold Captions cue sheet against a new video."""

import argparse
import json
import subprocess as sp
import tempfile
from fractions import Fraction
from pathlib import Path

import cv2
import numpy as np

from automatic import estimate, plan, subtitles
from style import layers, load_words, render, timeline
from typography import H, W, fonts, straighten


def probe(path):
    data = json.loads(
        sp.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_streams",
                "-show_format",
                "-of",
                "json",
                str(path.resolve()),
            ]
        )
    )
    vs = next(
        (
            s
            for s in data["streams"]
            if s["codec_type"] == "video"
            and not s.get("disposition", {}).get("attached_pic")
        ),
        None,
    )
    if not vs:
        raise ValueError("No video stream found")
    audio = next(
        (s["codec_name"] for s in data["streams"] if s["codec_type"] == "audio"), None
    )
    # Audio and picture may begin at different times. Animate on the file
    # clock, and leave the source streams in charge of their own ends.
    offset = float(vs.get("start_time", 0)) - float(data["format"].get("start_time", 0))
    duration = (
        float(vs["duration"]) + offset
        if "duration" in vs
        else float(data["format"]["duration"])
    )
    width, height = vs["width"], vs["height"]
    sar = vs.get("sample_aspect_ratio", "1:1")
    if sar != "0:1" and ":" in sar:
        width *= float(Fraction(sar.replace(":", "/")))
    rotation = next(
        (s["rotation"] for s in vs.get("side_data_list", []) if "rotation" in s), 0
    )
    if rotation % 180:
        width, height = height, width
    rate = vs.get("avg_frame_rate", "0/0")
    if rate in ("0/0", "0/1"):
        rate = vs["r_frame_rate"]
    fps = Fraction(rate).limit_denominator(100000)
    if vs.get("color_transfer") in ("smpte2084", "arib-std-b67"):
        raise ValueError(
            "HDR input. Prepare an SDR working copy or adapt the color pipeline first."
        )
    mat = vs.get("color_space")
    if mat not in ("bt709", "bt601", "bt470bg", "smpte170m"):
        mat = "bt709" if max(width, height) > 1000 else "bt601"
    if mat in ("bt470bg", "smpte170m"):
        mat = "bt601"
    return width, height, duration, fps, mat, audio, vs["index"]


def check(cues, count, rate):
    problems = {}
    seen = set()
    for fi in range(count):
        t = float(fi / rate)
        prev = []
        for idx, (x, y, alphas, _) in layers(cues, t):
            a = np.maximum.reduce(list(alphas.values()))
            h, w = a.shape
            if a.max() >= 127:
                seen.add(idx)
            l, top, bw, bh = cv2.boundingRect(a)
            if x + l < 0 or x + l + bw > W or y + top < 0 or y + top + bh > H:
                entry = (
                    (cues[idx - 1].fly or cues[idx - 1].effect == "slide")
                    and t - cues[idx - 1].start < 0.15
                    and x + l < 0
                    and y + top >= 0
                    and y + top + bh <= H
                    and x + l + bw <= W
                )
                if not entry:
                    problems.setdefault(f"edge at cue {idx}", t)
            for k, x2, y2, b in prev:
                if k == idx:
                    continue
                h2, w2 = b.shape
                left = max(x, x2)
                right = min(x + w, x2 + w2)
                top = max(y, y2)
                bottom = min(y + h, y2 + h2)
                if left >= right or top >= bottom:
                    continue
                both = np.minimum(
                    a[top - y : bottom - y, left - x : right - x],
                    b[top - y2 : bottom - y2, left - x2 : right - x2],
                )
                if both.max() > 55:
                    problems.setdefault(f"overlap between cues {k} and {idx}", t)
            prev.append((idx, x, y, a))
    for i, c in enumerate(cues, 1):
        if i not in seen:
            problems[f"cue {i} never became legible"] = c.start
    if problems:
        raise ValueError(
            "\n".join(f"{t:.3f}s  {issue}" for issue, t in problems.items())
        )
    print(f"Passed layout checks across {count} frames.", flush=True)


def even(n):
    return round(n / 2) * 2


def audio_hash(path):
    return sp.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(path.resolve()),
            "-map",
            "0:a:0",
            "-c:a",
            "copy",
            "-f",
            "hash",
            "-hash",
            "sha256",
            "-",
        ]
    )


def encode(source, dest, info, width, height, rate, count, cues):
    _, _, duration, _, srcmat, audio, vindex = info
    hd = max(width, height) > 1000
    scale = min(width / W, height / 1400)
    sw, sh = round(W * scale), round(H * scale)
    left = (width - sw) // 2
    top = round(height * 1134 / 1872 - sh / 2)
    mat = "bt709" if hd else srcmat
    flags = "lanczos+accurate_rnd+full_chroma_int"
    filters = (
        f"[0:{vindex}]scale={width}:{height}:flags={flags}:in_color_matrix={srcmat}:out_color_matrix={mat},setsar=1,format=yuv444p,fps={rate}[bg];"
        f"[1:v]scale=iw:ih:in_range=full:out_range=tv:out_color_matrix={mat},format=yuva444p[fg];"
        f"[bg][fg]overlay={left}:{top}:format=yuv444:alpha=straight:eof_action=pass,scale=iw:ih:flags=accurate_rnd+bicubic,format=yuv420p[v]"
    )
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-hide_banner",
        "-n",
        "-loglevel",
        "error",
        "-filter_complex_threads",
        "3",
        "-threads",
        "3",
        "-i",
        str(source.resolve()),
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgba",
        "-video_size",
        f"{sw}x{sh}",
        "-framerate",
        str(rate),
        "-i",
        "pipe:0",
        "-filter_complex",
        filters,
        "-map",
        "[v]",
        "-map",
        "0:a:0?",
    ]
    if audio in ("aac", "mp3", "alac"):
        cmd += ["-c:a", "copy"]
    elif audio:
        print(f"Converting {audio} to AAC for MP4.")
        cmd += ["-c:a", "aac", "-b:a", "224k"]
    cmd += [
        "-c:v",
        "libx264",
        "-preset",
        "veryfast" if hd else "fast",
        "-crf",
        "15" if hd else "14",
        "-threads",
        "6" if hd else "3",
        "-profile:v",
        "high",
        "-pix_fmt",
        "yuv420p",
        "-g",
        str(round(2 * rate)),
        "-movflags",
        "+faststart",
    ]
    if mat == "bt709":
        cmd += [
            "-colorspace",
            "bt709",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
            "-color_range",
            "tv",
        ]
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        out = Path(tmp) / "render.mp4"
        with sp.Popen(cmd + [str(out)], stdin=sp.PIPE) as proc:
            for frame in range(count):
                rgba = render(cues, float(frame / rate))
                if (sw, sh) != (W, H):
                    rgba = cv2.resize(
                        rgba,
                        (sw, sh),
                        interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC,
                    )
                proc.stdin.write(memoryview(straighten(rgba)))
                if frame and frame % max(1, round(10 * rate)) == 0:
                    print(f"{frame / count:.0%}", flush=True)
        if proc.returncode:
            raise RuntimeError(f"FFmpeg returned {proc.returncode}")
        ow, oh, od, ofps, _, oa, _ = probe(out)
        if (
            (ow, oh) != (width, height)
            or abs(od - duration) > max(0.002, 0.55 / float(rate))
            or bool(oa) != bool(audio)
        ):
            raise ValueError(f"Unexpected result {ow}x{oh}, {od:.3f}s, audio {oa}")
        sp.run(
            ["ffmpeg", "-v", "error", "-xerror", "-i", str(out), "-f", "null", "-"],
            check=True,
        )
        if (
            audio in ("aac", "mp3", "alac")
            and source.suffix.lower() in (".mp4", ".mov", ".m4v")
            and audio_hash(source) != audio_hash(out)
        ):
            raise ValueError("Audio packet checksum changed during muxing")
        if dest.exists():
            raise FileExistsError(dest)
        out.rename(dest)
        print(f"Verified {dest}  {ow}x{oh} at {ofps} fps, {od:.3f}s, audio {oa}.")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("cues", type=Path, nargs="?", help="Custom cue sheet in JSON")
    p.add_argument("--srt", type=Path, help="Timed SubRip subtitles")
    p.add_argument(
        "--transcript",
        type=Path,
        help="Plain text with approximate audio-energy timing",
    )
    p.add_argument(
        "--save-cues", type=Path, help="Save generated cues to a new JSON file"
    )
    p.add_argument("--font", type=Path, help="Main TrueType font")
    p.add_argument("--box-font", type=Path, help="Outline effect TrueType font")
    p.add_argument(
        "--words", type=Path, help="Verified [word,start,end] triples in JSON"
    )
    p.add_argument(
        "--output", type=Path, help="New MP4 file. Omit for layout checks only."
    )
    p.add_argument("--width", type=int)
    p.add_argument("--fps", type=Fraction)
    a = p.parse_args()
    if sum(map(bool, (a.srt, a.transcript, a.words or a.cues))) != 1:
        p.error(
            "Choose --srt, --transcript, --words or a cue sheet (optionally with --words)"
        )
    if a.save_cues and (
        a.cues or a.save_cues.exists() or a.save_cues.suffix.lower() != ".json"
    ):
        p.error("--save-cues requires automatic captions and a new .json path")
    if a.output and (a.output.exists() or a.output.suffix.lower() != ".mp4"):
        p.error("Choose a new output filename ending in .mp4")
    info = probe(a.source)
    w, h, duration, fps = info[:4]
    width = even(a.width if a.width is not None else w)
    height = even(width * h / w)
    rate = a.fps if a.fps is not None else fps
    if min(width, height, rate) <= 0:
        p.error("Width, height and frame rate must be positive")
    count = max(1, round(duration * float(rate)))
    print(f"{width}x{height}, {duration:.3f}s, {rate} fps")
    words = load_words(a.words)
    if a.cues:
        spec = json.loads(a.cues.read_text(encoding="utf-8-sig"))
    elif a.srt:
        spec = plan(
            subtitles(a.srt.read_text(encoding="utf-8-sig"), duration), duration
        )
    elif words:
        spec = plan([words], duration, lead=0.16)
    else:
        print("Estimating word times from volume. Review sync before publishing.")
        estimated = estimate(
            a.source, a.transcript.read_text(encoding="utf-8-sig"), duration
        )
        spec = plan([estimated], duration)
    if a.save_cues:
        with a.save_cues.open("x", encoding="utf-8") as f:
            json.dump(spec, f, indent=2)
    cues = timeline(spec, words, duration, *fonts(a.font, a.box_font))
    check(cues, count, rate)
    if a.output:
        encode(a.source, a.output, info, width, height, rate, count, cues)


if __name__ == "__main__":
    try:
        main()
    except (
        KeyError,
        TypeError,
        ValueError,
        OSError,
        sp.CalledProcessError,
        RuntimeError,
    ) as e:
        raise SystemExit(f"Caption input error: {e}") from e
