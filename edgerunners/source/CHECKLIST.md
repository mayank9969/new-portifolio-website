# Source checklist — BLOOD // WATER edit

Drop files in here named exactly `<ID>.<ext>` (mp4/mov/mkv/webm all work).
The rig resolves by filename stem, so `SCN-BW1.mov` is fine.
`min` = usable seconds the rig needs AFTER its retime, so give it more.

| ID | Ep | min s | what to grab | used at | retime |
|----|----|-------|--------------|---------|--------|
| `SCN-DT1` | 1 | 7 | Wide shot — David and Lucy on the NCART train, bathed in neon, looking out at the city and the moon. | 0:00.000 → 0:06.600 (6.600s) | 1x |
| `SCN-DT2` | 1 | 5 | David struggling to pay rent — the harsh economic reality of Night City. | 0:06.600 → 0:11.200 (4.600s) | 1x |
| `SCN-DT3` | 1 | 6 | Close-up — David staring at the Sandevistan neuralware implant, weighing its cost and risk. | 0:11.200 → 0:16.600 (5.400s) | 0.85x |
| `SCN-DT4` | 1 | 3 | Flashback-style clip of David's mother, Gloria — his motivation. | 0:16.600 → 0:19.200 (2.600s) | 1x |
| `SCN-DT5` | 1 | 10 | David and Lucy sharing a moment of quiet understanding amid the chaos of the city streets. | 0:19.200 → 0:28.400 (9.200s) | 1x |
| `SCN-AV1` | 1 | 8 | Extreme close-up — David's human eye widening in terror as Doc begins the Sandevistan surgery. | 0:28.400 → 0:32.600 (4.200s) | 0.7x |
| `SCN-AV2` | 1 | 6 | Quick flashing cuts of memories burning away in digital static: Lucy crying, Maine's jacket, David's mother's face. | 0:32.600 → 0:38.300 (5.700s) | 1x |
| `SCN-AV3` | 1 | 6 | David forcing a smile while blood drips from his nose — physical and emotional strain. | 0:38.300 → 0:42.600 (4.300s) | 0.85x |
| `SCN-AV4` | 9 | 5 | David stepping into the massive, terrifying Arasaka cyberskeleton, dwarfed by military-grade machinery. | 0:42.600 → 0:46.800 (4.200s) | 1x |
| `SCN-AV5` | 9 | 6 | David looking down at his massive, metallic, blood-stained cyber-hands for the first time. | 0:46.800 → 0:50.300 (3.500s) | 0.8x |
| `SCN-AV6` | 9 | 8 | Final shot — David's emotionless face as the mechanical hum peaks, just before the drop. | 0:50.300 → 0:55.783 (5.483s) | 0.9x |
| `SCN-BW1` | 10 | 3 | Iconic shot — David walking away from a large explosion, face completely blank, optics glowing red. | 0:55.783 → 0:58.500 (2.717s) | 1x |
| `SCN-BW2` | 10 | 80 | Montage — David activating the Sandevistan, multiple afterimages brutally defeating groups of enemies. | 0:58.500 → 1:09.200 (10.700s) | 1x |
| `SCN-BW3` | 10 | 5 | David standing over a defeated enemy, deadpan expression, crimson blood visible on his chrome. | 1:09.200 → 1:12.400 (3.200s) | 0.75x |
| `SCN-BW4` | 10 | 28 | David sprinting through the Arasaka Tower corridors — a blur of motion against dark neon. | 1:12.400 → 1:20.000 (7.600s) | 1x |
| `SCN-BW5` | 10 | 12 | Final confrontation with Adam Smasher — David savagely beaten, falling to his knees as his suppressants run out. | 1:20.000 → 1:41.000 (21.000s) | 0.45x |
| `SCN-BW6` | 10 | 14 | Final shot — David lying on the ground at the bottom of Arasaka Tower. | 1:41.000 → 1:55.200 (14.200s) | 0.85x |

## Music (put in `edgerunners/music/`)

| file | what |
|------|------|
| `another_love.mp3` | Tom Odell — Another Love, full master (~3:55) |
| `blood_water.mp3` | grandson — Blood // Water, full master |

### Calibrating the two song offsets (2 minutes of work, worth it)

The rig cuts on absolute edit time. It needs to know where in each master
the moment you want lands.

**Another Love** — the hard cut to silence is at edit time 0:28.400.
Find the vocal peak you want to die on (the chorus peak works best).
If that peak is at 1:15.4 in your file:

```bash
python build.py audio --p1-offset 47.0   # 75.4 - 28.4 = 47.0
```

**Blood // Water** — the bass drop must land on edit time 0:55.783
(frame 3347, the instant the word "sorry." ends). If the first heavy
distorted bassline hit is at 1:01.4 in your file:

```bash
python build.py audio --drop 61.4
```

Both flags just recompute `song_offset` for that render — timeline.json is
not modified. To make it permanent, edit `song_offset` in timeline.json.

## Retiming notes

* Source is expected to be 24 fps (the PDF's spec). Anything else works —
  every segment is conformed to 60 fps before the VFX pass.
* `speed` < 1.0 = slow motion. SCN-BW5 runs at 0.45x on 24 fps footage,
  which is 53 effective fps, so `minterpolate` motion compensation is
  forced on for that cue. Add `--no-minterpolate` if it is too slow.
* SCN-BW2 and SCN-BW4 are rapid-fire montages: each has a `sub_clips`
  table in timeline.json listing every hard cut and its `src_in`.
  Retarget those `src_in` values at the afterimage/sprint moments in
  your Ep 10 pool clip and the montage rebuilds itself.
