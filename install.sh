#!/usr/bin/env bash
# =============================================================================
# LipSync Studio installer  (macOS / Apple Silicon)
# -----------------------------------------------------------------------------
# Installs everything the pipeline needs and registers the Resolve launcher so
# it shows up under  Workspace > Scripts > Utility > Launch_LipSyncStudio
# (plus an optional Edit-page panel under Workspace > Scripts > Edit).
#
#   ./install.sh                # full install
#   ./install.sh --no-models    # skip large model installs (panel + ffmpeg only)
#   ./install.sh --resolve-only # only (re)install the Resolve panel
#
# Re-runnable: safe to run again to repair or update.
# =============================================================================
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="$REPO_DIR/.venv"
CFG_DIR="$HOME/.config/lipsync_studio"
NO_MODELS=0
RESOLVE_ONLY=0

for arg in "$@"; do
  case "$arg" in
    --no-models)   NO_MODELS=1 ;;
    --resolve-only) RESOLVE_ONLY=1 ;;
    *) echo "Unknown option: $arg"; exit 2 ;;
  esac
done

say() { printf "\033[36m==>\033[0m %s\n" "$1"; }
warn() { printf "\033[33m[warn]\033[0m %s\n" "$1"; }

# --- Resolve Scripts folder (Edit page) -------------------------------------
RES_BASE="$HOME/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts"
RES_EDIT="$RES_BASE/Edit"

install_resolve_panel() {
  say "Installing Resolve panel into the Edit page menu"
  if [ ! -d "$RES_BASE" ]; then
    warn "Resolve Scripts folder not found at:"
    warn "  $RES_BASE"
    warn "Is DaVinci Resolve installed? Creating the folder anyway."
  fi
  RES_UTIL="$RES_BASE/Utility"
  mkdir -p "$RES_EDIT" "$RES_UTIL"
  # Menu launcher for the web app. Utility/ is listed on EVERY page under
  # Workspace > Scripts > Utility. Scripts dropped in the Scripts root are not
  # reliably shown by Resolve, so we do NOT install there.
  cp "$REPO_DIR/resolve/Launch_LipSyncStudio.py" "$RES_UTIL/Launch_LipSyncStudio.py"
  # Clean up a launcher left in the Scripts root by older installs.
  rm -f "$RES_BASE/Launch_LipSyncStudio.py"
  # Optional in-Resolve panel (Edit page only).
  cp "$REPO_DIR/resolve/LipSyncStudio_Panel.py" "$RES_EDIT/LipSyncStudio_Panel.py"
  say "Installed Resolve menu items (fully quit + relaunch Resolve to see them):"
  echo "    -> Workspace > Scripts > Utility > Launch_LipSyncStudio   (opens the web app, any page)"
  echo "    -> Workspace > Scripts > Edit > LipSyncStudio_Panel   (optional panel, Edit page only)"
}

write_env() {
  mkdir -p "$CFG_DIR"
  local py="$VENV/bin/python"
  [ -x "$py" ] || py="$(command -v python3)"
  cat > "$CFG_DIR/env.json" <<JSON
{
  "python": "$py",
  "repo_dir": "$REPO_DIR"
}
JSON
  say "Wrote env: $CFG_DIR/env.json"
}

if [ "$RESOLVE_ONLY" -eq 1 ]; then
  install_resolve_panel
  write_env
  say "Resolve panel (re)installed. Done."
  exit 0
fi

# --- ffmpeg ------------------------------------------------------------------
if command -v ffmpeg >/dev/null 2>&1; then
  say "ffmpeg present: $(ffmpeg -version | head -1)"
else
  if command -v brew >/dev/null 2>&1; then
    say "Installing ffmpeg via Homebrew"
    brew install ffmpeg
  else
    warn "ffmpeg and Homebrew not found."
    warn "Install Homebrew (https://brew.sh) then: brew install ffmpeg"
    exit 1
  fi
fi

# --- Python venv + core ------------------------------------------------------
say "Creating virtualenv: $VENV"
python3 -m venv "$VENV"
# shellcheck disable=SC1091
source "$VENV/bin/activate"
python -m pip install --upgrade pip >/dev/null
say "Installing core deps (pyyaml)"
python -m pip install pyyaml

# Tkinter (GUI). Stdlib, but Homebrew Python needs the python-tk formula.
if ! python -c "import tkinter" >/dev/null 2>&1; then
  warn "Tkinter not available for this Python (needed for the app window)."
  if command -v brew >/dev/null 2>&1; then
    PYV="$(python -c 'import sys;print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
    say "Attempting: brew install python-tk@$PYV"
    brew install "python-tk@$PYV" || warn "Install python-tk manually, or use python.org Python."
  else
    warn "Install Tkinter (e.g. brew install python-tk) or use python.org Python."
  fi
fi

if [ "$NO_MODELS" -eq 0 ]; then
  say "Installing PyTorch (Apple Silicon / MPS build)"
  python -m pip install torch torchaudio || warn "torch install failed; install manually from pytorch.org"

  say "Installing voice backend: F5-TTS"
  python -m pip install f5-tts || warn "f5-tts install failed; you can use XTTS (pip install TTS) instead"

  # Wav2Lip's inference.py needs OpenCV. Pin numpy<=1.26.4 so it stays
  # compatible with f5-tts (which requires numpy<=1.26.4); a bare opencv install
  # would otherwise pull numpy 2.x and break the voice backend.
  say "Installing Wav2Lip runtime deps (opencv-python, numpy pin)"
  python -m pip install "opencv-python==4.10.0.84" "numpy==1.26.4" \
    || warn "opencv install failed; run: pip install opencv-python==4.10.0.84 numpy==1.26.4"

  # --- Wav2Lip (lip backend for fast/normal) --------------------------------
  WAV2LIP_DIR="$REPO_DIR/vendor/Wav2Lip"
  if [ ! -d "$WAV2LIP_DIR" ]; then
    say "Cloning Wav2Lip"
    mkdir -p "$REPO_DIR/vendor"
    git clone --depth 1 https://github.com/Rudrabha/Wav2Lip "$WAV2LIP_DIR" \
      || warn "git clone failed; clone Wav2Lip manually into vendor/Wav2Lip"
  fi
  mkdir -p "$WAV2LIP_DIR/checkpoints" "$WAV2LIP_DIR/face_detection/detection/sfd"

  # Patch Wav2Lip for modern librosa: librosa.filters.mel() dropped positional
  # sr/n_fft (0.7-era) and now requires keyword args. Idempotent.
  AUDIO_PY="$WAV2LIP_DIR/audio.py"
  if [ -f "$AUDIO_PY" ] && grep -q "librosa.filters.mel(hp.sample_rate, hp.n_fft" "$AUDIO_PY"; then
    say "Patching Wav2Lip audio.py for librosa>=0.10"
    sed -i '' 's/librosa\.filters\.mel(hp\.sample_rate, hp\.n_fft,/librosa.filters.mel(sr=hp.sample_rate, n_fft=hp.n_fft,/' "$AUDIO_PY"
  fi

  # Model weights. Upstream Wav2Lip weights are license-gated (research-only —
  # see the Rudrabha/Wav2Lip README). We fetch from the widely-used public
  # justinjohn0306/Wav2Lip release mirror so install is reproducible; review the
  # upstream license before any commercial use.
  W2L_MIRROR="https://github.com/justinjohn0306/Wav2Lip/releases/download/models"
  fetch_model() { # url  dest
    local url="$1" dest="$2"
    if [ -f "$dest" ]; then say "have $(basename "$dest")"; return 0; fi
    say "Downloading $(basename "$dest")"
    if curl -L --fail --retry 3 --retry-delay 2 -o "$dest.part" "$url"; then
      mv "$dest.part" "$dest"
    else
      rm -f "$dest.part"
      warn "Download failed: $(basename "$dest") — fetch manually from $url"
    fi
  }
  fetch_model "$W2L_MIRROR/wav2lip.pth"     "$WAV2LIP_DIR/checkpoints/wav2lip.pth"
  fetch_model "$W2L_MIRROR/wav2lip_gan.pth" "$WAV2LIP_DIR/checkpoints/wav2lip_gan.pth"
  fetch_model "$W2L_MIRROR/s3fd.pth"        "$WAV2LIP_DIR/face_detection/detection/sfd/s3fd.pth"
  mkdir -p "$CFG_DIR"
  echo "export WAV2LIP_HOME=\"$WAV2LIP_DIR\"" > "$CFG_DIR/wav2lip.env"
else
  say "--no-models: skipped torch / F5-TTS / Wav2Lip"
fi

# --- Register Resolve panel + env -------------------------------------------
install_resolve_panel
write_env

chmod +x "$REPO_DIR/run_app.sh" 2>/dev/null || true

say "Verifying CLI"
( cd "$REPO_DIR" && "$VENV/bin/python" -m lipsync_studio.cli --list-tiers ) || true

cat <<DONE

\033[32mInstall complete.\033[0m

Use it as a standalone third-party tool (recommended):
  1. Open DaVinci Resolve **Studio** and load your project.
  2. Launch the app:   ./run_app.sh   (or: .venv/bin/python -m lipsync_studio.app)
  3. Click "Connect", then "Pull selected clip".
  4. Choose reference voice (audio 1), tier, type the new line, hit
     "Run & send to Resolve". The result lands on your timeline.

Optional in-Resolve panel was also installed at:
  Workspace > Scripts > Edit > LipSyncStudio_Panel

best / super tiers need an NVIDIA GPU — on this Mac, use scripts/colab_lipsync.ipynb
for the lip stage and run the rest locally.
DONE
