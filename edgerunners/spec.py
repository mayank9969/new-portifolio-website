#!/usr/bin/env python3
"""
BLOOD // WATER edit rig — shared spec loader.

Loads edgerunners/timeline.json and resolves it into concrete, per-frame
render parameters. Every other tool (build.py, effects.py, audio.py,
tools/*, server.py) imports this so there is exactly ONE source of truth.

Nothing here renders anything; it only answers questions like
"what does frame 3400 look like and where does its audio come from?".
"""
from __future__ import annotations

import copy
import json
import math
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                      # repo root
PKG = os.path.join(ROOT, "edgerunners")
SOURCE = os.path.join(PKG, "source")
MUSIC = os.path.join(PKG, "music")
VO = os.path.join(PKG, "audio")
OUT = os.path.join(PKG, "output")
SEG = os.path.join(OUT, "segments")
FRAMES = os.path.join(OUT, "frames")
TESTSRC = os.path.join(OUT, "testfootage")
SFX = os.path.join(OUT, "sfx")
WEB = os.path.join(PKG, "web")

TIMELINE_JSON = os.path.join(PKG, "timeline.json")
SILENT = os.path.join(OUT, "picture_silent.mp4")
MIX_WAV = os.path.join(OUT, "mix.wav")
MASTER = os.path.join(OUT, "blood_water_edit_2160p60.mp4")
SHARE = os.path.join(OUT, "blood_water_edit_share.mp4")
STATUS_JSON = os.path.join(OUT, "status.json")

VIDEO_EXT = (".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi", ".ts", ".mxf")
AUDIO_EXT = (".mp3", ".m4a", ".wav", ".flac", ".ogg", ".opus", ".aac")

# Colour tuples in this project are (B, G, R) — the native channel order of
# both OpenCV and ffmpeg's bgr24, which is what the render path uses end to end.
# hex01() converts "#RRGGBB" accordingly. Cyan and magenta happen to be
# symmetric under the swap; red and blue are not, hence the ordering below.
NAMED_COLORS = {
    "white": (1.00, 1.00, 1.00),
    "black": (0.00, 0.00, 0.00),
    "cyan": (1.00, 1.00, 0.00),
    "magenta": (1.00, 0.00, 1.00),
    "red": (0.22, 0.12, 1.00),
    "blue": (1.00, 0.35, 0.15),
}


# ----------------------------------------------------------------- loading
def load_timeline(path: str | None = None) -> dict:
    with open(path or TIMELINE_JSON, "r", encoding="utf-8") as fh:
        tl = json.load(fh)
    tl["_path"] = path or TIMELINE_JSON
    return tl


def hex01(h: str) -> tuple[float, float, float]:
    """'#RRGGBB' -> (B, G, R) floats in 0..1 (the render path's channel order)."""
    h = (h or "#000000").lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    return (b, g, r)


def color(v) -> tuple[float, float, float]:
    if v is None:
        return (1.0, 1.0, 1.0)
    if isinstance(v, str):
        if v.startswith("#"):
            return hex01(v)
        return NAMED_COLORS.get(v.lower(), (1.0, 1.0, 1.0))
    return (float(v[0]), float(v[1]), float(v[2]))


class Spec:
    """Resolved timeline: geometry, cues, profiles, beat maps, sources."""

    def __init__(self, tl: dict | None = None,
                 width: int | None = None, height: int | None = None,
                 fps: float | None = None, fill: str = "cover"):
        self.tl = tl or load_timeline()
        p = self.tl["project"]
        self.W = int(width or p["width"])
        self.H = int(height or p["height"])
        self.fps = float(fps or p["fps"])
        self.fill = fill
        self.duration = float(p["duration"])
        self.total_frames = int(round(self.duration * self.fps))
        self.sr = int(p.get("sample_rate", 48000))
        self.master_crf = int(p.get("master_crf", 16))
        self.master_preset = p.get("master_preset", "slow")
        self.share_crf = int(p.get("share_crf", 23))
        self.share_preset = p.get("share_preset", "veryfast")
        self.profiles = self.tl.get("vfx_profiles", {})
        self.phases = self.tl.get("phases", [])
        self.cues = sorted(self.tl["cues"], key=lambda c: c["idx"])
        self._beats = {b["id"]: b for b in self.tl.get("beat_maps", [])}
        self._beat_cache: dict[str, list[float]] = {}
        self.drift = []
        self._snap_to_grid()
        self._validate()

    # ------------------------------------------------------- frame snapping
    def _snap_to_grid(self) -> None:
        """Make INTEGER FRAME COUNTS the source of truth.

        Durations and start times in timeline.json are human-editable decimals
        and are therefore allowed to be slightly off-grid (e.g. 5.483 s for a
        329-frame cue at 60 fps, which is really 5.4833333 s). Left alone, that
        produces fractional frame counts, a master whose length drifts from the
        blueprint, and a bass drop that lands a frame or two off the blackout.

        So every cue is snapped: frames = round(dur * fps), dur = frames / fps,
        and start times are rebuilt cumulatively so cues are exactly contiguous
        with no gaps or overlaps. Sub-clip montages are snapped the same way,
        with the final cut absorbing the remainder so the montage always sums to
        its cue exactly. Any authored value that moved by more than half a frame
        is recorded in self.drift so the correction is visible, never silent.
        """
        fps = self.fps
        t = 0.0
        for c in self.cues:
            authored_t = float(c.get("t", t))
            if abs(authored_t - t) * fps > 0.5:
                self.drift.append(
                    f'{c["id"]}: authored start {authored_t:.6f}s snapped to '
                    f'{t:.6f}s (frame {int(round(t * fps))})')
            frames = int(round(float(c["dur"]) * fps))
            if frames != float(c["dur"]) * fps:
                self.drift.append(
                    f'{c["id"]}: authored duration {float(c["dur"]):.6f}s '
                    f'({float(c["dur"]) * fps:.3f} frames) snapped to {frames} frames')
            c["frames"] = frames
            c["dur"] = frames / fps
            c["t"] = t
            c["t_frames"] = int(round(t * fps))

            subs = c.get("sub_clips")
            if subs:
                sf = [max(1, int(round(float(s["dur"]) * fps))) for s in subs]
                sf[-1] = frames - sum(sf[:-1])      # may be <= 0: validator flags it
                for s, fr in zip(subs, sf):
                    s["frames"] = fr
                    s["dur"] = fr / fps
            t += c["dur"]
        self._snapped_duration = t

    # ------------------------------------------------------------ geometry
    @property
    def size(self) -> tuple[int, int]:
        return (self.W, self.H)

    def f2t(self, frame: int) -> float:
        return frame / self.fps

    def t2f(self, t: float) -> int:
        return int(round(t * self.fps))

    # ----------------------------------------------------------- validation
    def _validate(self) -> None:
        """Structural validation.

        This is deliberately strict: an earlier version only checked that a
        cue's sub_clip durations summed to the cue duration, which let a
        NEGATIVE final duration cancel out an overflowing montage and pass
        silently — the rapid-fire cut then ran past its own cue and into the
        next scene's time. Every check below is a bug that actually happened or
        a class of bug that would corrupt the master.
        """
        frame = 1.0 / self.fps
        prev_end = 0.0
        problems = []
        for c in self.cues:
            t, d = float(c["t"]), float(c["dur"])
            cid = c["id"]
            if d <= 0:
                problems.append(f"{cid}: non-positive duration {d:.6f}s")
            want = int(round(d * self.fps))
            if want < 1:
                problems.append(f"{cid}: duration {d:.6f}s is less than one frame")
            if "frames" in c and int(c["frames"]) != want:
                problems.append(f'{cid}: frames={c["frames"]} but dur*fps={want}')
            c["frames"] = want
            if abs(d / frame - round(d / frame)) > 1e-6:
                problems.append(f"{cid}: duration {d:.6f}s is not frame-aligned "
                                f"({d / frame:.4f} frames)")
            if t + 1e-6 < prev_end:
                problems.append(f'{cid}: starts at {t:.3f} before previous cue '
                                f'ends {prev_end:.3f}')
            if t < -1e-9:
                problems.append(f"{cid}: negative start time {t:.3f}")
            prev_end = t + d

            subs = c.get("sub_clips")
            if not subs:
                continue
            # every cut must be individually valid, not just sum correctly
            running = 0.0
            for k, s in enumerate(subs, 1):
                sd = float(s["dur"])
                si = float(s.get("src_in", 0.0))
                if sd <= 0:
                    problems.append(f"{cid} cut {k}/{len(subs)}: non-positive "
                                    f"duration {sd:.6f}s")
                if int(round(sd * self.fps)) < 1:
                    problems.append(f"{cid} cut {k}/{len(subs)}: duration "
                                    f"{sd:.6f}s is shorter than one frame")
                if si < -1e-9:
                    problems.append(f"{cid} cut {k}/{len(subs)}: negative "
                                    f"src_in {si:.3f}s")
                running += sd
                if running > d + 1e-6:
                    problems.append(f"{cid} cut {k}/{len(subs)}: montage overruns "
                                    f"the cue ({running:.3f}s > {d:.3f}s)")
            if abs(running - d) > frame * 0.5:
                problems.append(f'{cid}: sub_clips total {running:.3f}s != '
                                f'dur {d:.3f}s')
        if abs(prev_end - self.duration) > frame * 0.5:
            problems.append(f"cues end at {prev_end:.3f}s but project duration "
                            f"is {self.duration:.3f}s")
        # segment-level: every render segment must be at least one frame
        for s in self.segments():
            if s["frames"] < 1:
                problems.append(f'segment {s["name"]}: {s["frames"]} frames')
        self.problems = problems

    # -------------------------------------------------------------- outputs
    @property
    def master_path(self) -> str:
        """Master render path, named for the geometry it ACTUALLY contains.

        A fixed name like blood_water_edit_2160p60.mp4 is a lie the moment
        anyone renders --profile test, so the filename carries the real
        width, height and frame rate.
        """
        return os.path.join(OUT, f"blood_water_edit_{self.W}x{self.H}_"
                                 f"{self.fps:g}fps.mp4")

    @property
    def share_path(self) -> str:
        return os.path.join(OUT, f"blood_water_edit_share_{self.W // 2 or 1}w.mp4")

    # -------------------------------------------------------------- sources
    def resolve_source(self, cid: str, want: str = "video") -> str | None:
        """Find a real file for a scene id, searching source/, music/, audio/."""
        exts = VIDEO_EXT if want == "video" else AUDIO_EXT
        roots = [SOURCE, MUSIC, VO, PKG, OUT]
        for root in roots:
            if not os.path.isdir(root):
                continue
            for name in sorted(os.listdir(root)):
                stem, ext = os.path.splitext(name)
                if ext.lower() in exts and stem.lower() == cid.lower():
                    return os.path.join(root, name)
        return None

    def track_file(self, track: dict) -> str | None:
        for cand in [track.get("file")] + list(track.get("accepts") or []):
            if not cand:
                continue
            p = cand if os.path.isabs(cand) else os.path.join(PKG, cand)
            if os.path.exists(p):
                return p
        stem = os.path.splitext(os.path.basename(track.get("file", "")))[0]
        return self.resolve_source(stem, "audio") if stem else None

    def inventory(self) -> list[dict]:
        """Status of every required source file (drives the web checklist)."""
        rows = []
        for item in self.tl["sources_required"]["video"]:
            path = self.resolve_source(item["id"], "video")
            rows.append({
                "id": item["id"], "kind": "video", "ep": item.get("ep"),
                "expected": item["file"], "what": item["what"],
                "min_seconds": item.get("min_seconds"),
                "found": path or None,
                "basename": os.path.basename(path) if path else None,
            })
        for tr in self.tl["audio_tracks"]:
            if tr.get("kind") == "silence":
                continue
            path = self.track_file(tr)
            rows.append({
                "id": tr["id"], "kind": "audio", "ep": None,
                "expected": tr.get("file"), "what": f'{tr.get("artist", "")} {tr.get("title", "")}'.strip() or tr.get("role"),
                "min_seconds": None,
                "found": path or None,
                "basename": os.path.basename(path) if path else None,
            })
        return rows

    # ------------------------------------------------------------- beat maps
    def beat_times(self, beat_id: str) -> list[float]:
        """Absolute timeline times of every hit in a beat map (cached)."""
        if beat_id in self._beat_cache:
            return self._beat_cache[beat_id]
        b = self._beats.get(beat_id)
        if not b:
            self._beat_cache[beat_id] = []
            return []
        period = 60.0 / float(b["bpm"])
        if b.get("grid") == "bar":
            period *= 4
        out, t = [], float(b["from"])
        while t <= float(b["to"]) + 1e-9:
            out.append(round(t, 6))
            t += period
        self._beat_cache[beat_id] = out
        return out

    def beat_env(self, beat_id: str, t_abs: float, attack: float = 0.008,
                 release: float = 0.11) -> float:
        """0..1 envelope: spikes to 1.0 on a hit, decays over `release`."""
        if not beat_id:
            return 0.0
        best = 0.0
        for hit in self.beat_times(beat_id):
            d = t_abs - hit
            if -attack <= d <= 0:
                v = 1.0
            elif 0 < d <= release:
                v = 1.0 - (d / release)
                v = v * v
            else:
                continue
            if v > best:
                best = v
        return best

    # ---------------------------------------------------------- cue lookup
    def cue_at(self, t_abs: float) -> dict | None:
        for c in self.cues:
            if c["t"] - 1e-9 <= t_abs < c["t"] + c["dur"] - 1e-9:
                return c
        return None

    def phase_at(self, t_abs: float) -> dict | None:
        for p in self.phases:
            if p["start"] - 1e-9 <= t_abs < p["end"] - 1e-9:
                return p
        return None

    # ------------------------------------------------------ resolved render
    def resolve_cue(self, cue: dict) -> dict:
        """Profile + cue overrides -> one flat dict of concrete FX numbers.

        Everything is deep-copied first: the profiles are shared by many cues,
        and the hex->tuple resolution below must not mutate them.
        """
        prof = self.profiles.get(cue.get("profile", ""), {})
        fx: dict = {}
        for key in ("grade", "glow", "chroma", "rgb_split", "pixel_sort",
                    "shake", "flash", "blackout", "vignette", "grain",
                    "radial_blur"):
            if key in prof:
                fx[key] = copy.deepcopy(prof[key])
        fx = _deep_merge(fx, copy.deepcopy(cue.get("fx", {})))
        entry = copy.deepcopy(cue.get("entry") or {})
        exit_ = copy.deepcopy(cue.get("exit") or {})

        # Resolve the blueprint's hex colour specs ("#0A1F3D" etc.) into the
        # (B,G,R) float tuples the render path consumes. A cue-level hex always
        # wins over the profile's; a literal tuple passes straight through.
        gr = fx.get("grade")
        if isinstance(gr, dict):
            for hk, tk in (("lift_hex", "lift"), ("gain_hex", "gain"),
                           ("gain2_hex", "gain2")):
                if gr.get(hk):
                    gr[tk] = hex01(gr[hk])
        for blk in ("flash", "blackout"):
            b = fx.get(blk)
            if not isinstance(b, dict):
                continue
            if isinstance(b.get("color"), str):
                b["color"] = color(b["color"])
            for p in b.get("pattern") or []:
                if isinstance(p.get("color"), str):
                    p["color"] = color(p["color"])
        ef = entry.get("flash")
        if isinstance(ef, dict) and isinstance(ef.get("color"), str):
            ef["color"] = color(ef["color"])

        r = {
            "idx": cue["idx"], "id": cue["id"], "phase": cue["phase"],
            "t": float(cue["t"]), "dur": float(cue["dur"]),
            "frames": int(cue["frames"]),
            "src_in": float(cue.get("src_in", 0.0)),
            "speed": float(cue.get("speed", 1.0)),
            "ep": cue.get("ep"), "desc": cue.get("desc", ""),
            "sync": cue.get("sync", ""), "note": cue.get("note", ""),
            "motion": cue.get("motion"),
            "sub_clips": cue.get("sub_clips"),
            "entry": entry,
            "exit": exit_,
            "interpolate": cue.get("interpolate"),
            "fx": fx,
            "profile": cue.get("profile", ""),
            "profile_label": prof.get("label", ""),
        }
        r["end"] = r["t"] + r["dur"]
        return r

    def resolved_cues(self) -> list[dict]:
        return [self.resolve_cue(c) for c in self.cues]

    # ------------------------------------------------- segment source table
    def segments(self) -> list[dict]:
        """
        Flat list of picture segments in render order. A cue with sub_clips
        explodes into N hard cuts (the PDF's 'rapid-fire montage').
        """
        segs = []
        for cue in self.cues:
            rc = self.resolve_cue(cue)
            subs = rc["sub_clips"]
            if not subs:
                subs = [{"src_in": rc["src_in"], "dur": rc["dur"]}]
            t_cursor = rc["t"]
            for k, s in enumerate(subs):
                d = float(s["dur"])
                segs.append({
                    "name": f'{rc["idx"]:02d}_{rc["id"]}' + (f"_s{k + 1:02d}" if len(subs) > 1 else ""),
                    "cue": rc, "part": k + 1, "parts": len(subs),
                    "t": round(t_cursor, 6), "dur": d,
                    "frames": int(round(d * self.fps)),
                    "src_in": float(s.get("src_in", rc["src_in"])),
                    "speed": rc["speed"],
                })
                t_cursor += d
        return segs

    # ------------------------------------------------------------- timeline
    def timeline_json(self) -> dict:
        """Everything the web preview needs to draw the edit."""
        return {
            "meta": self.tl.get("meta", {}),
            "project": {**self.tl["project"], "width": self.W, "height": self.H,
                        "fps": self.fps, "total_frames": self.total_frames},
            "phases": self.phases,
            "audio_tracks": self.tl["audio_tracks"],
            "sfx_events": self.tl["sfx_events"],
            "beat_maps": self.tl.get("beat_maps", []),
            "cues": self.resolved_cues(),
            "segments": [{k: v for k, v in s.items() if k != "cue"} | {"cue_id": s["cue"]["id"]}
                         for s in self.segments()],
            "vfx_profiles": self.profiles,
            "inventory": self.inventory(),
            "problems": self.problems,
        }


def _deep_merge(base, over):
    out = dict(base or {})
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


PROFILES = {
    "4k":       dict(W=3840, H=2160, crf=None, preset=None, label="3840x2160 (PDF spec)"),
    "1080p":    dict(W=1920, H=1080, crf=None, preset=None, label="1920x1080"),
    "vertical": dict(W=1080, H=1920, crf=None, preset=None, label="1080x1920 (TikTok/Reels/Shorts)"),
    "720p":     dict(W=1280, H=720,  crf=None, preset=None, label="1280x720 (fast draft)"),
    "test":     dict(W=960,  H=540,  crf=28, preset="veryfast", label="960x540 (rig smoke test)"),
}


def make_spec(profile: str = "4k", fill: str = "cover",
              fps: float | None = None) -> Spec:
    pr = PROFILES.get(profile, PROFILES["4k"])
    tl = load_timeline()
    if pr.get("crf"):
        tl["project"]["master_crf"] = pr["crf"]
    if pr.get("preset"):
        tl["project"]["master_preset"] = pr["preset"]
    return Spec(tl, width=pr["W"], height=pr["H"], fps=fps, fill=fill)


if __name__ == "__main__":
    s = Spec()
    print(f'{s.W}x{s.H} @ {s.fps} fps — {s.duration:.3f}s — {s.total_frames} frames')
    print(f'cues: {len(s.cues)}   segments: {len(s.segments())}')
    for p in s.phases:
        print(f'  Phase {p["id"]}: {p["start"]:.3f}-{p["end"]:.3f}s  {p["name"]}')
    if s.problems:
        print("PROBLEMS:")
        for x in s.problems:
            print("  !", x)
    else:
        print("timeline validated: no gaps, no overlaps, frame counts exact.")
