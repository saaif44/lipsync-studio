"""Import the finished clip into DaVinci Resolve 21 and lay it on the timeline.

Run this from inside Resolve (Workspace > Console > Py3) or via the external
scripting API. It uses Resolve's official Python API (DaVinciResolveScript).

On macOS the API module lives at:
  /Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/
      Scripting/Modules/DaVinciResolveScript.py
Make sure these env vars are set (Resolve sets them when launching from console):
  RESOLVE_SCRIPT_API, RESOLVE_SCRIPT_LIB, PYTHONPATH

Usage:
  python resolve/import_to_resolve.py /path/to/03_final_best.mp4 "MyProject"
"""
from __future__ import annotations

import sys


def get_resolve():
    try:
        import DaVinciResolveScript as dvr  # type: ignore
    except ImportError:
        # Fallback to the fusionscript bridge.
        try:
            import fusionscript as dvr  # type: ignore
        except ImportError as exc:
            raise SystemExit(
                "Could not import the DaVinci Resolve scripting module.\n"
                "Run this from Resolve's console, or set RESOLVE_SCRIPT_API / "
                "RESOLVE_SCRIPT_LIB / PYTHONPATH per Blackmagic's README."
            ) from exc
    resolve = dvr.scriptapp("Resolve")
    if resolve is None:
        raise SystemExit("Resolve is not running. Open DaVinci Resolve first.")
    return resolve


def import_clip(final_path: str, project_name: str | None = None) -> None:
    resolve = get_resolve()
    pm = resolve.GetProjectManager()
    project = pm.GetCurrentProject()
    if project_name:
        project = pm.LoadProject(project_name) or pm.CreateProject(project_name) or project
    if project is None:
        raise SystemExit("No Resolve project available.")

    media_pool = project.GetMediaPool()
    media_storage = resolve.GetMediaStorage()

    print(f"Importing {final_path} into '{project.GetName()}'")
    items = media_storage.AddItemListToMediaPool([final_path])
    if not items:
        raise SystemExit("Import failed — check the path and file format.")

    # Create a fresh timeline from the imported clip so it's ready to finish.
    timeline = media_pool.CreateTimelineFromClips("LipSync_Result", items)
    if timeline:
        project.SetCurrentTimeline(timeline)
        print("Created timeline 'LipSync_Result' and set it current.")
    else:
        print("Clip imported to Media Pool (timeline not auto-created).")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("Usage: import_to_resolve.py <final_clip> [project_name]")
    import_clip(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
