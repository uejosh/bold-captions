# /// script
# requires-python = ">=3.11,<3.14"
# dependencies = ["numpy==2.5.5","onnxruntime==1.32.0"]
# ///
"""Local English word timing. With --transcript, force-align the verified spoken words."""

import argparse
import hashlib
import itertools
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import onnxruntime as ort

ALPHABET = "....|ETAONIHSRDLUMWCFGYBPVK'XJQZ"
SHA = "cd5040c147381580ed73258143dd8e0c28e800a09e74ee42ee2b3e8cb4d760a3"
URL = (
    "https://huggingface.co/Xenova/wav2vec2-base-960h/resolve/"
    "a19f851b3d42865797e410752b4c570c871e4825/onnx/model_quantized.onnx"
)


def model():
    root = Path(os.getenv("XDG_CACHE_HOME", Path.home() / ".cache")) / "bold-captions"
    root.mkdir(parents=True, exist_ok=True)
    path = root / "wav2vec2-base-960h.onnx"

    def valid(p):
        with p.open("rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest() == SHA

    if path.exists() and valid(path):
        return path
    with tempfile.NamedTemporaryFile(dir=root, delete=False) as tmp:
        dest = Path(tmp.name)
    try:
        subprocess.run(
            ["curl", "-fsSL", "--retry", "2", URL, "-o", str(dest)], check=True
        )
        if not valid(dest):
            raise ValueError("Downloaded speech model does not match its SHA-256")
        dest.replace(path)
    finally:
        dest.unlink(missing_ok=True)
    return path


def emissions(video):
    sound = (
        np.frombuffer(
            subprocess.check_output(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-nostdin",
                    "-i",
                    str(video.resolve()),
                    "-map",
                    "0:a:0",
                    "-af",
                    "aresample=16000:async=1:first_pts=0",
                    "-ac",
                    "1",
                    "-ar",
                    "16000",
                    "-f",
                    "s16le",
                    "-",
                ]
            ),
            np.int16,
        ).astype(np.float32)
        / 32768.0
    )
    if len(sound) < 400 or np.max(np.abs(sound)) < 0.0001:
        raise ValueError("No audible speech to align")
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(
        str(model()), options, providers=["CPUExecutionProvider"]
    )
    mats = []
    for j in range(0, len(sound), 160000):
        beg = max(0, j - 16000)
        data = sound[beg : j + 176000]
        x = (data - data.mean()) / max(data.std(), 1e-6)
        y = session.run(None, {session.get_inputs()[0].name: x[None, :]})[0][0]
        k = (j - beg) // 320
        mats.append(y[k : k + 500])
    scores = np.concatenate(mats)
    scores -= scores.max(axis=1, keepdims=True)
    return scores - np.log(np.exp(scores).sum(axis=1, keepdims=True))


def align(scores, words):
    # Viterbi over CTC labels and blanks. The traceback is compressed to a
    # moving band around the best prefix for longer clips.
    text = "|" + "|".join(words) + "|"
    labels = np.zeros(2 * len(text) + 1, dtype=np.int32)
    labels[1::2] = [ALPHABET.index(c) for c in text]
    n = len(labels)
    skip = np.r_[False, False, (labels[2:] != labels[:-2]) & (labels[2:] != 0)]
    band = min(n, 2304)
    paths = np.zeros((len(scores), band), np.uint8)
    bases = np.zeros(len(scores), np.int32)
    score = np.full(band, -np.inf)
    score[0] = 0
    lo = 0
    for i, em in enumerate(scores):
        begin = min(n - band, max(lo, lo + int(score.argmax()) - band // 2))
        offset = begin - lo
        prev = np.pad(score, (2, offset), constant_values=-np.inf)
        view = slice(begin, begin + band)
        moves = np.stack(
            [
                prev[2 + offset :],
                prev[1 + offset : -1],
                np.where(skip[view], prev[offset:-2], -np.inf),
            ]
        )
        paths[i] = moves.argmax(axis=0)
        bases[i] = begin
        score = moves.max(axis=0) + em[labels[view]]
        lo = begin
    if lo + band < n or not np.isfinite(score[-2:]).any():
        raise ValueError(
            "Transcript does not fit the audio. Check the text or align shorter sections."
        )
    k = n - 2 + int(score[-2:].argmax())
    first = np.full(len(text), len(scores), np.int32)
    last = np.zeros(len(text), np.int32)
    for i in range(len(scores) - 1, -1, -1):
        if k % 2:
            first[k // 2] = i
            last[k // 2] = max(last[k // 2], i)
        k -= int(paths[i, k - bases[i]])
    result = []
    pos = 1
    for word in words:
        result.append(
            [
                word,
                round(int(first[pos]) * 0.02, 3),
                round((int(last[pos + len(word) - 1]) + 1) * 0.02, 3),
            ]
        )
        pos += len(word) + 1
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("video", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument(
        "--transcript", type=Path, help="UTF-8 English text. Spell out numbers."
    )
    a = p.parse_args()
    if a.output.exists():
        p.error(f"{a.output} already exists. Choose another path.")
    scores = emissions(a.video)
    if a.transcript:
        text = (
            a.transcript.read_text(encoding="utf-8-sig")
            .upper()
            .replace("’", "'")
            .replace("‘", "'")
        )
        if any(c.isalnum() and c not in ALPHABET for c in text):
            p.error(
                "Use English A-Z and spell numbers as pronounced for forced alignment."
            )
        words = re.findall("[A-Z]+(?:'[A-Z]+)*", text)
    else:
        text = "".join(
            ALPHABET[i] for i, _ in itertools.groupby(scores.argmax(axis=1)) if i >= 4
        )
        words = re.findall("[A-Z]+(?:'[A-Z]+)*", text)
        print(
            "Unverified English draft. Check names, numbers, contractions and missed words against the audio."
        )
    if not words:
        p.error("No words found")
    rows = align(scores, words)
    with a.output.open("x") as f:
        json.dump(rows, f)
    for i in range(0, len(rows), 6):
        print("  ".join(f"{start:.2f} {word}" for word, start, end in rows[i : i + 6]))


if __name__ == "__main__":
    main()
