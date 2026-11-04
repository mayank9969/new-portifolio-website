#!/usr/bin/env python3
"""
BLOOD // WATER edit rig — sound design + the final mix.

Synthesises everything the PDF specifies as sound-design assets:
    SOUND_METALLIC_CLUNK.wav     hard cut to silence, frame 1704
    SOUND_MECHANICAL_HUM.wav     starts with the clunk, sustains under the monologue
    sub-drop / riser / whoosh / heartbeat / stutter-glitch

then lays the two songs, the monologue VO and those SFX onto one 48 kHz stereo
master exactly on the blueprint's timeline:

    0:00.000   Another Love enters (offset into the master configurable)
    0:28.400   MUSIC DIES ON A FRAME — no fade (AUDIO VOID)
    0:28.400   58 frames of total silence  (PDF: "approximately 1 second")
    0:28.400   metallic CLUNK + mechanical HUM begin
    0:29.500   monologue line 1 ("TRANSITION_TIME + 1 frame")
    0:55.783   Blood // Water bass drop lands on the word "sorry."
    1:49.200   music starts a 6 s fade to silence over the final shot

No copyrighted audio is generated or bundled. If a song or the VO recording is
missing, the mix is still built with a clearly-labelled placeholder so the
picture cut can be previewed.
"""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys

import numpy as np
import soundfile as sf

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import spec as S  # noqa: E402
from util import ffmpeg_exe  # noqa: E402


# ---------------------------------------------------------------- utilities


def db(g):
    return 10.0 ** (float(g) / 20.0)


def ensure_stereo(x):
    if x.ndim == 1:
        return np.stack([x, x], -1)
    if x.shape[1] == 1:
        return np.repeat(x, 2, axis=1)
    return x[:, :2]


def blank(seconds, sr):
    return np.zeros((max(0, int(round(seconds * sr))), 2), np.float32)


def place(dst, src, at_sec, sr, gain=1.0):
    src = ensure_stereo(np.asarray(src, np.float32)) * gain
    i0 = int(round(at_sec * sr))
    if i0 < 0:
        src = src[-i0:]
        i0 = 0
    i1 = min(len(dst), i0 + len(src))
    if i1 <= i0:
        return dst
    n = i1 - i0
    dst[i0:i1] += src[:n]
    return dst


def env_ad(n, sr, attack=0.002, decay=6.0):
    """Percussive envelope: fast attack, exponential decay."""
    t = np.arange(max(1, n)) / sr
    e = np.exp(-t * decay).astype(np.float32)
    a = max(1, int(attack * sr))
    e[:a] *= np.linspace(0, 1, a)
    return e[:, None]


def one_pole_lp(x, cutoff, sr):
    """Simple one-pole low-pass (stateless loop via scipy for speed)."""
    from scipy.signal import butter, sosfilt
    sos = butter(4, min(cutoff, sr * 0.45) / (sr / 2), btype="low", output="sos")
    return sosfilt(sos, x, axis=0).astype(np.float32)


def one_pole_hp(x, cutoff, sr):
    from scipy.signal import butter, sosfilt
    sos = butter(2, max(20.0, cutoff) / (sr / 2), btype="high", output="sos")
    return sosfilt(sos, x, axis=0).astype(np.float32)


def echo(x, sr, delay_ms=95, decay=0.34, taps=4):
    out = x.copy()
    d = max(1, int(delay_ms * sr / 1000))
    buf = np.zeros((len(x) + d * taps + 8, x.shape[1]), np.float32)
    buf[:len(x)] = x
    g = 1.0
    for k in range(1, taps + 1):
        g *= decay
        buf[k * d:k * d + len(x)] += x * g
    return buf[:len(x) + d * taps // 2]


def soft_limit(x, ceil=0.985):
    peak = float(np.abs(x).max()) if x.size else 0.0
    if peak <= 1e-6:
        return x
    if peak > ceil:
        x = x * (ceil / peak)
    return np.tanh(x * 1.05) * (ceil / math.tanh(1.05))


# ------------------------------------------------------------------- SFX
def sfx_metallic_clunk(sr, partials=(72, 118, 191, 263, 411, 634),
                       decay=1.35, noise_ms=14, sub_hz=46):
    """Impact transient + inharmonic metal partials + a sub body."""
    dur = decay * 1.6
    n = int(dur * sr)
    t = np.arange(n) / sr
    rng = np.random.default_rng(7)
    x = np.zeros(n, np.float32)
    # transient: short bright noise burst
    nb = int(noise_ms * sr / 1000)
    burst = rng.standard_normal(nb).astype(np.float32)
    burst *= np.exp(-np.linspace(0, 9, nb)).astype(np.float32)
    burst = one_pole_lp(burst[:, None], 7200, sr)[:, 0]
    x[:nb] += burst * 0.85
    # inharmonic metal ring
    for i, f in enumerate(partials):
        a = 0.55 / (1 + i * 0.85)
        d = decay * (1.0 / (1 + i * 0.42))
        det = 1.0 + 0.0035 * math.sin(i * 2.1)
        x += (a * np.sin(2 * np.pi * f * det * t)
              * np.exp(-t / d)).astype(np.float32)
    # sub body
    x += (0.9 * np.sin(2 * np.pi * sub_hz * t) * np.exp(-t / (decay * 0.5))).astype(np.float32)
    x = one_pole_lp(x[:, None], 9000, sr)[:, 0]
    x /= max(1e-6, float(np.abs(x).max()))
    return np.stack([x, x * 0.96], -1) * 0.92


def sfx_mechanical_hum(sr, duration=25.6, base_hz=47,
                       harmonics=(1, 2.02, 3.01, 4.7, 6.13),
                       lfo_hz=0.27, lfo_depth=0.35,
                       swell_from=0.45, swell_to=1.0, air_noise_db=-34):
    """Low machine drone that swells toward the drop."""
    n = int(duration * sr)
    t = np.arange(n) / sr
    x = np.zeros(n, np.float32)
    for i, h in enumerate(harmonics):
        f = base_hz * h
        a = (0.75 ** i) * (0.9 if i == 0 else 0.42)
        wob = 1.0 + 0.0016 * np.sin(2 * np.pi * 0.11 * t + i)
        x += (a * np.sin(2 * np.pi * f * wob * t + i * 0.7) *
              (1.0 + 0.22 * np.sin(2 * np.pi * (lfo_hz * (1 + 0.13 * i)) * t))).astype(np.float32)
    swell = swell_from + (swell_to - swell_from) * (t / duration) ** 1.7
    lfo = 1.0 - lfo_depth * 0.5 * (1.0 - np.cos(2 * np.pi * lfo_hz * t))
    x = x * swell * lfo
    air = np.random.default_rng(3).standard_normal(n).astype(np.float32) * db(air_noise_db)
    air = one_pole_lp(air[:, None], 900, sr)[:, 0]
    x = one_pole_lp((x + air)[:, None], 1600, sr)[:, 0]
    # slow tremolo on the whole bed so it never sounds like a static tone
    x *= (0.86 + 0.14 * np.sin(2 * np.pi * 0.09 * t)).astype(np.float32)
    x /= max(1e-6, float(np.abs(x).max()))
    fade = int(0.35 * sr)
    x[:fade] *= np.linspace(0, 1, fade)
    x[-fade:] *= np.linspace(1, 0, fade)
    return np.stack([x, np.roll(x, int(0.012 * sr))], -1) * 0.55


def sfx_hum_swell(sr, duration=3.2, base_hz=47):
    n = int(duration * sr)
    t = np.arange(n) / sr
    x = np.zeros(n, np.float32)
    for i, h in enumerate((1, 2.02, 3.01, 5.1)):
        x += ((0.7 ** i) * np.sin(2 * np.pi * base_hz * h * t)).astype(np.float32)
    x *= (t / duration) ** 2.0
    x = one_pole_lp(x[:, None], 1200, sr)[:, 0]
    x /= max(1e-6, float(np.abs(x).max()))
    x[-int(0.05 * sr):] *= np.linspace(1, 0, int(0.05 * sr))
    return np.stack([x, x], -1) * 0.7


def sfx_sub_drop(sr, boom_hz=38, boom_decay=1.6, click_ms=6):
    n = int((boom_decay * 2.2) * sr)
    t = np.arange(n) / sr
    sweep = boom_hz * (1.0 + 5.5 * np.exp(-t / 0.045))
    phase = 2 * np.pi * np.cumsum(sweep) / sr
    x = (np.sin(phase) * np.exp(-t / boom_decay)).astype(np.float32)
    x += (0.35 * np.sin(2 * np.pi * boom_hz * 0.5 * t) * np.exp(-t / (boom_decay * 1.6))).astype(np.float32)
    cb = max(1, int(click_ms * sr / 1000))
    click = np.random.default_rng(11).standard_normal(cb).astype(np.float32) * np.exp(-np.linspace(0, 12, cb))
    x[:cb] += click * 0.6
    x /= max(1e-6, float(np.abs(x).max()))
    return np.stack([x, x * 0.98], -1) * 0.95


def sfx_riser(sr, duration=3.98, f0=38, f1=132):
    n = int(duration * sr)
    t = np.arange(n) / sr
    k = (t / duration) ** 1.9
    f = f0 * (f1 / f0) ** k
    phase = 2 * np.pi * np.cumsum(f) / sr
    x = (0.5 * np.sin(phase) + 0.22 * np.sin(2 * phase) + 0.11 * np.sin(3.03 * phase)).astype(np.float32)
    noise = np.random.default_rng(5).standard_normal(n).astype(np.float32)
    noise = one_pole_hp(noise[:, None], 400, sr)[:, 0]
    x += noise * (0.05 + 0.5 * k)
    x *= k * 0.9 + 0.05
    x = one_pole_lp(x[:, None], 9000, sr)[:, 0]
    x /= max(1e-6, float(np.abs(x).max()))
    return np.stack([x, np.roll(x, int(0.008 * sr))], -1) * 0.8


def sfx_whoosh(sr, duration=0.5, f_hi=9000, f_lo=400):
    n = int(duration * sr)
    t = np.arange(n) / sr
    noise = np.random.default_rng(9).standard_normal(n).astype(np.float32)
    k = t / duration
    out = np.zeros(n, np.float32)
    # 8 sweeping band-pass chunks (cheap approximation of a moving filter)
    for i in range(8):
        a, b = i / 8, (i + 1) / 8
        m = (k >= a) & (k < b)
        if not m.any():
            continue
        f = f_hi + (f_lo - f_hi) * ((a + b) / 2)
        seg = one_pole_lp(noise[:, None], float(f), sr)[:, 0]
        out[m] = seg[m]
    out *= np.sin(np.pi * k) ** 0.8
    out /= max(1e-6, float(np.abs(out).max()))
    return np.stack([out, np.roll(out, int(0.006 * sr))], -1) * 0.8


def sfx_heartbeat(sr, bpm=62, duration=8.4, hz=54):
    n = int(duration * sr)
    t = np.arange(n) / sr
    x = np.zeros(n, np.float32)
    period = 60.0 / bpm
    beats = int(duration / period) + 1
    for b in range(beats):
        for off, amp, f, dec in ((0.0, 1.0, hz, 0.14), (0.19, 0.62, hz * 0.86, 0.17)):
            t0 = b * period + off
            if t0 > duration:
                continue
            m = (t >= t0) & (t < t0 + dec * 5)
            if not m.any():
                continue
            tt = t[m] - t0
            x[m] += (amp * np.sin(2 * np.pi * f * tt) * np.exp(-tt / dec)).astype(np.float32)
    x = one_pole_lp(x[:, None], 220, sr)[:, 0]
    x *= (0.55 + 0.45 * np.clip(t / duration, 0, 1))
    x /= max(1e-6, float(np.abs(x).max()))
    return np.stack([x, x], -1) * 0.9


def sfx_stutter(sr, duration=0.35, slice_ms=45, repeats=3):
    """Digital glitch burst — used on 'burns them for fuel'."""
    sl = max(1, int(slice_ms * sr / 1000))
    rng = np.random.default_rng(21)
    src = (rng.standard_normal(sl) * 0.6 +
           0.5 * np.sin(2 * np.pi * np.arange(sl) * (180 + 90 * rng.random()) / sr)).astype(np.float32)
    src = one_pole_hp(src[:, None], 300, sr)[:, 0]
    out = []
    for k in range(repeats * 2):
        seg = src * np.exp(-np.linspace(0, 3, sl))
        out.append(seg)
        out.append(np.zeros(int(sl * 0.35), np.float32))
    x = np.concatenate(out)
    x /= max(1e-6, float(np.abs(x).max()))
    return np.stack([x, np.roll(x, 40)], -1) * 0.75


SFX_BUILDERS = {
    "metallic_clunk": lambda p, sr: sfx_metallic_clunk(sr, **p),
    "mechanical_hum": lambda p, sr: sfx_mechanical_hum(sr, **p),
    "hum_swell":      lambda p, sr: sfx_hum_swell(sr, **p),
    "sub_drop":       lambda p, sr: sfx_sub_drop(sr, **p),
    "riser":          lambda p, sr: sfx_riser(sr, **p),
    "whoosh":         lambda p, sr: sfx_whoosh(sr, **p),
    "heartbeat":      lambda p, sr: sfx_heartbeat(sr, **p),
    "stutter":        lambda p, sr: sfx_stutter(sr, **p),
}


# ------------------------------------------------------------ audio loading
def load_audio(path, sr, offset=0.0, duration=None, t_max=None):
    """Decode any container ffmpeg understands -> float32 stereo @ sr."""
    cmd = [ffmpeg_exe(), "-hide_banner", "-loglevel", "error"]
    if offset > 0:
        cmd += ["-ss", f"{offset:.6f}"]
    cmd += ["-i", path]
    if duration:
        cmd += ["-t", f"{duration:.6f}"]
    cmd += ["-f", "f32le", "-acodec", "pcm_f32le", "-ac", "2", "-ar", str(sr), "-"]
    raw = subprocess.run(cmd, capture_output=True).stdout
    if not raw:
        raise RuntimeError(f"ffmpeg could not decode {path}")
    x = np.frombuffer(raw, np.float32).reshape(-1, 2).copy()
    if t_max is not None and len(x) > int(t_max * sr):
        x = x[:int(t_max * sr)]
    return x


def fade_edges(x, sr, fade_in=0.0, fade_out=0.0):
    if fade_in > 0:
        n = min(len(x), int(fade_in * sr))
        x[:n] *= np.linspace(0, 1, n)[:, None]
    if fade_out > 0:
        n = min(len(x), int(fade_out * sr))
        x[-n:] *= np.linspace(1, 0, n)[:, None]
    return x


def vo_placeholder(sr, lines, gap=0.35):
    """Timing stand-in used when the real recording is missing."""
    total = 0.0
    chunks = []
    for i, ln in enumerate(lines):
        words = max(1, len(ln["text"].split()))
        d = max(0.9, words * 0.30)
        n = int(d * sr)
        t = np.arange(n) / sr
        f = 150.0 + 12 * math.sin(i * 1.3)
        x = 0.16 * np.sin(2 * np.pi * f * t) * np.exp(-((t - d * 0.4) ** 2) / (2 * (d * 0.42) ** 2))
        # syllable pulses so the placeholder still reads as speech rhythm
        syl = 0.5 + 0.5 * np.sin(2 * np.pi * 4.6 * t + i)
        x = x * (0.45 + 0.55 * syl)
        chunks.append((float(ln["t"]) - float(lines[0]["t"]), x.astype(np.float32)))
        total = max(total, float(ln["t"]) - float(lines[0]["t"]) + d)
    n = int((total + 1.0) * sr)
    out = np.zeros((n, 2), np.float32)
    for at, x in chunks:
        place(out, np.stack([x, x], -1), at, sr, 0.5)
    return out


def process_vo(x, sr, vfx, glitch_words=None, lines=None):
    """Intimate, muffled, inside-the-head delivery + subtle digital glitch."""
    x = ensure_stereo(x).copy()
    hp = float((vfx or {}).get("highpass_hz", 170))
    lp = float((vfx or {}).get("lowpass_hz", 3400))
    if hp > 0:
        x = one_pole_hp(x, hp, sr)
    if lp > 0:
        x = one_pole_lp(x, lp, sr)
    ec = (vfx or {}).get("echo") or {}
    if ec:
        x = echo(x, sr, ec.get("delay_ms", 95), ec.get("decay", 0.34), ec.get("taps", 4))
    for gw in (glitch_words or []):
        at = float(gw["at"])
        sl = max(1, int(float(gw.get("slice_ms", 45)) * sr / 1000))
        reps = int(gw.get("repeats", 3))
        base = x[:max(0, int(at * sr))]
        if len(base) < sl:
            continue
        tail_start = len(base) - sl
        frag = base[tail_start:tail_start + sl].copy()
        insert = np.concatenate([frag * (0.9 ** k) for k in range(reps)] +
                                [np.zeros((sl // 2, 2), np.float32)], 0)
        x = np.concatenate([base, insert, x[len(base):]], 0)
    peak = float(np.abs(x).max()) or 1.0
    return (x / peak * 0.72).astype(np.float32)


# ------------------------------------------------------------------- build
def build_sfx_library(sp: S.Spec, force=False, log=print):
    """Render every sfx_events entry to output/sfx/<id>.wav (cached)."""
    os.makedirs(S.SFX, exist_ok=True)
    made = []
    for ev in sp.tl["sfx_events"]:
        path = os.path.join(S.SFX, f'{ev["id"]}.wav')
        if os.path.exists(path) and not force:
            made.append((ev, path, False))
            continue
        fn = SFX_BUILDERS.get(ev["kind"])
        if not fn:
            log(f'  ! unknown sfx kind "{ev["kind"]}" for {ev["id"]}')
            continue
        x = fn(dict(ev.get("params") or {}), sp.sr)
        sf.write(path, np.asarray(x, np.float32), sp.sr, subtype="PCM_16")
        made.append((ev, path, True))
    return made


def build_mix(sp: S.Spec, drop_at=None, p1_offset=None, force_sfx=False,
              log=print, quiet_if_missing=True):
    """Assemble output/mix.wav — the complete edit audio bed."""
    sr = sp.sr
    total = sp.duration + 1.5
    mix = blank(total, sr)
    report = {"tracks": [], "sfx": [], "warnings": []}

    build_sfx_library(sp, force=force_sfx, log=log)

    for tr in sp.tl["audio_tracks"]:
        if tr.get("kind") == "silence":
            report["tracks"].append({"id": tr["id"], "kind": "silence",
                                     "at": tr["timeline_start"],
                                     "duration": tr["duration"],
                                     "frames_of_silence": tr.get("frames_of_silence")})
            continue
        path = sp.track_file(tr)
        start = float(tr.get("timeline_start", 0.0))
        offset = float(tr.get("song_offset", 0.0))
        if tr["id"] == "music_p1" and p1_offset is not None:
            offset = float(p1_offset)
        if tr["id"] == "music_p3" and drop_at is not None:
            # make the user-measured drop land exactly on tr.timeline_start
            offset = float(drop_at)
        if not path:
            report["warnings"].append(
                f'{tr["id"]}: no audio file found (looked for {", ".join(tr.get("accepts") or [str(tr.get("file"))])}). '
                f'{"Placeholder used." if tr["id"] == "monologue" else "Left silent — drop your file in and re-run."}')
            if tr["id"] == "monologue":
                lines = tr.get("lines") or []
                if lines:
                    x = vo_placeholder(sr, lines)
                    x = process_vo(x, sr, tr.get("voice_fx"), tr.get("glitch_words"), lines)
                    place(mix, x, start, sr, db(tr.get("gain_db", 0.0)))
                    report["tracks"].append({"id": tr["id"], "kind": "placeholder_vo",
                                             "at": start, "duration": len(x) / sr})
            continue

        is_vo = tr["id"] == "monologue"
        dur = None
        if not is_vo:
            # songs are trimmed to their timeline window
            if tr.get("hard_cut_at"):
                dur = float(tr["hard_cut_at"]) - start
            elif tr.get("fade_out_start"):
                dur = float(tr["fade_out_start"]) + float(tr.get("fade_out", 0)) - start
        try:
            x = load_audio(path, sr, offset=offset, duration=dur,
                           t_max=(total - start) if dur is None else dur)
        except Exception as exc:                      # noqa: BLE001
            report["warnings"].append(f'{tr["id"]}: decode failed ({exc})')
            continue
        if not is_vo:
            x = fade_edges(x, sr,
                           fade_in=float(tr.get("fade_in", 0.0)),
                           fade_out=float(tr.get("fade_out", 0.0)))
        else:
            x = process_vo(x, sr, tr.get("voice_fx"), tr.get("glitch_words"), tr.get("lines"))
        place(mix, x, start, sr, db(tr.get("gain_db", 0.0)))
        report["tracks"].append({"id": tr["id"], "file": os.path.basename(path),
                                 "at": start, "song_offset": offset,
                                 "duration": len(x) / sr,
                                 "hard_cut_at": tr.get("hard_cut_at"),
                                 "placeholder": False})

    for ev in sp.tl["sfx_events"]:
        path = os.path.join(S.SFX, f'{ev["id"]}.wav')
        if not os.path.exists(path):
            continue
        x, _ = sf.read(path, dtype="float32", always_2d=True)
        place(mix, ensure_stereo(x), float(ev["at"]), sr, db(ev.get("gain_db", 0.0)))
        report["sfx"].append({"id": ev["id"], "kind": ev["kind"],
                              "at": float(ev["at"]), "gain_db": ev.get("gain_db", 0.0)})

    # --- final polish: gentle master tilt + limiter, trimmed to the picture
    n = int(round(sp.duration * sr))
    mix = mix[:n]
    mix = one_pole_lp(mix, 17500, sr)
    mix = soft_limit(mix, 0.985)
    peak = float(np.abs(mix).max()) or 1.0
    mix = (mix * (0.985 / peak)).astype(np.float32)

    os.makedirs(S.OUT, exist_ok=True)
    sf.write(S.MIX_WAV, mix, sr, subtype="PCM_16")
    report["output"] = S.MIX_WAV
    report["duration"] = sp.duration
    report["peak_dbfs"] = 20 * math.log10(max(1e-9, float(np.abs(mix).max())))
    report["rms_dbfs"] = 20 * math.log10(max(1e-9, float(np.sqrt((mix ** 2).mean()))))
    with open(os.path.join(S.OUT, "mix_report.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)

    log(f'  mix -> {os.path.relpath(S.MIX_WAV, S.ROOT)}  '
        f'({report["duration"]:.3f}s, peak {report["peak_dbfs"]:.1f} dBFS, '
        f'rms {report["rms_dbfs"]:.1f} dBFS)')
    for w in report["warnings"]:
        log(f'  ! {w}')
    return report


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Build the edit's audio bed.")
    ap.add_argument("--drop", type=float, default=None,
                    help="time (s) of the bass drop inside your Blood // Water master")
    ap.add_argument("--p1-offset", type=float, default=None,
                    help="time (s) to start Another Love from")
    ap.add_argument("--force-sfx", action="store_true")
    a = ap.parse_args()
    sp = S.Spec()
    build_mix(sp, drop_at=a.drop, p1_offset=a.p1_offset, force_sfx=a.force_sfx)
