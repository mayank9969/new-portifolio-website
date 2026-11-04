# Cinematic edit projects

Two blueprint-driven edit projects live in this repository.

| Project | Where | Status | Deliverable |
|---|---|---|---|
| **BLOOD // WATER** — *Cyberpunk: Edgerunners* lyrical edit rig | [`edgerunners/`](edgerunners/README.md) | automation rig + live console | 3840×2160 @ 60 fps, 115.2 s |
| **UNRAVEL** — "From Prodigy to Prophet" 60-second fan edit | `scripts/`, `assets/`, `audio/` | complete | 1920×816 @ 60 fps, 60.1 s |

They are different kinds of artefact. UNRAVEL is a **finished original film** —
every frame and note was synthesised here, so it ships complete. BLOOD // WATER
is an **auto-edit rig**: it assembles *your* footage to a frame-accurate
blueprint, because the scenes and songs it specifies are copyrighted material
that cannot be generated, downloaded, or redistributed. See
[`edgerunners/README.md`](edgerunners/README.md) for that project.

---

# UNRAVEL — "From Prodigy to Prophet" 60-second fan edit

A fully original, AI-crafted cinematic edit built to the master blueprint
**"From Prodigy to Prophet: A Visual and Sonic Blueprint for Narrating Light
Yagami's God Complex in a 60-Second Edit"** — carried by an original score
that follows the emotional arc of the song **"Unravel"** (no copyrighted
audio is used).

**Final deliverable:** `output/unravel_fan_edit_60fps.mp4` —
1920×816 (2.35:1), 60 fps, H.264 CRF 16, AAC 384k, ~60.1 s.

## Structure (blueprint-accurate)

| Act | Time | Picture | Sound |
|-----|------|---------|-------|
| **Ascent** | 0:00–0:20 | School hallway → notebook drops in the alley (`"Write the criminal's name below."`) → flatline + `"CAUSE OF DEATH: HEART ATTACK"` → crowd before the billboard, **KIRA** ignites in white/red | Cold piano, notebook THUD, flatline tone, warm swell → big hit at 0:20 |
| **Apex** | 0:20–0:35 | Worship montage → music drops out → dark void: **"I AM JUSTICE"** + the god-of-a-new-world quote (VO) → throne room returns full force | Driving rock → **drop-out at 0:25** → sparse echo + heartbeat → music crashes back at 0:30 |
| **Fall** | 0:35–1:00 | Empire crumbles (jarring glitch cuts) → toy lion → Near's eye + flash cuts → **"YOU'RE NO GOD."** (VO) → music CUTS → freeze frame on red flash (final beat) → notebook dissolving in the rain → `"THE WORLD DID NOT NEED A GOD."` → fade to black | Frantic dissonance → terrifying peak → **music cut at 0:49.2** (Near speaks) → one final beat at 0:52.6 → silence |

## Build pipeline

```
scripts/compose_audio.py   original 60.1 s score mapped to the blueprint cue sheet
scripts/render_video.py    sfx | render | mux — per-frame compositor + encode
assets/p0*.png             9 blueprint plates (hallway, alley, flatline, billboard,
                           worship, throne, lion, Near's eye, puddle)
assets/shot_*.png          5 empire-crumble plates (storm colossus, mirrors, eye…)
fonts/                     Bebas Neue, Cinzel, Oswald, Marcellus, Noto Sans JP (OFL)
audio/voice_*.wav          Light's "I am justice…" VO, Near's verdict, whispers
```

```bash
.venv/bin/python scripts/compose_audio.py          # score
.venv/bin/python scripts/render_video.py sfx       # audio envelopes
.venv/bin/python scripts/render_video.py render    # frames -> video
.venv/bin/python scripts/render_video.py mux       # + score -> final mp4
```

Video features: Ken Burns moves, quick-cut montage, camera shake, glitch
chromatic shifts, radial-blur, flash frames, billboard-tracked KIRA overlay,
7 audio-reactive overlay layers, per-act colour grade (cool → red/gold →
grey → black), film grain, tracked titles (EN + JP), voice performances for
Light and Near.
