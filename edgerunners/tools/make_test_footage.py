#!/usr/bin/env python3
"""
Synthetic stand-in footage so the rig can be validated end-to-end without any
copyrighted material.

Creates edgerunners/source/SCN-*.mp4 — 24 fps clips, one per blueprint scene,
each long enough for its cue at its retime speed. They are NOT anime and are
NOT the deliverable: they are colour/motion test plates with a scene label and
burnt-in timecode, built to exercise every part of the pipeline (split-tone
grade, glow, chromatic aberration, RGB split, pixel sort, shake, flashes,
slow-motion interpolation, 24 -> 60 fps conform).

Delete them (or just drop your real clips in with the same names) and re-run
build.py all.
"""
from __future__ import annotations

import argparse
import math
import os
import subprocess
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
sys.path.insert(0, PKG)

import spec as S                      # noqa: E402
from util import ffmpeg_exe           # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

FONT = os.path.join(os.path.dirname(PKG), "fonts", "Oswald.ttf")
FONT_SMALL = os.path.join(os.path.dirname(PKG), "fonts", "BebasNeue-Regular.ttf")


def hsv(h, s, v):
    """h in degrees -> rgb 0..1"""
    import colorsys
    return colorsys.hsv_to_rgb((h % 360) / 360.0, s, v)


def make_frame(i, n, W, H, clip, seed, overlay=True):
    t = i / max(1, n - 1)
    tt = i / 24.0
    base_hue = clip["hue"]
    rng = np.random.default_rng(seed)

    # vertical gradient + moving horizon glow
    y = np.linspace(0, 1, H, dtype=np.float32)[:, None]
    x = np.linspace(0, 1, W, dtype=np.float32)[None, :]
    h1 = np.array(hsv(base_hue, 0.70, 0.46), np.float32)
    h2 = np.array(hsv(base_hue + 40, 0.80, 0.16), np.float32)
    y3 = y[:, :, None]                                   # (H,1,1) -> broadcasts to (H,W,3)
    img = h1[None, None, :] * (1.0 - y3) + h2[None, None, :] * y3
    img = np.broadcast_to(img, (H, W, 3)).copy()

    # neon horizon band that breathes
    band = np.exp(-((y - (0.62 + 0.03 * math.sin(tt * 0.7))) ** 2) / 0.0016)
    nc = np.array(hsv(base_hue + 150, 1.0, 1.0), np.float32)
    img += band[..., None] * nc[None, None, :] * (0.55 + 0.30 * math.sin(tt * 3.1))

    # perspective grid scrolling toward camera (fully vectorised)
    horizon = int(H * 0.62)
    ys = np.arange(H, dtype=np.float32)
    xs = np.arange(W, dtype=np.float32)
    hh = np.zeros((H, W), np.float32)
    below = (ys[:, None] > horizon).reshape(-1)
    if below.any():
        p = ((ys[below] - horizon) / max(1.0, H - horizon))
        # lines at u = k/15, scrolling: frac(p^(1/2.2) + scroll) near 0
        q = np.power(np.clip(p, 0, 1), 1.0 / 2.2) * 15.0 + (tt * 2.7)
        frac = np.abs(q - np.round(q))
        thick = np.clip(0.30 - frac, 0, 1) / 0.30
        hh[below, :] = thick[:, None]
    vv = np.zeros((H, W), np.float32)
    if below.any():
        pb = (ys[below] - horizon) / max(1.0, H - horizon)   # (Hb,)
        depth = 0.15 + pb * 2.4                              # perspective spread
        hb = pb.shape[0]
        acc = np.zeros((hb, W), np.float32)
        for k in range(-9, 10):
            xo = W * 0.5 + k * W * 0.055
            xx = W * 0.5 + (xo - W * 0.5) * depth            # (Hb,)
            acc = np.maximum(acc, np.clip(2.2 - np.abs(xx[:, None] - xs[None, :]), 0, 1))
        vv[below, :] = acc
    g = np.clip(hh + vv, 0, 1) * below[:, None]
    gc = np.array(hsv(base_hue + 190, 0.9, 1.0), np.float32)
    img += g[..., None] * gc[None, None, :] * 0.55

    # a bright moving subject block (stands in for the character)
    cx = int(W * (0.5 + 0.16 * math.sin(tt * 0.9 + seed)))
    cy = int(H * (0.52 + 0.05 * math.cos(tt * 0.6 + seed)))
    bw, bh = int(W * 0.10), int(H * 0.22)
    x0, y0 = max(0, cx - bw // 2), max(0, cy - bh // 2)
    x1, y1 = min(W, x0 + bw), min(H, y0 + bh)
    sc = np.array(hsv(base_hue + 25, 0.35, 0.95), np.float32)
    img[y0:y1, x0:x1] = img[y0:y1, x0:x1] * 0.25 + sc[None, None, :] * 0.9

    # specular highlights (needed to test the glow + highlight split-tone)
    for k, (fx_, fy_, fr) in enumerate(clip["lights"]):
        lx = int(W * (fx_ + 0.02 * math.sin(tt * (0.8 + 0.2 * k))))
        ly = int(H * fy_)
        rr = int(min(W, H) * fr)
        yy0, yy1 = max(0, ly - rr), min(H, ly + rr)
        xx0, xx1 = max(0, lx - rr), min(W, lx + rr)
        if yy1 <= yy0 or xx1 <= xx0:
            continue
        gy = np.linspace(-1, 1, yy1 - yy0, dtype=np.float32)[:, None]
        gx = np.linspace(-1, 1, xx1 - xx0, dtype=np.float32)[None, :]
        d2 = gx * gx + gy * gy
        fall = np.exp(-d2 * 3.2)[..., None]
        lc = np.array(hsv(base_hue + 120 + 70 * k, 1.0, 1.0), np.float32)
        img[yy0:yy1, xx0:xx1] += fall * lc[None, None, :] * (0.85 + 0.15 * math.sin(tt * 6 + k))

    # motion streaks on the action plates (vectorised)
    if clip["streak"]:
        st = np.zeros((H, W), np.float32)
        sy = np.arange(H, dtype=np.float32)
        q = sy / H * 14.0 + (tt * 22.4)
        st[:, :] = np.clip(0.85 - np.abs(q - np.round(q)), 0, 1)[:, None] * np.ones((1, W), np.float32)
        img += st[..., None] * np.array(hsv(base_hue + 200, 0.7, 1.0), np.float32) * 0.22

    img = np.clip(img, 0, 1)
    if not overlay:
        return (img * 255).astype(np.uint8)

    # ---- overlays via PIL (label + timecode + colour chip)
    pil = Image.fromarray((img * 255).astype(np.uint8))
    d = ImageDraw.Draw(pil)
    fs = max(14, int(H * 0.055))
    try:
        f_big = ImageFont.truetype(FONT, fs)
        f_sm = ImageFont.truetype(FONT_SMALL, max(11, int(H * 0.028)))
    except Exception:
        f_big = f_sm = ImageFont.load_default()
    label = f'{clip["id"]}  —  {clip["short"]}'
    d.text((int(W * 0.04), int(H * 0.06)), label, font=f_big,
           fill=(255, 255, 255, 255))
    d.text((int(W * 0.04), int(H * 0.06) + fs + 6),
           f'EP {clip["ep"]}   TEST PLATE   {int(tt * 1000) / 1000:.3f}s   '
           f'frame {i + 1}/{n}',
           font=f_sm, fill=(190, 235, 255, 255))
    # colour chip: lets you verify the grade is actually applied
    cw = int(W * 0.16)
    d.rectangle([W - cw - int(W * 0.03), int(H * 0.06), W - int(W * 0.03),
                 int(H * 0.06) + int(H * 0.05)], outline=(255, 255, 255), width=2)
    for k, hh in enumerate((base_hue, base_hue + 150, base_hue + 25)):
        c = tuple(int(v * 255) for v in hsv(hh, 0.9, 1.0))
        seg = cw // 3
        d.rectangle([W - cw - int(W * 0.03) + k * seg + 2, int(H * 0.06) + 2,
                     W - cw - int(W * 0.03) + (k + 1) * seg - 2,
                     int(H * 0.06) + int(H * 0.05) - 2], fill=c)
    return np.asarray(pil, np.uint8)


CLIP_STYLE = {
    "SCN-DT1": dict(hue=205, short="train / neon moon", lights=[(0.78, 0.22, 0.05), (0.20, 0.35, 0.03)], streak=False),
    "SCN-DT2": dict(hue=265, short="rent / street level", lights=[(0.30, 0.30, 0.04), (0.68, 0.42, 0.035)], streak=False),
    "SCN-DT3": dict(hue=190, short="sandevistan ECU", lights=[(0.50, 0.40, 0.06)], streak=False),
    "SCN-DT4": dict(hue=35,  short="mother / memory", lights=[(0.55, 0.35, 0.05)], streak=False),
    "SCN-DT5": dict(hue=300, short="quiet moment", lights=[(0.25, 0.30, 0.04), (0.72, 0.28, 0.045)], streak=False),
    "SCN-AV1": dict(hue=180, short="eye / surgery", lights=[(0.50, 0.45, 0.07)], streak=False),
    "SCN-AV2": dict(hue=280, short="memories burning", lights=[(0.20, 0.25, 0.03), (0.50, 0.55, 0.04), (0.80, 0.30, 0.03)], streak=True),
    "SCN-AV3": dict(hue=350, short="forced smile / blood", lights=[(0.52, 0.42, 0.05)], streak=False),
    "SCN-AV4": dict(hue=210, short="cyberskeleton", lights=[(0.35, 0.20, 0.06), (0.65, 0.25, 0.05)], streak=False),
    "SCN-AV5": dict(hue=320, short="cyber-hands", lights=[(0.48, 0.55, 0.06)], streak=False),
    "SCN-AV6": dict(hue=250, short="emotionless face", lights=[(0.50, 0.38, 0.05)], streak=False),
    "SCN-BW1": dict(hue=15,  short="walk from explosion", lights=[(0.50, 0.45, 0.10), (0.30, 0.60, 0.04)], streak=True),
    "SCN-BW2": dict(hue=190, short="sandevistan afterimages", lights=[(0.25, 0.40, 0.05), (0.55, 0.35, 0.05), (0.80, 0.50, 0.04)], streak=True),
    "SCN-BW3": dict(hue=0,   short="standing over the enemy", lights=[(0.48, 0.44, 0.06)], streak=False),
    "SCN-BW4": dict(hue=170, short="corridor sprint", lights=[(0.20, 0.35, 0.04), (0.50, 0.30, 0.05), (0.80, 0.40, 0.04)], streak=True),
    "SCN-BW5": dict(hue=290, short="smasher beatdown", lights=[(0.45, 0.40, 0.07), (0.70, 0.55, 0.05)], streak=True),
    "SCN-BW6": dict(hue=225, short="final shot / tower base", lights=[(0.50, 0.35, 0.04)], streak=False),
}


def needed_seconds(sp, cid):
    need = 0.0
    for seg in sp.segments():
        if seg["cue"]["id"] == cid:
            need = max(need, float(seg["src_in"]) + float(seg["dur"]) * float(seg["speed"]))
    for row in sp.tl["sources_required"]["video"]:
        if row["id"] == cid:
            need = max(need, float(row.get("min_seconds") or 0))
    return need + 1.0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--width", type=int, default=1920)
    ap.add_argument("--height", type=int, default=1080)
    ap.add_argument("--fps", type=int, default=24, help="source frame rate (24 = the PDF's spec)")
    ap.add_argument("--only", default=None)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--pad", type=float, default=1.0, help="extra seconds per clip")
    ap.add_argument("--fast", action="store_true",
                    help="skip the burnt-in label/timecode overlay (quickest plates)")
    args = ap.parse_args()

    sp = S.Spec()
    os.makedirs(S.SOURCE, exist_ok=True)
    only = {o.strip().upper() for o in args.only.split(",")} if args.only else None
    W, H = args.width, args.height

    for row in sp.tl["sources_required"]["video"]:
        cid = row["id"]
        if only and cid.upper() not in only:
            continue
        out = os.path.join(S.SOURCE, f"{cid}.mp4")
        if os.path.exists(out) and not args.force:
            print(f'  [skip] {cid} (exists — --force to overwrite)')
            continue
        secs = needed_seconds(sp, cid) + args.pad
        n = int(round(secs * args.fps))
        style = dict(CLIP_STYLE.get(cid, dict(hue=200, short=cid, lights=[(0.5, 0.4, 0.05)], streak=False)))
        style.update(id=cid, ep=row.get("ep", "?"))
        seed = int(row.get("ep") or 1) * 13 + sum(ord(c) for c in cid) % 97

        enc = [ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error",
               "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
               "-r", str(args.fps), "-i", "-",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
               "-pix_fmt", "yuv420p", "-g", str(args.fps * 2), out]
        p = subprocess.Popen(enc, stdin=subprocess.PIPE,
                             stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        for i in range(n):
            p.stdin.write(make_frame(i, n, W, H, style, seed,
                                     overlay=not args.fast).tobytes())
        p.stdin.close()
        err = p.stderr.read().decode("utf-8", "replace")
        if p.wait() != 0:
            raise RuntimeError(f"encode failed for {cid}: {err[-800:]}")
        print(f'  [ok] {cid:<9} {n:>4} fr  {secs:>6.2f}s  {W}x{H}@{args.fps}  '
              f'{os.path.getsize(out) / 1e6:.2f} MB')
    print(f'\nstand-ins written to {os.path.relpath(S.SOURCE, S.ROOT)}/')
    print('these are test plates, not the deliverable. replace them with your own')
    print('clips (same filenames) and re-run:  python build.py all')


if __name__ == "__main__":
    main()
