# LipSync Studio — Windows + NVIDIA (CUDA) setup

Tested target: **RTX 3060 12 GB, 24 GB RAM, Windows 10/11.**

On this box the pipeline auto-detects CUDA and runs Wav2Lip on the GPU, so the
`sharif`-style clip that took ~6.5 h on a Mac CPU should finish in a couple of
minutes. The `best` / `super` tiers (MuseTalk / LatentSync) are also viable here.

> The Wav2Lip code in `vendor/Wav2Lip` is **already patched** in this repo
> (GPU device selection, output-dir creation, quoted ffmpeg muxing, and MPS
> fallback). Do **not** re-clone upstream Wav2Lip over it or you'll lose the fixes.

---

## 1. Prerequisites

- **Python 3.10 or 3.11** (from python.org — tick "Add to PATH").
- **ffmpeg** on PATH:  `winget install Gyan.FFmpeg`  (or `choco install ffmpeg`).
- **NVIDIA driver** recent enough for CUDA 12.x (any current GeForce driver).

Verify in a fresh PowerShell:
```powershell
python --version
ffmpeg -version
nvidia-smi          # should list your RTX 3060
```

## 2. Clone + virtualenv

```powershell
git clone <YOUR_REPO_URL> lipsync_studio
cd lipsync_studio
python -m venv .venv
.\.venv\Scripts\Activate.ps1     # if blocked: Set-ExecutionPolicy -Scope Process RemoteSigned
python -m pip install --upgrade pip
```

## 3. Install dependencies (CUDA build of PyTorch)

```powershell
# PyTorch with CUDA 12.1 — this is what uses the 3060
pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu121

# Core + Wav2Lip runtime (numpy pinned for f5-tts compatibility)
pip install pyyaml "opencv-python==4.10.0.84" "numpy==1.26.4" librosa

# Voice backend (Stage 1) — optional if you only do lip-sync to existing audio
pip install f5-tts
```

Confirm the GPU is visible to PyTorch:
```powershell
python -c "import torch; print('CUDA:', torch.cuda.is_available(), torch.cuda.get_device_name(0))"
# -> CUDA: True NVIDIA GeForce RTX 3060
```

## 4. Download the model checkpoints (~900 MB, not in git)

```powershell
python download_models.py
```

## 5. Run

**Lip-sync a clip to an existing audio track (what the sharif run did):**
```powershell
python -m lipsync_studio.cli --video "sharif video.mov" --ref "saif audio.wav" --tier normal --workdir out
```

**TTS voice-clone then lip-sync (type the new line):**
```powershell
python -m lipsync_studio.cli --video "clip.mp4" --ref "voice_to_clone.wav" --text "the corrected line" --tier best --workdir out
```

**Web app (browser UI):**
```powershell
python -m lipsync_studio.server
# open the printed http://127.0.0.1:8765 (or next free port)
```

Outputs land in the `--workdir` (default `out\`):
`01_audio2.wav` → `02_lipsync.mp4` → `03_final_<tier>.mp4`.

## 6. DaVinci Resolve integration (optional)

The Resolve bridge defaults to **macOS** install paths. On Windows, set these
before launching if you want the send-to-timeline feature (Resolve **Studio**
only — external scripting is disabled in the free edition):
```powershell
$env:RESOLVE_SCRIPT_API = "C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\Developer\Scripting"
$env:RESOLVE_SCRIPT_LIB = "C:\Program Files\Blackmagic Design\DaVinci Resolve\fusionscript.dll"
```
The render itself does not need Resolve — it only tries to push the finished
clip to the timeline at the end, and warns (file still saved) if Resolve isn't up.

## Tiers on a 3060 12 GB

| Tier   | Lip backend | Notes on 3060 12 GB                          |
|--------|-------------|----------------------------------------------|
| fast   | Wav2Lip     | instant; lowest mouth res                    |
| normal | Wav2Lip-GAN | recommended default; fast on GPU             |
| best   | MuseTalk    | needs `pip install` of MuseTalk; fits in VRAM|
| super  | LatentSync  | highest VRAM; 512px may be tight at 12 GB    |
