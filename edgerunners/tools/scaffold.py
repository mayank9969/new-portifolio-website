#!/usr/bin/env python3
"""
Create the folders the rig expects and write out the paperwork you need to
source the footage: a monologue recording script, a per-scene sourcing
checklist, and a drop-in README for source/.

    python tools/scaffold.py
"""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
sys.path.insert(0, PKG)
import spec as S  # noqa: E402

MONOLOGUE = """BLOOD // WATER — custom monologue recording script
===================================================

Role: David Martinez. Interior voice — inside his own head, not spoken aloud.
Delivery: intimate, quiet, flat. No acting-up. The closer to a whisper without
being breathy, the better. Slight muffle, small-room echo, subtle digital
glitch are added by the rig (see voice_fx in timeline.json).

Length target: ~24 s. Leave ~0.4 s of air between lines. Record 3 takes.
Sample rate: 48 kHz, mono or stereo, WAV. Save as:
    edgerunners/audio/monologue_david.wav

--------------------------------------------------------------------
LINE 1  (edit time 0:29.500 — over SCN-AV1, the eye widening in surgery)
        "They told me the chrome eats your memories."

LINE 2  (edit time 0:33.700 — over SCN-AV2, memories burning in static)
        "But it doesn't eat them... it burns them for fuel."
        -> beat on "burns" and on "fuel"; those are the glitch flashes.

LINE 3  (edit time 0:38.300 — over SCN-AV3, the forced smile, nosebleed)
        "I traded my pulse so you could breathe."

LINE 4  (edit time 0:42.600 — over SCN-AV4, stepping into the cyberskeleton)
        "I traded my mind so we could fly."

LINE 5  (edit time 0:46.500 — over SCN-AV5, looking at the cyber-hands)
        "You ask what's left inside me now?"

LINE 6  (edit time 0:50.300 — over SCN-AV6, the emotionless face)
        "...Just the recoil."
        -> the pause before "Just" is the edit. Don't rush it.

LINE 7  (edit time 0:52.500 — over SCN-AV6, blackout on the last word)
        "And weapons don't feel sorry."
        -> "sorry." lands on frame 3347-4 blackout. The Blood // Water bass
           drop hits the instant the word ends, at 0:55.783.
--------------------------------------------------------------------

If you record it as one continuous take instead of 7 separate lines, the rig
places the whole file at 0:29.500 — just keep the pacing above and it lines up.
"""


def main():
    sp = S.Spec()
    for d in (S.SOURCE, S.MUSIC, S.VO, S.OUT, S.SEG, S.SFX, S.TESTSRC):
        os.makedirs(d, exist_ok=True)

    with open(os.path.join(S.VO, "MONOLOGUE_SCRIPT.txt"), "w", encoding="utf-8") as fh:
        fh.write(MONOLOGUE)

    lines = [
        "# Source checklist — BLOOD // WATER edit",
        "",
        "Drop files in here named exactly `<ID>.<ext>` (mp4/mov/mkv/webm all work).",
        "The rig resolves by filename stem, so `SCN-BW1.mov` is fine.",
        "`min` = usable seconds the rig needs AFTER its retime, so give it more.",
        "",
        "| ID | Ep | min s | what to grab | used at | retime |",
        "|----|----|-------|--------------|---------|--------|",
    ]
    by_id = {r["id"]: r for r in sp.tl["sources_required"]["video"]}
    for cue in sp.cues:
        r = by_id.get(cue["id"], {})
        t = cue["t"]; d = cue["dur"]
        lines.append(
            f'| `{cue["id"]}` | {cue.get("ep", "?")} | {r.get("min_seconds", "—")} | '
            f'{cue["desc"]} | {int(t // 60)}:{t % 60:06.3f} → '
            f'{int((t + d) // 60)}:{(t + d) % 60:06.3f} ({d:.3f}s) | '
            f'{cue.get("speed", 1.0):g}x |')
    lines += [
        "",
        "## Music (put in `edgerunners/music/`)",
        "",
        "| file | what |",
        "|------|------|",
        "| `another_love.mp3` | Tom Odell — Another Love, full master (~3:55) |",
        "| `blood_water.mp3` | grandson — Blood // Water, full master |",
        "",
        "### Calibrating the two song offsets (2 minutes of work, worth it)",
        "",
        "The rig cuts on absolute edit time. It needs to know where in each master",
        "the moment you want lands.",
        "",
        "**Another Love** — the hard cut to silence is at edit time 0:28.400.",
        "Find the vocal peak you want to die on (the chorus peak works best).",
        "If that peak is at 1:15.4 in your file:",
        "",
        "```bash",
        "python build.py audio --p1-offset 47.0   # 75.4 - 28.4 = 47.0",
        "```",
        "",
        "**Blood // Water** — the bass drop must land on edit time 0:55.783",
        "(frame 3347, the instant the word \"sorry.\" ends). If the first heavy",
        "distorted bassline hit is at 1:01.4 in your file:",
        "",
        "```bash",
        "python build.py audio --drop 61.4",
        "```",
        "",
        "Both flags just recompute `song_offset` for that render — timeline.json is",
        "not modified. To make it permanent, edit `song_offset` in timeline.json.",
        "",
        "## Retiming notes",
        "",
        "* Source is expected to be 24 fps (the PDF's spec). Anything else works —",
        "  every segment is conformed to 60 fps before the VFX pass.",
        "* `speed` < 1.0 = slow motion. SCN-BW5 runs at 0.45x on 24 fps footage,",
        "  which is 53 effective fps, so `minterpolate` motion compensation is",
        "  forced on for that cue. Add `--no-minterpolate` if it is too slow.",
        "* SCN-BW2 and SCN-BW4 are rapid-fire montages: each has a `sub_clips`",
        "  table in timeline.json listing every hard cut and its `src_in`.",
        "  Retarget those `src_in` values at the afterimage/sprint moments in",
        "  your Ep 10 pool clip and the montage rebuilds itself.",
    ]
    with open(os.path.join(S.SOURCE, "CHECKLIST.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")

    with open(os.path.join(S.MUSIC, "README.txt"), "w", encoding="utf-8") as fh:
        fh.write("Put the two songs here:\n"
                 "  another_love.mp3   Tom Odell — Another Love\n"
                 "  blood_water.mp3    grandson — Blood // Water\n"
                 ".m4a/.wav/.flac/.ogg also accepted. Nothing in this folder is committed.\n")

    print("scaffolded:")
    for p in (S.SOURCE, S.MUSIC, S.VO, S.OUT):
        print("  ", os.path.relpath(p, S.ROOT))
    print("wrote:")
    for f in (os.path.join(S.VO, "MONOLOGUE_SCRIPT.txt"),
              os.path.join(S.SOURCE, "CHECKLIST.md"),
              os.path.join(S.MUSIC, "README.txt")):
        print("  ", os.path.relpath(f, S.ROOT))


if __name__ == "__main__":
    main()
