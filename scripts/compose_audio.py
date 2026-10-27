#!/usr/bin/env python3
"""
UNRAVEL — fan edit score v2 ("From Prodigy to Prophet" blueprint).
60.1 s original instrumental mapped to the blueprint's cue sheet, carrying
Unravel's emotional arc (whisper prologue -> tension -> drop-out ->
explosion -> collapse -> abrupt silence).

CUES
  0:00-0:05  cold piano + drone (prodigy boredom)      whisper "oshiete"
  0:05-0:10  notebook THUD (5.3)  - tension seeds
  0:10-0:15  flatline beep (10.4) - first kill, pulse enters
  0:15-0:20  warm swell, crescendo -> BIG HIT at 20.0 (Kira is born)
  0:20-0:25  driving worship montage
  0:25-0:26  MUSIC DROPS OUT (blueprint: echo only)
  0:26-0:30  "I am justice..." VO over sparse echo + heartbeat
  0:30-0:35  music returns FULL FORCE (throne, unchecked power)
  0:35-0:45  empire crumbles - dissonant, frantic, decaying
  0:45-0:49  confrontation - terrifying peak
  0:49.2     MUSIC CUTS -> near-silence, Near speaks (49.6)
  0:52.6     ONE FINAL BEAT -> dying piano
  0:55-1:00  silence. The world moves on.
"""
import numpy as np
from scipy import signal
import soundfile as sf
import os

SR = 48000
DUR = 60.1
N = int(SR * DUR)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
AUD = os.path.join(ROOT, "audio")
OUT = os.path.join(ROOT, "output")
os.makedirs(OUT, exist_ok=True)

rng = np.random.default_rng(13)

# ---------------------------------------------------------------- utilities
def butter_sos(kind, fc, order=2):
    nyq = SR / 2
    if kind == "band":
        wn = [max(10, fc[0]) / nyq, min(nyq - 100, fc[1]) / nyq]
    else:
        wn = min(max(fc, 20), nyq - 100) / nyq
    return signal.butter(order, wn, btype=kind, output="sos")

def lp(x, fc, order=2): return signal.sosfilt(butter_sos("low", fc, order), x)
def hp(x, fc, order=2): return signal.sosfilt(butter_sos("high", fc, order), x)
def bp(x, f1, f2, order=2): return signal.sosfilt(butter_sos("band", (f1, f2), order), x)
def nz(n): return rng.standard_normal(n)

def exp_env(n, attack, decay, hold=0.0):
    t = np.arange(n) / SR
    a = np.clip(t / max(attack, 1e-5), 0, 1)
    d = np.exp(-np.maximum(t - attack - hold, 0) / max(decay, 1e-5))
    return a * d

def rel_env(n, release=0.02):
    e = np.ones(n)
    r = max(1, int(release * SR))
    if r < n:
        e[-r:] = np.linspace(1, 0, r) ** 1.5
    return e

def freq(m): return 440.0 * 2 ** ((m - 69) / 12)
def drive(x, amt=3.0, out_amt=1.0): return np.tanh(x * amt) * out_amt

def pitch_shift(x, semitones):
    ratio = 2 ** (semitones / 12)
    m = max(1, int(round(len(x) / ratio)))
    return signal.resample(x, m)

def load_voice(name, target_sr=SR):
    x, sr = sf.read(os.path.join(AUD, name), always_2d=True)
    x = x.mean(axis=1)
    if sr != target_sr:
        x = signal.resample_poly(x, target_sr, sr)
    return x / (np.abs(x).max() + 1e-9)

# ------------------------------------------------------------------ buses
dry = np.zeros(N)
wet = np.zeros(N)

def add(buf, t, sig, gain=1.0):
    i = int(t * SR)
    if i < 0:
        sig = sig[-i:]; i = 0
    j = min(N, i + len(sig))
    if j > i:
        buf[i:j] += sig[: j - i] * gain

def place(t, sig, gain=1.0, send=0.25):
    add(dry, t, sig, gain)
    add(wet, t, sig, gain * send)

def make_ir(dur=2.0, decay=0.5, damp=6000, width=1.0):
    n = int(dur * SR)
    t = np.arange(n) / SR
    ir = nz(n) * np.exp(-t / decay)
    ir[: int(0.004 * SR)] *= np.linspace(0, 1, int(0.004 * SR))
    ir = lp(ir, damp, 3)
    ir2 = lp(nz(n) * np.exp(-t / (decay * 1.05)), damp, 3)
    return np.stack([ir, ir2 * width + ir * (1 - width)], axis=1)

IR = make_ir()

# ------------------------------------------------------------------ synths
def piano_note(m, dur, vel=1.0, soft=1100):
    """felt-piano-ish: heavily damped karplus with round excitation"""
    n = int(dur * SR)
    Np = max(2, int(SR / freq(m)))
    r = np.random.default_rng(int(m) * 37 + 5)
    exc = lp(r.standard_normal(Np), soft, 2)
    exc /= np.abs(exc).max() + 1e-9
    x = np.concatenate([exc, np.zeros(n)])
    a = np.zeros(Np + 2)
    a[0] = 1.0
    a[Np] = -0.5 * 0.997
    a[Np + 1] = -0.5 * 0.997
    y = signal.lfilter([1.0], a, x)[:n]
    t = np.arange(n) / SR
    y *= np.exp(-t / (dur * 0.55))
    y *= rel_env(n, 0.04)
    return y * vel

def pad_chord(midis, dur, attack=1.2, release=1.0, cutoff=1200, detune=0.008):
    n = int(dur * SR)
    t = np.arange(n) / SR
    out = np.zeros(n)
    for m in midis:
        f = freq(m)
        for d in (-detune, 0.0, detune):
            ph = 2 * np.pi * f * (1 + d) * t + rng.uniform(0, 6.28)
            out += signal.sawtooth(ph)
    out /= (len(midis) * 3)
    out = lp(out, cutoff, 2)
    env = np.clip(t / attack, 0, 1) * np.clip((dur - t) / release, 0, 1) ** 1.2
    return out * env

def bass_note(m, dur, cutoff=320, dist=1.6):
    n = int(dur * SR)
    t = np.arange(n) / SR
    f = freq(m)
    x = np.sin(2 * np.pi * f * t) + 0.5 * signal.sawtooth(2 * np.pi * f * t)
    x = lp(x, cutoff, 2)
    x = drive(x, dist) * 0.7
    return x * exp_env(n, 0.004, dur * 0.55, hold=dur * 0.25)

def power_chord(m, dur, dist=6.0, cutoff=2800, bright=4200):
    n = int(dur * SR)
    t = np.arange(n) / SR
    x = np.zeros(n)
    for mm, amp in ((m, 1.0), (m + 7, 0.85), (m + 12, 0.7), (m + 19, 0.35)):
        f = freq(mm)
        x += amp * (signal.sawtooth(2 * np.pi * f * t) +
                    0.5 * signal.square(2 * np.pi * f * t, 0.42))
    x /= 2.9
    x = drive(x, dist)
    x = bp(x, 90, cutoff, 2) * 0.9 + lp(x, bright, 2) * 0.4
    return x * rel_env(n, 0.03)

def lead_note(m, dur, dist=2.2, vib=5.2):
    n = int(dur * SR)
    t = np.arange(n) / SR
    vib_env = np.clip((t - 0.12) * 6, 0, 1)
    f = freq(m) * (1 + 0.006 * np.sin(2 * np.pi * vib * t) * vib_env)
    ph = 2 * np.pi * np.cumsum(f) / SR
    x = signal.sawtooth(ph) + 0.6 * signal.sawtooth(ph * 1.005)
    x = lp(x, 3600, 2)
    x = drive(x, dist)
    return x * exp_env(n, 0.015, dur * 0.7, hold=dur * 0.2)

def dis_chord(m, dur, dist=7.0):
    """dissonant stab: tritone + minor 2nd cluster"""
    n = int(dur * SR)
    t = np.arange(n) / SR
    x = np.zeros(n)
    for mm, amp in ((m, 1.0), (m + 6, 0.8), (m + 13, 0.7), (m + 1, 0.45)):
        f = freq(mm)
        x += amp * signal.sawtooth(2 * np.pi * f * t)
    x = drive(x / 2.4, dist)
    x = bp(x, 110, 3200, 2)
    return x * exp_env(n, 0.004, dur * 0.5, hold=dur * 0.2)

# drums ---------------------------------------------------------------
def kick(vel=1.0, decay=0.32):
    n = int(0.5 * SR)
    t = np.arange(n) / SR
    f = 42 + 130 * np.exp(-t / 0.028)
    x = np.sin(2 * np.pi * np.cumsum(f) / SR)
    x *= np.exp(-t / decay)
    click = hp(nz(n), 2500) * np.exp(-t / 0.004) * 0.5
    return drive(x * 1.1 + click, 1.4) * vel

def snare(vel=1.0, decay=0.16, tone=190):
    n = int(0.32 * SR)
    t = np.arange(n) / SR
    body = np.sin(2 * np.pi * tone * t) * np.exp(-t / (decay * 0.5))
    noise = bp(nz(n), 900, 8500) * np.exp(-t / decay)
    return drive(body * 0.6 + noise * 1.1, 1.7) * vel

def rim(vel=1.0):
    n = int(0.09 * SR)
    t = np.arange(n) / SR
    x = bp(nz(n), 1200, 6000) * np.exp(-t / 0.012)
    x += np.sin(2 * np.pi * 420 * t) * np.exp(-t / 0.01)
    return x * vel

def hat(vel=1.0, decay=0.045, open_=False):
    n = int((0.3 if open_ else 0.08) * SR)
    t = np.arange(n) / SR
    return hp(nz(n), 7200) * np.exp(-t / (decay * (3 if open_ else 1))) * vel

def crash(vel=1.0, decay=1.4):
    n = int(2.2 * SR)
    t = np.arange(n) / SR
    x = hp(nz(n), 3800) * np.exp(-t / decay)
    x += hp(nz(n), 9000) * np.exp(-t / (decay * 0.4)) * 0.6
    return x * vel

def tom(f0=180, vel=1.0, decay=0.18):
    n = int(0.3 * SR)
    t = np.arange(n) / SR
    f = f0 * (1 + 0.5 * np.exp(-t / 0.03))
    return drive(np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / decay), 1.2) * vel

def sub_drop(vel=1.0, f1=55, f2=28, dur=0.9):
    n = int(dur * SR)
    t = np.arange(n) / SR
    f = f1 * (f2 / f1) ** (t / dur)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / (dur * 0.5)) * vel

def boom(vel=1.0):
    """big cinematic impact"""
    n = int(1.6 * SR)
    t = np.arange(n) / SR
    x = np.sin(2 * np.pi * 34 * t) * np.exp(-t / 0.5)
    x += bp(nz(n), 60, 400) * np.exp(-t / 0.09) * 0.9
    x += hp(nz(n), 3000) * np.exp(-t / 0.045) * 0.35
    return drive(x, 1.8) * vel

def riser(dur=4.0, f1=200, f2=7000, vel=1.0):
    n = int(dur * SR)
    t = np.arange(n) / SR
    noise = nz(n)
    out = np.zeros(n)
    chunks = 24
    edges = np.linspace(0, n, chunks + 1).astype(int)
    for i in range(chunks):
        a, b = edges[i], edges[i + 1]
        fc = f1 * (f2 / f1) ** (i / (chunks - 1))
        seg = bp(noise[max(0, a - 2000): b], fc * 0.7, fc * 1.5, 2)[-(b - a):]
        out[a:b] = seg
    out *= (t / dur) ** 1.8
    tone_f = 110 * 2 ** (2.2 * t / dur)
    out += 0.25 * np.sin(2 * np.pi * np.cumsum(tone_f) / SR) * (t / dur) ** 2
    return out * vel

def rev_crash(dur=1.2, vel=1.0):
    n = int(dur * SR)
    x = crash(1.0, decay=dur * 0.7)[:n]
    return x[::-1] * np.linspace(0.15, 1, n) * vel

def breath(dur=0.55, vel=1.0):
    n = int(dur * SR)
    t = np.arange(n) / SR
    x = nz(n)
    out = np.zeros(n)
    chunks = 12
    edges = np.linspace(0, n, chunks + 1).astype(int)
    for i in range(chunks):
        a, b = edges[i], edges[i + 1]
        fc = 320 * (2200 / 320) ** (i / (chunks - 1))
        out[a:b] = bp(x[max(0, a - 1000): b], fc * 0.6, fc * 1.8, 2)[-(b - a):]
    out *= np.sin(np.pi * t / dur) ** 1.3
    return out * vel

def heartbeat(vel=1.0):
    x = kick(0.9, 0.14)
    return np.concatenate([x, np.zeros(int(0.16 * SR)), kick(0.65, 0.12)]) * vel

def beep(vel=1.0):
    n = int(0.18 * SR)
    t = np.arange(n) / SR
    return np.sin(2 * np.pi * 880 * t) * exp_env(n, 0.004, 0.06) * vel

def flat_tone(dur=3.2, vel=1.0):
    n = int(dur * SR)
    t = np.arange(n) / SR
    x = np.sin(2 * np.pi * 440 * t) + 0.25 * np.sin(2 * np.pi * 443 * t)
    e = rel_env(n, 0.5)
    return x * e * vel

# ============================================================ COMPOSITION
print("synthesizing v2...")

# ---- ACT 1 : ASCENT (0:00-0:20) -----------------------------------------
# 0:00-0:05 hallway - cold piano + drone (prodigy boredom)
place(0.0, pad_chord([33, 45], 6.0, attack=2.6, release=2.4, cutoff=420), 0.26, send=0.5)
place(0.0, pad_chord([57], 5.6, attack=2.8, release=2.2, cutoff=700), 0.10, send=0.7)
p_intro = [(0.55, 69), (1.75, 72), (2.95, 76), (4.15, 74)]
for t0, m in p_intro:
    place(t0, piano_note(m, 3.0), 0.30, send=0.55)
w1 = pitch_shift(load_voice("voice_ja_tellme.wav"), -2)
place(1.15, lp(w1, 4000, 2) * rel_env(len(w1), 0.15), 0.34, send=0.7)

# 0:05-0:10 alley - notebook THUD, tension seeds
place(5.30, boom(0.9), 0.95, send=0.25)
place(5.30, sub_drop(0.7, 50, 30, 0.7), 0.8, send=0.05)
place(5.05, pad_chord([33, 45], 5.6, attack=1.8, release=2.2, cutoff=480), 0.24, send=0.5)
p2 = [(5.75, 69), (6.95, 72), (8.15, 77), (9.35, 76)]
for t0, m in p2:
    place(t0, piano_note(m, 2.6), 0.28, send=0.55)
atm = lp(nz(int(20 * SR)), 600) * 0.018
atm *= 0.6 + 0.4 * np.sin(2 * np.pi * 0.1 * np.arange(len(atm)) / SR)
add(dry, 0.0, atm)

# 0:10-0:15 first kill - flatline + heartbeat pulse
place(10.40, beep(0.55), 0.8, send=0.3)
place(10.75, flat_tone(3.0, 0.22), 0.62, send=0.25)
place(10.0, pad_chord([33, 45, 48], 5.2, attack=1.2, release=1.6, cutoff=560), 0.24, send=0.45)
p3 = [(10.55, 72), (11.75, 68), (12.95, 71), (14.15, 69)]
for t0, m in p3:
    place(t0, piano_note(m, 2.2), 0.26, send=0.5)
for k in range(9):                       # heartbeat kicks 10.5 -> 14.5
    place(10.5 + k * 0.5, heartbeat(0.5 + 0.03 * k), 0.75, send=0.1)
place(13.0, riser(2.0, 150, 2600), 0.10, send=0.3)   # subtle tension seed

# 0:15-0:20 billboard / KIRA - warm swell to BIG HIT at 20
place(15.0, pad_chord([29, 41, 45, 48], 5.2, attack=1.6, release=0.9, cutoff=900), 0.28, send=0.45)
place(17.5, pad_chord([31, 43, 47, 50], 3.2, attack=1.0, release=0.6, cutoff=1300), 0.30, send=0.45)
for k in range(6):
    place(15.0 + k * 0.833, piano_note([57, 60, 64][k % 3], 1.8), 0.22, send=0.5)
vr = load_voice("voice_light_rotten.wav")
place(16.4, drive(lp(vr, 4200), 1.3, 0.9), 0.5, send=0.4)
for k in range(6):                       # kick pulse doubles
    place(15.0 + k * 0.5, kick(0.55 + 0.06 * k), 0.8, send=0.08)
for k in range(3):                       # snare accents
    place(16.5 + k * 1.0, snare(0.4 + 0.1 * k), 0.7, send=0.2)
place(18.0, riser(2.0, 200, 6000), 0.24, send=0.3)
place(19.86, rev_crash(0.14, 0.5), 0.5, send=0.2)
place(20.0, crash(1.0, 1.9), 0.95, send=0.35)
place(20.0, boom(1.0), 0.95, send=0.2)
place(20.0, sub_drop(1.0), 0.9, send=0.05)
place(20.0, kick(1.1, 0.4), 1.0, send=0.1)

# ---- ACT 2 : APEX (0:20-0:35) -------------------------------------------
# 0:20-0:25 worship montage - driving
CH = [(20.0, 45), (21.25, 41), (22.5, 43), (23.75, 40)]   # Am F G Em
for t0, m in CH:
    place(t0, power_chord(m, 1.22, dist=5.5), 0.26, send=0.15)
    place(t0, bass_note(m - 12, 1.2, cutoff=400, dist=2.0), 0.36, send=0.05)
    for h in range(8):
        place(t0 + h * 0.15625, hat(0.3 if h % 2 else 0.22), 0.55, send=0.12)
    for k in (0.0, 0.625):
        place(t0 + k, kick(0.95), 0.9, send=0.08)
    place(t0 + 0.625 * 0.5, snare(0.8), 0.8, send=0.2)
    place(t0 + 0.9375, snare(0.5, 0.06), 0.6, send=0.2)
place(24.2, piano_note(69, 1.5), 0.20, send=0.5)

# 0:25.0-0:25.8 MUSIC DROPS OUT (echo only) -------------------
gate = np.ones(N)
g0, g1_, g2_ = int(25.02 * SR), int(25.16 * SR), int(25.80 * SR)
gate[g0:g1_] = np.linspace(1, 0, g1_ - g0) ** 2
gate[g1_:g2_] = 0.0
dry *= gate
wet *= gate

# 0:25.8-0:30 "I am justice" - sparse echo over the void
place(25.55, rev_crash(0.5, 0.4), 0.35, send=0.5)
place(26.0, pad_chord([33, 45], 4.6, attack=0.9, release=1.6, cutoff=500), 0.20, send=0.75)
vj = load_voice("voice_light_justice.wav")
vjx = lp(vj, 6000) * rel_env(len(vj), 0.25)
place(26.05, vjx, 0.72, send=0.5)
place(27.6, heartbeat(0.42), 0.7, send=0.15)
place(29.0, heartbeat(0.38), 0.7, send=0.15)
w2 = pitch_shift(load_voice("voice_ja_tellme.wav"), -4)   # haunting callback
place(28.55, lp(w2, 2600, 2) * rel_env(len(w2), 0.3), 0.17, send=0.85)
for t0 in (26.9, 28.9):
    place(t0, piano_note(57, 1.6), 0.16, send=0.65)
place(29.6, riser(0.4, 300, 3000), 0.12, send=0.3)

# 0:30-0:35 throne - music returns FULL FORCE
place(30.0, crash(1.0, 1.7), 0.95, send=0.35)
place(30.0, sub_drop(1.0), 0.9, send=0.05)
place(30.0, kick(1.1, 0.4), 1.0, send=0.1)
CH2 = [(30.0, 45), (31.25, 41), (32.5, 43), (33.75, 45)]
for bi, (t0, m) in enumerate(CH2):
    kick_pat = [0.0, 0.2, 0.4, 0.6, 0.8, 1.0, 1.2]
    for k in kick_pat:
        place(t0 + k, kick(0.95), 0.9, send=0.08)
    place(t0 + 0.625, snare(1.0), 0.9, send=0.2)
    place(t0 + 0.9375, snare(0.55, 0.06), 0.65, send=0.2)
    for h in range(16):
        place(t0 + h * 0.078125, hat(0.3 if h % 2 else 0.2), 0.55, send=0.1)
    place(t0, crash(0.4, 1.0), 0.6, send=0.25)
    for h in range(8):
        place(t0 + h * 0.15625, power_chord(m, 0.15, dist=7.0), 0.27, send=0.12)
    place(t0, power_chord(m, 1.2, dist=6.0, cutoff=3200), 0.20, send=0.16)
    for h in range(8):
        place(t0 + h * 0.15625, bass_note(m - 12, 0.15, cutoff=420, dist=2.2), 0.40, send=0.05)
lead_seq = [(30.0, 69, 0.6), (30.625, 72, 0.6), (31.25, 76, 1.2),
            (32.5, 74, 0.6), (33.125, 72, 0.6), (33.75, 76, 1.2)]
for t0, m, d in lead_seq:
    place(t0, lead_note(m, d), 0.24, send=0.3)
vs = load_voice("voice_ja_broken.wav")
vss = drive(bp(pitch_shift(vs, 1), 300, 7500), 4.5, 0.8)
place(30.35, vss * rel_env(len(vss), 0.1), 0.5, send=0.45)
place(31.6, pitch_shift(vs[: int(len(vs) * 0.45)], 2), 0.26, send=0.4)
place(34.4, riser(0.6, 400, 7000), 0.20, send=0.3)

# ---- ACT 3 : FALL (0:35-0:55) -------------------------------------------
# 0:35-0:45 empire crumbles - frantic, dissonant, decaying
place(35.0, crash(0.9, 1.6), 0.85, send=0.35)
place(35.0, dis_chord(45, 1.4), 0.4, send=0.3)
block_bars = [(35.0, 1.0), (37.5, 0.8), (40.0, 0.6), (42.5, 0.42)]
for t0, en in block_bars:
    for b in range(5):
        tt = t0 + b * 0.5
        place(tt, kick(0.7 * en + 0.3), 0.85, send=0.08)
        if b % 2 == 1:
            place(tt + 0.25, snare(0.5 * en + 0.3, 0.07), 0.7, send=0.2)
    place(t0, dis_chord(41 if t0 < 40 else 44, 1.2), 0.30 * en + 0.1, send=0.3)
    place(t0 + 1.25, dis_chord(46 if t0 < 40 else 43, 1.0), 0.26 * en + 0.08, send=0.3)
    for h in range(10):
        place(t0 + h * 0.25, hat(0.3 * en + 0.08), 0.5, send=0.1)
    place(t0 + 1.25, bass_note(29 if t0 < 40 else 32, 1.2, dist=2.4), 0.32, send=0.05)
stut = [(37.9, 45), (40.4, 41), (42.9, 44)]     # stutter stabs
for t0, m in stut:
    for k in range(3):
        place(t0 + k * 0.11, power_chord(m, 0.09, dist=8.0, cutoff=2400), 0.30, send=0.15)
t = 38.0                                          # falling toms (floored step)
step = 0.16
while t < 41.5:
    place(t, tom(150 + 220 * (t - 38) / 3.5, 0.3 + 0.2 * (t - 38) / 3.5, 0.12), 0.7, send=0.2)
    t += step
    step = max(step * 0.94, 0.05)
vc = pitch_shift(load_voice("voice_ja_cry.wav"), -1)
vc = lp(vc, 3600) * (0.75 + 0.25 * np.sin(
    2 * np.pi * 5.0 * np.arange(len(vc)) / SR))
place(43.15, vc, 0.45, send=0.6)
p_fall = [(43.4, 60), (44.3, 57), (45.2, 53)]     # dying piano returns
for t0, m in p_fall:
    place(t0, piano_note(m, 2.2), 0.24, send=0.6)
place(43.6, pad_chord([33, 40, 45], 5.8, attack=1.4, release=1.8, cutoff=620), 0.24, send=0.5)

# 0:45-0:49.2 confrontation - terrifying peak, then CUT
place(45.0, crash(0.8, 1.3), 0.8, send=0.3)
place(45.0, dis_chord(45, 2.0), 0.42, send=0.35)
place(45.0, bass_note(33, 2.0, dist=2.6), 0.38, send=0.05)
for k in range(8):
    place(45.0 + k * 0.5, kick(0.9 - 0.03 * k), 0.85, send=0.08)
place(46.0, snare(0.9), 0.8, send=0.2)
place(47.0, snare(0.95), 0.85, send=0.2)
t = 47.4
step = 0.14
while t < 49.15:                                  # accelerating snare to peak
    place(t, snare(0.5 + 0.5 * (t - 47.4) / 1.75, 0.05), 0.85, send=0.2)
    t += step
    step = max(step * 0.93, 0.028)
place(47.0, riser(2.2, 300, 6800), 0.28, send=0.3)
place(48.6, dis_chord(41, 1.0), 0.5, send=0.35)   # peak cluster
place(48.6, crash(0.9, 1.0), 0.85, send=0.3)
place(48.6, kick(1.05), 0.95, send=0.1)

# 0:49.2 MUSIC CUTS -> near silence; Near speaks
cut = int(49.2 * SR)
fade = int(0.010 * SR)
dry[cut - fade:cut] *= np.linspace(1, 0, fade)
wet[cut - fade:cut] *= np.linspace(1, 0, fade)
dry[cut:] = 0.0
wet[cut:] = 0.0

place(49.62, lp(load_voice("voice_near_nogod.wav"), 6800), 0.85, send=0.16)
hum = np.sin(2 * np.pi * 41 * np.arange(int(3.4 * SR)) / SR) * 0.05
place(49.3, hum * rel_env(int(3.4 * SR), 0.8), 0.5, send=0.05)
place(51.9, breath(0.5, 0.35), 0.4, send=0.3)

# 0:52.6 ONE FINAL BEAT -> dying piano
place(52.60, kick(1.15, 0.5), 1.0, send=0.1)
place(52.60, boom(0.95), 0.9, send=0.2)
place(52.60, crash(0.7, 1.8), 0.75, send=0.35)
place(52.60, sub_drop(0.9, 48, 26, 1.4), 0.85, send=0.05)
place(53.30, piano_note(69, 2.2), 0.26, send=0.7)
place(54.05, piano_note(64, 2.2), 0.22, send=0.7)
place(54.70, piano_note(57, 2.6), 0.20, send=0.7)

# 0:55-1:00 dead silence --------------------------------------------------
cut2 = int(55.0 * SR)
fade2 = int(0.020 * SR)
dry[cut2 - fade2:cut2] *= np.linspace(1, 0, fade2)
wet[cut2 - fade2:cut2] *= np.linspace(1, 0, fade2)
dry[cut2:] = 0.0
wet[cut2:] = 0.0

# ---------------------------------------------------------------- reverb
print("convolving reverb...")
wet_l = signal.fftconvolve(wet, IR[:, 0])[:N]
wet_r = signal.fftconvolve(wet, IR[:, 1])[:N]
mix = np.stack([dry + 0.32 * wet_l, dry + 0.32 * wet_r], axis=1)

# dead silence + tail kill after the cuts (only zero after the LAST cut)
for cta, ctl in ((49.2, 0.16), (55.0, 0.16)):
    cf, ce = int(cta * SR), int((cta + ctl) * SR)
    mix[cf:ce] *= np.linspace(1, 0, ce - cf)[:, None] ** 0.5
mix[int(55.16 * SR):] = 0.0

# duck reverb ringing into the 0:25 drop-out
duck = np.ones(N)
d0, d1 = int(25.16 * SR), int(25.32 * SR)
d2, d3 = int(25.60 * SR), int(25.90 * SR)
duck[d0:d1] = 1 - 0.85 * (0.5 - 0.5 * np.cos(np.pi * np.linspace(0, 1, d1 - d0)))
duck[d1:d2] = 0.15
duck[d2:d3] = 0.15 + 0.85 * (0.5 - 0.5 * np.cos(np.pi * np.linspace(0, 1, d3 - d2)))
mix *= duck[:, None]

# ------------------------------------------------------- bus compression
def compress(x, thresh=0.55, ratio=1.8, attack=0.008, release=0.22):
    mono = np.abs(x).max(axis=1)
    env = np.zeros_like(mono)
    a = np.exp(-1 / (attack * SR))
    r = np.exp(-1 / (release * SR))
    e = 0.0
    for i in range(len(mono)):
        v = mono[i]
        e = a * e + (1 - a) * v if v > e else r * e + (1 - r) * v
        env[i] = e
    over = np.maximum(env, 1e-9) / thresh
    gain = np.where(over > 1, over ** (1 / ratio - 1), 1.0)
    gain = signal.sosfilt(butter_sos("low", 120, 1), gain)
    return x * gain[:, None]

print("compressing...")
mix = compress(mix)

peak = np.abs(mix).max()
mix = np.tanh(mix / max(peak, 1e-9) * 1.06) * 0.94
mix /= np.abs(mix).max()
mix *= 10 ** (-0.9 / 20)

assert not np.isnan(mix).any()
sf.write(os.path.join(OUT, "unravel_score.wav"), mix, SR, subtype="PCM_24")
print("wrote output/unravel_score.wav")

def rms_db(seg):
    return 20 * np.log10(np.sqrt(np.mean(seg ** 2)) + 1e-12)

print("\ncue-sheet check (RMS dBFS):")
for name, a, b in [
    ("0:00-0:05 hallway", 0, 5), ("0:05-0:10 alley/thud", 5, 10),
    ("0:10-0:15 kill", 10, 15), ("0:15-0:20 swell->hit", 15, 20),
    ("0:20-0:25 worship", 20, 25), ("0:25-0:26 DROP-OUT", 25.2, 25.8),
    ("0:26-0:30 justice VO", 26, 30), ("0:30-0:35 full force", 30, 35),
    ("0:35-0:45 crumble", 35, 45), ("0:45-0:49 peak", 45, 49.1),
    ("0:49.2-0:52.6 NEAR silence", 49.35, 52.5), ("0:52.6 final beat", 52.6, 54.9),
    ("0:55-1:00 DEAD", 55.3, 60.0),
]:
    seg = mix[int(a * SR):int(b * SR)]
    print(f"  {name:26s} {rms_db(seg):7.2f} dB  peak {np.abs(seg).max():.3f}")
