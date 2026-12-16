# Cue guide

Create a JSON array of objects. Each object represents one animated block. The only required field with word timings is `text`. Use `/` for a line break, uppercase for display, a straight apostrophe for contractions, and occasional ellipses for pauses. All words in all blocks together must match the timing file in order. Write new text for the current clip.

## Choose the motion by meaning

| effect | Treatment | Typical use |
| --- | --- | --- |
| `type` | White, soft dark halo. Moving first row and successive letter reveals, then letter-by-letter exit | Opening and main story beats. Use `accent` on one key word |
| `track` | Small, spaced letters grow together in about 155 ms | Compact setup, question or reset. Add `"exit":"type"` for a cascading exit |
| `pop` | Yellow by default. Rapid scale from 54% to full, slow growth, short black extrusion and fade | A strong isolated phrase. Set `"color":"red"` on a sharp contrast. Use `"angle":-11.7` on an occasional punch line |
| `word` | Yellow words fade on and off in sequence while the line drifts left | Transition or qualifier above a departing block |
| `fold` | Green-to-blue middle line unfolds vertically, lifting the white top line, then folds back down | Three lines, optionally four with two middle lines. Place the stressed word in the middle |
| `slide` | Left-aligned white rows enter in sequence | A longer explanation of three or four short lines |
| `wave` | Tracked white letters settle individually with a hard shadow | Supporting lines above and below an outline |
| `box` | Red Verdana Bold in a thin white rounded outline traced clockwise then erased | One pivotal word. Keep level. Uses Verdana Bold when available, otherwise the main font |
| `fade` | Simple opacity ramp in and out | Quiet handoffs |

Use white as the base. The original uses The Bold Font by Sven Pels for the geometric capitals. The palette is white, yellow `#FFF900`, red `#FF2000` and the preset green-blue gradient. Avoid adding a filled caption bar or coloring every word. Preserve pauses with brief clear frames.

## Cue examples

These examples are independent. The first relies on word timings. Use 1–4 short lines per block, typically 2–6 words total. The renderer fits the width unless you supply a size.

```json
[
  {"text":"HI LOVELY/LEARNERS !","effect":"type","size":98,"fly":209},
  {"text":"DO YOU KNOW/THAT...","effect":"track","exit":"type"},
  {"text":"SETTING/LANGUAGE/GOALS","effect":"pop","y":1249},
  {"text":"THAT REFLECT/YOUR REALITY","effect":"word"},
  {"text":"CAN/COMPLETELY/INCREASE","effect":"fold","left":true,"x":145},
  {"text":"YOUR SPEED/OF ENGLISH/LEARNING?","effect":"type","accent":"SPEED"}
]
```

Use deliberate overlaps in separate lanes to build one thought. End the stack together. These times demonstrate a three-part reveal in seconds.

```json
[
  {"text":"MEET THE/LANGUAGE","start":12.695,"stop":15.35,"x":450,"y":861,"size":88,"intro":0.41,"fly":180},
  {"text":"WHERE YOU/ARE...","start":13.64,"stop":15.43,"x":466,"y":1110,"size":86,"starts":[0,0.43],"intro":0.58},
  {"text":"RIGHT NOW","start":14.45,"stop":15.54,"effect":"pop","x":464,"y":1368,"angle":-11.8,"outro":0.20}
]
```

For the signature outlined keyword, let the border begin drawing before the stressed word and hold the entire sentence briefly.

```json
[
  {"text":"BUT I DON'T/NECESSARILY","effect":"wave","start":34.14,"stop":37.07,"intro":0.96,"outro":0.68},
  {"text":"BELIEVE","effect":"box","start":35.06,"stop":36.99},
  {"text":"THAT'S THE/CASE","effect":"wave","start":35.61,"stop":37.145,"y":1290,"size":68,"tracking":7.6,"intro":0.54,"outro":0.66}
]
```

## Fine control

- Work in the saved 1080 × 1872 coordinate system. `x` and `y` locate the center, or the left edge and vertical center with `"left":true`. The usable animated region spans y 648–1620. On portrait footage center most phrases at x 450–495, y 1100–1250. Keep the right margin clear. The compositor scales this region to the displayed frame without cropping footage.
- `size` is approximate cap height in reference pixels, usually 80–98 for normal text and 100–136 for emphasis. `lead` is line spacing as a multiplier of size. `tracking` adds pixel spacing. Prefer rewrapping long lines to reducing legibility.
- `color` and `accent_color` take `white`, `yellow`, `red` or `gradient`. `accent` selects the first exact substring. Separate multiple selections with `|`. Put a short accent in its own block if a substring is ambiguous.
- Without explicit times, a block enters 0.16 s before its first word and ends at the next entry or up to 0.40 s after its last word. Override `start` and `stop` for overlapping stacks, quick beats and the last phrase. If no timing file is available, set both for every cue. Keep the final emphasis visible through the cut with `"exit":"snap","outro":0` on a type or pop cue.
- `intro`, `outro` and `fold` are durations in seconds. `starts` gives offsets from the cue start, per row for type, per word for word, or top, middle and bottom for fold. An empty array uses the preset's evenly timed reveals. `fly` sets the entering first row's horizontal travel. `drift` sets total travel over the whole cue. `angle` is clockwise degrees.
- The timeline is editable. Check any fast change where the last word appears briefly, even after a successful geometry check. Extend the cue, reveal slightly earlier, or stack with the next phrase at a different height.
