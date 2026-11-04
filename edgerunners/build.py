#!/usr/bin/env python3
"""
BLOOD // WATER — the auto-edit rig.

Drop your clips + songs into edgerunners/source|music|audio, then:

    python build.py all                      # 3840x2160 @ 60 fps master (PDF spec)
    python build.py all --profile 1080p      # faster preview render
    python build.py all --profile test       # 960x540 smoke test (~1 min)
    python build.py probe                    # what's missing / too short
    python build.py seg --only 13            # re-render one scene only
    python build.py audio --drop 61.4        # calibrate the Blood // Water drop
    python build.py share                    # small H.264 cut for uploading here

Stages
    probe  -> validate timeline + inventory every source file
    seg    -> per-scene: trim / retime / fit -> per-frame VFX -> H.264 segment
    concat -> hard-cut assembly of all segments (stream copy, lossless)
    audio  -> SFX synthesis + songs + monologue -> output/mix.wav
    mux    -> picture + mix -> output/blood_water_edit_2160p60.mp4
    share  -> downscale to a small file that can be committed/previewed

The rig never invents footage: if a clip is missing the stage fails loudly and
tells you exactly which file to add (or run tools/make_test_footage.py to
validate the pipeline with synthetic stand-ins).
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import spec as S                                   # noqa: E402
import effects as FX                               # noqa: E402
from util import ffmpeg_exe, probe, human, StageLog  # noqa: E402

LOG_PREFIX = "  "


def log(*a):
    print(*a, flush=True)


# ------------------------------------------------------------------ probing
def cmd_probe(sp, args):
    log(f'== {sp.tl["meta"]["title"]} — {sp.W}x{sp.H} @ {sp.fps:g} fps ==')
    log(f'   timeline {sp.tl["_path"]}')
    log(f'   duration {sp.duration:.3f}s = {sp.total_frames} frames')
    if sp.problems:
        log("   TIMELINE PROBLEMS:")
        for p in sp.problems:
            log(f'     ! {p}')
    else:
        log("   timeline: validated (no gaps, no overlaps, frame counts exact)")

    segs = sp.segments()
    log(f'   cues {len(sp.cues)}  ->  render segments {len(segs)}')
    for p in sp.phases:
        log(f'     phase {p["id"]}  {p["start"]:>7.3f}-{p["end"]:>7.3f}s  '
            f'{p["frames"][0]:>5}-{p["frames"][1]:<5}  {p["name"]}')

    log("\n   SOURCES")
    missing = []
    for row in sp.inventory():
        if row["found"]:
            info = probe(row["found"])
            d = info.get("duration")
            extra = ""
            if row["min_seconds"] and d is not None and d < row["min_seconds"]:
                extra = f'  <-- TOO SHORT (need >= {row["min_seconds"]}s)'
                missing.append((row["id"], "too short"))
            log(f'     [ok]      {row["id"]:<9} {os.path.basename(row["found"]):<28} '
                f'{d if d is None else round(d, 2)}s '
                f'{info.get("width", "?")}x{info.get("height", "?")} '
                f'{info.get("fps", "?")}fps{extra}')
        else:
            log(f'     [MISSING] {row["id"]:<9} -> {row["expected"]:<28} {row["what"]}')
            missing.append((row["id"], "missing"))

    log("\n   BEAT MAPS")
    for b in sp.tl["beat_maps"]:
        hits = sp.beat_times(b["id"])
        log(f'     {b["id"]:<12} {b["from"]:.3f}-{b["to"]:.3f}s  {b["bpm"]} BPM  '
            f'{len(hits)} hits  drives {", ".join(b["drives"])}')

    log("\n   SFX EVENTS")
    for ev in sp.tl["sfx_events"]:
        log(f'     {ev["at"]:>7.3f}s  {ev["kind"]:<15} {ev["id"]:<13} {ev.get("gain_db", 0):+.1f} dB')

    log("\n   OUTPUTS")
    for p in (S.SEG, S.MIX_WAV, S.SILENT, sp.master_path,
              os.path.join(S.OUT, "blood_water_edit_share.mp4")):
        if os.path.isdir(p):
            n = len([f for f in os.listdir(p) if f.endswith(".mp4")])
            log(f'     {os.path.relpath(p, S.ROOT):<44} dir, {n} segment(s)')
        elif os.path.exists(p):
            log(f'     {os.path.relpath(p, S.ROOT):<44} {human(os.path.getsize(p))}')
        else:
            log(f'     {os.path.relpath(p, S.ROOT):<44} not built')

    if missing:
        log(f'\n   {len(missing)} source(s) not ready: ' +
            ", ".join(f'{i}({w})' for i, w in missing))
        log('   -> put them in edgerunners/source|music|audio, or run')
        log('      .venv/bin/python edgerunners/tools/make_test_footage.py')
    else:
        log("\n   every source resolved — ready to render.")
    return 0 if not missing else 2


# ------------------------------------------------------------------- render
def _fit_filters(sp, scale_only=False):
    W, H = sp.W, sp.H
    if sp.fill == "contain":
        return [f"scale={W}:{H}:force_original_aspect_ratio=decrease:"
                f"flags=lanczos", f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black",
                "setsar=1"]
    return [f"scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos",
            f"crop={W}:{H}", "setsar=1"]


def normalize_segment(src_path, seg, sp, out_raw_cmd, use_minterpolate=True):
    """ffmpeg command that turns one source clip into exactly N 24-bit frames."""
    frames = seg["frames"]
    speed = float(seg["speed"])
    src_in = float(seg["src_in"])
    src_dur = frames / sp.fps * speed
    vf = []
    if abs(speed - 1.0) > 1e-4:
        vf.append(f"setpts=PTS/{speed:.6f}")
        if speed < 1.0 and use_minterpolate:
            # interpolate real in-between frames for the slow-motion cues
            vf.append(f"minterpolate=fps={sp.fps:g}:mi_mode=mci:"
                      f"mc_mode=aobmc:me_mode=bidir:vsbmc=1")
    vf.append(f"fps={sp.fps:g}")
    vf += _fit_filters(sp)
    vf.append("format=bgr24")

    cmd = [ffmpeg_exe(), "-hide_banner", "-loglevel", "error",
           "-ss", f"{max(0.0, src_in):.6f}", "-t", f"{src_dur + 0.35:.6f}",
           "-i", src_path,
           "-vf", ",".join(vf),
           "-frames:v", str(frames),
           "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    return cmd


def render_segment(seg, sp, src_path, args, log=log):
    """Decode -> per-frame VFX -> encode. Returns the segment mp4 path."""
    rc = seg["cue"]
    name = seg["name"]
    out_path = os.path.join(S.SEG, f"{name}.mp4")
    os.makedirs(S.SEG, exist_ok=True)
    if os.path.exists(out_path) and not args.force:
        log(f'    [skip] {name} (exists — use --force to re-render)')
        return out_path

    fx = rc["fx"]
    W, H, fps = sp.W, sp.H, sp.fps
    frames = seg["frames"]
    t0 = seg["t"]
    cue_t = rc["t"]
    cue_dur = rc["dur"]
    phase = rc["phase"]
    # local time inside the CUE (not the sub-clip) so flash patterns stay put
    local_offset = t0 - cue_t

    dec = normalize_segment(src_path, seg, sp, None,
                            use_minterpolate=(not args.no_minterpolate))
    enc = [ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}",
           "-r", f"{fps:g}", "-i", "-",
           "-an", "-c:v", "libx264", "-preset", args.preset or sp.master_preset,
           "-crf", str(args.crf if args.crf is not None else sp.master_crf),
           "-pix_fmt", sp.tl["project"]["pix_fmt"],
           "-colorspace", "bt709", "-color_primaries", "bt709",
           "-color_trc", "bt709", "-g", str(int(fps * 2)),
           "-movflags", "+faststart", out_path]

    log(f'    [seg ] {name}  {frames} fr  t={t0:.3f}-{t0 + seg["dur"]:.3f}s  '
        f'src_in={seg["src_in"]:.2f}s speed={seg["speed"]:g}  {W}x{H}')

    pdec = subprocess.Popen(dec, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    penc = subprocess.Popen(enc, stdin=subprocess.PIPE,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    frame_bytes = W * H * 3
    env_cache: dict[str, float] = {}

    def env(beat_id, t_abs):
        if not beat_id:
            return 0.0
        k = f'{beat_id}:{round(t_abs, 4)}'
        v = env_cache.get(k)
        if v is None:
            if len(env_cache) > 4096:
                env_cache.clear()
            v = sp.beat_env(beat_id, t_abs)
            env_cache[k] = v
        return v

    written = 0
    last = None
    try:
        for i in range(frames):
            raw = pdec.stdout.read(frame_bytes)
            if raw is None or len(raw) < frame_bytes:
                break
            src = np.frombuffer(raw, np.uint8).reshape(H, W, 3).astype(np.float32) / 255.0
            last = src
            t_abs = t0 + i / fps
            t_local = local_offset + i / fps
            img = FX.render_frame(src, W, H, t_local, t_abs, fx, i,
                                  motion=rc.get("motion"),
                                  env=lambda b, _t=t_abs: env(b, _t),
                                  mode=sp.fill, phase=phase)
            img = FX.apply_entry_flash(img, rc.get("entry"), t_local)
            img = FX.apply_edge_fades(img, rc.get("entry") or {}, rc.get("exit") or {},
                                      t_local, cue_dur, fps)
            penc.stdin.write(np.clip(img * 255.0, 0, 255).astype(np.uint8).tobytes())
            written += 1
            if args.progress and written % args.progress == 0:
                log(f'           {written}/{frames} frames')
    except BrokenPipeError:
        pass
    finally:
        # if the source ran dry, hold the last frame so the cut stays frame-accurate
        if last is not None and written < frames:
            log(f'           ! source ran dry at frame {written}/{frames} — holding last frame')
            for i in range(written, frames):
                t_abs = t0 + i / fps
                t_local = local_offset + i / fps
                img = FX.render_frame(last, W, H, t_local, t_abs, fx, i,
                                      motion=rc.get("motion"),
                                      env=lambda b, _t=t_abs: env(b, _t),
                                      mode=sp.fill, phase=phase)
                penc.stdin.write(np.clip(img * 255.0, 0, 255).astype(np.uint8).tobytes())
                written += 1
        try:
            penc.stdin.close()
        except Exception:
            pass
        pdec.stdout.close()
        pdec.wait()
        err = penc.stderr.read().decode("utf-8", "replace") if penc.stderr else ""
        rc_enc = penc.wait()
    if rc_enc != 0:
        raise RuntimeError(f"encoder failed for {name}: {err[-1500:]}")
    if written != frames:
        raise RuntimeError(f"{name}: wrote {written}/{frames} frames")
    return out_path


def _render_worker(payload):
    """Render one segment in a worker process (used by --jobs > 1).

    The Spec is rebuilt inside the worker from timeline.json rather than
    pickled; the segment dict itself is plain JSON-compatible data.
    """
    from types import SimpleNamespace
    seg, prof, fill, fps, crf, preset, no_mint, force = payload
    try:
        sp = S.make_spec(prof, fill=fill, fps=fps)
        src = sp.resolve_source(seg["cue"]["id"], "video")
        if not src:
            return (seg["name"], False, "missing source clip")
        wargs = SimpleNamespace(force=force, crf=crf, preset=preset,
                                no_minterpolate=no_mint, progress=0)
        render_segment(seg, sp, src, wargs, log=lambda *a: None)
        return (seg["name"], True, "")
    except Exception as exc:                              # noqa: BLE001
        return (seg["name"], False, f"{type(exc).__name__}: {exc}")


def cmd_seg(sp, args):
    segs = sp.segments()
    if args.only:
        want = {w.strip().lower() for w in args.only.split(",")}
        segs = [s for s in segs
                if s["cue"]["id"].lower() in want or str(s["cue"]["idx"]) in want
                or s["name"].lower() in want]
        if not segs:
            log(f'   ! --only {args.only} matched nothing')
            return 1
    os.makedirs(S.SEG, exist_ok=True)
    t_start = time.time()
    st = StageLog(S.STATUS_JSON) if args.status else None
    missing = []

    # ---- parallel path: segments are fully independent, so they farm out
    if args.jobs and args.jobs > 1 and len(segs) > 1:
        import concurrent.futures as cf
        todo = []
        for seg in segs:
            out_path = os.path.join(S.SEG, f'{seg["name"]}.mp4')
            if os.path.exists(out_path) and not args.force:
                continue
            if not sp.resolve_source(seg["cue"]["id"], "video"):
                missing.append(seg["cue"]["id"])
                continue
            todo.append(seg)
        log(f'   rendering {len(todo)} segment(s) across {args.jobs} workers '
            f'({len(segs) - len(todo)} skipped/cached, {len(missing)} missing)')
        payload = [(seg, args.profile, sp.fill, sp.fps, args.crf, args.preset,
                    args.no_minterpolate, args.force) for seg in todo]
        done = 0
        failed = []
        with cf.ProcessPoolExecutor(max_workers=args.jobs) as ex:
            for name, ok, err in ex.map(_render_worker, payload):
                done += 1
                el = time.time() - t_start
                if ok:
                    log(f'   [{done}/{len(todo)}] {name}  ok  '
                        f'({el:.0f}s elapsed, ~{el / done * (len(todo) - done):.0f}s left)')
                else:
                    failed.append((name, err))
                    log(f'   [{done}/{len(todo)}] {name}  FAILED: {err}')
                if st:
                    st.write({"stage": "seg", "done": done, "total": len(todo),
                              "current": name, "jobs": args.jobs,
                              "profile": f'{sp.W}x{sp.H}@{sp.fps:g}',
                              "elapsed": round(el, 1),
                              "eta_seconds": round(el / max(1, done) * (len(todo) - done))})
        if failed:
            log(f'   {len(failed)} segment(s) failed:')
            for n, e in failed[:10]:
                log(f'     ! {n}: {e}')
            return 1
        if missing:
            log('   missing: ' + ", ".join(sorted(set(missing))))
            return 2
        return 0

    done = 0
    for k, seg in enumerate(segs, 1):
        cid = seg["cue"]["id"]
        src = sp.resolve_source(cid, "video")
        if not src:
            missing.append(cid)
            log(f'    [MISS] {cid}: no clip found — expected edgerunners/source/{cid}.<ext>')
            continue
        log(f'   ({k}/{len(segs)}) {cid}  <- {os.path.relpath(src, S.ROOT)}')
        if st:
            st.write({"stage": "seg", "done": done, "total": len(segs),
                      "current": cid, "seg_index": k,
                      "profile": f'{sp.W}x{sp.H}@{sp.fps:g}'})
        t_seg = time.time()
        render_segment(seg, sp, src, args)
        done += 1
        if st:
            el = time.time() - t_start
            st.write({"stage": "seg", "done": done, "total": len(segs),
                      "current": cid, "seg_index": k,
                      "profile": f'{sp.W}x{sp.H}@{sp.fps:g}',
                      "last_seg_seconds": round(time.time() - t_seg, 2),
                      "last_seg_frames": seg["frames"],
                      "fps_observed": round(seg["frames"] / max(1e-6, time.time() - t_seg), 2),
                      "eta_seconds": round(el / max(1, done) * (len(segs) - done)),
                      "elapsed": round(el, 1)})
    log(f'   segments rendered: {done}/{len(segs)} in {time.time() - t_start:.1f}s')
    if missing:
        log('   missing: ' + ", ".join(sorted(set(missing))))
        return 2
    return 0


# ------------------------------------------------------------------- concat
def cmd_concat(sp, args):
    segs = sp.segments()
    files = [os.path.join(S.SEG, f'{s["name"]}.mp4') for s in segs]
    absent = [f for f in files if not os.path.exists(f)]
    if absent:
        log(f'   ! {len(absent)} segment(s) not rendered yet, e.g. {os.path.basename(absent[0])}')
        log('     run: build.py seg')
        return 2
    os.makedirs(S.OUT, exist_ok=True)
    lst = os.path.join(S.OUT, "concat.txt")
    with open(lst, "w", encoding="utf-8") as fh:
        for f in files:
            fh.write("file '" + f.replace("'", "'\\''") + "'\n")
    total_frames = sum(s["frames"] for s in segs)
    log(f'   concat {len(files)} segments -> {total_frames} frames '
        f'({total_frames / sp.fps:.3f}s)')
    cmd = ["-y", "-hide_banner", "-loglevel", "error", "-f", "concat",
           "-safe", "0", "-i", lst, "-c", "copy", "-movflags", "+faststart",
           S.SILENT]
    subprocess.run(cmd[:0] + [ffmpeg_exe()] + cmd, check=True)
    info = probe(S.SILENT)
    log(f'   -> {os.path.relpath(S.SILENT, S.ROOT)}  {human(os.path.getsize(S.SILENT))} '
        f'{info.get("duration", 0):.3f}s')
    if abs(info.get("duration", 0) - sp.duration) > 0.06:
        log(f'   ! duration {info.get("duration"):.3f}s != timeline {sp.duration:.3f}s')
    return 0


# -------------------------------------------------------------------- audio
def cmd_audio(sp, args):
    import audio as A
    log(f'   building the audio bed @ {sp.sr} Hz stereo, {sp.duration:.3f}s')
    A.build_mix(sp, drop_at=args.drop, p1_offset=args.p1_offset,
                force_sfx=args.force_sfx, log=log)
    return 0


# ---------------------------------------------------------------------- mux
def cmd_mux(sp, args):
    for p, what in ((S.SILENT, "picture (run: build.py concat)"),
                    (S.MIX_WAV, "audio (run: build.py audio)")):
        if not os.path.exists(p):
            log(f'   ! missing {what}')
            return 2
    out = args.out or sp.master_path
    log(f'   mux -> {os.path.relpath(out, S.ROOT)}')
    cmd = [ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error",
           "-i", S.SILENT, "-i", S.MIX_WAV,
           "-map", "0:v:0", "-map", "1:a:0",
           "-c:v", "copy", "-c:a", "aac", "-b:a", str(args.ab or 384) + "k",
           "-ar", str(sp.sr), "-shortest",
           "-movflags", "+faststart", out]
    subprocess.run(cmd, check=True)
    info = probe(out)
    log(f'   OK {human(os.path.getsize(out))}  {info.get("width")}x{info.get("height")}  '
        f'{info.get("duration", 0):.3f}s  {info.get("fps")} fps')
    return 0


def cmd_share(sp, args):
    master = sp.master_path
    src = args.src or (master if os.path.exists(master) else S.SILENT)
    if not os.path.exists(src):
        log('   ! nothing to downscale yet (run: build.py mux)')
        return 2
    out = args.out or os.path.join(S.OUT, "blood_water_edit_share.mp4")

    # A share cut exists to be SMALL. Two ways it can come out bigger than the
    # master, both of which actually happened: upscaling a small master to the
    # requested width, and re-encoding at a lower CRF (higher quality) than the
    # master. Clamp the width to the source and force the CRF above the
    # master's, so the result is always a genuine downgrade.
    info = probe(src)
    src_w = int(info.get("width") or sp.W)
    want_w = int(args.width or 1280)
    w = max(320, min(want_w, src_w))
    crf = int(args.crf or 0) or max(26, sp.master_crf + 6)
    if w != want_w:
        log(f'   share width clamped {want_w} -> {w} (never upscale the master)')
    log(f'   share cut -> {os.path.relpath(out, S.ROOT)}  ({w}px wide, crf {crf})')
    cmd = [ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error", "-i", src]
    if os.path.exists(S.MIX_WAV) and src == S.SILENT:
        cmd += ["-i", S.MIX_WAV, "-map", "0:v:0", "-map", "1:a:0",
                "-c:a", "aac", "-b:a", "160k", "-shortest"]
    else:
        cmd += ["-map", "0", "-c:a", "aac", "-b:a", "160k"]
    cmd += ["-vf", f"scale={w}:-2:flags=lanczos",
            "-c:v", "libx264", "-preset", args.preset or "veryfast",
            "-crf", str(crf), "-pix_fmt", "yuv420p",
            "-r", f"{sp.fps:g}", "-movflags", "+faststart", out]
    subprocess.run(cmd, check=True)
    src_mb = os.path.getsize(src) / 1e6
    out_mb = os.path.getsize(out) / 1e6
    log(f'   OK {human(os.path.getsize(out))}  '
        f'(source {human(os.path.getsize(src))}, {out_mb / max(src_mb, 1e-9) * 100:.0f}% of it)')
    if out_mb > src_mb:
        log('   ! share cut is still larger than its source — raise --crf')
    return 0


def cmd_poster(sp, args):
    """Grab a few stills for the web preview / QC."""
    share = os.path.join(S.OUT, "blood_water_edit_share.mp4")
    src = args.src or next((p for p in (share, sp.master_path, S.SILENT)
                            if os.path.exists(p)), None)
    if not src:
        log('   ! nothing to grab stills from yet (run: build.py mux)')
        return 2
    if not os.path.exists(src):
        return 2
    times = args.times.split(",") if args.times else ["2.0", "20.0", "34.0", "44.0", "57.0", "75.0", "90.0", "108.0"]
    os.makedirs(os.path.join(S.OUT, "stills"), exist_ok=True)
    for t in times:
        out = os.path.join(S.OUT, "stills", f'frame_{float(t):07.3f}.jpg')
        subprocess.run([ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error",
                        "-ss", t, "-i", src, "-frames:v", "1",
                        "-vf", f"scale={args.width or 960}:-2:flags=lanczos",
                        "-q:v", "3", out], check=True)
        log(f'   still {os.path.relpath(out, S.ROOT)}')
    return 0


# ---------------------------------------------------------------------- all
def cmd_all(sp, args):
    stages = ["seg", "concat", "audio", "mux", "share"]
    if args.stages:
        stages = [s.strip() for s in args.stages.split(",") if s.strip()]
    st = StageLog(S.STATUS_JSON) if args.status else None
    t0 = time.time()
    for i, stage in enumerate(stages, 1):
        log(f'\n=== [{i}/{len(stages)}] {stage.upper()} ===')
        if st:
            st.write({"stage": stage, "index": i, "total": len(stages),
                      "profile": f'{sp.W}x{sp.H}@{sp.fps:g}', "done": 0,
                      "started": t0})
        code = {"seg": cmd_seg, "concat": cmd_concat, "audio": cmd_audio,
                "mux": cmd_mux, "share": cmd_share, "poster": cmd_poster,
                "probe": cmd_probe}[stage](sp, args)
        if code not in (0, 2):
            return code
        if code == 2 and stage in ("seg", "concat", "mux"):
            log(f'   stopping: {stage} incomplete')
            return 2
    _share = os.path.join(S.OUT, "blood_water_edit_share.mp4")
    if st:
        st.write({"stage": "done", "index": len(stages), "total": len(stages),
                  "elapsed": round(time.time() - t0, 1), "done": len(stages),
                  "profile": f'{sp.W}x{sp.H}@{sp.fps:g}',
                  "master": sp.master_path if os.path.exists(sp.master_path) else None,
                  "master_bytes": os.path.getsize(sp.master_path) if os.path.exists(sp.master_path) else 0,
                  "share": _share if os.path.exists(_share) else None,
                  "share_bytes": os.path.getsize(_share) if os.path.exists(_share) else 0})
    log(f'\n=== done in {time.time() - t0:.1f}s ===')
    return 0


# --------------------------------------------------------------------- cli
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", nargs="?", default="probe",
                    choices=["probe", "seg", "concat", "audio", "mux", "share",
                             "poster", "all"])
    ap.add_argument("--profile", default="4k", choices=sorted(S.PROFILES))
    ap.add_argument("--fill", default="cover", choices=["cover", "contain"])
    ap.add_argument("--fps", type=float, default=None)
    ap.add_argument("--timeline", default=None)
    ap.add_argument("--only", default=None, help="scene ids to render (comma separated)")
    ap.add_argument("--force", action="store_true", help="re-render existing segments")
    ap.add_argument("--crf", type=int, default=None)
    ap.add_argument("--preset", default=None)
    ap.add_argument("--ab", type=int, default=None, help="AAC bitrate (kbps) for mux")
    ap.add_argument("--out", default=None)
    ap.add_argument("--src", default=None)
    ap.add_argument("--width", type=int, default=None)
    ap.add_argument("--times", default=None)
    ap.add_argument("--stages", default=None, help="comma list for 'all'")
    ap.add_argument("--drop", type=float, default=None,
                    help="seconds: where the bass drop sits in your Blood // Water file")
    ap.add_argument("--p1-offset", type=float, default=None,
                    help="seconds: where to start Another Love from")
    ap.add_argument("--force-sfx", action="store_true")
    ap.add_argument("--jobs", type=int, default=1,
                    help="render N segments in parallel (default 1). Segments are "
                         "fully independent, so this scales near-linearly with cores. "
                         "On the 2160p master each worker peaks around 1-2 GB RAM, so "
                         "keep jobs * 2 GB under your free memory.")
    ap.add_argument("--no-minterpolate", action="store_true",
                    help="use simple frame blending for slow-mo instead of motion compensation")
    ap.add_argument("--progress", type=int, default=120, help="log every N frames")
    ap.add_argument("--status", action="store_true", help="write output/status.json for the web preview")
    args = ap.parse_args(argv)

    if args.timeline:
        S.TIMELINE_JSON = os.path.abspath(args.timeline)
    sp = S.make_spec(args.profile, fill=args.fill, fps=args.fps)
    if args.timeline:
        sp = S.Spec(S.load_timeline(args.timeline), width=sp.W, height=sp.H,
                    fps=sp.fps, fill=args.fill)

    log(f'BLOOD // WATER rig — profile {args.profile} ({sp.W}x{sp.H} @ {sp.fps:g} fps), '
        f'fill={sp.fill}')
    log(f'ffmpeg: {ffmpeg_exe()}')
    fn = {"probe": cmd_probe, "seg": cmd_seg, "concat": cmd_concat,
          "audio": cmd_audio, "mux": cmd_mux, "share": cmd_share,
          "poster": cmd_poster, "all": cmd_all}[args.stage]
    return fn(sp, args)


if __name__ == "__main__":
    sys.exit(main())
