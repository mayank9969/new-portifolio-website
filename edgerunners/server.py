#!/usr/bin/env python3
"""
Live preview server for the BLOOD // WATER edit rig.

    python server.py [--port 8080]

Serves the web console: the full blueprint timeline, every resolved VFX number,
the source checklist (live: what's found / missing / too short), any rendered
videos with HTTP range support so you can scrub them, and a one-click smoke
test that runs the rig on the synthetic plates.

Binds 0.0.0.0 so it works behind the Arena preview proxy.
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import re
import shlex
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = HERE
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import spec as S                       # noqa: E402
from util import probe, human          # noqa: E402

BUILD_LOG = os.path.join(S.OUT, "build.log")
BUILD_LOCK = threading.Lock()
BUILD_STATE = {"running": False, "cmd": None, "started": None, "code": None}


# ------------------------------------------------------------------ helpers
def renders():
    out = []
    if not os.path.isdir(S.OUT):
        return out
    for name in sorted(os.listdir(S.OUT)):
        p = os.path.join(S.OUT, name)
        if not os.path.isfile(p):
            continue
        if name.endswith(".mp4"):
            info = probe(p)
            out.append({
                "name": name, "path": f"/output/{name}",
                "bytes": os.path.getsize(p), "size": human(os.path.getsize(p)),
                "width": info.get("width"), "height": info.get("height"),
                "fps": info.get("fps"), "duration": info.get("duration"),
                "has_audio": bool(info.get("audio_codec")),
                "modified": os.path.getmtime(p),
            })
        elif name.endswith(".wav"):
            out.append({"name": name, "path": f"/output/{name}",
                        "bytes": os.path.getsize(p), "size": human(os.path.getsize(p)),
                        "audio_only": True, "duration": probe(p).get("duration"),
                        "modified": os.path.getmtime(p)})
    out.sort(key=lambda r: -r["modified"])
    return out


def stills():
    d = os.path.join(S.OUT, "stills")
    if not os.path.isdir(d):
        return []
    return [{"name": n, "path": f"/output/stills/{n}"}
            for n in sorted(os.listdir(d)) if n.endswith((".jpg", ".png"))]


def seg_status():
    segs = S.Spec().segments()
    have, missing = [], []
    for s in segs:
        p = os.path.join(S.SEG, f'{s["name"]}.mp4')
        (have if os.path.exists(p) else missing).append(s["name"])
    return {"total": len(segs), "rendered": len(have), "missing": missing[:40]}


def build_snapshot():
    st = dict(BUILD_STATE)
    log_tail = ""
    if os.path.exists(BUILD_LOG):
        with open(BUILD_LOG, "r", encoding="utf-8", errors="replace") as fh:
            log_tail = "".join(fh.readlines()[-160:])
    st["log"] = log_tail
    st["log_bytes"] = os.path.getsize(BUILD_LOG) if os.path.exists(BUILD_LOG) else 0
    if os.path.exists(S.STATUS_JSON):
        try:
            with open(S.STATUS_JSON, "r", encoding="utf-8") as fh:
                st["stage"] = json.load(fh)
        except Exception:
            pass
    return st


SAFE_TOKEN = re.compile(r"^[A-Za-z0-9_./:@=-]+$")


def run_build(argv):
    with BUILD_LOCK:
        if BUILD_STATE["running"]:
            return False, "a build is already running"
        BUILD_STATE.update(running=True, cmd=" ".join(argv),
                           started=time.time(), code=None)

    def go():
        os.makedirs(S.OUT, exist_ok=True)
        try:
            with open(BUILD_LOG, "w", encoding="utf-8") as fh:
                p = subprocess.Popen(
                    [sys.executable, os.path.join(HERE, "build.py")] + argv,
                    cwd=HERE, stdout=fh, stderr=subprocess.STDOUT,
                    env={**os.environ, "PYTHONUNBUFFERED": "1"})
                code = p.wait()
            BUILD_STATE["code"] = code
        except Exception as exc:                     # noqa: BLE001
            with open(BUILD_LOG, "a", encoding="utf-8") as fh:
                fh.write(f"\nserver error: {exc}\n")
            BUILD_STATE["code"] = -1
        finally:
            BUILD_STATE["running"] = False

    threading.Thread(target=go, daemon=True).start()
    return True, "started"


# -------------------------------------------------------------------- http
class Handler(BaseHTTPRequestHandler):
    server_version = "BloodWaterRig/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *a):                   # quiet
        pass

    # ---- helpers
    def _json(self, obj, code=200):
        body = json.dumps(obj, default=str).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _text(self, s, code=200, ctype="text/plain; charset=utf-8"):
        body = s.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path, ctype=None):
        if not os.path.isfile(path):
            return self._text("not found", 404)
        size = os.path.getsize(path)
        ctype = ctype or mimetypes.guess_type(path)[0] or "application/octet-stream"
        rng = self.headers.get("Range")
        start, end = 0, size - 1
        code = 200
        if rng:
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m:
                if m.group(1):
                    start = int(m.group(1))
                if m.group(2):
                    end = min(int(m.group(2)), size - 1)
                if not m.group(1) and m.group(2):     # suffix range
                    start, end = max(0, size - int(m.group(2))), size - 1
                code = 206
        length = max(0, end - start + 1)
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if code == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command == "HEAD":
            return
        with open(path, "rb") as fh:
            fh.seek(start)
            left = length
            while left > 0:
                chunk = fh.read(min(1 << 16, left))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    break
                left -= len(chunk)

    def _safe_under(self, rel, base):
        rel = rel.lstrip("/")
        p = os.path.normpath(os.path.join(base, rel))
        if not p.startswith(os.path.normpath(base)):
            return None
        return p

    # ---- routes
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        u = urlparse(self.path)
        path = u.path
        q = parse_qs(u.query)

        if path in ("/", "/index.html"):
            return self._file(os.path.join(S.WEB, "index.html"), "text/html; charset=utf-8")

        if path == "/api/timeline":
            sp = S.Spec()
            data = sp.timeline_json()
            data["segments_summary"] = seg_status()
            return self._json(data)

        if path == "/api/renders":
            return self._json({"renders": renders(), "stills": stills()})

        if path == "/api/status":
            return self._json(build_snapshot())

        if path == "/api/probe":
            sp = S.Spec()
            rows = []
            for r in sp.inventory():
                info = probe(r["found"]) if r["found"] else {}
                rows.append({**r, "duration": info.get("duration"),
                             "width": info.get("width"), "height": info.get("height"),
                             "fps": info.get("fps")})
            return self._json({"inventory": rows, "problems": sp.problems})

        if path.startswith("/output/"):
            p = self._safe_under(path[len("/output/"):], S.OUT)
            return self._file(p) if p else self._text("forbidden", 403)

        if path.startswith("/fonts/"):
            p = self._safe_under(path[len("/fonts/"):], os.path.join(ROOT, "fonts"))
            return self._file(p) if p else self._text("forbidden", 403)

        if path.startswith("/web/"):
            p = self._safe_under(path[len("/web/"):], S.WEB)
            return self._file(p) if p else self._text("forbidden", 403)

        return self._text("not found", 404)

    def do_POST(self):
        u = urlparse(self.path)
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n).decode("utf-8") if n else "{}"
        try:
            payload = json.loads(raw or "{}")
        except Exception:
            payload = {}

        if u.path == "/api/build":
            argv = payload.get("argv") or ["probe"]
            if not isinstance(argv, list) or not all(isinstance(a, str) for a in argv):
                return self._json({"ok": False, "error": "argv must be a list of strings"}, 400)
            for tok in argv:
                if not SAFE_TOKEN.match(tok):
                    return self._json({"ok": False, "error": f"unsafe token: {tok}"}, 400)
            if argv and argv[0] not in ("probe", "seg", "concat", "audio", "mux",
                                        "share", "poster", "all"):
                return self._json({"ok": False, "error": f"unknown stage {argv[0]}"}, 400)
            ok, msg = run_build(argv)
            return self._json({"ok": ok, "msg": msg, "cmd": " ".join(argv)})

        return self._text("not found", 404)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8080)
    a = ap.parse_args()
    os.makedirs(S.OUT, exist_ok=True)
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    srv.daemon_threads = True
    print(f'BLOOD // WATER rig console on http://{a.host}:{a.port}', flush=True)
    print(f'  repo root  {ROOT}', flush=True)
    print(f'  package    {PKG}', flush=True)
    print(f'  outputs    {S.OUT}', flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")


if __name__ == "__main__":
    main()
