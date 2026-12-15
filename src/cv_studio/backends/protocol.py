"""Backend-agnostic rendering protocol and measurement value types."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from cv_studio.core.document_models import CvDocument
from cv_studio.core.resources import ResourceResolver
from cv_studio.core.style_models import PaperFormat, StyleConfiguration

__all__ = [
    "DocumentBackend",
    "LayoutMeasurementReport",
    "RegionMeasurement",
    "RenderArtifacts",
    "ResolvedLayoutParameters",
    "WrapViolation",
]


@dataclass(frozen=True, slots=True)
class ResolvedLayoutParameters:
    """Candidate or solved layout parameters evaluated by a rendering backend."""

    paper_format: PaperFormat
    sidebar_width_percent: int
    spacing_scale: float
    font_scale: float
    level_font_scales: tuple[tuple[str, float], ...] = ()

    def level_scale(self, level_group: str) -> float:
        """Return the active per-level font multiplier (defaults to ``1.0``)."""
        for group_name, scale_value in self.level_font_scales:
            if group_name == level_group:
                return scale_value
        return 1.0

    def with_level_scale(
        self,
        level_group: str,
        scale_value: float,
    ) -> ResolvedLayoutParameters:
        """Return a copy with ``level_group`` font multiplier updated."""
        updated = {
            group_name: existing_scale
            for group_name, existing_scale in self.level_font_scales
        }
        updated[level_group] = scale_value
        sorted_pairs = tuple(sorted(updated.items()))
        return ResolvedLayoutParameters(
            paper_format=self.paper_format,
            sidebar_width_percent=self.sidebar_width_percent,
            spacing_scale=self.spacing_scale,
            font_scale=self.font_scale,
            level_font_scales=sorted_pairs,
        )

    def with_level_scales_dict(
        self,
        scales_by_level: dict[str, float],
    ) -> ResolvedLayoutParameters:
        """Return a copy with ``level_font_scales`` replaced from a dict."""
        filtered = tuple(
            sorted(
                (group_name, round(scale_value, 4))
                for group_name, scale_value in scales_by_level.items()
                if abs(scale_value - 1.0) > 1e-4
            )
        )
        return ResolvedLayoutParameters(
            paper_format=self.paper_format,
            sidebar_width_percent=self.sidebar_width_percent,
            spacing_scale=self.spacing_scale,
            font_scale=self.font_scale,
            level_font_scales=filtered,
        )


@dataclass(frozen=True, slots=True)
class WrapViolation:
    """Reports a ``no_wrap`` element whose single-line width exceeds container width."""

    element_key: str
    region_name: str
    level_group: str
    natural_width_points: float
    available_width_points: float

    @property
    def required_scale(self) -> float:
        """Compute the font-scale factor needed for this element to fit on one line."""
        if self.natural_width_points <= 0.0:
            return 1.0
        return min(1.0, self.available_width_points / self.natural_width_points)


@dataclass(frozen=True, slots=True)
class RegionMeasurement:
    """Exact rendered end position for a single layout region."""

    region_name: str
    page_number: int
    bottom_y_points: float
    top_offset_points: float
    usable_height_points: float

    @property
    def fill_ratio(self) -> float:
        """Compute continuous vertical fill relative to a single usable page."""
        consumed_points = (self.page_number - 1) * self.usable_height_points + (
            self.bottom_y_points - self.top_offset_points
        )
        return max(0.0, consumed_points / self.usable_height_points)

    def overflow_millimeters(self, target_pages: int) -> float:
        """Return vertical overflow past ``target_pages`` in millimeters."""
        target_capacity = float(target_pages)
        excess_ratio = self.fill_ratio - target_capacity
        if excess_ratio <= 0.0:
            return 0.0
        excess_points = excess_ratio * self.usable_height_points
        return excess_points / (72.0 / 25.4)


@dataclass(frozen=True, slots=True)
class LayoutMeasurementReport:
    """Aggregated region fill and wrap-violation data for a render pass."""

    region_measurements: dict[str, RegionMeasurement]
    total_page_count: int
    wrap_violations: tuple[WrapViolation, ...] = ()

    @property
    def bottleneck_fill_ratio(self) -> float:
        """Return the highest fill ratio across all measured regions."""
        if not self.region_measurements:
            return 0.0
        return max(
            measurement.fill_ratio for measurement in self.region_measurements.values()
        )

    @property
    def spread_ratio(self) -> float:
        """Return the difference between fullest and emptiest region fill ratios."""
        if len(self.region_measurements) <= 1:
            return 0.0
        ratios = [
            measurement.fill_ratio for measurement in self.region_measurements.values()
        ]
        return max(ratios) - min(ratios)


@dataclass(frozen=True, slots=True)
class RenderArtifacts:
    """Paths to output files generated by a backend render pass."""

    pdf_path: Path
    preview_png_paths: tuple[Path, ...]
    backend_source_path: Path | None = None


class DocumentBackend(Protocol):
    """Protocol implemented by concrete rendering backends (Typst, HTML, LaTeX)."""

    @property
    def backend_name(self) -> str:
        """Return the short lowercase identifier for this backend."""
        ...

    def supports_adjustable_sidebar(self, style: StyleConfiguration) -> bool:
        """Return True if the active preset uses an adjustable two-column split."""
        ...

    def measure_layout(
        self,
        document: CvDocument,
        style: StyleConfiguration,
        parameters: ResolvedLayoutParameters,
        prepared_images: dict[str, Path],
        resolver: ResourceResolver,
    ) -> LayoutMeasurementReport:
        """Measure exact page count, fill ratios, and ``no_wrap`` violations."""
        ...

    def render_outputs(
        self,
        document: CvDocument,
        style: StyleConfiguration,
        parameters: ResolvedLayoutParameters,
        prepared_images: dict[str, Path],
        resolver: ResourceResolver,
        output_directory: Path,
        output_stem: str,
        *,
        render_preview_pngs: bool = False,
        preview_ppi: int = 144,
    ) -> RenderArtifacts:
        """Compile final PDF output and optional PNG previews."""
        ...
