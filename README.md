# LipSync Studio

A local, modular pipeline that fixes audio↔lip mismatch by **cloning a voice**,
**synthesizing a clean replacement track (audio 2)**, **regenerating the mouth**
to match it, and handing a finished clip to **DaVinci Resolve 21**.

Built for free / open-source tools on **Apple Silicon**, with four quality
tiers: `fast`, `normal`, `best`, `super`.

---

## Architecture

```
                         ┌─────────────────────────────────────────────┐
                         │            quality_tiers.yaml                │
                         │   fast · normal · best · super  (one knob)   │
                         └───────────────────────┬─────────────────────┘
                                                 │ TierConfig
        audio 1 (reference voice) ──┐            ▼
                                    │   ┌───────────────────┐
        --text  "new line"  ───────┼──▶│ Stage 1: VOICE    │  F5-TTS / XTTS / RVC
        --source-audio (alt take)  │   │ clone → audio 2   │  + loudness normalize
                                    │   └─────────┬─────────┘
                                    │             │ audio 2 (.wav)
        video clip ────────────────┼─────────────┼────────────┐
                                    │             ▼            ▼
                                    │   ┌───────────────────────────┐
                                    │   │ Stage 2: LIP REGEN        │ Wav2Lip / MuseTalk /
                                    │   │ video + audio2 → new mouth│ LatentSync (+restore)
                                    │   └────────────┬──────────────┘
                                    │                │ lipsynced video
                                    ▼                ▼
                              ┌──────────────────────────────┐
                              │ Stage 3: ASSEMBLE (ffmpeg)   │ mux at tier CRF/preset
                              └──────────────┬───────────────┘
                                             ▼
                              resolve/import_to_resolve.py  → DaVinci Resolve 21
```

Design principles:

- **One tier controls everything.** Each stage reads its slice of the tier
  (`voice`, `lip`, `render`); you change quality in one place.
- **Adapter backends.** Voice and lip engines are interchangeable adapters with
  a uniform `available() / plan() / run()` interface. Swap F5-TTS for XTTS, or
  Wav2Lip for MuseTalk, without touching the orchestrator.
- **Graceful hardware degradation.** Device detection (CUDA/MPS/CPU) warns
  before a tier that needs CUDA runs on a Mac, and lip tiers can declare a
  `fallback` backend.
- **Dry-run first.** `--dry-run` prints the full plan (device, backends, params,
  output paths) without loading a single model — validate before spending time.
- **Resumable.** `--only voice|lip|assemble` runs a single stage; intermediates
  are kept in the workdir.

## Quality tiers

| Tier   | Voice            | Lip backend | Face res | Restore    | Hardware            |
|--------|------------------|-------------|----------|------------|---------------------|
| fast   | F5-TTS (16 step) | Wav2Lip     | 96 px    | none       | Mac MPS/CPU         |
| normal | F5-TTS (32 step) | Wav2Lip-GAN | 96 px    | GFPGAN ½   | Mac MPS/CPU         |
| best   | XTTS v2          | MuseTalk    | 256 px   | GFPGAN     | CUDA (Colab) ✅      |
| super  | XTTS v2 +EQ      | LatentSync  | 512 px   | CodeFormer | CUDA (high VRAM) ✅  |

On Apple Silicon, `fast`/`normal` run locally. For `best`/`super`, run Stage 2
on Google Colab (free NVIDIA T4) via `scripts/colab_lipsync.ipynb` — the rest
stays on your Mac.

## Setup

```bash
brew install ffmpeg                 # required
pip install -r requirements.txt    # core (pyyaml) + pick voice/lip backends
```

Install a voice backend (at least one) and a lip backend as noted in
`requirements.txt`. For Wav2Lip set `WAV2LIP_HOME` to your checkout.

## Usage

```bash
# Inspect the tiers and your hardware:
python -m lipsync_studio.cli --list-tiers
python -m lipsync_studio.cli --device-info

# Preview the full plan (no models run):
python -m lipsync_studio.cli --video clip.mp4 --ref audio1.wav \
    --text "the corrected line" --tier best --dry-run

# Real run (TTS voice clone, balanced quality):
python -m lipsync_studio.cli --video clip.mp4 --ref audio1.wav \
    --text "the corrected line" --tier normal --workdir out

# Speech-to-speech instead of TTS (keep a performance, swap the voice):
python -m lipsync_studio.cli --video clip.mp4 --ref audio1.wav \
    --source-audio my_take.wav --tier normal

# Run one stage only:
python -m lipsync_studio.cli --video clip.mp4 --ref audio1.wav \
    --text "..." --only lip --tier best
```

### Just a sync problem? (no AI)

If the words already match and the audio is merely offset or drifting:

```bash
python -m lipsync_studio.cli --video clip.mp4 --offset-ms -120   # advance 120ms
python -m lipsync_studio.cli --video clip.mp4 --fix-drift        # fix VFR drift
```

## DaVinci Resolve integration — standalone third-party app

LipSync Studio runs as its **own app** and *talks to* a running DaVinci Resolve
over the external scripting API — it does not run inside Resolve. The bridge
(`lipsync_studio/resolve_bridge.py`) connects to Resolve, reads the clip under
your playhead, and sends the finished clip back to the timeline.

```bash
# 1) open DaVinci Resolve Studio and your project
# 2) launch the app (opens your browser at http://127.0.0.1:8765):
./run_app.sh            # or:  .venv/bin/python -m lipsync_studio.server
```

It's a local web app (pure-stdlib server — no Flask, no Tkinter). In the page:
**Connect → Pull selected clip → choose voice + tier → Run & send to Resolve.**
Progress streams live to the log and the result is appended to your timeline
automatically.

Requires **DaVinci Resolve Studio** — external scripting (controlling Resolve
from another process) is Studio-only; the free edition can't be driven this way.
The bridge auto-points the scripting env vars at the default macOS install;
override `RESOLVE_SCRIPT_API` / `RESOLVE_SCRIPT_LIB` if yours differs.

An optional in-Resolve panel (`resolve/LipSyncStudio_Panel.py`) is also
installed under `Workspace > Scripts > Edit` if you prefer running it from
Resolve's own menu. See `INSTALL_RESOLVE.md`.

## Outputs

```
out/
  00_video_driftfixed.mp4   # if --fix-drift
  01_audio2.wav             # cloned voice (stage 1)
  02_lipsync.mp4            # regenerated mouth (stage 2)
  03_final_<tier>.mp4       # deliverable (stage 3)
```

## Notes & ethics

Clone only voices you have the right/consent to use. Lip-sync quality drops with
extreme head angles, fast motion, or anything covering the mouth. Keep takes
front-facing and well-lit for best results.
