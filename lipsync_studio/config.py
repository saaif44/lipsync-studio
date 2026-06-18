"""Quality-tier configuration loading and validation.

A `TierConfig` is a frozen, validated view over one entry in
`config/quality_tiers.yaml`. The loader merges the shared `defaults` anchor
into each tier so stages can read a flat dict without worrying about
inheritance.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict

try:
    import yaml
except ImportError as exc:  # pragma: no cover - dependency guard
    raise SystemExit(
        "PyYAML is required. Install with: pip install pyyaml"
    ) from exc

VALID_TIERS = ("fast", "normal", "best", "super")

# Resolve the bundled config relative to the repo root (../config/...).
_DEFAULT_CONFIG = Path(__file__).resolve().parent.parent / "config" / "quality_tiers.yaml"


@dataclass(frozen=True)
class TierConfig:
    """Flat, validated configuration for a single quality tier."""

    name: str
    label: str
    requires_cuda: bool
    audio_sample_rate: int
    loudness_lufs: float
    voice: Dict[str, Any] = field(default_factory=dict)
    lip: Dict[str, Any] = field(default_factory=dict)
    render: Dict[str, Any] = field(default_factory=dict)
    raw: Dict[str, Any] = field(default_factory=dict)

    @property
    def voice_backend(self) -> str:
        return self.voice["backend"]

    @property
    def lip_backend(self) -> str:
        return self.lip["backend"]

    def summary(self) -> str:
        return (
            f"{self.label}: voice={self.voice_backend} "
            f"({self.audio_sample_rate} Hz), lip={self.lip_backend} "
            f"@ {self.lip.get('face_resolution', '?')}px, "
            f"restore={self.lip.get('face_restore', 'none')}, "
            f"cuda={'required' if self.requires_cuda else 'optional'}"
        )


def _merge_defaults(defaults: Dict[str, Any], tier: Dict[str, Any]) -> Dict[str, Any]:
    """Shallow-merge the top-level defaults, then deep-merge nested sections."""
    merged = copy.deepcopy(defaults)
    for key, value in tier.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            nested = copy.deepcopy(merged[key])
            nested.update(value)
            merged[key] = nested
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def load_tier(name: str, config_path: Path | str | None = None) -> TierConfig:
    """Load and validate a single tier by name."""
    if name not in VALID_TIERS:
        raise ValueError(
            f"Unknown tier {name!r}. Choose one of: {', '.join(VALID_TIERS)}"
        )

    path = Path(config_path) if config_path else _DEFAULT_CONFIG
    if not path.exists():
        raise FileNotFoundError(f"Quality tier config not found: {path}")

    data = yaml.safe_load(path.read_text())
    defaults = data.get("defaults", {})
    tiers = data.get("tiers", {})
    if name not in tiers:
        raise KeyError(f"Tier {name!r} missing from {path}")

    merged = _merge_defaults(defaults, tiers[name])

    _require_keys(merged, ["voice", "lip", "render"], name)
    if "backend" not in merged["voice"]:
        raise ValueError(f"Tier {name!r} voice section missing 'backend'")
    if "backend" not in merged["lip"]:
        raise ValueError(f"Tier {name!r} lip section missing 'backend'")

    return TierConfig(
        name=name,
        label=merged.get("label", name),
        requires_cuda=bool(merged.get("requires_cuda", False)),
        audio_sample_rate=int(merged.get("audio_sample_rate", 24000)),
        loudness_lufs=float(merged.get("loudness_lufs", -16.0)),
        voice=merged["voice"],
        lip=merged["lip"],
        render=merged["render"],
        raw=merged,
    )


def _require_keys(d: Dict[str, Any], keys, tier_name: str) -> None:
    missing = [k for k in keys if k not in d]
    if missing:
        raise ValueError(
            f"Tier {tier_name!r} is missing required sections: {', '.join(missing)}"
        )


def list_tiers(config_path: Path | str | None = None) -> Dict[str, TierConfig]:
    """Load every known tier (useful for `--list-tiers`)."""
    return {name: load_tier(name, config_path) for name in VALID_TIERS}
