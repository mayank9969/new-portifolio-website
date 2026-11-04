#!/usr/bin/env python3
"""Small shared helpers: locate the bundled ffmpeg, run it, probe media."""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import time

_FFMPEG = None


def ffmpeg_exe() -> str:
    """ffmpeg binary shipped inside the venv by imageio-ffmpeg (7.0.2 + libx264)."""
    global _FFMPEG
    if _FFMPEG:
        return _FFMPEG
    env = os.environ.get("FFMPEG")
    if env and os.path.exists(env):
        _FFMPEG = env
        return _FFMPEG
    for cand in ("ffmpeg",):
        from shutil import which
        p = which(cand)
        if p:
            _FFMPEG = p
            return _FFMPEG
    import imageio_ffmpeg
    _FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
    return _FFMPEG


def run(args, log=None, capture=False, check=True, stdin=None):
    cmd = [ffmpeg_exe()] + [str(a) for a in args]
    if log:
        log("    $ " + " ".join(shlex.quote(c) for c in cmd[:6]) +
            (" ..." if len(cmd) > 6 else ""))
    r = subprocess.run(cmd, capture_output=capture, input=stdin)
    if check and r.returncode != 0:
        err = (r.stderr or b"").decode("utf-8", "replace") if capture else ""
        raise RuntimeError(f"ffmpeg failed ({r.returncode}):\n{' '.join(cmd)}\n{err[-4000:]}")
    return r


def probe(path: str) -> dict:
    """Duration / size / fps / resolution of any media file (ffmpeg-based)."""
    cmd = [ffmpeg_exe(), "-hide_banner", "-i", path]
    r = subprocess.run(cmd, capture_output=True)
    txt = (r.stderr or b"").decode("utf-8", "replace")
    import re
    out = {"path": path, "exists": os.path.exists(path)}
    m = re.search(r"Duration: (\d+):(\d+):(\d+\.\d+)", txt)
    if m:
        h, mi, s = m.groups()
        out["duration"] = int(h) * 3600 + int(mi) * 60 + float(s)
    m = re.search(r"Video:.*?, (\d{2,5})x(\d{2,5})", txt)
    if m:
        out["width"], out["height"] = int(m.group(1)), int(m.group(2))
    m = re.search(r"(\d+(?:\.\d+)?) fps", txt)
    if m:
        out["fps"] = float(m.group(1))
    m = re.search(r"Audio: ([^,]+), (\d+) Hz", txt)
    if m:
        out["audio_codec"], out["audio_hz"] = m.group(1), int(m.group(2))
    return out


class StageLog:
    """Append-only progress log the web preview polls."""

    def __init__(self, path):
        self.path = path
        self.t0 = time.time()
        os.makedirs(os.path.dirname(path), exist_ok=True)

    def write(self, data: dict):
        data = dict(data)
        data["updated"] = time.time()
        data["elapsed"] = round(time.time() - self.t0, 1)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        os.replace(tmp, self.path)


def human(nbytes) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if nbytes < 1024 or unit == "GB":
            return f"{nbytes:.1f} {unit}" if unit != "B" else f"{int(nbytes)} B"
        nbytes /= 1024.0
    return f"{nbytes:.1f} GB"


def log_print(*a):
    print(*a, flush=True)
    sys.stdout.flush()
