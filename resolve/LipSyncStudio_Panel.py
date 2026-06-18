"""LipSync Studio — DaVinci Resolve panel (Edit page).

Installs into Resolve's Scripts/Edit folder and appears under
  Workspace > Scripts > Edit > LipSyncStudio_Panel
on the Edit page. It opens a docked panel whose controls mirror an effect
Inspector: pick the reference voice, the new line / source take, the quality
tier, and the lip + restore backends, then run it on the clip under the
playhead. The regenerated clip is imported and dropped on the timeline.

Why a panel and not an "Audio FX": Fairlight Audio FX are real-time audio DSP
plugins (VST/AU). This tool regenerates *video* (the mouth) from new audio, so
it runs as a Resolve script panel — the supported way to expose a Python tool
with parameters inside Resolve.

Requires DaVinci Resolve **Studio** (external/menu Python scripting).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

# --- Locate the installed pipeline (written by install.sh) -------------------
ENV_FILE = Path.home() / ".config" / "lipsync_studio" / "env.json"


def load_env():
    """Return (python_exe, repo_dir). Falls back to system python if no env."""
    if ENV_FILE.exists():
        data = json.loads(ENV_FILE.read_text())
        return data.get("python", sys.executable), data.get("repo_dir", "")
    return sys.executable, ""


PY, REPO_DIR = load_env()

# --- Acquire Resolve + Fusion UI handles ------------------------------------
# When launched from the Scripts menu, `resolve`, `fusion`/`fu` and `bmd` are
# injected as globals. We resolve them defensively so the file also imports
# cleanly outside Resolve (for syntax checks / installation).
try:
    resolve  # type: ignore  # noqa: F821
except NameError:
    try:
        import DaVinciResolveScript as _dvr  # type: ignore
        resolve = _dvr.scriptapp("Resolve")  # type: ignore
    except Exception:
        resolve = None  # type: ignore

try:
    fusion  # type: ignore  # noqa: F821
except NameError:
    fusion = resolve.Fusion() if resolve else None  # type: ignore

try:
    bmd  # type: ignore  # noqa: F821
except NameError:
    try:
        import BlackmagicFusion as bmd  # type: ignore
    except Exception:
        bmd = None  # type: ignore


TIERS = ["fast", "normal", "best", "super"]
LIP_BACKENDS = ["auto (tier default)", "wav2lip", "musetalk", "latentsync"]
RESTORE = ["tier default", "none", "gfpgan", "codeformer"]
MODES = ["TTS (type new line)", "Voice conversion (use a take)"]


# --- Resolve helpers --------------------------------------------------------
def current_clip_path():
    """Path of the clip under the playhead on the current timeline."""
    if not resolve:
        return None, "Resolve not available."
    pm = resolve.GetProjectManager()
    proj = pm.GetCurrentProject()
    if not proj:
        return None, "No project open."
    tl = proj.GetCurrentTimeline()
    if not tl:
        return None, "No timeline open."
    item = tl.GetCurrentVideoItem()
    if not item:
        return None, "No clip under the playhead. Park the playhead on a clip."
    mpi = item.GetMediaPoolItem()
    if not mpi:
        return None, "Selected clip has no media pool item."
    return mpi.GetClipProperty("File Path"), None


def import_to_timeline(final_path: str):
    pm = resolve.GetProjectManager()
    proj = pm.GetCurrentProject()
    mp = proj.GetMediaPool()
    items = resolve.GetMediaStorage().AddItemListToMediaPool([final_path])
    if items:
        mp.AppendToTimeline(items)
    return bool(items)


# --- Build the panel --------------------------------------------------------
def run_panel():
    if not (resolve and fusion and bmd):
        print("LipSync Studio: run this from inside DaVinci Resolve Studio "
              "(Workspace > Scripts).")
        return
    if not REPO_DIR or not Path(REPO_DIR).exists():
        print("LipSync Studio: install path not found. Run install.sh first.")
        return

    ui = fusion.UIManager
    disp = bmd.UIDispatcher(ui)

    win = disp.AddWindow(
        {"ID": "LipSyncStudio", "WindowTitle": "LipSync Studio — Voice & Lip Sync",
         "Geometry": [200, 200, 560, 620]},
        [
            ui.VGroup([
                ui.Label({"Text": "Reference voice (audio 1)", "Weight": 0}),
                ui.HGroup({"Weight": 0}, [
                    ui.LineEdit({"ID": "RefAudio", "PlaceholderText": "/path/to/audio1.wav"}),
                    ui.Button({"ID": "RefBrowse", "Text": "Browse", "Weight": 0.2}),
                ]),

                ui.Label({"Text": "Mode"}),
                ui.ComboBox({"ID": "Mode"}),

                ui.Label({"Text": "New line to speak (TTS mode)"}),
                ui.TextEdit({"ID": "Text", "PlaceholderText": "Type the corrected line…",
                             "Weight": 0.6}),

                ui.Label({"Text": "Source take (voice-conversion mode)"}),
                ui.HGroup({"Weight": 0}, [
                    ui.LineEdit({"ID": "SrcAudio", "PlaceholderText": "/path/to/my_take.wav"}),
                    ui.Button({"ID": "SrcBrowse", "Text": "Browse", "Weight": 0.2}),
                ]),

                ui.HGroup({"Weight": 0}, [
                    ui.VGroup([ui.Label({"Text": "Quality tier"}),
                               ui.ComboBox({"ID": "Tier"})]),
                    ui.VGroup([ui.Label({"Text": "Lip backend"}),
                               ui.ComboBox({"ID": "Lip"})]),
                    ui.VGroup([ui.Label({"Text": "Face restore"}),
                               ui.ComboBox({"ID": "Restore"})]),
                ]),

                ui.HGroup({"Weight": 0}, [
                    ui.CheckBox({"ID": "FixDrift", "Text": "Fix sample-rate drift"}),
                    ui.Label({"Text": "Audio offset (ms)", "Weight": 0.4}),
                    ui.SpinBox({"ID": "Offset", "Minimum": -2000, "Maximum": 2000,
                                "Value": 0, "Weight": 0.3}),
                ]),

                ui.HGroup({"Weight": 0}, [
                    ui.Button({"ID": "Plan", "Text": "Dry-run (plan)"}),
                    ui.Button({"ID": "Run", "Text": "Run on current clip"}),
                ]),
                ui.Label({"Text": "Status"}),
                ui.TextEdit({"ID": "Log", "ReadOnly": True, "Weight": 1}),
            ]),
        ])

    itm = win.GetItems()
    for m in MODES:
        itm["Mode"].AddItem(m)
    for t in TIERS:
        itm["Tier"].AddItem(t)
    itm["Tier"].CurrentIndex = 1  # default: normal
    for b in LIP_BACKENDS:
        itm["Lip"].AddItem(b)
    for r in RESTORE:
        itm["Restore"].AddItem(r)

    def logln(msg):
        itm["Log"].Text = (itm["Log"].PlainText + msg + "\n")

    def build_cmd(dry: bool):
        clip, err = current_clip_path()
        if err:
            logln("ERROR: " + err)
            return None
        workdir = str(Path(clip).with_suffix("")) + "_lipsync_out"
        cmd = [PY, "-m", "lipsync_studio.cli",
               "--video", clip,
               "--ref", itm["RefAudio"].Text.strip(),
               "--tier", TIERS[itm["Tier"].CurrentIndex],
               "--workdir", workdir]
        if itm["Mode"].CurrentIndex == 0:
            cmd += ["--text", itm["Text"].PlainText.strip()]
        else:
            cmd += ["--source-audio", itm["SrcAudio"].Text.strip()]
        if itm["Lip"].CurrentIndex > 0:
            cmd += ["--lip-backend", LIP_BACKENDS[itm["Lip"].CurrentIndex]]
        if itm["Restore"].CurrentIndex > 0:
            cmd += ["--face-restore", RESTORE[itm["Restore"].CurrentIndex]]
        if itm["FixDrift"].Checked:
            cmd += ["--fix-drift"]
        if dry:
            cmd += ["--dry-run"]
        return cmd, workdir

    def execute(dry):
        built = build_cmd(dry)
        if not built:
            return
        cmd, workdir = built
        if not itm["RefAudio"].Text.strip():
            logln("ERROR: choose a reference voice (audio 1) first.")
            return
        logln(("PLAN" if dry else "RUN") + ": " + " ".join(cmd))
        try:
            p = subprocess.run(cmd, cwd=REPO_DIR, capture_output=True, text=True)
            logln(p.stdout.strip())
            if p.stderr.strip():
                logln(p.stderr.strip())
            if p.returncode != 0:
                logln(f"Exited with code {p.returncode}")
                return
        except Exception as exc:  # noqa: BLE001
            logln("ERROR: " + str(exc))
            return
        if not dry:
            tier = TIERS[itm["Tier"].CurrentIndex]
            final = Path(workdir) / f"03_final_{tier}.mp4"
            if final.exists() and import_to_timeline(str(final)):
                logln("Imported result to timeline: " + str(final))
            else:
                logln("Render done. Check workdir: " + workdir)

    # --- events ---
    def on_close(ev):
        disp.ExitLoop()

    def on_plan(ev):
        execute(dry=True)

    def on_run(ev):
        execute(dry=False)

    def on_ref_browse(ev):
        sel = fusion.RequestFile() if hasattr(fusion, "RequestFile") else None
        if sel:
            itm["RefAudio"].Text = sel

    def on_src_browse(ev):
        sel = fusion.RequestFile() if hasattr(fusion, "RequestFile") else None
        if sel:
            itm["SrcAudio"].Text = sel

    win.On.LipSyncStudio.Close = on_close
    win.On.Plan.Clicked = on_plan
    win.On.Run.Clicked = on_run
    win.On.RefBrowse.Clicked = on_ref_browse
    win.On.SrcBrowse.Clicked = on_src_browse

    win.Show()
    disp.RunLoop()
    win.Hide()


if __name__ == "__main__":
    run_panel()
