"""Backend-agnostic layout solver exports."""

from __future__ import annotations

from cv_studio.layout.auto_layout_solver import (
    AutoLayoutResult,
    AutoLayoutSolver,
    LayoutOverflowError,
)

__all__ = ["AutoLayoutResult", "AutoLayoutSolver", "LayoutOverflowError"]
