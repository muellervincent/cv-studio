"""Generic block-based CV engine with multi-backend rendering and auto-layout."""

from __future__ import annotations

from cv_studio.cli.application import run_cli
from cv_studio.engine import BuildOutcome, BuildRequest, CheckReport, CvStudioEngine

__all__ = [
    "BuildOutcome",
    "BuildRequest",
    "CheckReport",
    "CvStudioEngine",
    "run_cli",
]
