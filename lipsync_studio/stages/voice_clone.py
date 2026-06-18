"""Stage 1 — Voice cloning (reference audio 1 -> audio 2 in the same voice).

Two modes:
  * TTS   : you provide TEXT, it is spoken in audio-1's voice  (F5-TTS / XTTS)
  * VC    : you provide ANOTHER recording, its voice is converted to audio-1 (RVC)

Backends are adapters with a uniform interface so the orchestrator and quality
tiers don't care which engine is active. Each adapter knows how to detect
whether it is installed and prints precise setup instructions if not.
"""
from __future__ import annotations

from dataclasses import dataclass
from importlib import util as importutil
from pathlib import Path
from typing import Optional

from ..utils.logging import log
from ..utils import media


@dataclass
class VoiceJob:
    reference_audio: str        # audio 1 (the voice to clone)
    text: Optional[str]         # for TTS mode
    source_audio: Optional[str] # for voice-conversion mode
    out_path: str
    sample_rate: int
    lufs: float
    params: dict                # tier.voice
    device: str
    dry_run: bool = False


def _have(mod: str) -> bool:
    return importutil.find_spec(mod) is not None


class VoiceBackend:
    name = "base"
    install_hint = ""

    def available(self) -> bool:
        raise NotImplementedError

    def plan(self, job: VoiceJob) -> str:
        raise NotImplementedError

    def run(self, job: VoiceJob) -> str:
        raise NotImplementedError


class F5TTS(VoiceBackend):
    name = "f5tts"
    install_hint = "pip install f5-tts   (Apple Silicon: works on MPS/CPU)"

    def available(self) -> bool:
        return _have("f5_tts")

    def plan(self, job: VoiceJob) -> str:
        steps = job.params.get("nfe_steps", 32)
        return (f"F5-TTS: clone from '{Path(job.reference_audio).name}', "
                f"speak provided text, nfe_steps={steps}, "
                f"denoise={job.params.get('denoise')}, device={job.device}")

    def run(self, job: VoiceJob) -> str:
        if not job.text:
            raise ValueError("F5-TTS needs --text to synthesize audio 2.")
        # Real call lives behind the optional dependency. We import lazily so the
        # package only loads when this backend is actually used.
        from f5_tts.api import F5TTS as _F5  # type: ignore

        model = _F5(device=job.device)
        raw = str(Path(job.out_path).with_suffix(".raw.wav"))
        model.infer(
            ref_file=job.reference_audio,
            ref_text="",                # auto-transcribe reference
            gen_text=job.text,
            nfe_step=job.params.get("nfe_steps", 32),
            remove_silence=job.params.get("denoise", True),
            file_wave=raw,
        )
        return media.normalize_audio(raw, job.out_path, job.sample_rate, job.lufs)


class XTTS(VoiceBackend):
    name = "xtts"
    install_hint = "pip install TTS   (Coqui XTTS v2; MPS/CPU on Mac, CUDA faster)"

    def available(self) -> bool:
        return _have("TTS")

    def plan(self, job: VoiceJob) -> str:
        return (f"XTTS v2: clone from '{Path(job.reference_audio).name}', "
                f"temperature={job.params.get('temperature', 0.65)}, "
                f"post_eq={job.params.get('post_eq', False)}, device={job.device}")

    def run(self, job: VoiceJob) -> str:
        if not job.text:
            raise ValueError("XTTS needs --text to synthesize audio 2.")
        from TTS.api import TTS  # type: ignore

        tts = TTS("tts_models/multilingual/multi-dataset/xtts_v2").to(job.device)
        raw = str(Path(job.out_path).with_suffix(".raw.wav"))
        tts.tts_to_file(
            text=job.text,
            speaker_wav=job.reference_audio,
            language=job.params.get("language", "en"),
            temperature=job.params.get("temperature", 0.65),
            file_path=raw,
        )
        return media.normalize_audio(raw, job.out_path, job.sample_rate, job.lufs)


class RVC(VoiceBackend):
    """Speech-to-speech: convert another recording into audio-1's timbre."""
    name = "rvc"
    install_hint = "Install RVC (rvc-python) + train/import a model for the target voice"

    def available(self) -> bool:
        return _have("rvc_python") or _have("rvc")

    def plan(self, job: VoiceJob) -> str:
        return (f"RVC voice-conversion: source '{Path(job.source_audio).name}' "
                f"-> voice of '{Path(job.reference_audio).name}', device={job.device}")

    def run(self, job: VoiceJob) -> str:
        if not job.source_audio:
            raise ValueError("RVC needs --source-audio (the take to convert).")
        from rvc_python.infer import RVCInference  # type: ignore

        rvc = RVCInference(device=job.device)
        raw = str(Path(job.out_path).with_suffix(".raw.wav"))
        rvc.infer_file(job.source_audio, raw)  # model selection via RVC config
        return media.normalize_audio(raw, job.out_path, job.sample_rate, job.lufs)


_BACKENDS = {b.name: b for b in (F5TTS(), XTTS(), RVC())}


def get_backend(name: str) -> VoiceBackend:
    if name not in _BACKENDS:
        raise ValueError(f"Unknown voice backend {name!r}. "
                         f"Options: {', '.join(_BACKENDS)}")
    return _BACKENDS[name]


def run_voice_stage(job: VoiceJob) -> str:
    backend = get_backend(job.params["backend"])
    if job.dry_run:
        log.info(f"[plan] {backend.plan(job)}")
        return job.out_path
    if not backend.available():
        raise RuntimeError(
            f"Voice backend '{backend.name}' not installed.\n  -> {backend.install_hint}"
        )
    log.info(f"Voice cloning with {backend.name} -> {job.out_path}")
    return backend.run(job)
