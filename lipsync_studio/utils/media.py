"""ffmpeg/ffprobe helpers.

These are the parts that work on ANY machine with ffmpeg installed — no GPU,
no AI models. They cover:
  * probing media (duration, fps, sample rate)
  * fixing the most common "audio drifts out of sync" cause (sample-rate /
    container mismatch) via a clean re-encode
  * loudness normalization of the cloned voice
  * muxing the regenerated video with audio 2
  * applying a fixed sync offset (for the simple non-AI fix)
"""
from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


class FFmpegNotFound(RuntimeError):
    pass


def ensure_ffmpeg() -> None:
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        raise FFmpegNotFound(
            "ffmpeg/ffprobe not found on PATH. Install it:\n"
            "  macOS:  brew install ffmpeg\n"
            "  Ubuntu: sudo apt install ffmpeg"
        )


def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=True, capture_output=True, text=True)


@dataclass
class MediaInfo:
    path: str
    duration: float
    has_video: bool
    has_audio: bool
    fps: Optional[float]
    sample_rate: Optional[int]
    width: Optional[int]
    height: Optional[int]


def probe(path: str | Path) -> MediaInfo:
    """Return basic stream info via ffprobe."""
    ensure_ffmpeg()
    path = str(path)
    out = _run(
        ["ffprobe", "-v", "quiet", "-print_format", "json",
         "-show_format", "-show_streams", path]
    ).stdout
    data = json.loads(out)
    streams = data.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)

    fps = None
    if v and v.get("avg_frame_rate", "0/0") not in ("0/0", "0/1"):
        num, _, den = v["avg_frame_rate"].partition("/")
        try:
            fps = round(float(num) / float(den), 3) if float(den) else None
        except ZeroDivisionError:
            fps = None

    return MediaInfo(
        path=path,
        duration=float(data.get("format", {}).get("duration", 0.0) or 0.0),
        has_video=v is not None,
        has_audio=a is not None,
        fps=fps,
        sample_rate=int(a["sample_rate"]) if a and a.get("sample_rate") else None,
        width=int(v["width"]) if v and v.get("width") else None,
        height=int(v["height"]) if v and v.get("height") else None,
    )


def normalize_audio(src: str | Path, dst: str | Path, sample_rate: int,
                    lufs: float = -16.0) -> str:
    """Resample + loudness-normalize an audio file (used on cloned audio 2)."""
    ensure_ffmpeg()
    _run([
        "ffmpeg", "-y", "-i", str(src),
        "-ar", str(sample_rate), "-ac", "1",
        "-af", f"loudnorm=I={lufs}:TP=-1.5:LRA=11",
        str(dst),
    ])
    return str(dst)


def fix_sample_rate_drift(video: str | Path, dst: str | Path,
                          sample_rate: int = 48000) -> str:
    """The classic 'audio progressively drifts' fix.

    Re-encodes the container so audio is resampled to a constant rate and
    re-aligned to the video timebase. Solves drift caused by VFR video or a
    sample-rate mismatch between the recorder and the NLE project.
    """
    ensure_ffmpeg()
    _run([
        "ffmpeg", "-y", "-i", str(video),
        "-c:v", "copy",
        "-ar", str(sample_rate), "-c:a", "aac", "-b:a", "192k",
        "-async", "1", "-vsync", "cfr",
        str(dst),
    ])
    return str(dst)


def apply_offset(video: str | Path, dst: str | Path, offset_ms: int) -> str:
    """Shift audio by a fixed offset (+ delays audio, - advances it).

    The simple, no-AI fix when audio and video are the right words but nudged.
    """
    ensure_ffmpeg()
    if offset_ms >= 0:
        afilter = f"adelay={offset_ms}|{offset_ms}"
        cmd = ["ffmpeg", "-y", "-i", str(video), "-c:v", "copy",
               "-af", afilter, str(dst)]
    else:
        # advance audio: trim the start by |offset|
        secs = abs(offset_ms) / 1000.0
        cmd = ["ffmpeg", "-y", "-i", str(video), "-c:v", "copy",
               "-af", f"atrim=start={secs},asetpts=PTS-STARTPTS", str(dst)]
    _run(cmd)
    return str(dst)


def mux(video: str | Path, audio: str | Path, dst: str | Path,
        crf: int = 18, preset: str = "slow") -> str:
    """Combine a (silent or to-be-replaced) video with a new audio track."""
    ensure_ffmpeg()
    _run([
        "ffmpeg", "-y", "-i", str(video), "-i", str(audio),
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "libx264", "-crf", str(crf), "-preset", preset,
        "-c:a", "aac", "-b:a", "192k",
        "-shortest", str(dst),
    ])
    return str(dst)
