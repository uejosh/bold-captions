# Bold Captions

Burn animated captions into a new MP4 with Python and FFmpeg. The main command works offline after installation, without Codex, models, accounts or API keys. Supply the words as text, subtitles, timed words or a custom cue sheet.

## Setup

Use Python 3.12 and install FFmpeg with libx264 and FFprobe on your PATH. Install DejaVu Sans Bold or supply a TrueType font. On Debian or Ubuntu the system packages are `ffmpeg` and `fonts-dejavu-core`.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python bold_captions.py --help
```

## Render

Choose one command. The input video stays untouched. Use a new output path each time.

```sh
python bold_captions.py clip.mp4 --srt speech.srt --output captioned.mp4
python bold_captions.py clip.mp4 --words words.json --output timed.mp4
python bold_captions.py clip.mp4 --transcript speech.txt --save-cues edit.json --output draft.mp4
```

- **SRT** keeps each subtitle's time window and estimates word positions within it. Use chronological, non-overlapping blocks.
- **Words** gives the most precise control. Supply JSON triples of word, start and end in seconds, such as `[["HELLO", 0.2, 0.6], ["WORLD", 0.7, 1.2]]`. Use one unpunctuated word per entry. Internal apostrophes are supported. Captions can lead speech by 160 ms.
- **Transcript** uses word length and audio volume to estimate timing. Music, background noise and changing speech rates can cause drift. Check the result against the recording. This mode cannot infer words from audio.
- Use UTF-8 text with basic Latin lettering. The renderer capitalizes text. A slash is reserved for a line break in a cue sheet.

## Edit and verify

Add `--save-cues edit.json` to any automatic mode to save an editable timeline. The planner groups short phrases and chooses type, track, pop and fold effects. Review faces, reading time and emphasis manually. See the [cue guide](references/cues.md) for all nine effects, colors, positions and timing overrides.

```sh
python bold_captions.py clip.mp4 edit.json
python bold_captions.py clip.mp4 edit.json --output revised.mp4
python bold_captions.py clip.mp4 custom.json --words words.json --width 1080 --fps 50 --output smooth.mp4
```

Omit `--output` to check layout only. Custom cues need explicit start and stop times or matching word timings. By default the renderer uses the source display size and average frame rate, encodes SDR H.264, and keeps the first audio track. It copies AAC, MP3 and ALAC or converts other audio to AAC. It checks geometry, decodes the result and verifies copied audio packets for MP4, MOV and M4V inputs.

**Fonts.** For the original style put your copy of The Bold Font at `assets/THEBOLDFONT-FREEVERSION.ttf` or use `--font path/to/font.ttf`. Otherwise the renderer tries DejaVu Sans Bold. The outline uses Verdana Bold at the Linux msttcorefonts location if available, then falls back to the main font. Use `--box-font` to override it. Local font files are excluded from Git. Different fonts change line widths.

## Optional English transcription and alignment

Only the separate `align_english.py` helper uses a model. Skip this section for a model-free workflow. With curl installed, it downloads a SHA-256-verified quantized wav2vec2 model from Hugging Face on first use and caches it in `~/.cache/bold-captions` (or under XDG_CACHE_HOME). Audio stays local.

```sh
python -m pip install onnxruntime==1.32.0
python align_english.py clip.mp4 draft-words.json
python align_english.py clip.mp4 verified-words.json --transcript speech.txt
python bold_captions.py clip.mp4 --words verified-words.json --output aligned.mp4
```

Check the phonetic draft against the recording and write corrected plain English in speech.txt, spelling out numbers, before the second command.

## Tests

Run `python -m unittest -v` from this directory. The tests generate temporary video and audio, exercise each model-free input mode, and check timing, cue replay, coverage and overwrite protection.
