"""LipSync Studio — local voice-clone + lip-regeneration pipeline.

A modular, tier-driven pipeline that:
  1. clones a voice from a reference clip and synthesizes new speech (audio 2),
  2. regenerates a talking face to match that speech, and
  3. assembles the result for DaVinci Resolve.

See README.md for architecture and setup.
"""

__version__ = "1.0.0"
