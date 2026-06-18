"""LipSync Studio — local web app (stdlib only).

A small HTTP server that serves a single-page UI and a JSON API. It runs in the
same Python process as the pipeline and the Resolve bridge, so it can:

  * connect to a running DaVinci Resolve (external scripting API)
  * pull the clip under the playhead
  * run the voice-clone + lip-regen pipeline in a background thread
  * stream progress to the browser (poll /api/log)
  * push the finished clip back to the timeline

No Flask, no Tkinter — only the Python standard library.

Run:  python -m lipsync_studio.server   (then open http://127.0.0.1:8765)
"""
from __future__ import annotations

import json
import os
import socket
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

from . import resolve_bridge as bridge
from .config import VALID_TIERS
from .pipeline import PipelineInputs, run_pipeline
from .utils.logging import log

HOST = "127.0.0.1"
PORT = 8765                       # preferred; auto-advances if the port is busy
_INDEX = Path(__file__).resolve().parent / "web" / "index.html"
_URL_FILE = Path.home() / ".config" / "lipsync_studio" / "url"


def _pick_port(host: str, start: int, tries: int = 50) -> int:
    """First free TCP port at/after `start`.

    Port 8765 is commonly taken by other local dev/runtime servers, so we probe
    upward instead of crashing with 'address already in use'.
    """
    for port in range(start, start + tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind((host, port))
                return port
            except OSError:
                continue
    raise OSError(f"No free port found in {start}..{start + tries}")


_VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".mpg", ".mpeg", ".mxf"}
_AUDIO_EXT = {".wav", ".mp3", ".aac", ".m4a", ".flac", ".aif", ".aiff", ".ogg", ".opus"}


def _list_dir(dir_path: str, kind: str = "any") -> dict:
    """List a local directory for the in-browser file picker.

    `kind` filters files to video/audio (directories are always shown so the
    user can navigate). Runs locally on 127.0.0.1, so it reads the real paths.
    """
    base = Path(dir_path).expanduser() if dir_path else Path.home()
    if not base.is_dir():
        base = Path.home()
    base = base.resolve()
    entries = []
    try:
        for p in sorted(base.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
            if p.name.startswith("."):
                continue
            is_dir = p.is_dir()
            if not is_dir:
                ext = p.suffix.lower()
                if kind == "video" and ext not in _VIDEO_EXT:
                    continue
                if kind == "audio" and ext not in _AUDIO_EXT:
                    continue
            entries.append({"name": p.name, "path": str(p), "is_dir": is_dir})
    except PermissionError:
        pass
    parent = str(base.parent) if base != base.parent else None
    return {"dir": str(base), "parent": parent, "entries": entries}


class JobState:
    """Single-job-at-a-time state shared with the browser via polling."""

    def __init__(self):
        self.lines: list[dict] = []
        self.running = False
        self.done = False
        self.final: str | None = None
        self.resolve = None
        self._lock = threading.Lock()

    def add(self, level: str, msg: str):
        with self._lock:
            self.lines.append({"level": level, "msg": msg})

    def since(self, n: int):
        with self._lock:
            return self.lines[n:], len(self.lines)


JOB = JobState()
# Mirror every pipeline log line into the job buffer for the browser.
log.subscribe(JOB.add)


def _connect():
    JOB.resolve = bridge.connect()
    return bridge.status(JOB.resolve)


def _run_job(params: dict):
    JOB.running, JOB.done, JOB.final = True, False, None
    try:
        video = params.get("video", "").strip()
        ref = params.get("ref", "").strip()
        source = params.get("source", "").strip()
        text = params.get("text", "").strip()
        mode = params.get("mode", "tts")

        # Per-mode input validation.
        if not video:
            JOB.add("ERROR", "Need a video clip — pull it from Resolve or paste a path.")
            return
        if mode == "lip":
            if not source:
                JOB.add("ERROR", "Lip-sync mode needs an audio clip to sync to "
                                 "(assign one as 'Audio to lip-sync').")
                return
        else:
            if not ref:
                JOB.add("ERROR", "Need a reference voice (audio 1) for voice cloning.")
                return
            if mode == "tts" and not text:
                JOB.add("ERROR", "TTS mode needs the line text to speak.")
                return
            if mode == "vc" and not source:
                JOB.add("ERROR", "Voice-conversion mode needs a source take to convert.")
                return

        workdir = str(Path(video).with_suffix("")) + "_lipsync_out"
        lip = params.get("lip") or None
        if lip == "auto":
            lip = None
        restore = params.get("restore") or None
        if restore in ("tier default", ""):
            restore = None

        inp = PipelineInputs(
            video=video,
            # In lip-only mode there's no voice work; reference is unused but the
            # field is required, so point it at the sync audio.
            reference_audio=(ref or source) if mode == "lip" else ref,
            text=(text or None) if mode == "tts" else None,
            source_audio=(source or None) if mode in ("vc", "lip") else None,
            workdir=workdir,
            tier_name=params.get("tier", "normal"),
            skip_voice=(mode == "lip"),
            fix_drift=bool(params.get("fix_drift")),
            dry_run=bool(params.get("dry_run")),
            lip_backend=lip,
            face_restore=restore,
        )
        res = run_pipeline(inp)
        if inp.dry_run:
            JOB.add("INFO", "Dry-run complete — review the plan above.")
            return
        if res.final and Path(res.final).exists():
            JOB.final = res.final
            JOB.add("INFO", f"Rendered: {res.final}")
            try:
                if JOB.resolve is None:
                    _connect()
                bridge.send_to_timeline(JOB.resolve, res.final)
                JOB.add("INFO", "Sent to Resolve timeline ✓")
            except Exception as exc:  # noqa: BLE001
                JOB.add("WARN", f"Not sent to Resolve ({exc}). File saved; import manually.")
        else:
            JOB.add("INFO", "Finished. Output folder: " + workdir)
    except Exception as exc:  # noqa: BLE001
        JOB.add("ERROR", str(exc))
    finally:
        JOB.running, JOB.done = False, True


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # silence default access logging
        pass

    def _send(self, code: int, body: bytes, ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj).encode("utf-8"))

    def _body(self):
        n = int(self.headers.get("Content-Length", 0) or 0)
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    # -- routing --
    def do_GET(self):
        route = urlparse(self.path)
        if route.path in ("/", "/index.html"):
            try:
                self._send(200, _INDEX.read_bytes(), "text/html; charset=utf-8")
            except FileNotFoundError:
                self._send(500, b"index.html missing", "text/plain")
            return
        if route.path == "/api/health":
            self._json({"ok": True, "tiers": list(VALID_TIERS)})
            return
        if route.path == "/api/log":
            since = int((parse_qs(route.query).get("since", ["0"])[0]) or 0)
            lines, total = JOB.since(since)
            self._json({"lines": lines, "total": total,
                        "running": JOB.running, "done": JOB.done, "final": JOB.final})
            return
        if route.path == "/api/download":
            fpath = parse_qs(route.query).get("path", [""])[0]
            p = Path(fpath)
            if not fpath or not p.is_file():
                self._send(404, b"file not found", "text/plain")
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Disposition", f'attachment; filename="{p.name}"')
            self.send_header("Content-Length", str(p.stat().st_size))
            self.end_headers()
            with open(p, "rb") as fh:
                while True:
                    chunk = fh.read(262144)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
            return
        self._json({"error": "not found"}, 404)

    def do_POST(self):
        route = urlparse(self.path)
        try:
            if route.path == "/api/connect":
                self._json({"status": _connect()})
                return
            if route.path == "/api/browse":
                body = self._body()
                self._json(_list_dir(body.get("dir", ""), body.get("kind", "any")))
                return
            if route.path == "/api/pull":
                if JOB.resolve is None:
                    _connect()
                sel = bridge.get_selection(JOB.resolve)
                v = sel["video"]
                self._json({
                    "video": {"path": v.file_path, "name": v.name, "fps": v.fps},
                    "audio": [{"path": a.file_path, "name": a.name, "track": a.track}
                              for a in sel["audio"]],
                })
                return
            if route.path == "/api/run":
                if JOB.running:
                    self._json({"error": "a job is already running"}, 409)
                    return
                params = self._body()
                threading.Thread(target=_run_job, args=(params,), daemon=True).start()
                self._json({"started": True})
                return
        except Exception as exc:  # noqa: BLE001
            self._json({"error": str(exc)}, 500)
            return
        self._json({"error": "not found"}, 404)


def main():
    port = _pick_port(HOST, PORT)
    httpd = ThreadingHTTPServer((HOST, port), Handler)
    url = f"http://{HOST}:{port}"
    # Publish the live URL so the Resolve launcher opens the right port.
    try:
        _URL_FILE.parent.mkdir(parents=True, exist_ok=True)
        _URL_FILE.write_text(url)
    except OSError:
        pass
    print(f"LipSync Studio web app running at {url}  (Ctrl+C to stop)")
    if port != PORT:
        print(f"(port {PORT} was busy — using {port} instead)")
    # The Resolve launcher opens the browser itself; avoid a duplicate tab.
    if os.environ.get("LIPSYNC_NO_BROWSER") != "1":
        try:
            webbrowser.open(url)
        except Exception:  # noqa: BLE001
            pass
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
        httpd.shutdown()
    finally:
        try:                                  # remove our URL file on exit
            if _URL_FILE.read_text().strip() == url:
                _URL_FILE.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    main()
