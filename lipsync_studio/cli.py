"""Command-line interface for LipSync Studio.

Examples
--------
# See what each tier would do, no models needed:
python -m lipsync_studio.cli --list-tiers

# Dry-run the full plan for a clip (validates device + backends, runs nothing):
python -m lipsync_studio.cli --video clip.mp4 --ref audio1.wav \
    --text "the new line to speak" --tier best --dry-run

# Real run, balanced quality, TTS voice clone:
python -m lipsync_studio.cli --video clip.mp4 --ref audio1.wav \
    --text "the new line to speak" --tier normal --workdir out

# Just the classic non-AI sync fixes:
python -m lipsync_studio.cli --video clip.mp4 --fix-drift --workdir out
python -m lipsync_studio.cli --video clip.mp4 --offset-ms -120 --workdir out
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .config import VALID_TIERS, list_tiers
from .pipeline import PipelineInputs, run_pipeline
from .utils import media
from .utils.device import detect_device
from .utils.logging import log


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="lipsync_studio",
        description="Local voice-clone + lip-regeneration pipeline with quality tiers.",
    )
    p.add_argument("--video", help="Input talking-head clip")
    p.add_argument("--ref", dest="reference_audio", help="audio 1: voice to clone")
    p.add_argument("--text", help="TTS mode: text to speak in audio-1's voice")
    p.add_argument("--source-audio", help="VC mode: recording to convert to audio-1's voice")
    p.add_argument("--tier", choices=VALID_TIERS, default="normal",
                   help="Quality tier (default: normal)")
    p.add_argument("--only", choices=["voice", "lip", "assemble"],
                   help="Run a single stage")
    p.add_argument("--lip-backend", choices=["wav2lip", "musetalk", "latentsync"],
                   help="Override the tier's lip backend")
    p.add_argument("--face-restore", choices=["none", "gfpgan", "codeformer"],
                   help="Override the tier's face restoration")
    p.add_argument("--workdir", default="out", help="Output directory")
    p.add_argument("--dry-run", action="store_true",
                   help="Print the execution plan without running models")
    p.add_argument("--list-tiers", action="store_true",
                   help="Show the four quality tiers and exit")
    p.add_argument("--device-info", action="store_true",
                   help="Print detected compute device and exit")

    # Classic non-AI fixes (no models, just ffmpeg):
    p.add_argument("--fix-drift", action="store_true",
                   help="Re-encode to fix progressive audio sample-rate drift")
    p.add_argument("--offset-ms", type=int,
                   help="Shift audio by N ms (+delay / -advance) and exit")
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)

    if args.list_tiers:
        for name, tier in list_tiers().items():
            print(f"  {name:<7} {tier.summary()}")
        return 0

    if args.device_info:
        print(detect_device())
        return 0

    if args.offset_ms is not None:
        if not args.video:
            log.error("--offset-ms needs --video")
            return 2
        Path(args.workdir).mkdir(parents=True, exist_ok=True)
        out = str(Path(args.workdir) / "synced_offset.mp4")
        media.apply_offset(args.video, out, args.offset_ms)
        log.info(f"Wrote {out}")
        return 0

    if args.fix_drift and not args.reference_audio:
        # Standalone drift fix (no AI).
        if not args.video:
            log.error("--fix-drift needs --video")
            return 2
        Path(args.workdir).mkdir(parents=True, exist_ok=True)
        out = str(Path(args.workdir) / "driftfixed.mp4")
        media.fix_sample_rate_drift(args.video, out)
        log.info(f"Wrote {out}")
        return 0

    if not args.video or not args.reference_audio:
        log.error("Need --video and --ref for the AI pipeline "
                  "(or use --list-tiers / --offset-ms / --fix-drift).")
        return 2

    res = run_pipeline(PipelineInputs(
        video=args.video,
        reference_audio=args.reference_audio,
        text=args.text,
        source_audio=args.source_audio,
        workdir=args.workdir,
        tier_name=args.tier,
        only=args.only,
        fix_drift=args.fix_drift,
        dry_run=args.dry_run,
        lip_backend=args.lip_backend,
        face_restore=args.face_restore,
    ))

    if res.final:
        log.info(f"Final: {res.final}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
