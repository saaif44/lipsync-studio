"""External bridge to DaVinci Resolve.

This is what makes LipSync Studio a *third-party tool*: it runs as its own
process and CONNECTS to a running DaVinci Resolve over the external scripting
API — it does not run inside Resolve. It can:

  * connect()            attach to a running Resolve instance
  * get_selected_clip()  read the clip under the playhead (path + fps + range)
  * send_to_timeline()   import a finished file and append it to the timeline

Requirements
------------
DaVinci Resolve **Studio** must be running. External scripting (controlling
Resolve from another process) is a Studio-only feature; the free edition can be
scripted only from its internal console.

On macOS the bridge auto-points the standard env vars at the default install:
  RESOLVE_SCRIPT_API = /Library/Application Support/Blackmagic Design/
                       DaVinci Resolve/Developer/Scripting
  RESOLVE_SCRIPT_LIB = /Applications/DaVinci Resolve/DaVinci Resolve.app/
                       Contents/Libraries/Fusion/fusionscript.so
Override either with an environment variable before launching if your install
lives elsewhere.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

_MAC_API = ("/Library/Application Support/Blackmagic Design/"
            "DaVinci Resolve/Developer/Scripting")
_MAC_LIB = ("/Applications/DaVinci Resolve/DaVinci Resolve.app/"
            "Contents/Libraries/Fusion/fusionscript.so")


class ResolveNotAvailable(RuntimeError):
    pass


_NO_SOURCE_HELP = (
    "Compound / Fusion / multicam / generator clips are not single files on "
    "disk, so they can't be pulled directly.\n"
    "Fix: in the timeline, right-click the clip -> 'Render in Place' (or "
    "decompose/flatten it) so it points to a real media file, then pull again. "
    "Or export it and paste the file path into the form."
)


@dataclass
class ClipInfo:
    file_path: str
    name: str
    fps: Optional[str]
    start_frame: int
    end_frame: int


@dataclass
class AudioClip:
    file_path: str
    name: str
    track: int          # 1-based audio track number (A1, A2, …)
    start_frame: int
    end_frame: int


def _ensure_env() -> None:
    """Point the scripting env vars at the default macOS install if unset."""
    if sys.platform == "darwin":
        os.environ.setdefault("RESOLVE_SCRIPT_API", _MAC_API)
        os.environ.setdefault("RESOLVE_SCRIPT_LIB", _MAC_LIB)
        modules = str(Path(os.environ["RESOLVE_SCRIPT_API"]) / "Modules")
        if modules not in sys.path:
            sys.path.append(modules)


def connect():
    """Attach to a running Resolve. Raises ResolveNotAvailable on failure."""
    _ensure_env()
    try:
        import DaVinciResolveScript as dvr  # type: ignore
    except ImportError as exc:
        raise ResolveNotAvailable(
            "Could not import DaVinciResolveScript.\n"
            "Check that DaVinci Resolve Studio is installed and that "
            "RESOLVE_SCRIPT_API / RESOLVE_SCRIPT_LIB are correct."
        ) from exc

    resolve = dvr.scriptapp("Resolve")
    if resolve is None:
        raise ResolveNotAvailable(
            "Resolve is not running, or this is the free edition (external "
            "scripting needs DaVinci Resolve Studio). Open Resolve Studio first."
        )
    return resolve


def _current_project(resolve):
    proj = resolve.GetProjectManager().GetCurrentProject()
    if not proj:
        raise ResolveNotAvailable("No project is open in Resolve.")
    return proj


def status(resolve) -> str:
    """Human-readable connection summary for the GUI."""
    proj = resolve.GetProjectManager().GetCurrentProject()
    if not proj:
        return "Connected — no project open."
    tl = proj.GetCurrentTimeline()
    tl_name = tl.GetName() if tl else "no timeline"
    return f"Connected — project '{proj.GetName()}', timeline '{tl_name}'."


def get_selected_clip(resolve) -> ClipInfo:
    """Return the clip under the playhead on the current timeline."""
    proj = _current_project(resolve)
    tl = proj.GetCurrentTimeline()
    if not tl:
        raise ResolveNotAvailable("No timeline open.")
    item = tl.GetCurrentVideoItem()
    if not item:
        raise ResolveNotAvailable(
            "No clip under the playhead — park the playhead on a clip."
        )
    mpi = item.GetMediaPoolItem()
    path = mpi.GetClipProperty("File Path") if mpi else ""
    if not path:
        raise ResolveNotAvailable(
            f"'{item.GetName()}' has no source media file.\n" + _NO_SOURCE_HELP
        )
    return ClipInfo(
        file_path=path,
        name=item.GetName(),
        fps=mpi.GetClipProperty("FPS") if mpi else None,
        start_frame=int(item.GetStart()),
        end_frame=int(item.GetEnd()),
    )


def _audio_under(tl, vstart: int, vend: int) -> list["AudioClip"]:
    """Every audio clip whose timeline range overlaps [vstart, vend).

    These are the audio takes sitting under the selected video clip — e.g.
    A1 = the reference voice, A2 = the take to lip-sync to.
    """
    out: list[AudioClip] = []
    try:
        ntracks = int(tl.GetTrackCount("audio") or 0)
    except Exception:  # noqa: BLE001
        ntracks = 0
    for trk in range(1, ntracks + 1):
        for item in (tl.GetItemListInTrack("audio", trk) or []):
            s, e = int(item.GetStart()), int(item.GetEnd())
            if e <= vstart or s >= vend:        # no overlap with the video clip
                continue
            mpi = item.GetMediaPoolItem()
            path = mpi.GetClipProperty("File Path") if mpi else ""
            out.append(AudioClip(
                file_path=path or "",
                name=item.GetName(),
                track=trk,
                start_frame=s,
                end_frame=e,
            ))
    return out


def get_selection(resolve) -> dict:
    """Video clip under the playhead plus the audio clips beneath it.

    Returns {"video": ClipInfo, "audio": [AudioClip, …]} so the caller can let
    the user assign which audio is the reference voice and which is the take to
    lip-sync to.
    """
    video = get_selected_clip(resolve)            # reuses playhead + validation
    tl = _current_project(resolve).GetCurrentTimeline()
    audio = _audio_under(tl, video.start_frame, video.end_frame)
    return {"video": video, "audio": audio}


def send_to_timeline(resolve, final_path: str, new_timeline: bool = False):
    """Import a finished file and place it on the timeline."""
    proj = _current_project(resolve)
    mp = proj.GetMediaPool()
    items = resolve.GetMediaStorage().AddItemListToMediaPool([final_path])
    if not items:
        raise ResolveNotAvailable(f"Resolve could not import: {final_path}")
    if new_timeline:
        tl = mp.CreateTimelineFromClips("LipSync_Result", items)
        if tl:
            proj.SetCurrentTimeline(tl)
    else:
        mp.AppendToTimeline(items)
    return True


def probe_connection() -> str:
    """Best-effort connection check used by the GUI's Connect button."""
    try:
        r = connect()
        return status(r)
    except ResolveNotAvailable as exc:
        return f"Not connected: {exc}"


if __name__ == "__main__":
    print(probe_connection())
