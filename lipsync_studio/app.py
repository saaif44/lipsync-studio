"""LipSync Studio — standalone third-party app.

A separate desktop window (not inside Resolve) that connects to a running
DaVinci Resolve over the external scripting API, pulls the selected clip, runs
the voice-clone + lip-regeneration pipeline, and sends the result back to the
timeline. Built on Tkinter (ships with Python) so it has no extra GUI deps.

Run:  python -m lipsync_studio.app
"""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from .config import VALID_TIERS
from .pipeline import PipelineInputs, run_pipeline
from . import resolve_bridge as bridge

LIP_BACKENDS = ["auto", "wav2lip", "musetalk", "latentsync"]
RESTORE = ["tier default", "none", "gfpgan", "codeformer"]


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.q: "queue.Queue[str]" = queue.Queue()
        self.resolve = None
        root.title("LipSync Studio — Voice & Lip Sync for DaVinci Resolve")
        root.geometry("640x720")
        self._build()
        self._drain_log()

    # -- layout ---------------------------------------------------------------
    def _build(self):
        pad = {"padx": 8, "pady": 4}
        frm = ttk.Frame(self.root)
        frm.pack(fill="both", expand=True, padx=10, pady=10)

        # Connection row
        conn = ttk.LabelFrame(frm, text="DaVinci Resolve")
        conn.pack(fill="x", **pad)
        ttk.Button(conn, text="Connect", command=self.on_connect).pack(side="left", padx=6, pady=6)
        ttk.Button(conn, text="Pull selected clip", command=self.on_pull).pack(side="left", padx=6)
        self.conn_status = ttk.Label(conn, text="Not connected")
        self.conn_status.pack(side="left", padx=10)

        # Reference voice
        self.ref = self._file_row(frm, "Reference voice (audio 1)")

        # Mode
        mode = ttk.LabelFrame(frm, text="Mode")
        mode.pack(fill="x", **pad)
        self.mode = tk.StringVar(value="tts")
        ttk.Radiobutton(mode, text="TTS — type a new line", variable=self.mode,
                        value="tts").pack(side="left", padx=6, pady=4)
        ttk.Radiobutton(mode, text="Voice conversion — use a take", variable=self.mode,
                        value="vc").pack(side="left", padx=6)

        ttk.Label(frm, text="New line to speak (TTS mode)").pack(anchor="w", padx=10)
        self.text = tk.Text(frm, height=3)
        self.text.pack(fill="x", padx=10)
        self.src = self._file_row(frm, "Source take (voice-conversion mode)")

        # Video (clip) row
        self.video = self._file_row(frm, "Video clip (or pull from Resolve)")

        # Parameters
        params = ttk.LabelFrame(frm, text="Parameters")
        params.pack(fill="x", **pad)
        self.tier = self._combo(params, "Quality tier", list(VALID_TIERS), 1)
        self.lip = self._combo(params, "Lip backend", LIP_BACKENDS, 0)
        self.restore = self._combo(params, "Face restore", RESTORE, 0)

        opts = ttk.Frame(params)
        opts.grid(row=1, column=0, columnspan=6, sticky="w", padx=6, pady=4)
        self.fix_drift = tk.BooleanVar()
        ttk.Checkbutton(opts, text="Fix sample-rate drift",
                        variable=self.fix_drift).pack(side="left", padx=6)
        ttk.Label(opts, text="Audio offset (ms)").pack(side="left", padx=6)
        self.offset = tk.IntVar(value=0)
        ttk.Spinbox(opts, from_=-2000, to=2000, textvariable=self.offset,
                    width=7).pack(side="left")

        # Actions
        act = ttk.Frame(frm)
        act.pack(fill="x", **pad)
        ttk.Button(act, text="Dry-run (plan)", command=lambda: self.run(dry=True)).pack(side="left", padx=6)
        self.run_btn = ttk.Button(act, text="Run & send to Resolve",
                                  command=lambda: self.run(dry=False))
        self.run_btn.pack(side="left", padx=6)

        # Log
        ttk.Label(frm, text="Status").pack(anchor="w", padx=10)
        self.log = tk.Text(frm, height=12, state="disabled", bg="#111", fg="#ddd")
        self.log.pack(fill="both", expand=True, padx=10, pady=(0, 10))

    def _file_row(self, parent, label):
        f = ttk.LabelFrame(parent, text=label)
        f.pack(fill="x", padx=8, pady=4)
        var = tk.StringVar()
        ttk.Entry(f, textvariable=var).pack(side="left", fill="x", expand=True, padx=6, pady=6)
        ttk.Button(f, text="Browse",
                   command=lambda: self._browse(var)).pack(side="left", padx=6)
        return var

    def _combo(self, parent, label, values, default_idx):
        col = len([w for w in parent.grid_slaves(row=0)]) * 2
        ttk.Label(parent, text=label).grid(row=0, column=col, sticky="w", padx=6, pady=4)
        var = tk.StringVar(value=values[default_idx])
        cb = ttk.Combobox(parent, textvariable=var, values=values, width=14, state="readonly")
        cb.grid(row=0, column=col + 1, padx=6)
        return var

    def _browse(self, var):
        path = filedialog.askopenfilename()
        if path:
            var.set(path)

    # -- logging (thread-safe) ------------------------------------------------
    def logln(self, msg: str):
        self.q.put(msg)

    def _drain_log(self):
        try:
            while True:
                msg = self.q.get_nowait()
                self.log.configure(state="normal")
                self.log.insert("end", msg + "\n")
                self.log.see("end")
                self.log.configure(state="disabled")
        except queue.Empty:
            pass
        self.root.after(120, self._drain_log)

    # -- Resolve actions ------------------------------------------------------
    def on_connect(self):
        def work():
            try:
                self.resolve = bridge.connect()
                self.logln(bridge.status(self.resolve))
                self.conn_status.config(text="Connected ✓")
            except Exception as exc:  # noqa: BLE001
                self.resolve = None
                self.conn_status.config(text="Not connected")
                self.logln(f"Connect failed: {exc}")
        threading.Thread(target=work, daemon=True).start()

    def on_pull(self):
        def work():
            try:
                if not self.resolve:
                    self.resolve = bridge.connect()
                clip = bridge.get_selected_clip(self.resolve)
                self.video.set(clip.file_path)
                self.logln(f"Pulled clip: {clip.name} @ {clip.fps} fps -> {clip.file_path}")
            except Exception as exc:  # noqa: BLE001
                self.logln(f"Pull failed: {exc}")
        threading.Thread(target=work, daemon=True).start()

    # -- pipeline -------------------------------------------------------------
    def run(self, dry: bool):
        video = self.video.get().strip()
        ref = self.ref.get().strip()
        if not video or not ref:
            self.logln("Need a video clip and a reference voice (audio 1).")
            return
        workdir = str(Path(video).with_suffix("")) + "_lipsync_out"
        lip = None if self.lip.get() == "auto" else self.lip.get()
        restore = None if self.restore.get() == "tier default" else self.restore.get()

        inp = PipelineInputs(
            video=video,
            reference_audio=ref,
            text=self.text.get("1.0", "end").strip() if self.mode.get() == "tts" else None,
            source_audio=self.src.get().strip() if self.mode.get() == "vc" else None,
            workdir=workdir,
            tier_name=self.tier.get(),
            fix_drift=self.fix_drift.get(),
            dry_run=dry,
            lip_backend=lip,
            face_restore=restore,
        )

        def work():
            self.run_btn.config(state="disabled")
            try:
                self.logln(("PLAN" if dry else "RUN") + f": tier={inp.tier_name}, clip={Path(video).name}")
                res = run_pipeline(inp)
                for n in res.notes:
                    self.logln("note: " + n)
                if dry:
                    self.logln("Dry-run complete — review the plan above.")
                    return
                if res.final and Path(res.final).exists():
                    self.logln(f"Rendered: {res.final}")
                    if self.resolve or self._try_connect():
                        bridge.send_to_timeline(self.resolve, res.final)
                        self.logln("Sent to Resolve timeline ✓")
                    else:
                        self.logln("Not connected to Resolve — file saved; import manually.")
                else:
                    self.logln("Finished. Check the output folder: " + workdir)
            except Exception as exc:  # noqa: BLE001
                self.logln(f"ERROR: {exc}")
            finally:
                self.run_btn.config(state="normal")
        threading.Thread(target=work, daemon=True).start()

    def _try_connect(self) -> bool:
        try:
            self.resolve = bridge.connect()
            return True
        except Exception:  # noqa: BLE001
            return False


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
