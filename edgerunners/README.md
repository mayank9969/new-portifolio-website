# BLOOD // WATER — auto-edit rig

A frame-accurate, fully automated edit rig built to the master blueprint
**“The Anatomy of a Viral Edit: A Technical Blueprint for a *Cyberpunk:
Edgerunners* Lyrical Edit Using Tom Odell's *Another Love*, a Custom Monologue,
and grandson's *Blood // Water*”** (`_Water'.pdf`).

**This rig edits footage you supply. It never invents any.** No anime frames and
no commercial audio are downloaded, generated, stored, or shipped here — the
sandbox this was built in has no route to YouTube/TikTok/streaming services, and
the two songs are copyrighted masters. What *is* here is the machine that turns
your clips into the finished edit: the exact timeline, every resolved VFX number
from the PDF, and a renderer that applies them.

```
final deliverable   output/blood_water_edit_3840x2160_60fps.mp4
                    3840x2160, 60 fps, H.264 CRF 16, AAC 384k, 115.200 s (6912 frames)
```

The master is named for the geometry it actually contains, so
`--profile 1080p` writes `blood_water_edit_1920x1080_60fps.mp4` and
`--profile test` writes `blood_water_edit_960x540_60fps.mp4` — a fixed
`2160p60` filename would be a lie the moment you render a draft. `build.py share`
additionally writes `blood_water_edit_share.mp4`, which is always clamped to be
*narrower and more compressed than its source* (it refuses to upscale, and forces
CRF at least 6 above the master's) so it can never come out larger than the thing
it is supposed to be a lightweight copy of.

---

## Quick start

```bash
# 1. scaffold the folders + paperwork
.venv/bin/python edgerunners/tools/scaffold.py

# 2. put your files in (names matter, extensions don't)
#    edgerunners/source/ SCN-DT1.mp4 … SCN-BW6.mp4      17 clips
#    edgerunners/music/  another_love.mp3, blood_water.mp3
#    edgerunners/audio/  monologue_david.wav

# 3. check what the rig can see
.venv/bin/python edgerunners/build.py probe

# 4. render the master
.venv/bin/python edgerunners/build.py all
```

Live console (timeline, VFX tables, source checklist, player, build button):

```bash
.venv/bin/python edgerunners/server.py --port 8080   # binds 0.0.0.0
```

---

## The edit (115.2 s, 17 cues, 61 render segments)

| Phase | Edit time | Frames | Audio | Grade | VFX |
|---|---|---|---|---|---|
| **1 — Exhaustion of Humanity** | 0:00.000 – 0:28.400 | 0–1704 | Tom Odell, *Another Love* | desaturated cool; lift `#0A1F3D`, gain `#FF3FA4`, skin pulled 55% to neutral | minimal; 1.5 px chromatic aberration, soft glow, light grain |
| **2 — The Fracture Point** | 0:28.400 – 0:55.783 | 1704–3347 | **AUDIO VOID** → CLUNK + hum → monologue | same split-tone, contrast 1.42, neon +25%, blacks crushed but not pure | RGB channel split 16 px, chaotic flashes, glitch pulses on the words |
| **3 — Reign of the Monster** | 0:55.783 – 1:55.200 | 3347–6912 | grandson, *Blood // Water* | blacks to pure `#000000`, highlights magenta `#FF00FF` + cyan `#00FFFF`, midtones −55% | pixel sort on bass hits, 7–14 px chromatic aberration, shake on hi-hats |

The three structural beats the whole edit hangs on:

* **0:28.400 — frame 1704.** Music dies on a frame. No fade. 58 frames
  (0.9667 s) of *total* silence, then the metallic CLUNK and the mechanical hum.
* **0:53.950 — 4-frame blackout** on the word “sorry.” (`FRAME_COUNT_BLACKOUT`).
* **0:55.783 — frame 3347.** The *Blood // Water* bass drop lands exactly as the
  blackout ends. This alignment *is* the edit.

---

## Files

| Path | What it is |
|---|---|
| `timeline.json` | **The single source of truth.** Every cue, frame count, retime, beat map and VFX value. Edit this, not code. |
| `spec.py` | Loads/validates the timeline; resolves profile + cue overrides into concrete per-frame parameters. |
| `effects.py` | The VFX engine (grade, glow, chroma, RGB split, pixel sort, shake, grain, flashes). |
| `audio.py` | Sound design synthesis + the final 48 kHz stereo mix. |
| `build.py` | The pipeline: `probe / seg / concat / audio / mux / share / poster / all`. |
| `util.py` | ffmpeg discovery, probing, stage logging. |
| `server.py`, `web/` | The live console. |
| `tools/scaffold.py` | Creates folders + `source/CHECKLIST.md` + `audio/MONOLOGUE_SCRIPT.txt`. |
| `tools/make_test_footage.py` | Synthetic stand-in plates for pipeline validation (see below). |
| `source/`, `music/`, `audio/` | **Your** files. Git-ignored except the two generated docs. |
| `output/` | Renders, segments, mix, stills. Git-ignored. |

---

## Pipeline stages

```bash
build.py probe                      # validate timeline + inventory every source
build.py seg                        # per-scene: trim/retime/fit -> VFX -> H.264
build.py seg --only SCN-BW5 --force # rebuild one scene (id, index or segment name)
build.py concat                     # hard-cut assembly, stream copy (lossless)
build.py audio                      # SFX + songs + monologue -> output/mix.wav
build.py mux                        # picture + mix -> the master mp4
build.py share                      # small H.264 cut for uploading/previewing
build.py poster                     # QC stills at chosen timecodes
build.py all                        # seg -> concat -> audio -> mux -> share
```

Each segment is rendered independently, so a failure never costs you the whole
run, and `--only` lets you iterate on one scene. `concat` is a stream copy, so
assembling 61 segments is lossless and instant.

**Profiles:** `--profile 4k` (default, the PDF spec) · `1080p` · `vertical`
(1080×1920 for TikTok/Reels/Shorts) · `720p` · `test` (960×540 smoke test).
**Framing:** `--fill cover` (crop-fill, default) · `contain` (fit inside a
blurred, darkened pad — never crops).

---

## Calibrating the two songs (2 minutes, worth doing)

The rig cuts on absolute edit time, so it needs to know where in each master the
moment you want actually lands.

**Blood // Water** — the bass drop must hit edit time **0:55.783**. Find the
first heavy distorted bassline hit in your file and pass *that* time:

```bash
.venv/bin/python edgerunners/build.py audio --drop 61.4
```

**Another Love** — the hard cut to silence is at **0:28.400**, and it should die
on a vocal peak. If the peak you want is at 1:15.4 in your file:

```bash
.venv/bin/python edgerunners/build.py audio --p1-offset 47.0   # 75.4 - 28.4
```

Both flags recompute `song_offset` for that render only. To make it permanent,
edit `song_offset` in `timeline.json`.

---

## Resolved VFX parameters

Every bracketed placeholder in the PDF's *Concise Technical Execution Prompt* is
resolved to a concrete number in `timeline.json`. `build.py probe` prints them
all; the console renders them as tables.

| PDF placeholder | Resolved value | Where |
|---|---|---|
| `[VALUE_R]`, `[VALUE_C]` (Phase 1 aberration) | red +1.5 px, blue −1.5 px | `p1_dream.chroma` |
| `[VALUE_G]` (glitch threshold) | flashes at 0.55–0.90 peak, 50–70 ms | `SCN-DT4`, `SCN-AV2` |
| `[FRAME_COUNT_SILENCE]` | **58 frames** (0.9667 s) | `audio_tracks.void` |
| `[VALUE_RGB_DRIFT]` | **+16 px horizontal, ±4 px vertical, chaos 0.9** | `SCN-AV2.rgb_split` |
| `[DURATION_GLITCH]` | 5.700 s (the whole SCN-AV2 cue) | `SCN-AV2` |
| `[FRAME_COUNT_BLACKOUT]` | **4 frames** (66 ms) at 0:53.950 | `SCN-AV6.blackout` |
| `[DROP_TIME]` | **55.783 s = frame 3347** | `music_p3.timeline_start` |
| `[PIXEL_SORT_THRESHOLD]` | **0.5** (0.45 on the beatdown) | `p3_nightmare.pixel_sort` |
| `[PIXEL_SORT_ANGLE]` | **vertical** (horizontal on the sprint = speed streaks) | `p3_nightmare`, `SCN-BW4` |
| `[PIXEL_SORT_INTENSITY]` | 0.10–0.20 base + **1.0 × bass envelope** | `pixel_sort.beat_amount` |
| `[HIGH_VALUE_ABERRATION]` | 7–14 px, up to ×2.5 on bass hits | `p3_nightmare.chroma` |
| `[MONTAGE_DURATION]` | **10.700 s = 642 frames, 37 hard cuts on a 225 BPM grid** | `SCN-BW2.sub_clips` |
| `[TIME_1]`, `[TIME_2]` | 28.400 s, 55.783 s | `phases` |
| `[VOLUME_LEVEL]`, `[DURATION_HUM]` | CLUNK 0 dB, hum −4 dB, 25.6 s | `sfx_events` |

Beat maps drive the FX directly: `p3_kicks` (225 BPM, 41 hits) drives
flash + chroma + pixel sort; `p3_hats` (450 BPM, 82 hits) drives camera shake;
`p3_heavy` (112.5 BPM, 40 hits) drives pixel sort + chroma on the slow-motion
beatdown. Pixel-sort and aberration intensity are modulated by the bass
envelope, exactly as p.14 requires.

---

## Sound design

Everything the PDF names as a sound-design asset is synthesised from scratch in
`audio.py` (48 kHz stereo) — no library, no samples:

`SOUND_METALLIC_CLUNK` (inharmonic metal partials + noise transient + sub body) ·
`SOUND_MECHANICAL_HUM` (47 Hz drone, 5 harmonics, 0.27 Hz LFO, swells under the
monologue) · sub-drop · riser · whoosh ×2 · heartbeat (62 BPM) · stutter-glitch.

The monologue is processed to spec: 170 Hz high-pass + 3.4 kHz low-pass (the
muffled inside-the-head quality), a 95 ms / 0.34-decay 4-tap echo, and digital
stutter glitches on “burns them for fuel”, “Just the recoil” and “sorry.”

Recording script with per-line edit timings: `audio/MONOLOGUE_SCRIPT.txt`.
If the VO file is missing the rig synthesises a clearly-labelled **timing
placeholder** so the picture cut still previews correctly. If a song is missing
that slot stays **silent** — it is never filled with substitute audio.

---

## Channel order (read before touching a colour)

The render path is **B,G,R** throughout — the native layout of both OpenCV and
ffmpeg's `bgr24` — so decode → VFX → encode never needs a channel swap.
Index 0 = BLUE, 1 = GREEN, 2 = RED. `spec.hex01("#RRGGBB")` returns `(B, G, R)`,
so blueprint hex codes like `#0A1F3D` land as the cyan-blue shadow tint they
describe. Chromatic aberration pushes RED (index 2) and BLUE (index 0) in
opposite directions while green stays put, which is what makes it read as lens
fringing rather than a stereo pair.

---

## Performance notes (measured, not guessed)

This was built and measured on a 2-CPU / 3 GB sandbox, so the numbers are
pessimistic — but the conclusions transfer:

* `render_frame` at 960×540: **60.7 ms** after optimisation (was 97.1 ms).
* The grade is the hot spot and is **memory-bound, not FLOP-bound**. A 3-D LUT
  was implemented and benchmarked: 3-axis fancy indexing made it **4–6×
  *slower*** than evaluating the arithmetic directly. It was removed. Do not
  reintroduce a LUT without re-measuring.
* In-place evaluation of the identical algebra is **1.3–1.6× faster at 2160p**
  with a max deviation of 2.4e-7 (~1/16000 of one 8-bit step).
* The skin-tone matte is computed at half resolution and upsampled:
  **28.8 → 6.8 ms**. It is a 9σ-blurred mask, so it carries no high-frequency
  detail to lose.

Expect roughly 2.5–4 h for the 2160p master on 2 cores; on an 8-core machine
with `--jobs` it is a fraction of that. `--profile 1080p` is ~4× cheaper and is
the sensible way to check a re-cut before committing to the 4K pass.

---

## Synthetic test plates

`tools/make_test_footage.py` writes abstract colour/motion test patterns into
`source/` — a scrolling perspective grid, a breathing neon horizon, moving
highlights and a burnt-in scene label + timecode.

**They are not anime, not footage from the show, and not the deliverable.** They
exist so the pipeline can be validated end-to-end (24 → 60 fps conform, retime +
motion interpolation, grade, glow, aberration, RGB split, pixel sort, shake,
flashes, concat, mix, mux) with zero copyrighted material in the repo. Replace
them with your own clips under the same filenames and re-run.

---

## Hand-editing instead

`timeline.json` is a complete, self-describing edit decision list: cue in-points,
durations, exact frame counts, retimes, sub-clip montage tables, and every FX
value. Import it into Premiere/Resolve/CapCut, or read the parameter tables and
set them by hand. `build.py probe` prints the full spec dump including beat maps
and SFX events. The rig is a reference implementation, not a walled garden.
