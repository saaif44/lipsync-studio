"""Stage 3 — Assembly.

Mux the regenerated video with audio 2 at the tier's render quality, producing a
single deliverable ready to drop into DaVinci Resolve. (Resolve import itself is
handled by resolve/import_to_resolve.py, run from inside Resolve.)
"""
from __future__ import annotations

from dataclasses import dataclass

from ..utils import media
from ..utils.logging import log


@dataclass
class AssembleJob:
    video: str          # lip-synced video (may already contain audio)
    audio: str          # audio 2 (authoritative track)
    out_path: str
    crf: int
    preset: str
    dry_run: bool = False


def run_assemble_stage(job: AssembleJob) -> str:
    if job.dry_run:
        log.info(f"[plan] ffmpeg mux video+audio2 -> {job.out_path} "
                 f"(crf={job.crf}, preset={job.preset})")
        return job.out_path
    log.info(f"Assembling final clip -> {job.out_path}")
    return media.mux(job.video, job.audio, job.out_path,
                     crf=job.crf, preset=job.preset)
