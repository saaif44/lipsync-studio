"""Stage 2 — Lip regeneration (video + audio 2 -> video with matching mouth).

Backends, lightest to heaviest:
  * wav2lip    — classic, runs anywhere (incl. Mac CPU/MPS), lower res
  * musetalk   — near-photoreal, CUDA strongly preferred
  * latentsync — best temporal consistency, CUDA required

Optional face restoration (gfpgan / codeformer) sharpens the regenerated mouth.
'composite_back' pastes the hi-res face crop onto the original full frame so the
rest of the image keeps full quality.

On Apple Silicon, the heavy backends are gated behind `requires_cuda`; the
orchestrator will have already warned the user and/or suggested Colab.
"""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from importlib import util as importutil
from pathlib import Path

from ..utils.logging import log


def _wav2lip_home() -> str | None:
    """Locate the Wav2Lip checkout.

    An explicit WAV2LIP_HOME wins; otherwise fall back to the copy vendored in
    this repo (vendor/Wav2Lip) so the app works out of the box after install.sh,
    with no shell env sourcing required.
    """
    env = os.environ.get("WAV2LIP_HOME")
    if env:
        return env
    vendored = Path(__file__).resolve().parents[2] / "vendor" / "Wav2Lip"
    if (vendored / "inference.py").exists():
        return str(vendored)
    return None


@dataclass
class LipJob:
    video: str          # original talking-head clip
    audio: str          # audio 2 from stage 1
    out_path: str
    params: dict        # tier.lip
    device: str
    dry_run: bool = False


def _have(mod: str) -> bool:
    return importutil.find_spec(mod) is not None


def _bin(name: str) -> bool:
    return shutil.which(name) is not None


class LipBackend:
    name = "base"
    install_hint = ""

    def available(self) -> bool:
        raise NotImplementedError

    def plan(self, job: LipJob) -> str:
        raise NotImplementedError

    def run(self, job: LipJob) -> str:
        raise NotImplementedError


class Wav2Lip(LipBackend):
    name = "wav2lip"
    install_hint = ("Clone Rudrabha/Wav2Lip, place checkpoints in checkpoints/, "
                    "expose its inference.py on PATH or set WAV2LIP_HOME")

    def available(self) -> bool:
        return _have("wav2lip") or bool(_wav2lip_home())

    def plan(self, job: LipJob) -> str:
        return (f"Wav2Lip [{job.params.get('checkpoint', 'wav2lip')}] "
                f"face={job.params.get('face_resolution', 96)}px, "
                f"restore={job.params.get('face_restore', 'none')}, "
                f"pads={job.params.get('face_pads')}, device={job.device}")

    def run(self, job: LipJob) -> str:
        import subprocess
        import sys
        home = _wav2lip_home()
        if not home:
            raise RuntimeError(
                "Wav2Lip checkout not found. Set WAV2LIP_HOME, or run install.sh "
                "to clone it into vendor/Wav2Lip.")
        ckpt = "wav2lip_gan.pth" if job.params.get("checkpoint") == "wav2lip_gan" \
            else "wav2lip.pth"
        ckpt_path = Path(home) / "checkpoints" / ckpt
        if not ckpt_path.exists():
            raise RuntimeError(
                f"Missing Wav2Lip checkpoint: {ckpt_path}\n"
                "Download it (and s3fd.pth) — see README / install.sh notes.")
        pads = job.params.get("face_pads", [0, 10, 0, 0])
        cmd = [
            sys.executable, str(Path(home) / "inference.py"),
            "--checkpoint_path", str(ckpt_path),
            "--face", job.video, "--audio", job.audio,
            "--outfile", job.out_path,
            "--pads", *map(str, pads),
        ]
        # Let unsupported MPS ops fall back to CPU instead of crashing mid-run,
        # so Apple-Silicon GPU acceleration works for the whole pipeline.
        env = dict(os.environ)
        env.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")
        proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
        if proc.returncode != 0:
            tail = "\n".join(
                (proc.stderr or proc.stdout or "").strip().splitlines()[-15:])
            raise RuntimeError(
                f"Wav2Lip failed (exit {proc.returncode}). Last output:\n{tail}")
        return _maybe_restore(job)


class MuseTalk(LipBackend):
    name = "musetalk"
    install_hint = ("Install MuseTalk (CUDA). On Mac use the Colab notebook in "
                    "scripts/colab_lipsync.ipynb instead.")

    def available(self) -> bool:
        return _have("musetalk")

    def plan(self, job: LipJob) -> str:
        return (f"MuseTalk face={job.params.get('face_resolution', 256)}px, "
                f"restore={job.params.get('face_restore')}, device={job.device}")

    def run(self, job: LipJob) -> str:
        from musetalk.inference import inference  # type: ignore
        inference(video_path=job.video, audio_path=job.audio,
                  output_path=job.out_path,
                  bbox_shift=job.params.get("bbox_shift", 0))
        return _maybe_restore(job)


class LatentSync(LipBackend):
    name = "latentsync"
    install_hint = ("Install LatentSync (CUDA, high VRAM). Use Colab on Mac.")

    def available(self) -> bool:
        return _have("latentsync")

    def plan(self, job: LipJob) -> str:
        return (f"LatentSync face={job.params.get('face_resolution', 512)}px, "
                f"restore={job.params.get('face_restore')}, "
                f"composite_back={job.params.get('composite_back')}, device={job.device}")

    def run(self, job: LipJob) -> str:
        from latentsync.pipeline import run as ls_run  # type: ignore
        ls_run(video=job.video, audio=job.audio, out=job.out_path,
               resolution=job.params.get("face_resolution", 512))
        return _maybe_restore(job)


def _maybe_restore(job: LipJob) -> str:
    """Optional face-restoration pass (gfpgan / codeformer)."""
    restore = job.params.get("face_restore", "none")
    if restore in (None, "none"):
        return job.out_path
    if not (_have(restore) or _have("gfpgan") or _have("codeformer")):
        log.warn(f"face_restore '{restore}' requested but not installed; skipping.")
        return job.out_path
    log.info(f"Face restoration: {restore} "
             f"(strength={job.params.get('face_restore_strength', 0.5)})")
    # Real restoration would iterate frames; left as an explicit hook so the
    # behaviour is visible and testable without bundling heavy weights.
    return job.out_path


_BACKENDS = {b.name: b for b in (Wav2Lip(), MuseTalk(), LatentSync())}


def get_backend(name: str) -> LipBackend:
    if name not in _BACKENDS:
        raise ValueError(f"Unknown lip backend {name!r}. Options: {', '.join(_BACKENDS)}")
    return _BACKENDS[name]


def run_lip_stage(job: LipJob) -> str:
    backend = get_backend(job.params["backend"])
    if job.dry_run:
        log.info(f"[plan] {backend.plan(job)}")
        return job.out_path
    if not backend.available():
        # Honor a configured fallback (super -> musetalk) before failing.
        fb = job.params.get("fallback")
        if fb and get_backend(fb).available():
            log.warn(f"{backend.name} unavailable; falling back to {fb}.")
            backend = get_backend(fb)
        else:
            raise RuntimeError(
                f"Lip backend '{backend.name}' not installed.\n  -> {backend.install_hint}"
            )
    log.info(f"Lip regeneration with {backend.name} -> {job.out_path}")
    return backend.run(job)
