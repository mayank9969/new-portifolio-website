#!/usr/bin/env python3
"""
UNRAVEL — fan edit renderer v3 ("From Prodigy to Prophet" blueprint).
60.1 s, 1920x816. Master at 30 fps, each frame written twice -> 60 fps file.
H.264 CRF 16 + AAC 384k.

Steps:  sfx    -> audio-reactive envelopes from the score
        render -> per-frame compose + encode silent video
        mux    -> combine with output/unravel_score.wav -> final mp4
"""
import os, sys, json, math, subprocess
import numpy as np
import soundfile as sf
from PIL import Image, ImageDraw, ImageFont, ImageFilter
from scipy import signal as sps
import cv2

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
A = lambda *p: os.path.join(ROOT, *p)
FFMPEG = ("/home/user/.venv/lib/python3.11/site-packages/imageio_ffmpeg/"
          "binaries/ffmpeg-linux-x86_64-v7.0.2")

W, H = 1920, 816
FPS = 30.0
TOTAL = 60.1
N_FR = int(round(TOTAL * FPS))
SR = 48000

os.makedirs(A("output", "clips"), exist_ok=True)

# ================================================================ utils
def clamp(v, a, b): return max(a, min(b, v))

def smoothstep(e0, e1, x):
    t = clamp((x - e0) / max(e1 - e0, 1e-6), 0.0, 1.0)
    return t * t * (3 - 2 * t)

def ease_io(x):
    x = clamp(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)

def load_rgb(path):
    return np.asarray(Image.open(path).convert("RGB"), np.float32)

def crop_resize(img, scale, cx, cy):
    h, w = img.shape[:2]
    sw, sh = w / scale, h / scale
    x0 = clamp(cx - sw / 2, 0, w - sw)
    y0 = clamp(cy - sh / 2, 0, h - sh)
    M = np.float32([[scale, 0, -x0 * scale], [0, scale, -y0 * scale]])
    return cv2.warpAffine(img, M, (W, H), flags=cv2.INTER_LINEAR,
                          borderMode=cv2.BORDER_REFLECT)

def zoompan(img, z0, z1, c0, c1, t):
    e = ease_io(t)
    return crop_resize(img, z0 + (z1 - z0) * e,
                       c0[0] + (c1[0] - c0[0]) * e,
                       c0[1] + (c1[1] - c0[1]) * e)

def warp_xy(img, dx, dy, ang=0.0):
    M = cv2.getRotationMatrix2D((W / 2, H / 2), ang, 1.0)
    M[0, 2] += dx
    M[1, 2] += dy
    return cv2.warpAffine(img, M, (W, H), flags=cv2.INTER_LINEAR,
                          borderMode=cv2.BORDER_REFLECT)

def pulse(img, amount):
    m = float(img.mean())
    return img + (img - m) * amount

def chromatic(img, px_):
    if px_ == 0:
        return img
    r = cv2.warpAffine(img[..., 2], np.float32([[1, 0, px_], [0, 1, 0]]), (W, H))
    b = cv2.warpAffine(img[..., 0], np.float32([[1, 0, -px_], [0, 1, 0]]), (W, H))
    return np.stack([b, img[..., 1], r], axis=-1)

def radial(img, strength):
    small = cv2.resize(img, (W // 2, H // 2), interpolation=cv2.INTER_AREA)
    cx, cy = (W // 2) / 2.0, (H // 2) / 2.0
    acc = np.zeros_like(small)
    for i in range(8):
        s = 1.0 - strength * (i / 8.0)
        M = np.float32([[s, 0, cx * (1 - s)], [0, s, cy * (1 - s)]])
        acc += cv2.warpAffine(small, M, (W // 2, H // 2))
    return cv2.resize(acc / 8.0, (W, H), interpolation=cv2.INTER_LINEAR)

def jitter(i, amp, seed0=777):
    rng = np.random.default_rng(seed0 + i)
    return rng.uniform(-amp, amp, 2)

# ------------------------------------------------------------ film look
yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
_r = np.sqrt(((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2)
VIGNETTE = (1.0 - 0.42 * np.clip(_r - 0.55, 0, 1) ** 1.6)[..., None].astype(np.float32)
del yy, xx, _r

GRADE_FAMS = [
    (0.0,   (0.90, 0.97, 1.08), (4, 6, 10),  0.70, 0.98),
    (10.0,  (0.88, 1.00, 1.02), (3, 5, 7),   0.65, 1.00),
    (15.0,  (0.98, 0.98, 0.98), (5, 5, 5),   0.85, 1.02),
    (20.0,  (1.10, 1.00, 0.92), (7, 5, 3),   1.20, 1.10),
    (25.3,  (0.90, 0.90, 0.95), (2, 2, 4),   0.55, 1.00),
    (30.0,  (1.08, 1.03, 0.95), (6, 5, 3),   1.15, 1.08),
    (35.0,  (0.95, 0.95, 1.00), (4, 4, 5),   0.95, 1.02),
    (42.0,  (0.88, 0.93, 1.02), (2, 3, 5),   0.70, 1.00),
    (49.2,  (0.85, 0.87, 0.90), (1, 1, 2),   0.38, 0.98),
    (52.4,  (0.92, 0.96, 1.05), (2, 2, 4),   0.60, 1.02),
    (55.0,  (0.86, 0.90, 0.96), (1, 1, 2),   0.38, 0.96),
    (60.1,  (0.86, 0.90, 0.96), (1, 1, 2),   0.38, 0.96),
]

def grade_params(t):
    for k in range(len(GRADE_FAMS) - 1):
        t0, t1 = GRADE_FAMS[k][0], GRADE_FAMS[k + 1][0]
        if t0 <= t <= t1:
            f0, f1 = GRADE_FAMS[k], GRADE_FAMS[k + 1]
            w = smoothstep(t1 - 0.4, t1, t) if t1 < 60.0 else 0.0
            g0, g1 = np.array(f0[1]), np.array(f1[1])
            l0, l1 = np.array(f0[2]), np.array(f1[2])
            return (g0 * (1 - w) + g1 * w, l0 * (1 - w) + l1 * w,
                    f0[3] * (1 - w) + f1[3] * w,
                    f0[4] * (1 - w) + f1[4] * w)
    f = GRADE_FAMS[-1]
    return np.array(f[1]), np.array(f[2]), f[3], f[4]

# ---------------------------------------------------------------- text
FDIR = A("fonts")

def bake_text(text, fontfile, px, color, weight=None, outline=0,
              spacing=0, outline_col=(0, 0, 0), blur=0):
    f = ImageFont.truetype(os.path.join(FDIR, fontfile), px)
    if weight:
        try:
            f.set_variation_by_axes([weight])
        except Exception:
            pass
    dummy = ImageDraw.Draw(Image.new("L", (8, 8)))
    bbox = dummy.textbbox((0, 0), text, font=f)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    tw += spacing * max(0, len(text) - 1)
    pad = px // 2 + 60
    Wt, Ht = tw + pad * 2, th + pad * 2
    mask = Image.new("L", (Wt, Ht), 0)
    d = ImageDraw.Draw(mask)
    if spacing:
        x = pad - bbox[0]
        for ch in text:
            d.text((x, pad - bbox[1]), ch, font=f, fill=255)
            x += dummy.textbbox((0, 0), ch, font=f)[2] + spacing
    else:
        d.text((pad - bbox[0], pad - bbox[1]), text, font=f, fill=255)
    if blur:
        mask = mask.filter(ImageFilter.GaussianBlur(blur))
    if outline:
        alpha = np.asarray(mask.filter(ImageFilter.MaxFilter(outline * 2 + 1)),
                           np.float32)
    else:
        alpha = np.asarray(mask, np.float32)
    rgb = np.zeros((Ht, Wt, 3), np.float32)
    rgb[..., :] = np.array(color, np.float32)[None, None, :]
    return rgb, alpha

def stamp(frame, baked, cx, cy, alpha, scale=1.0):
    rgb, am = baked
    if scale != 1.0:
        nw = max(2, int(rgb.shape[1] * scale))
        nh = max(2, int(rgb.shape[0] * scale))
        rgb = cv2.resize(rgb, (nw, nh), interpolation=cv2.INTER_AREA)
        am = cv2.resize(am, (nw, nh), interpolation=cv2.INTER_AREA)
    h, w = rgb.shape[:2]
    x0, y0 = int(cx - w / 2), int(cy - h / 2)
    sx0, sy0 = max(0, -x0), max(0, -y0)
    sx1, sy1 = w - max(0, x0 + w - W), h - max(0, y0 + h - H)
    if sx1 <= sx0 or sy1 <= sy0:
        return
    x0, y0 = max(0, x0), max(0, y0)
    sub_a = am[sy0:sy1, sx0:sx1][..., None] * alpha
    if sub_a.max() <= 0.5:
        return
    reg = frame[y0:y0 + sy1 - sy0, x0:x0 + sx1 - sx0]
    frame[y0:y0 + sy1 - sy0, x0:x0 + sx1 - sx0] = (
        reg * (1 - sub_a) + rgb[sy0:sy1, sx0:sx1] * sub_a)

GOLD, WHITE, RED = (232, 201, 130), (245, 245, 245), (210, 36, 36)
TEXTS = [
    # blueprint overlays
    dict(t0=5.60,  t1=8.80,  text="Write the criminal's name below.",
         ff="Oswald.ttf", px=42, col=WHITE, pos=(960, 706), wt=300, ol=3,
         s0=1, s1=1, sp=0, fi=0.35, fo=0.40),
    dict(t0=11.00, t1=14.60, text="CAUSE OF DEATH: HEART ATTACK",
         ff="BebasNeue-Regular.ttf", px=68, col=WHITE, pos=(960, 700),
         wt=None, ol=3, s0=1, s1=1, sp=3, fi=0.25, fo=0.30),
    dict(t0=16.80, t1=20.10, text="KIRA", ff="BebasNeue-Regular.ttf", px=150,
         col=WHITE, pos=(960, 200), wt=None, ol=6, s0=1.0, s1=1.0,
         sp=14, fi=0.30, fo=0.25, billboard=True),
    dict(t0=25.60, t1=30.00, text="I AM JUSTICE", ff="BebasNeue-Regular.ttf",
         px=150, col=WHITE, pos=(960, 396), wt=None, ol=5, s0=1.07, s1=1.0,
         sp=4, fi=0.28, fo=0.30),
    dict(t0=26.60, t1=29.60,
         text='"...the one who will become god of a new world"',
         ff="Oswald.ttf", px=34, col=(205, 205, 205), pos=(960, 506), wt=300,
         ol=3, s0=1, s1=1, sp=0, fi=0.35, fo=0.35),
    dict(t0=49.50, t1=52.30, text="YOU'RE NO GOD.", ff="BebasNeue-Regular.ttf",
         px=120, col=WHITE, pos=(960, 412), wt=None, ol=5, s0=1, s1=1, sp=6,
         fi=0.14, fo=0.22),
    dict(t0=56.60, t1=59.40, text="THE WORLD DID NOT NEED A GOD.",
         ff="Cinzel.ttf", px=54, col=WHITE, pos=(960, 396), wt=600, ol=3,
         s0=1, s1=1, sp=3, fi=0.55, fo=0.55),
    dict(t0=57.40, t1=59.40, text="it only needed those who stayed human.",
         ff="Oswald.ttf", px=34, col=(196, 196, 196), pos=(960, 478), wt=300,
         ol=3, s0=1, s1=1, sp=0, fi=0.50, fo=0.45),
]
TEXT_BAKE = [bake_text(x["text"], x["ff"], x["px"], x["col"], weight=x["wt"],
                       outline=x["ol"], spacing=x["sp"]) for x in TEXTS]

# KIRA gets a custom triple bake: red glow, red outline, white glyph
KIRA_X = TEXTS[2]
KIRA_GLOW = bake_text(KIRA_X["text"], KIRA_X["ff"], KIRA_X["px"],
                      (185, 30, 18), weight=None, outline=6,
                      spacing=KIRA_X["sp"], blur=10)
KIRA_LINE = bake_text(KIRA_X["text"], KIRA_X["ff"], KIRA_X["px"],
                      (215, 40, 34), weight=None, outline=6,
                      spacing=KIRA_X["sp"])
KIRA_FILL = bake_text(KIRA_X["text"], KIRA_X["ff"], KIRA_X["px"],
                      (250, 250, 248), weight=None, outline=0,
                      spacing=KIRA_X["sp"])
KIRA_W0 = float(KIRA_FILL[0].shape[1])          # canvas width at scale 1.0

# ============================================================ sources
def prep(name):
    im = load_rgb(A("assets", name))
    return cv2.resize(im, None, fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC)

SRC = {k: prep(v) for k, v in dict(
    hall="p01_hallway.png", alley="p02_alley_notebook.png",
    flat="p03_flatline.png", bill="p04_billboard.png",
    worship="p05_worship.png", throne="p06_throne.png",
    lion="p07_lion.png", neareye="p08_neareye.png",
    puddle="p09_puddle.png", god="shot_e_god.png",
    mirr="shot_f_mirror.png", storm="shot_g_stormeye.png",
    eye="shot_d_eye.png").items()}

def C(key, fx, fy):
    im = SRC[key]
    return (im.shape[1] * fx, im.shape[0] * fy)

# billboard bright-rect centroid (source coords) for the KIRA stamp
_bill = load_rgb(A("assets", "p04_billboard.png"))
_blu = _bill.mean(axis=2).astype(np.uint8)
_bw = (_blu[: _blu.shape[0] // 2] > 205).astype(np.uint8)
_n, _lbl, _stats, _cent = cv2.connectedComponentsWithStats(_bw, 8)
_best, _area = None, 0
for _k in range(1, _n):
    if _stats[_k, cv2.CC_STAT_AREA] > _area:
        _area = _stats[_k, cv2.CC_STAT_AREA]
        _best = _k
BILL_C = (float(_cent[_best][0]) * 1.5, float(_cent[_best][1]) * 1.5) \
    if _best is not None else C("bill", 0.5, 0.2)
BILL_W = math.sqrt(float(_stats[_best, cv2.CC_STAT_WIDTH])) * 1.5 \
    if _best is not None else W * 0.25
del _bill, _blu, _bw, _n, _lbl, _stats, _cent, _best, _area

VOID_BG = None          # built lazily
def void_bg():
    global VOID_BG
    if VOID_BG is None:
        g = np.zeros((H, W, 3), np.float32)
        yyv, xxv = np.mgrid[0:H, 0:W].astype(np.float32)
        rr = np.sqrt(((xxv - W / 2) / (W / 2)) ** 2 + ((yyv - 400) / 700) ** 2)
        g[..., 0] = 26 * np.exp(-(rr ** 2) * 2.2)
        g[..., 1] = 6 * np.exp(-(rr ** 2) * 2.6)
        g[..., 2] = 10 * np.exp(-(rr ** 2) * 2.4)
        return g
    return VOID_BG

BLACK = np.zeros((H, W, 3), np.float32)

# ============================================================ segments
SEGS = [
    ("hall",    0.0,   5.20, 0.60, 0.40),
    ("alley",   4.80,  10.20, 0.40, 0.40),
    ("kill",    9.80,  15.20, 0.40, 0.40),
    ("kira",    14.80, 20.20, 0.40, 0.40),
    ("worship", 19.80, 25.30, 0.40, 0.0),
    ("void",    25.30, 30.20, 0.20, 0.35),
    ("throne",  29.80, 35.20, 0.40, 0.0),
    ("crumble", 34.80, 45.00, 0.20, 0.40),
    ("confront",44.60, 52.40, 0.40, 0.0),
    ("freeze",  52.40, 55.20, 0.0,  0.0),
    ("puddle",  55.00, 60.1, 0.50, 0.0),
]

def seg_cam(name, i, p, t):
    """returns the framed image for one segment"""
    if name == "hall":
        im = zoompan(SRC["hall"], 1.04, 1.24, C("hall", .50, .50),
                     C("hall", .58, .52), p)
        return warp_xy(im, 4 * math.sin(t * .35), 2.5 * math.cos(t * .3))
    if name == "alley":
        im = zoompan(SRC["alley"], 1.10, 1.26, C("alley", .52, .55),
                     C("alley", .50, .48), p)
        sh = 0.0
        if 5.28 <= t <= 5.75:                 # notebook THUD shake
            k = 1.0 - (t - 5.28) / 0.47
            j = jitter(i, 9 * k, seed0=99)
            im = warp_xy(im, j[0], j[1], 0.35 * k * jitter(i, 1, 5)[0])
        return warp_xy(im, 3 * math.sin(t * .4), sh)
    if name == "kill":
        im = zoompan(SRC["flat"], 1.06, 1.18, C("flat", .50, .50),
                     C("flat", .50, .47), p)
        if 10.36 <= t <= 10.62:               # beep flash
            im = im * 1.5 + 26
        j = jitter(i, 0.8 + 1.2 * p)
        return warp_xy(im, j[0], j[1])
    if name == "kira":
        im = zoompan(SRC["bill"], 1.02, 1.10, C("bill", .50, .30),
                     C("bill", .50, .26), p)
        im = pulse(im, 0.06 * math.sin(t * 6.0) * max(0, math.sin((t - 15) * .8)))
        return im
    if name == "worship":
        im = zoompan(SRC["worship"], 1.04, 1.16, C("worship", .50, .55),
                     C("worship", .50, .50), p)
        im = warp_xy(im, 0, 0, 0.18 * math.sin(t * 1.1))
        j = jitter(i, 1.0)
        return warp_xy(im, j[0], j[1])
    if name == "void":
        e = 26 * math.exp(-max(0.0, t - 25.3) * 0.55)      # red afterglow fades
        im = void_bg() * (1.0 + 0.35 * math.sin(t * 2.2)) + e
        return im
    if name == "throne":
        im = zoompan(SRC["throne"], 1.04, 1.22, C("throne", .50, .52),
                     C("throne", .50, .46), p)
        im = pulse(im, 0.05 * math.sin(t * 5.0))
        return im
    if name == "crumble":
        # quick jarring cuts through the falling empire
        seq = ["mirr", "storm", "god", "eye", "mirr", "storm"]
        CUT = 1.7
        k = clamp(int((t - 34.8) / CUT), 0, len(seq) - 1)
        key = seq[k]
        loc_t = (t - 34.8 - k * CUT) / CUT
        im = zoompan(SRC[key], 1.02, 1.14, C(key, .5, .5), C(key, .5, .47),
                     loc_t)
        desat = 1.0 - 0.5 * k / (len(seq) - 1)
        grey = im.mean(axis=2, keepdims=True)
        im = grey + (im - grey) * desat
        j = jitter(i, 2.2)
        im = warp_xy(im, j[0], j[1], 0.2 * math.sin(t * 1.7))
        if (i // 5) % 7 == 0:                 # occasional glitch shift
            im = chromatic(im, 4)
        return im
    if name == "confront":
        if t < 47.4:                          # toy lion, slow push
            p2 = clamp((t - 44.6) / 2.8, 0, 1)
            im = zoompan(SRC["lion"], 1.04, 1.30, C("lion", .42, .52),
                         C("lion", .40, .50), p2)
            return im
        elif t < 49.2:                        # Near's eye + flash cuts
            p2 = clamp((t - 47.4) / 1.8, 0, 1)
            im = zoompan(SRC["neareye"], 1.06, 1.26, C("neareye", .50, .50),
                         C("neareye", .48, .47), p2)
            if (i // 4) % 5 == 0:
                im = im * 1.6 + 40            # stark flash frame
            return im
        else:                                 # black with a ghost of the eye
            fade = clamp((t - 49.2) / 0.5, 0, 1)
            ghost = cv2.resize(SRC["neareye"], (W, H),
                               interpolation=cv2.INTER_AREA)
            return ghost * 0.06 * (1 - fade) + 2.0
    if name == "freeze":
        im = zoompan(SRC["eye"], 1.18, 1.18, C("eye", .50, .50),
                     C("eye", .50, .50), 1.0)          # frozen frame
        if (i // 7) % 4 == 0:                     # glitch rolls
            im = chromatic(im, 5)
            im = np.roll(im, int(6 * math.sin(i * 1.7)), axis=1)
        if 52.55 <= t <= 52.85:                   # final-beat red flash
            im = im * 1.25 + np.array([46, 4, 4], np.float32)
        return im
    if name == "puddle":
        im = zoompan(SRC["puddle"], 1.08, 1.14, C("puddle", .50, .55),
                     C("puddle", .50, .52), p)
        im = warp_xy(im, 3 * math.sin(t * .3), 2 * math.cos(t * .25))
        return im
    return BLACK.copy()

def base_stack(i, env_bass):
    t = i / FPS
    out = np.zeros((H, W, 3), np.float32)
    for (name, s, e, xi, xo) in SEGS:
        if not (s - 1e-6 <= t < e + 1e-6):
            continue
        a = (smoothstep(s, s + xi, t) * (1 - smoothstep(e - xo, e, t))
             if (xi > 0 or xo > 0) else 1.0)
        if a <= 0:
            continue
        p = clamp((t - s) / max(e - s, 1e-6), 0, 1)
        im = seg_cam(name, i, p, t)
        if name in ("worship", "throne", "crumble"):
            im = pulse(im, 0.07 * env_bass[i])
        out += im * a
    return out

# ======================================================== envelopes
def sched(knots):
    t = np.arange(N_FR) / FPS
    out = np.zeros(N_FR)
    for (t0, v0, t1, v1) in knots:
        seg = (t >= t0) & (t < t1)
        out[seg] = v0 + (v1 - v0) * (t[seg] - t0) / max(t1 - t0, 1e-6)
    out[t >= knots[-1][2]] = knots[-1][3]
    return out

def band_env(sig, kind, f1, f2=None):
    if kind == "band":
        y = sps.sosfilt(sps.butter(2, [f1 / (SR / 2), f2 / (SR / 2)],
                                   btype="band", output="sos"), sig)
    elif kind == "low":
        y = sps.sosfilt(sps.butter(2, f1 / (SR / 2), btype="low",
                                   output="sos"), sig)
    else:
        y = sps.sosfilt(sps.butter(2, f1 / (SR / 2), btype="high",
                                   output="sos"), sig)
    e = np.abs(y).reshape(-1, 1600).max(axis=1)[:N_FR]
    e = np.pad(e, (0, max(0, N_FR - len(e))))
    e = np.convolve(e, np.ones(3) / 3.0, "same")
    return e / (e.max() + 1e-12)

def run_sfx():
    x, sr = sf.read(A("output", "unravel_score.wav"), always_2d=True)
    assert sr == SR
    mono = x.mean(axis=1).astype(np.float64)
    win = lambda a, b: sched([(0, 0, a, 0), (a, 0, b, 1), (b, 1, 61, 1)])

    hat = band_env(mono, "band", 5000, 14000)
    bass = band_env(mono, "low", 120)
    low = band_env(mono, "band", 40, 180)
    voc = band_env(np.abs(x[:, 0] - x[:, 1]), "high", 200)
    wave = band_env(mono, "low", 8000)

    envs = {}
    envs["bass"] = bass * sched([
        (0, 0, 10.2, 0), (10.2, 0, 10.5, .6), (10.5, .6, 25.02, .75),
        (25.02, .75, 25.2, 0), (25.2, 0, 29.9, 0), (29.9, 0, 30.2, .95),
        (30.2, .95, 49.1, .95), (49.1, .95, 49.25, 0), (49.25, 0, 61, 0)])
    envs["hat"] = hat * sched([
        (0, 0, 19.8, 0), (19.8, 0, 20.3, .85), (20.3, .85, 25.02, .85),
        (25.02, .85, 25.2, 0), (25.2, 0, 29.8, 0), (29.8, 0, 30.3, .9),
        (30.3, .9, 43.0, .9), (43.0, .9, 43.4, 0), (43.4, 0, 61, 0)])
    envs["vocal"] = voc * sched([
        (0, .6, 5.0, .6), (5.0, .6, 5.4, 0), (5.4, 0, 25.5, 0),
        (25.5, 0, 25.9, .85), (25.9, .85, 30.1, .85), (30.1, .85, 30.4, 0),
        (30.4, 0, 61, 0)])
    envs["low"] = low * sched([
        (0, 0, 29.8, 0), (29.8, 0, 30.3, 1.0), (30.3, 1.0, 35.1, 1.0),
        (35.1, 1.0, 35.5, 0), (35.5, 0, 44.8, 0), (44.8, 0, 45.2, .9),
        (45.2, .9, 49.1, .9), (49.1, .9, 49.25, 0), (49.25, 0, 61, 0)])
    envs["un2"] = (0.55 + 0.45 * np.sin(
        2 * np.pi * 0.45 * (np.arange(N_FR) / FPS - 55.0))) * sched(
        [(0, 0, 55.6, 0), (55.6, 0, 56.2, 1.0), (56.2, 1.0, 59.6, 1.0),
         (59.6, 1.0, 60.1, 0), (60.1, 0, 61, 0)])
    envs["un2"] = np.clip(envs["un2"], 0, 1)

    for k in envs:
        envs[k] = np.clip(envs[k], 0, 1).astype(np.float32)
    out = {k: [round(float(v), 5) for v in arr] for k, arr in envs.items()}
    json.dump(out, open(A("output", "clips", "envs.json"), "w"))
    print("envs.json written:",
          ", ".join(f"{k} {v.max():.2f}" for k, v in envs.items()))

def load_envs():
    d = json.load(open(A("output", "clips", "envs.json")))
    return {k: np.array(v, np.float32) for k, v in d.items()}

# ======================================================== overlay plates
_TPL = {}
def build_plate(name):
    if name in _TPL:
        return _TPL[name]
    spec = dict(
        vfx_bass=("shot_g_stormeye.png", (1.00, 0.90, 0.72), 0.5, False),
        vfx_light=("shot_f_mirror.png",  (1.00, 0.94, 0.80), 0.55, False),
        vfx_vocal=("p01_hallway.png",    (0.82, 0.90, 1.00), 0.5, False),
        vfx_text=("shot_d_eye.png",      (1.00, 1.00, 1.00), 0.32, False),
        vfx_un2=("p09_puddle.png",       (0.85, 0.89, 0.96), 0.35, True),
    )[name]
    src, tint, base, flip = spec
    g = np.asarray(Image.open(A("assets", src)).convert("L").resize(
        (W, H), Image.LANCZOS), np.float32) / 255.0
    if flip:
        g = g[:, ::-1].copy()
    rgb = np.zeros((H, W, 3), np.float32)
    tint = np.array(tint, np.float32)
    for c in range(3):
        rgb[..., c] = g * tint[c]
    _TPL[name] = rgb * base * 255.0
    return _TPL[name]

def paint_alpha(name, t):
    if name == "vfx_bass":
        return float((10.2 <= t < 25.02) or (30.0 <= t < 49.1))
    if name == "vfx_light":
        return float((19.8 <= t < 25.02) or (29.8 <= t < 43.0))
    if name == "vfx_vocal":
        return float(t < 5.1 or (25.5 <= t < 30.1))
    if name == "vfx_text":
        return float((29.8 <= t < 35.1) or (44.8 <= t < 49.15))
    if name == "vfx_un2":
        return float(55.4 <= t < 60.1)
    return 0.0

# ============================================================= compose
def compose_frame(i, envs):
    t = i / FPS
    frame = base_stack(i, envs["bass"])

    # ---- audio-reactive plates
    if paint_alpha("vfx_bass", t) and envs["bass"][i] > 0.004:
        frame += build_plate("vfx_bass") * envs["bass"][i]
    if paint_alpha("vfx_light", t) and envs["hat"][i] > 0.004:
        frame += build_plate("vfx_light") * envs["hat"][i]
    if paint_alpha("vfx_vocal", t) and envs["vocal"][i] > 0.004:
        pv = build_plate("vfx_vocal") * envs["vocal"][i]
        if (i // 8) % 2:
            pv = np.roll(pv, 2, axis=0)
        frame += pv
    if paint_alpha("vfx_text", t) and envs["low"][i] > 0.004:
        frame += build_plate("vfx_text") * envs["low"][i]
    if paint_alpha("vfx_un2", t) and envs["un2"][i] > 0.004:
        frame += build_plate("vfx_un2") * envs["un2"][i]

    # ---- Near-cut white flash (3 frames at 49.2)
    if 49.166 <= t <= 49.266:
        k = 1.0 - abs((t - 49.2) / 0.1)
        frame = frame * (1 - k) + np.array([250, 250, 252], np.float32) * k

    # ---- titles
    for x, baked in zip(TEXTS, TEXT_BAKE):
        if x["t0"] - 0.05 <= t <= x["t1"] + 0.05:
            al = (smoothstep(x["t0"], x["t0"] + x["fi"], t)
                  * (1 - smoothstep(x["t1"] - x["fo"], x["t1"], t)))
            if al > 0.004:
                cx, cy = x["pos"]
                sc = x["s0"] + (x["s1"] - x["s0"]) * ease_io(
                    clamp((t - x["t0"]) / max(x["t1"] - x["t0"], .1), 0, 1))
                if x.get("billboard"):
                    # track the billboard through the kira-segment camera,
                    # accounting for the clamped crop window in crop_resize
                    _, s_, e_, _, _ = SEGS[3]
                    p = clamp((t - s_) / max(e_ - s_, 1e-6), 0, 1)
                    e2 = ease_io(p)
                    z = 1.02 + (1.10 - 1.02) * e2
                    src_h, src_w = SRC["bill"].shape[:2]
                    sw, sh = src_w / z, src_h / z
                    c0, c1 = C("bill", .50, .30), C("bill", .50, .26)
                    ccx = c0[0] + (c1[0] - c0[0]) * e2
                    ccy = c0[1] + (c1[1] - c0[1]) * e2
                    sx_eff = clamp(ccx, sw / 2, src_w - sw / 2)
                    sy_eff = clamp(ccy, sh / 2, src_h - sh / 2)
                    cx = z * (BILL_C[0] - sx_eff) + src_w / 2
                    cy = z * (BILL_C[1] - sy_eff) + src_h / 2
                    sc = (0.55 * z * 607.5) / KIRA_W0
                    flick = 0.75 + 0.25 * math.sin(t * 6.0)
                    stamp(frame, KIRA_GLOW, cx, cy, float(al) * 0.30 * flick, sc)
                    stamp(frame, KIRA_LINE, cx, cy, float(al), sc)
                    stamp(frame, KIRA_FILL, cx, cy, float(al), sc)
                    continue
                stamp(frame, baked, cx, cy, float(al), sc)

    # ---- grade, vignette, grain
    g, lift, sat, con = grade_params(t)
    frame = frame * g[None, None, :] + lift[None, None, :]
    if con != 1.0:
        frame = (frame - 110.0) * con + 110.0
    if sat != 1.0:
        grey = frame.mean(axis=2, keepdims=True)
        frame = grey + (frame - grey) * sat
    frame *= VIGNETTE

    # fade in / fade to black
    frame *= smoothstep(0.0, 0.6, t)
    frame *= 1.0 - smoothstep(58.8, 59.9, t)

    rng = np.random.default_rng(1000 + i)
    noise = cv2.resize(rng.standard_normal((H // 2, W // 2), np.float32),
                       (W, H), interpolation=cv2.INTER_LINEAR)
    frame += noise[..., None] * 5.5 * (0.4 + 0.6 * float(t < 55.0))

    return np.clip(frame, 0, 255).astype(np.uint8)

# ================================================================ steps
def step_render():
    envs = load_envs()
    import imageio.v2 as imageio
    import time
    wr = imageio.get_writer(
        A("output", "clips", "video_silent.mp4"), fps=60, codec="libx264",
        macro_block_size=1,
        ffmpeg_params=["-crf", "16", "-preset", "medium", "-pix_fmt", "yuv420p"])
    t0 = time.time()
    for i in range(N_FR):
        f = compose_frame(i, envs)
        wr.append_data(f)
        wr.append_data(f)
        if i % 150 == 0:
            el = time.time() - t0
            print(f"  frame {i}/{N_FR}  ({el:.0f}s elapsed, "
                  f"{el / max(i, 1):.2f}s/frame)", flush=True)
    wr.close()
    print("silent video done")

def step_mux():
    out = A("output", "unravel_fan_edit_60fps.mp4")
    subprocess.run([
        FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
        "-i", A("output", "clips", "video_silent.mp4"),
        "-i", A("output", "unravel_score.wav"),
        "-c:v", "copy", "-c:a", "aac", "-b:a", "384k", "-movflags",
        "+faststart", "-shortest", out], check=True)
    print("FINAL:", out, f"{os.path.getsize(out) / 1e6:.1f} MB")

if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "all"
    if what in ("sfx", "all"):
        run_sfx()
    if what in ("render", "all"):
        step_render()
    if what in ("mux", "all"):
        step_mux()
