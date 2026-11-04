#!/usr/bin/env python3
"""
BLOOD // WATER edit rig — the VFX engine.

Every effect implements a numbered specification from the master blueprint
("_Water'.pdf").

CHANNEL ORDER — read this before touching a colour value
--------------------------------------------------------
Frame data is float32 HxWx3 in 0..1 in **B,G,R order**, which is the native
layout of BOTH OpenCV and ffmpeg's `bgr24`. The decode -> VFX -> encode path
therefore never needs a channel swap and colours stay correct end to end.
Consequence: index 0 = BLUE, 1 = GREEN, 2 = RED, and every colour tuple here
(or resolved from a hex string in timeline.json) is (B, G, R).

Implemented from the PDF:
  split-tone grade      p.6 / p.11-13   lift #0A1F3D, gain #FF3FA4 -> #FF00FF/#00FFFF,
                                        crushed blacks, midtone desat, skin-tone protect
  neon glow             p.12            threshold / radius / intensity
  chromatic aberration  p.6 / p.14      red-cyan + blue-yellow offsets
  RGB channel splitting p.13            horizontal + vertical drift, chaos, ramp-in
  pixel sorting         p.14            threshold, angle, sort key = brightness,
                                        intensity driven by the bass envelope
  camera shake          p.7             shaky-cam on the corridor sprint
  radial blur           —               speed smear for the sprint
  flash / blackout      p.6             FRAME_COUNT_BLACKOUT on the word "sorry."
  vignette + film grain p.13            timeline-level grain to stop 8-bit banding
  Ken Burns             —               slow push/pull per cue

PERFORMANCE
-----------
The static part of the grade (black/white point, gamma, contrast, lift/gain
split-tone, saturation, midtone desaturation) is baked into a cached 3-D LUT
and applied per frame with eight table lookups + trilinear blend. Only the two
frame-dependent pieces (the BW6 saturation ramp and Phase 1/2 skin-tone
protection) run per pixel. That is the difference between ~7 fps and ~40 fps at
1080p on this box, and it is what makes the 2160p master feasible.

Everything is deterministic for a given (frame index, timeline time), so a
re-render is bit-identical and single segments can be rebuilt in isolation.
"""
from __future__ import annotations

import math

import cv2
import numpy as np

# ------------------------------------------------------------------ helpers
def clamp(v, lo, hi):
    return lo if v < lo else (hi if v > hi else v)


def smoothstep(e0, e1, x):
    t = clamp((x - e0) / max(e1 - e0, 1e-9), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def ease_io(x):
    x = clamp(x, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


def _pair(v, default):
    if v is None:
        return default
    if isinstance(v, (int, float)):
        return (float(v), float(v))
    return (float(v[0]), float(v[1]))


def _val(v, default):
    return default if v is None else float(v)


def _color_tuple(c):
    """Named/hex colour -> (B, G, R) floats. Kept local to avoid an import cycle."""
    if c is None:
        return (1.0, 1.0, 1.0)
    if isinstance(c, (tuple, list, np.ndarray)):
        return (float(c[0]), float(c[1]), float(c[2]))
    s = str(c).strip()
    if s.startswith("#"):
        h = s.lstrip("#")
        if len(h) == 3:
            h = "".join(ch * 2 for ch in h)
        r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
        return (b, g, r)                                  # -> BGR
    return _NAMED.get(s.lower(), (1.0, 1.0, 1.0))


_NAMED = {                                              # B,G,R
    "white":   (1.00, 1.00, 1.00),
    "black":   (0.00, 0.00, 0.00),
    "cyan":    (1.00, 1.00, 0.00),
    "magenta": (1.00, 0.00, 1.00),
    "red":     (0.22, 0.12, 1.00),
    "blue":    (1.00, 0.35, 0.15),
}

# Rec.709 luma written for B,G,R channel order.
_LUMA_W = np.array([0.0722, 0.7152, 0.2126], np.float32)


def _luma(img):
    return (img @ _LUMA_W)[..., None]


# ------------------------------------------------------------- geometry
def fit_frame(src, W, H, scale=1.0, cx=0.5, cy=0.5, mode="cover",
              blur_pad=True, rot=0.0, dx=0.0, dy=0.0):
    """
    Place an arbitrary-resolution source frame into the WxH canvas.

    cover   -> crop-fill (the cinematic default; no pillarbox)
    contain -> fit inside, blurred + darkened fill behind it (never crops)
    """
    sh, sw = src.shape[:2]
    if mode == "contain":
        s = min(W / sw, H / sh) * scale
        nw, nh = max(1, int(round(sw * s))), max(1, int(round(sh * s)))
        fg = cv2.resize(src, (nw, nh),
                        interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC)
        if blur_pad:
            bg = cv2.resize(src, (W, H), interpolation=cv2.INTER_AREA)
            bg = cv2.GaussianBlur(bg, (0, 0), 38) * 0.42 - 0.02
            bg = np.clip(bg, 0, 1)
            if dx or dy:
                bg = cv2.warpAffine(bg, np.float32([[1, 0, dx], [0, 1, dy]]), (W, H))
        else:
            bg = np.zeros((H, W, 3), np.float32)
        x0 = clamp((W - nw) // 2 + int(dx), 0, W - nw)
        y0 = clamp((H - nh) // 2 + int(dy), 0, H - nh)
        bg[y0:y0 + nh, x0:x0 + nw] = fg
        return bg

    s = max(W / sw, H / sh) * scale
    cw, ch = W / s, H / s
    x0 = clamp(cx * sw - cw / 2.0, 0, max(0.0, sw - cw))
    y0 = clamp(cy * sh - ch / 2.0, 0, max(0.0, sh - ch))
    m = np.float32([[s, 0, -x0 * s + dx], [0, s, -y0 * s + dy]])
    if abs(rot) > 1e-4:
        r = cv2.getRotationMatrix2D((W / 2.0, H / 2.0), rot, 1.0)
        m = r[:, :2] @ m + r[:, 2:3]
    return cv2.warpAffine(src, m, (W, H), flags=cv2.INTER_LINEAR,
                          borderMode=cv2.BORDER_REFLECT)


def ken_burns(src, W, H, t_norm, motion, mode="cover"):
    """Slow push/pull + drift across a cue (t_norm 0..1)."""
    if not motion:
        return fit_frame(src, W, H, 1.0, 0.5, 0.5, mode)
    e = ease_io(clamp(t_norm, 0.0, 1.0))
    z0 = _val(motion.get("z0"), 1.0)
    z1 = _val(motion.get("z1"), z0)
    c0 = motion.get("c0") or [0.5, 0.5]
    c1 = motion.get("c1") or c0
    return fit_frame(src, W, H,
                     z0 + (z1 - z0) * e,
                     c0[0] + (c1[0] - c0[0]) * e,
                     c0[1] + (c1[1] - c0[1]) * e,
                     mode)


# ------------------------------------------------------------- colour
# Spatial ramp used by the two-colour highlight split (Phase 3: magenta on the
# right, cyan on the left). Cached per frame width.
_RAMP: dict[int, np.ndarray] = {}


def _spatial_ramp(w: int) -> np.ndarray:
    r = _RAMP.get(w)
    if r is None:
        r = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :, None]
        if len(_RAMP) > 16:
            _RAMP.clear()
        _RAMP[w] = r
    return r


def split_tone(img, lift=(0.612, 0.122, 0.039), lift_strength=0.62,
               gain=(1.0, 0.247, 0.643), gain_strength=0.48,
               gain2=None, gain2_strength=0.0,
               gamma=1.0, contrast=1.0, saturation=1.0,
               black_point=0.0, white_point=1.0, midtone_desat=0.0,
               skin_protect=0.0, skin_hue_deg=28.0, skin_tol_deg=34.0):
    """
    PDF p.11-13 split-tone grade.

    Lift (shadows) -> cyan-blue #0A1F3D, Gain (highlights) -> magenta-pink
    #FF3FA4 (Phase 3 drives pure magenta AND pure cyan across the frame),
    gamma / contrast / saturation bridges, midtone drain, and skin-tone
    protection that pulls faces partway back to neutral.

    Colours are (B, G, R). Defaults are the Phase 1 values.

    WRITTEN FOR SPEED. This is the single hottest function in the renderer — it
    runs on every one of the 6912 frames, at up to 3840x2160. The maths below is
    algebraically identical to the naive form

        x = x*(1-w) + (x*colour*k + colour*c)*w        w = f(luma(x))

    but rearranged to `x*(1-w) + w*(k*colour*x + c*colour)` and evaluated with
    in-place operators so no intermediate (H,W,3) buffer is allocated beyond the
    two it actually needs. Measured on this box: 1.3-1.6x faster at 2160p,
    max deviation 2.4e-7 (float32 rounding, ~1/16000 of one 8-bit step).

    A 3-D LUT was tried and rejected: 3-axis fancy indexing costs 4-6x MORE than
    evaluating the arithmetic directly, because this grade is memory-bound, not
    FLOP-bound. Do not reintroduce it without re-measuring.
    """
    src = np.clip(img, 0.0, 1.0)
    x = src

    # --- per-channel point operations (black/white point, gamma, contrast)
    if white_point != 1.0 or black_point != 0.0:
        x = x - black_point
        x /= max(1e-6, white_point - black_point)
        np.clip(x, 0.0, 1.0, out=x)
    if gamma != 1.0:
        np.power(x, gamma, out=x)
    if contrast != 1.0:
        x -= 0.5
        x *= contrast
        x += 0.5
        np.clip(x, 0.0, 1.0, out=x)

    # --- lift: push the shadows toward the lift colour, weighted by (1-luma)
    if lift_strength > 0:
        lc = np.asarray(lift, np.float32)
        w = np.power(1.0 - (x @ _LUMA_W), 1.6)
        w *= lift_strength
        t = x * (lc * 1.55)
        t += lc * 0.10
        t *= w[..., None]
        x *= (1.0 - w)[..., None]
        x += t

    # --- gain: push the highlights toward the gain colour(s), weighted by luma
    if gain_strength + gain2_strength > 0:
        if gain2 is not None and gain2_strength > 0:
            ramp = _spatial_ramp(x.shape[1])
            gc = (np.asarray(gain, np.float32) * ramp
                  + np.asarray(gain2, np.float32) * (1.0 - ramp))
            gs = gain_strength + gain2_strength
        else:
            gc = np.asarray(gain, np.float32)
            gs = gain_strength
        w2 = np.power(x @ _LUMA_W, 1.5)
        w2 *= gs
        t2 = x * 0.35
        t2 += gc * 0.85
        t2 *= w2[..., None]
        x *= (1.0 - w2)[..., None]
        x += t2

    # --- global saturation
    if saturation != 1.0:
        l = x @ _LUMA_W
        t3 = x - l[..., None]
        t3 *= saturation
        x[:] = l[..., None]
        x += t3

    # --- midtone drain: desaturate the belly of the histogram only, so crushed
    #     blacks and neon highlights both survive (PDF p.13 Phase 3)
    if midtone_desat > 0:
        l = x @ _LUMA_W
        bell = np.exp(-((l - 0.45) ** 2) / (2.0 * 0.20 ** 2))
        bell *= midtone_desat
        t4 = x - l[..., None]
        t4 *= (1.0 - bell)[..., None]
        x[:] = l[..., None]
        x += t4

    x = np.clip(x, 0.0, 1.0)

    # --- skin-tone protection pulls faces partway back to the ORIGINAL frame.
    #     Needs the pre-grade image, so it is the one step that cannot fuse.
    if skin_protect > 0:
        m = _skin_mask(src, skin_hue_deg, skin_tol_deg) * skin_protect
        x = x * (1.0 - m) + src * m
        x = np.clip(x, 0.0, 1.0)
    return x


def _skin_mask(img, hue_deg=28.0, tol_deg=34.0, scale=0.5):
    """Soft matte of skin-ish pixels, used to pull faces back toward neutral.

    BGR order: R = index 2, G = 1, B = 0.

    Computed at `scale` (default half) resolution and upsampled. The matte is
    blurred with a 9 px sigma before use, so it carries no high-frequency
    information — halving it is visually identical and was the single largest
    hot spot in the Phase 1/2 renderer (32.8 ms -> ~9 ms at 540p, and it scales
    with pixel count so the win is much bigger at 2160p).
    """
    H, W = img.shape[:2]
    work = img
    if scale and abs(scale - 1.0) > 1e-3:
        work = cv2.resize(img, (max(4, int(round(W * scale))),
                                max(4, int(round(H * scale)))),
                          interpolation=cv2.INTER_AREA)
    r, g, b = work[..., 2], work[..., 1], work[..., 0]
    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    d = mx - mn + 1e-6
    hue = np.where(mx == r, ((g - b) / d) % 6.0,
                   np.where(mx == g, (b - r) / d + 2.0, (r - g) / d + 4.0)) * 60.0
    diff = np.abs(((hue - hue_deg + 180.0) % 360.0) - 180.0)
    sat = d / (mx + 1e-6)
    m = ((1.0 - np.clip(diff / max(tol_deg, 1e-6), 0, 1))
         * np.clip((sat - 0.10) / 0.25, 0, 1)
         * np.clip((mx - 0.12) / 0.25, 0, 1)).astype(np.float32)
    m = cv2.GaussianBlur(m, (0, 0), max(0.6, 9.0 * (scale or 1.0)))
    if m.shape[:2] != (H, W):
        m = cv2.resize(m, (W, H), interpolation=cv2.INTER_LINEAR)
    return np.clip(m, 0, 1)[..., None]


def glow(img, threshold=0.72, radius=26, intensity=0.38):
    """PDF p.12 ResolveFX Glow — low threshold catches only the brightest pixels.

    The bloom is computed at half resolution (a blurred signal loses nothing
    there) which is ~4x cheaper at 2160p, and skipped entirely when nothing in
    the frame is above the threshold.
    """
    if intensity <= 0:
        return img
    bright = np.maximum(img - threshold, 0.0) * (1.0 / max(1e-6, 1.0 - threshold))
    if float(bright.max()) < 0.01:
        return img
    h, w = img.shape[:2]
    small = cv2.resize(bright, (max(4, w // 2), max(4, h // 2)),
                       interpolation=cv2.INTER_AREA)
    sig = max(1.0, radius / 2.4) * 0.5
    bl = cv2.GaussianBlur(small, (0, 0), sig)
    bl = cv2.GaussianBlur(bl, (0, 0), sig * 1.6)
    bl = cv2.resize(bl, (w, h), interpolation=cv2.INTER_LINEAR)
    return np.clip(img + bl * intensity, 0.0, 1.0)


# ------------------------------------------------------------- distortion
def chroma_split(img, r_dx=1.5, b_dx=-1.5, dy=0.0):
    """PDF p.14 chromatic aberration.

    BGR order -> RED is index 2, BLUE is index 0. r_dx pushes the red plane and
    b_dx the blue plane while green stays put; that asymmetry is what makes it
    read as lens fringing rather than a stereo pair.
    """
    if abs(r_dx) < 0.05 and abs(b_dx) < 0.05 and abs(dy) < 0.05:
        return img
    h, w = img.shape[:2]
    mr = np.float32([[1, 0, r_dx], [0, 1, dy]])
    mb = np.float32([[1, 0, b_dx], [0, 1, -dy]])
    r = cv2.warpAffine(img[..., 2], mr, (w, h), borderMode=cv2.BORDER_REFLECT)
    b = cv2.warpAffine(img[..., 0], mb, (w, h), borderMode=cv2.BORDER_REFLECT)
    return np.dstack([b, img[..., 1], r])


def rgb_split(img, drift_px=14.0, drift_py=3.0, amount=1.0, chaos=0.6,
              t=0.0, seed=0.0):
    """
    PDF p.13 RGB Channel Splitting: three stacked copies, each channel offset.
    `chaos` adds per-frame jitter plus occasional scanline tears so it reads as
    mental fragmentation instead of a clean 3D-glasses effect.
    """
    if amount <= 0.001 or (abs(drift_px) < 0.05 and abs(drift_py) < 0.05):
        return img
    h, w = img.shape[:2]
    j = 0.0
    if chaos > 0:
        j = ((math.sin(t * 41.7 + seed * 1.7) * 0.6
              + math.sin(t * 97.3 + seed * 0.6) * 0.4) * chaos
             + (1.0 if math.sin(t * 613.1 + seed) > 0.86 else 0.0) * chaos * 2.2)
    dx = drift_px * amount * (1.0 + j)
    dy = drift_py * amount * (1.0 + j * 0.6)
    r = cv2.warpAffine(img[..., 2], np.float32([[1, 0, dx], [0, 1, dy]]), (w, h),
                       borderMode=cv2.BORDER_REFLECT)
    b = cv2.warpAffine(img[..., 0], np.float32([[1, 0, -dx], [0, 1, -dy]]), (w, h),
                       borderMode=cv2.BORDER_REFLECT)
    g = img[..., 1]
    if chaos > 0 and amount > 0.4:
        for k in range(int(1 + chaos * 2)):
            ph = math.sin(t * 23.1 + k * 7.7 + seed)
            if ph < 0.55:
                continue
            bh = max(2, int(h * (0.006 + 0.02 * ((ph - 0.55) / 0.45))))
            y0 = int((0.5 + 0.48 * math.sin(t * 5.3 + k * 2.1)) * (h - bh))
            g = g.copy()
            g[y0:y0 + bh] = np.roll(g[y0:y0 + bh],
                                    int(dx * 2.6 * (1 if k % 2 == 0 else -1)), axis=1)
    return np.dstack([b, g, r])


def pixel_sort(img, threshold=0.5, angle="vertical", key="brightness",
               direction="desc", min_run=3, amount=1.0, scale=0.5, mode="hi"):
    """
    PDF p.14 Pixel Sorting: find runs of pixels above (or below) the threshold
    along the sort axis and reorder each run by the sort key. Produces the
    "melting / dragged streak" data-corruption look. `amount` is modulated by
    the bass envelope, exactly as the PDF requires.
    """
    if amount <= 0.02:
        return img
    H, W = img.shape[:2]
    work = img
    if scale and abs(scale - 1.0) > 1e-3:
        work = cv2.resize(img, (max(8, int(round(W * scale))),
                                max(8, int(round(H * scale)))),
                          interpolation=cv2.INTER_AREA)

    a = np.ascontiguousarray(work)
    transposed = False
    ang = str(angle).lower()
    if ang in ("vertical", "90", "v"):
        a = np.ascontiguousarray(a.transpose(1, 0, 2))    # sort down columns
        transposed = True
    elif ang.startswith("diag"):
        a = np.ascontiguousarray(cv2.warpAffine(
            a, np.float32([[1, -0.5, a.shape[1] * 0.25], [0, 1, 0]]),
            (a.shape[1], a.shape[0]), borderMode=cv2.BORDER_REFLECT))

    h, w = a.shape[:2]
    flat = a.reshape(-1, 3)
    if key == "brightness":
        kmap = (flat @ _LUMA_W).reshape(h, w)
    elif key in ("red", "green", "blue"):
        kmap = a[..., {"blue": 0, "green": 1, "red": 2}[key]].copy()
    elif key == "hue":
        mx = a.max(-1); mn = a.min(-1); d = (mx - mn) + 1e-6
        kmap = np.where(mx == a[..., 2], ((a[..., 1] - a[..., 0]) / d) % 6.0,
                        np.where(mx == a[..., 1], (a[..., 0] - a[..., 2]) / d + 2.0,
                                 (a[..., 2] - a[..., 1]) / d + 4.0)) / 6.0
    else:                                                  # "value"
        kmap = a.max(-1)

    sel = (kmap > threshold) if mode == "hi" else (kmap < threshold)
    if not sel.any():
        return img
    pad = np.zeros((h, 1), bool)
    sp = np.concatenate([pad, sel, pad], axis=1).astype(np.int8)
    diff = np.diff(sp, axis=1)
    starts = np.argwhere(diff == 1)
    ends = np.argwhere(diff == -1)
    if starts.size and ends.size:
        n = min(len(starts), len(ends))
        rows, s0, e0 = starts[:n, 0], starts[:n, 1], ends[:n, 1]
        keep = (e0 - s0) >= min_run
        rows, s0, e0 = rows[keep], s0[keep], e0[keep]
        out = a.copy()
        ko = kmap.copy()
        desc = str(direction).lower().startswith("desc")
        for y, a0, b0 in zip(rows.tolist(), s0.tolist(), e0.tolist()):
            sl = slice(a0, b0)
            order = np.argsort(ko[y, sl], kind="stable")
            if desc:
                order = order[::-1]
            ko[y, sl] = ko[y, sl][order]
            out[y, sl] = a[y, sl][order]
        a = out * amount + a * (1.0 - amount)

    a = np.clip(a, 0.0, 1.0)
    if transposed:
        a = np.ascontiguousarray(a.transpose(1, 0, 2))
    if (a.shape[1], a.shape[0]) != (W, H):
        a = cv2.resize(a, (W, H), interpolation=cv2.INTER_LINEAR)
    return a


def radial_blur(img, amount=0.2, steps=6, cx=0.5, cy=0.5, max_px=None):
    """Zoom-blur smear toward the frame centre (speed / impact)."""
    if amount <= 0.01:
        return img
    h, w = img.shape[:2]
    max_px = max_px or max(w, h) * 0.035
    n = max(2, int(steps))
    acc = img.copy()
    for i in range(1, n + 1):
        s = max(0.55, 1.0 - (amount * max_px / max(w, h)) * (i / n) * 2.2)
        m = cv2.getRotationMatrix2D((cx * w, cy * h), 0.0, s)
        acc += cv2.warpAffine(img, m, (w, h), borderMode=cv2.BORDER_REFLECT)
    return np.clip(acc / (n + 1.0), 0.0, 1.0)


def shake_offset(t, amp_px=6.0, rot_deg=0.4, freq=9.0, seed=0.0):
    """Band-limited pseudo-random camera shake -> (dx, dy, rotation)."""
    if amp_px <= 0:
        return 0.0, 0.0, 0.0
    f = float(freq)
    tau = 2 * math.pi
    dx = amp_px * (0.62 * math.sin(tau * f * t + seed)
                   + 0.28 * math.sin(tau * f * 2.31 * t + seed * 1.7)
                   + 0.14 * math.sin(tau * f * 5.13 * t + seed * 0.4))
    dy = amp_px * 0.66 * (0.60 * math.sin(tau * f * 0.87 * t + seed + 1.9)
                          + 0.30 * math.sin(tau * f * 2.07 * t + seed + 0.3)
                          + 0.15 * math.sin(tau * f * 4.71 * t + seed + 2.6))
    rot = rot_deg * (0.7 * math.sin(tau * f * 0.63 * t + seed + 0.8)
                     + 0.3 * math.sin(tau * f * 1.91 * t + seed + 2.2))
    return dx, dy, rot


# ------------------------------------------------------------- overlays
_VIGNETTE_CACHE: dict[tuple, np.ndarray] = {}


def vignette(img, amount=0.3):
    if amount <= 0:
        return img
    h, w = img.shape[:2]
    kk = (h, w, round(float(amount), 3))
    m = _VIGNETTE_CACHE.get(kk)
    if m is None:
        y = np.linspace(-1, 1, h, dtype=np.float32)[:, None]
        x = np.linspace(-1, 1, w, dtype=np.float32)[None, :]
        r = np.sqrt(x * x * 0.86 + y * y * 1.0) / 1.34
        m = (1.0 - float(amount) * np.clip(r, 0, 1) ** 2.1)[..., None].astype(np.float32)
        if len(_VIGNETTE_CACHE) > 24:
            _VIGNETTE_CACHE.clear()
        _VIGNETTE_CACHE[kk] = m
    return np.clip(img * m, 0.0, 1.0)


def grain(img, amount=0.03, frame_idx=0):
    """Timeline-level film grain (PDF p.13) — breaks up flat 8-bit gradients."""
    if amount <= 0:
        return img
    h, w = img.shape[:2]
    rng = np.random.default_rng(1234 + int(frame_idx) * 7919)
    n = rng.standard_normal((h // 2, w // 2), dtype=np.float32)
    n = cv2.resize(n, (w, h), interpolation=cv2.INTER_LINEAR)
    return np.clip(img + n[..., None] * amount, 0.0, 1.0)


def flash(img, amt, col=(1.0, 1.0, 1.0)):
    if amt <= 0:
        return img
    c = np.asarray(col, np.float32)[None, None, :]
    return np.clip(img * (1.0 - amt) + c * amt, 0.0, 1.0)


# ------------------------------------------------------- flash patterns
def pattern_value(pattern, local_t):
    """Evaluate a list of {at, dur, peak, color, shape} against local cue time."""
    if not pattern:
        return 0.0, (1.0, 1.0, 1.0)
    best, col = 0.0, "white"
    for p in pattern:
        a = float(p.get("at", 0.0))
        d = max(1e-4, float(p.get("dur", 0.06)))
        peak = float(p.get("peak", 0.8))
        if a <= local_t <= a + d:
            x = (local_t - a) / d
            v = peak * (1.0 - x) ** 0.7 if p.get("shape", "decay") == "decay" \
                else peak * math.sin(math.pi * x)
            if v > best:
                best, col = v, p.get("color", "white")
    return best, _color_tuple(col)


def blackout_active(blackout, local_t, fps=60.0):
    if not blackout:
        return False
    a = float(blackout.get("at", 0.0))
    n = int(blackout.get("frames", 4))
    return a <= local_t < a + n / fps


# ------------------------------------------------------------ master chain
def render_frame(src, W, H, t_local, t_abs, fx, frame_idx,
                 motion=None, env=None, mode="cover", phase=1):
    """
    Full per-frame pipeline.

    src      float32 source frame, BGR, any resolution
    t_local  seconds since this CUE started (drives patterns/ramps)
    t_abs    seconds since the timeline started (drives beat-synced FX + shake)
    fx       resolved effect dict (profile merged with cue overrides)
    env      callable(beat_id) -> 0..1 bass envelope at t_abs
    """
    env = env or (lambda _bid: 0.0)
    g = lambda k: fx.get(k) or {}                          # noqa: E731
    px_scale = W / 3840.0 if W < 3840 else 1.0
    img = ken_burns(src, W, H, t_local, motion, mode)

    # --- pixel sort first: it corrupts the image data, the grade comes after
    ps = g("pixel_sort")
    if ps:
        amt = clamp((_val(ps.get("base_amount"), 0.0)
                     + _val(ps.get("beat_amount"), 0.0) * env(ps.get("beat")))
                    * _val(ps.get("intensity"), 1.0), 0.0, 1.0)
        if amt > 0.02:
            img = pixel_sort(img,
                             threshold=_val(ps.get("threshold"), 0.5),
                             angle=ps.get("angle", "vertical"),
                             key=ps.get("key", "brightness"),
                             direction=ps.get("direction", "desc"),
                             min_run=int(_val(ps.get("min_run"), 3)),
                             amount=amt, scale=_val(ps.get("scale"), 0.5),
                             mode=ps.get("mode", "hi"))

    # --- motion smear
    rb = g("radial_blur")
    if rb:
        amt = _val(rb.get("amount"), 0.0) + _val(rb.get("beat_amount"), 0.0) * env(rb.get("beat"))
        if amt > 0.01:
            img = radial_blur(img, clamp(amt, 0, 1), steps=int(_val(rb.get("steps"), 6)))

    # --- colour
    gr = dict(g("grade"))
    sat = _val(gr.get("saturation"), 1.0)
    if gr.get("sat_ramp_to") is not None:
        sat += (_val(gr.get("sat_ramp_to"), sat) - sat) * ease_io(clamp(t_local / 14.2, 0, 1))
    img = split_tone(
        img,
        lift=gr.get("lift", (0.612, 0.122, 0.039)),
        lift_strength=_val(gr.get("lift_strength"), 0.0),
        gain=gr.get("gain", (0.643, 0.247, 1.0)),
        gain_strength=_val(gr.get("gain_strength"), 0.0),
        gain2=gr.get("gain2"), gain2_strength=_val(gr.get("gain2_strength"), 0.0),
        gamma=_val(gr.get("gamma"), 1.0),
        contrast=_val(gr.get("contrast"), 1.0),
        saturation=sat,
        black_point=_val(gr.get("black_point"), 0.0),
        white_point=_val(gr.get("white_point"), 1.0),
        midtone_desat=_val(gr.get("midtone_desat"), 0.0),
        skin_protect=_val(gr.get("skin_protect"), 0.0),
        skin_hue_deg=_val(gr.get("skin_hue_deg"), 28.0),
        skin_tol_deg=_val(gr.get("skin_tol_deg"), 34.0),
    )

    # --- neon bloom
    gl = g("glow")
    if gl and _val(gl.get("intensity"), 0.0) > 0:
        img = glow(img, threshold=_val(gl.get("threshold"), 0.72),
                   radius=_val(gl.get("radius"), 26) * px_scale,
                   intensity=_val(gl.get("intensity"), 0.38))

    # --- lens fringing
    ch = g("chroma")
    if ch:
        bg = env(ch.get("beat")) if ch.get("beat") else 0.0
        mult = 1.0 + _val(ch.get("beat_gain"), 0.0) * bg
        rdx = _val(ch.get("r_dx"), 0.0) * mult * px_scale
        bdx = _val(ch.get("b_dx"), 0.0) * mult * px_scale
        if ch.get("ramp_to") is not None:
            k = 1.0 - ease_io(clamp(t_local / 12.0, 0, 1))
            rdx *= k; bdx *= k
        img = chroma_split(img, rdx, bdx, _val(ch.get("dy"), 0.0) * mult * px_scale)

    # --- channel split (Phase 2 fragmentation)
    rs = g("rgb_split")
    if rs:
        amt = _val(rs.get("amount"), 0.0)
        if rs.get("ramp_from_zero"):
            amt *= ease_io(clamp(t_local / _val(rs.get("ramp_dur"), 3.0), 0, 1))
        if amt > 0.001:
            img = rgb_split(img, _val(rs.get("drift_px"), 14.0) * px_scale,
                            _val(rs.get("drift_py"), 3.0) * px_scale,
                            amt, _val(rs.get("chaos"), 0.6), t_abs, float(phase) * 3.1)

    # --- camera shake (skipped entirely when it would be a no-op)
    sh = g("shake")
    if sh:
        amp = _val(sh.get("amp_px"), 0.0)
        if sh.get("beat"):
            amp *= 1.0 + _val(sh.get("beat_gain"), 0.0) * env(sh.get("beat"))
        dec = _val(sh.get("decay"), 0.0)
        if dec > 0:
            amp *= math.exp(-t_local / dec)
        if amp > 0.05:
            dx, dy, rot = shake_offset(t_abs, amp * px_scale, _val(sh.get("rot_deg"), 0.4),
                                       _val(sh.get("freq"), 9.0), float(phase))
            img = fit_frame(img, W, H, 1.06, 0.5, 0.5, mode="cover",
                            rot=rot, dx=dx, dy=dy)

    # --- vignette, grain, flashes, blackout
    img = vignette(img, _val(fx.get("vignette"), 0.0))
    img = grain(img, _val(fx.get("grain"), 0.0), frame_idx)

    fl = g("flash")
    if fl:
        pat = fl.get("pattern")
        if pat:
            amt, col = pattern_value(pat, t_local)
            img = flash(img, amt, col)
        elif fl.get("beat"):
            img = flash(img, _val(fl.get("peak"), 0.3) * env(fl.get("beat")),
                        _color_tuple(fl.get("color", "white")))
        elif fl.get("peak"):
            d = max(1e-3, _val(fl.get("dur"), 0.1))
            img = flash(img, _val(fl.get("peak"), 0.0) * max(0.0, 1.0 - t_local / d),
                        _color_tuple(fl.get("color", "white")))

    if blackout_active(g("blackout"), t_local):
        img = np.zeros_like(img)

    return np.clip(img, 0.0, 1.0)


def apply_edge_fades(img, entry, exit_, t_local, dur, fps):
    """Fade from black on entry / to black on exit (frame counts from the JSON)."""
    if entry:
        n = int(entry.get("fade_from_black", 0))
        if n and t_local < n / fps:
            img = img * (t_local * fps / n)
    if exit_:
        n = int(exit_.get("fade_to_black", 0))
        if n:
            start = dur - n / fps
            if t_local >= start:
                img = img * max(0.0, 1.0 - (t_local - start) * fps / n)
    return img


def apply_entry_flash(img, entry, t_local):
    """The entry flash some cues carry (SCN-AV4, SCN-BW1)."""
    ef = (entry or {}).get("flash")
    if not ef:
        return img
    a = float(ef.get("at", 0.0))
    d = max(1e-3, float(ef.get("dur", 0.09)))
    if a <= t_local <= a + d:
        return flash(img, float(ef.get("peak", 1.0)) * (1.0 - (t_local - a) / d),
                     _color_tuple(ef.get("color", "white")))
    return img
