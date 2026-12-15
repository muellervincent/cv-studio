"""Rendering backend protocols and concrete renderer implementations."""

from __future__ import annotations

from cv_studio.backends.protocol import (
    DocumentBackend,
    LayoutMeasurementReport,
    RegionMeasurement,
    RenderArtifacts,
    ResolvedLayoutParameters,
    WrapViolation,
)
from cv_studio.backends.typst_backend import TypstBackend

__all__ = [
    "DocumentBackend",
    "LayoutMeasurementReport",
    "RegionMeasurement",
    "RenderArtifacts",
    "ResolvedLayoutParameters",
    "TypstBackend",
    "WrapViolation",
]
