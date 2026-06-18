"""Compute-device detection and tier compatibility checks.

The pipeline runs on three kinds of hardware:
  * CUDA   - NVIDIA GPU (best for lip-sync; e.g. Google Colab T4)
  * MPS    - Apple Silicon GPU (good for voice cloning, slow for lip-sync)
  * CPU    - fallback, slow

We never hard-fail on a missing GPU; instead we surface a clear warning so the
user can decide to continue locally or move the heavy stage to Colab.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Device:
    kind: str          # "cuda" | "mps" | "cpu"
    name: str
    cuda: bool
    mps: bool

    def __str__(self) -> str:
        return f"{self.kind} ({self.name})"


def detect_device() -> Device:
    """Best-effort detection that degrades gracefully without torch installed."""
    try:
        import torch  # noqa: WPS433 (local import is intentional)
    except Exception:
        return Device(kind="cpu", name="CPU (torch not installed)", cuda=False, mps=False)

    cuda = bool(getattr(torch, "cuda", None) and torch.cuda.is_available())
    mps = bool(
        getattr(torch.backends, "mps", None)
        and torch.backends.mps.is_available()
    )
    if cuda:
        try:
            name = torch.cuda.get_device_name(0)
        except Exception:
            name = "NVIDIA GPU"
        return Device(kind="cuda", name=name, cuda=True, mps=mps)
    if mps:
        return Device(kind="mps", name="Apple Silicon (MPS)", cuda=False, mps=True)
    return Device(kind="cpu", name="CPU", cuda=False, mps=False)


def check_tier_compat(tier, device: Device):
    """Return (ok, message). ok=False means the tier needs a GPU it lacks."""
    if tier.requires_cuda and not device.cuda:
        return (
            False,
            (
                f"Tier '{tier.name}' is tuned for CUDA but this machine reports "
                f"{device}. The lip-sync backend '{tier.lip_backend}' will be very "
                f"slow or unsupported here. Recommended: run the lip stage on "
                f"Google Colab (free T4), or drop to --tier normal locally."
            ),
        )
    if device.kind == "cpu":
        return (True, "Running on CPU — expect long render times. MPS/CUDA preferred.")
    return (True, f"Device OK: {device}")
