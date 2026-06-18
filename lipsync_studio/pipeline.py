"""Orchestrator — wires the three stages together under one quality tier.

Flow:
    audio1 (+text | +source) --stage1--> audio2
    video + audio2           --stage2--> lipsynced video
    lipsynced video + audio2 --stage3--> final clip

Supports `dry_run` to print the full execution plan (device, backends, params,
output paths) without running any model — ideal for validating a setup before
committing GPU time.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .config import TierConfig, load_tier
from .stages.assemble import AssembleJob, run_assemble_stage
from .stages.lip_sync import LipJob, run_lip_stage
from .stages.voice_clone import VoiceJob, run_voice_stage
from .utils import media
from .utils.device import check_tier_compat, detect_device
from .utils.logging import log


@dataclass
class PipelineInputs:
    video: str
    reference_audio: str           # audio 1
    text: Optional[str] = None     # TTS mode
    source_audio: Optional[str] = None  # voice-conversion mode
    workdir: str = "out"
    tier_name: str = "normal"
    only: Optional[str] = None     # run a single stage: voice|lip|assemble
    skip_voice: bool = False       # use source_audio directly as audio2 (lip-sync only)
    fix_drift: bool = False        # pre-clean container sample-rate drift
    dry_run: bool = False
    lip_backend: Optional[str] = None    # override tier.lip backend
    face_restore: Optional[str] = None   # override tier.lip face_restore


@dataclass
class PipelineResult:
    audio2: Optional[str] = None
    lip_video: Optional[str] = None
    final: Optional[str] = None
    notes: list = field(default_factory=list)


def run_pipeline(inp: PipelineInputs) -> PipelineResult:
    tier: TierConfig = load_tier(inp.tier_name)
    device = detect_device()
    work = Path(inp.workdir)
    work.mkdir(parents=True, exist_ok=True)
    res = PipelineResult()

    # Apply per-run overrides on a copy of the tier's lip params. Pull shared
    # top-level knobs (face_pads, temporal_smooth) into the lip section so the
    # backend sees them regardless of where they were declared.
    lip_params = dict(tier.lip)
    for shared in ("face_pads", "temporal_smooth"):
        lip_params.setdefault(shared, tier.raw.get(shared))
    if inp.lip_backend:
        lip_params["backend"] = inp.lip_backend
        log.info(f"Override: lip backend -> {inp.lip_backend}")
    if inp.face_restore:
        lip_params["face_restore"] = inp.face_restore
        log.info(f"Override: face restore -> {inp.face_restore}")

    log.info(f"Tier: {tier.summary()}")
    log.info(f"Device: {device}")
    ok, msg = check_tier_compat(tier, device)
    (log.info if ok else log.warn)(msg)
    if not ok:
        res.notes.append(msg)

    # Validate inputs early (skip hard checks in dry-run so users can preview).
    will_run_voice = (inp.only in (None, "voice")) and not inp.skip_voice
    if not inp.dry_run:
        must_exist = [(inp.video, "video")]
        if will_run_voice:
            must_exist.append((inp.reference_audio, "reference audio"))
        elif inp.source_audio:
            # lip-sync only / resume: we sync the video to this existing audio
            must_exist.append((inp.source_audio, "audio to lip-sync"))
        for p, label in must_exist:
            if not p or not Path(p).exists():
                raise FileNotFoundError(f"{label} not found: {p}")

    dev = device.kind  # passed to torch-based backends

    # Optional: classic drift pre-fix on the source container.
    video_in = inp.video
    if inp.fix_drift and not inp.dry_run:
        fixed = str(work / "00_video_driftfixed.mp4")
        log.info("Pre-fixing audio sample-rate drift on source container")
        video_in = media.fix_sample_rate_drift(inp.video, fixed, tier.audio_sample_rate)

    stages = inp.only or "all"

    # ---- Stage 1: voice clone -------------------------------------------------
    audio2 = str(work / "01_audio2.wav")
    if stages in ("all", "voice") and not inp.skip_voice:
        run_voice_stage(VoiceJob(
            reference_audio=inp.reference_audio,
            text=inp.text,
            source_audio=inp.source_audio,
            out_path=audio2,
            sample_rate=tier.audio_sample_rate,
            lufs=tier.loudness_lufs,
            params=tier.voice,
            device=dev,
            dry_run=inp.dry_run,
        ))
        res.audio2 = audio2
    else:
        # Lip-sync only (skip_voice) or resuming: use the supplied audio as-is.
        audio2 = inp.source_audio or audio2
        res.audio2 = audio2
        if inp.skip_voice:
            log.info(f"Voice stage skipped — lip-syncing video to {Path(audio2).name}")

    # ---- Stage 2: lip regeneration -------------------------------------------
    lip_video = str(work / "02_lipsync.mp4")
    if stages in ("all", "lip"):
        run_lip_stage(LipJob(
            video=video_in,
            audio=audio2,
            out_path=lip_video,
            params=lip_params,
            device=dev,
            dry_run=inp.dry_run,
        ))
        res.lip_video = lip_video

    # ---- Stage 3: assemble ----------------------------------------------------
    final = str(work / f"03_final_{tier.name}.mp4")
    if stages in ("all", "assemble"):
        run_assemble_stage(AssembleJob(
            video=lip_video,
            audio=audio2,
            out_path=final,
            crf=int(tier.render.get("crf", 18)),
            preset=str(tier.render.get("preset", "slow")),
            dry_run=inp.dry_run,
        ))
        res.final = final

    log.info("Pipeline complete." if not inp.dry_run else "Dry-run plan complete.")
    return res
