"""Launch LipSync Studio from inside DaVinci Resolve.

Install this file into Resolve's Scripts/Utility folder (install.sh does it for
you). It then appears under  Workspace > Scripts > Utility > Launch_LipSyncStudio
in Resolve, on every page. Clicking it starts the local web app in the
background and opens your browser — so from Resolve's point of view, the tool is
"installed in DaVinci."

It does NOT run the AI inside Resolve (Resolve can't host that). It just starts
the external third-party app, which connects back to Resolve over the scripting
API. Requires DaVinci Resolve **Studio**.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ENV_FILE = Path.home() / ".config" / "lipsync_studio" / "env.json"
URL_FILE = Path.home() / ".config" / "lipsync_studio" / "url"
DEFAULT_URL = "http://127.0.0.1:8765"


def _read_url() -> str | None:
    try:
        return (URL_FILE.read_text().strip() or None)
    except OSError:
        return None


def _is_up(url: str) -> bool:
    """True only if *our* server answers (the health route returns ok:true)."""
    try:
        with urllib.request.urlopen(url + "/api/health", timeout=0.6) as r:
            return r.status == 200
    except Exception:  # noqa: BLE001
        return False


def main():
    if not ENV_FILE.exists():
        print("LipSync Studio is not installed yet. Run install.sh first.")
        return
    cfg = json.loads(ENV_FILE.read_text())
    py = cfg.get("python", sys.executable)
    repo = cfg.get("repo_dir", "")
    if not repo or not Path(repo).exists():
        print("LipSync Studio install path missing. Re-run install.sh.")
        return

    # Already running? Just reopen it instead of starting a second server.
    existing = _read_url()
    if existing and _is_up(existing):
        webbrowser.open(existing)
        print(f"LipSync Studio already running — opened {existing}")
        return

    # Clear any stale URL so we can detect the fresh one the server publishes.
    try:
        URL_FILE.unlink()
    except FileNotFoundError:
        pass

    # Start the web server detached. It auto-picks a free port (8765 is often
    # taken) and writes the live URL to URL_FILE; we open the browser ourselves.
    try:
        env = dict(os.environ, LIPSYNC_NO_BROWSER="1")
        subprocess.Popen(
            [py, "-m", "lipsync_studio.server"],
            cwd=repo, env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        print("LipSync Studio starting…")
        url = None
        for _ in range(40):                # wait up to ~8s for the server
            url = _read_url()
            if url and _is_up(url):
                break
            time.sleep(0.2)
        url = url or DEFAULT_URL
        webbrowser.open(url)
        print(f"Opened {url} — Connect, pull your clip, and run.")
    except Exception as exc:  # noqa: BLE001
        print(f"Could not launch LipSync Studio: {exc}")


if __name__ == "__main__":
    main()
