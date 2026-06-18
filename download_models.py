#!/usr/bin/env python3
"""Download the Wav2Lip model checkpoints into vendor/Wav2Lip.

These weights (~900 MB total) are too large for git, so they are fetched here
instead. Cross-platform (Windows / macOS / Linux), standard library only.

    python download_models.py            # fetch any that are missing
    python download_models.py --force    # re-download even if present

Weights come from the widely-used public justinjohn0306/Wav2Lip release mirror.
The upstream Wav2Lip weights are research-only — review the Rudrabha/Wav2Lip
license before any commercial use.
"""
from __future__ import annotations

import argparse
import sys
import urllib.request
from pathlib import Path

MIRROR = "https://github.com/justinjohn0306/Wav2Lip/releases/download/models"
HERE = Path(__file__).resolve().parent
W2L = HERE / "vendor" / "Wav2Lip"

MODELS = [
    (f"{MIRROR}/wav2lip.pth",     W2L / "checkpoints" / "wav2lip.pth"),
    (f"{MIRROR}/wav2lip_gan.pth", W2L / "checkpoints" / "wav2lip_gan.pth"),
    (f"{MIRROR}/s3fd.pth",        W2L / "face_detection" / "detection" / "sfd" / "s3fd.pth"),
]


def _progress(done: int, total: int):
    if total <= 0:
        return
    pct = done * 100 // total
    bar = "#" * (pct // 4)
    sys.stdout.write(f"\r    [{bar:<25}] {pct:3d}%  ({done >> 20}/{total >> 20} MB)")
    sys.stdout.flush()


def fetch(url: str, dest: Path, force: bool) -> None:
    if dest.exists() and not force:
        print(f"  have {dest.name} ({dest.stat().st_size >> 20} MB) — skipping")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    print(f"  downloading {dest.name}")
    try:
        with urllib.request.urlopen(url) as resp:  # noqa: S310 (trusted mirror)
            total = int(resp.headers.get("Content-Length", 0))
            done = 0
            with open(part, "wb") as fh:
                while True:
                    chunk = resp.read(1 << 20)
                    if not chunk:
                        break
                    fh.write(chunk)
                    done += len(chunk)
                    _progress(done, total)
        print()
        part.replace(dest)
    except Exception as exc:  # noqa: BLE001
        part.unlink(missing_ok=True)
        print(f"\n  FAILED: {dest.name} — {exc}\n  Fetch manually from: {url}")
        raise


def main() -> int:
    ap = argparse.ArgumentParser(description="Download Wav2Lip checkpoints.")
    ap.add_argument("--force", action="store_true", help="re-download even if present")
    args = ap.parse_args()

    print("Fetching Wav2Lip checkpoints into vendor/Wav2Lip ...")
    failed = 0
    for url, dest in MODELS:
        try:
            fetch(url, dest, args.force)
        except Exception:  # noqa: BLE001
            failed += 1
    if failed:
        print(f"\n{failed} download(s) failed — see messages above.")
        return 1
    print("\nAll checkpoints present. You can now run the pipeline.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
