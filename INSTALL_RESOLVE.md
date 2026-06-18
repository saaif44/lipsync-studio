# Installing LipSync Studio into DaVinci Resolve 21

## What this gives you

A panel that opens **on the Edit page** (`Workspace > Scripts > Edit >
LipSyncStudio_Panel`) with all parameters laid out like an effect Inspector:

- **Reference voice (audio 1)** — the voice to clone (Browse…)
- **Mode** — TTS (type a new line) or Voice conversion (use another take)
- **New line to speak** — the text for TTS mode
- **Source take** — the recording to convert in voice-conversion mode
- **Quality tier** — fast / normal / best / super
- **Lip backend** — auto / wav2lip / musetalk / latentsync
- **Face restore** — tier default / none / gfpgan / codeformer
- **Fix sample-rate drift** + **Audio offset (ms)**
- **Dry-run (plan)** and **Run on current clip** buttons, plus a status log

It reads the clip under your playhead, regenerates the mouth to the cloned
audio, and drops the finished clip back on the timeline.

## Important constraint

This is a **Resolve script panel**, not a Fairlight **Audio FX**. Audio FX slots
host real-time audio DSP plugins (VST/AU) and cannot run a video lip-sync /
voice-cloning pipeline — and Blackmagic doesn't publish a public custom-FairlightFX
SDK. The script panel is the supported way to expose a Python tool with
parameters inside Resolve.

Running scripts from the menu requires **DaVinci Resolve Studio**. The free
edition can only run scripts from its internal console; for free Resolve, use the
manual route (render in Terminal, drag the result into the Media Pool).

## Install

```bash
cd lipsync_studio
chmod +x install.sh
./install.sh                 # ffmpeg + venv + F5-TTS + Wav2Lip + Resolve panel
# or, just (re)install the Resolve panel:
./install.sh --resolve-only
```

The installer copies the panel to:
```
~/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Edit/
```
and writes `~/.config/lipsync_studio/env.json` so the panel knows which Python
and repo to use.

Wav2Lip's face checkpoints are license-gated — download `wav2lip_gan.pth`
manually into `vendor/Wav2Lip/checkpoints/` (the installer prints the link).

## Use

1. Restart Resolve Studio after installing.
2. Edit page → park the playhead on the clip to fix.
3. `Workspace > Scripts > Edit > LipSyncStudio_Panel`.
4. Browse to your reference voice, choose a tier, type the new line, **Run**.
5. The regenerated clip appears on the timeline; grade and export as usual.

On Apple Silicon use `fast`/`normal` locally. For `best`/`super`, run the lip
stage on Google Colab (`scripts/colab_lipsync.ipynb`) and bring the result back.
