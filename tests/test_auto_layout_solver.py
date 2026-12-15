"""Tests verifying backend-agnostic multi-stage AutoLayoutSolver behavior."""

from __future__ import annotations

from pathlib import Path

import pytest

from cv_studio.backends.protocol import (
    LayoutMeasurementReport,
    RegionMeasurement,
    RenderArtifacts,
    ResolvedLayoutParameters,
    WrapViolation,
)
from cv_studio.core.document_models import CvDocument, GenericBlock, HeadingElement
from cv_studio.core.resources import ResourceResolver
from cv_studio.core.style_models import StyleConfiguration
from cv_studio.layout.auto_layout_solver import AutoLayoutSolver, LayoutOverflowError


class _MockBackend:
    """Deterministic mock backend simulating two-column layout fill physics."""

    def __init__(
        self,
        base_main_fill: float,
        base_sidebar_fill: float,
        *,
        heading_2_natural_width: float = 0.0,
    ) -> None:
        self._base_main_fill = base_main_fill
        self._base_sidebar_fill = base_sidebar_fill
        self._heading_2_natural_width = heading_2_natural_width

    @property
    def backend_name(self) -> str:
        return "mock"

    def supports_adjustable_sidebar(self, style: StyleConfiguration) -> bool:
        return style.layout_preset == "sidebar-modern"

    def measure_layout(
        self,
        document: CvDocument,
        style: StyleConfiguration,
        parameters: ResolvedLayoutParameters,
        prepared_images: dict[str, Path],
        resolver: ResourceResolver,
    ) -> LayoutMeasurementReport:
        _ = (document, style, prepared_images, resolver)
        width_delta = (parameters.sidebar_width_percent - 34) / 100.0
        scale_factor = (parameters.font_scale**1.3) * (parameters.spacing_scale**0.45)

        main_fill = max(0.2, (self._base_main_fill + width_delta * 1.4) * scale_factor)
        sidebar_fill = max(
            0.2, (self._base_sidebar_fill - width_delta * 1.4) * scale_factor
        )

        usable_height = 700.0
        main_pages = max(1, int(main_fill) + (1 if main_fill > 1.0 else 0))
        sidebar_pages = max(1, int(sidebar_fill) + (1 if sidebar_fill > 1.0 else 0))
        if main_fill <= 1.0:
            main_pages = 1
        if sidebar_fill <= 1.0:
            sidebar_pages = 1

        measurements = {
            "main": RegionMeasurement(
                region_name="main",
                page_number=main_pages,
                bottom_y_points=(main_fill - (main_pages - 1)) * usable_height + 20.0,
                top_offset_points=20.0,
                usable_height_points=usable_height,
            ),
            "sidebar": RegionMeasurement(
                region_name="sidebar",
                page_number=sidebar_pages,
                bottom_y_points=(sidebar_fill - (sidebar_pages - 1)) * usable_height
                + 20.0,
                top_offset_points=20.0,
                usable_height_points=usable_height,
            ),
        }
        wrap_violations: tuple[WrapViolation, ...] = ()
        if self._heading_2_natural_width > 0.0:
            available_sidebar = parameters.sidebar_width_percent * 5.0
            effective_natural = (
                self._heading_2_natural_width
                * parameters.font_scale
                * parameters.level_scale("heading_2")
            )
            if effective_natural > available_sidebar + 0.5:
                wrap_violations = (
                    WrapViolation(
                        element_key="sidebar.interests.0",
                        region_name="sidebar",
                        level_group="heading_2",
                        natural_width_points=effective_natural,
                        available_width_points=available_sidebar,
                    ),
                )

        return LayoutMeasurementReport(
            region_measurements=measurements,
            total_page_count=max(main_pages, sidebar_pages),
            wrap_violations=wrap_violations,
        )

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
        raise NotImplementedError


def _sample_document() -> CvDocument:
    return CvDocument(
        language="de",
        regions={
            "main": [
                GenericBlock(
                    id="h1",
                    elements=[HeadingElement(level=1, text="Test")],
                )
            ]
        },
    )


def test_solver_optimizes_sidebar_width_before_shrinking_fonts(tmp_path: Path) -> None:
    """Stage 1 widens or narrows sidebar to fit without compressing fonts."""
    backend = _MockBackend(base_main_fill=1.02, base_sidebar_fill=0.80)
    solver = AutoLayoutSolver(backend=backend)
    style = StyleConfiguration()
    resolver = ResourceResolver(project_directory=tmp_path)

    result = solver.solve(_sample_document(), style, {}, resolver)
    assert result.parameters.sidebar_width_percent < 34
    assert result.parameters.font_scale == 1.0
    assert result.measurement_report.total_page_count == 1


def test_solver_scales_fonts_proportionally_when_spacing_insufficient(
    tmp_path: Path,
) -> None:
    """Stage 3 proportionally scales fonts down to fit single target page."""
    backend = _MockBackend(base_main_fill=1.28, base_sidebar_fill=1.18)
    solver = AutoLayoutSolver(backend=backend)
    style = StyleConfiguration()
    resolver = ResourceResolver(project_directory=tmp_path)

    result = solver.solve(_sample_document(), style, {}, resolver)
    assert result.parameters.spacing_scale == style.spacing.minimum_spacing_scale
    assert result.parameters.font_scale < 1.0
    assert result.measurement_report.total_page_count == 1


def test_solver_report_error_overflow_policy_raises(tmp_path: Path) -> None:
    """Stage 4 raises LayoutOverflowError under strict report_error policy."""
    backend = _MockBackend(base_main_fill=1.95, base_sidebar_fill=1.70)
    solver = AutoLayoutSolver(backend=backend)
    style = StyleConfiguration.model_validate(
        {"auto_layout": {"overflow_policy": "report_error"}}
    )
    resolver = ResourceResolver(project_directory=tmp_path)

    with pytest.raises(LayoutOverflowError):
        solver.solve(_sample_document(), style, {}, resolver)


def test_solver_fill_page_grows_fonts_and_spacings_on_underfilled_page(
    tmp_path: Path,
) -> None:
    """Stage 3 scales fonts and spacings up to fill an underfilled page."""
    backend = _MockBackend(base_main_fill=0.68, base_sidebar_fill=0.66)
    solver = AutoLayoutSolver(backend=backend)
    style = StyleConfiguration.model_validate(
        {
            "auto_layout": {
                "fit_mode": "fill_page",
                "fill_target_min": 0.92,
                "fill_target_max": 0.985,
            }
        }
    )
    resolver = ResourceResolver(project_directory=tmp_path)

    result = solver.solve(_sample_document(), style, {}, resolver)
    assert result.parameters.font_scale > 1.0
    assert result.parameters.spacing_scale > 1.0
    assert result.measurement_report.bottleneck_fill_ratio >= 0.90
    assert result.measurement_report.total_page_count == 1


def test_solver_respects_scale_spacings_false(tmp_path: Path) -> None:
    """Disabling spacing scaling preserves spacing_scale=1.0 while scaling fonts."""
    backend = _MockBackend(base_main_fill=1.18, base_sidebar_fill=1.05)
    solver = AutoLayoutSolver(backend=backend)
    style = StyleConfiguration.model_validate(
        {"auto_layout": {"scale_spacings": False, "scale_fonts": True}}
    )
    resolver = ResourceResolver(project_directory=tmp_path)

    result = solver.solve(_sample_document(), style, {}, resolver)
    assert result.parameters.spacing_scale == 1.0
    assert result.parameters.font_scale < 1.0
    assert result.measurement_report.total_page_count == 1


def test_solver_resolves_no_wrap_by_widening_then_shrinking_level(
    tmp_path: Path,
) -> None:
    """no_wrap first widens sidebar, or shrinks offending level when fixed."""
    backend = _MockBackend(
        base_main_fill=0.80,
        base_sidebar_fill=0.78,
        heading_2_natural_width=182.0,
    )
    solver = AutoLayoutSolver(backend=backend)
    resolver = ResourceResolver(project_directory=tmp_path)

    widen_style = StyleConfiguration.model_validate(
        {
            "auto_layout": {
                "fit_mode": "shrink_only",
                "sidebar_width_mode": "auto",
                "sidebar_width_min_percent": 30,
                "sidebar_width_max_percent": 38,
            }
        }
    )
    widened_result = solver.solve(_sample_document(), widen_style, {}, resolver)
    assert widened_result.parameters.sidebar_width_percent >= 37
    assert widened_result.parameters.level_scale("heading_2") == 1.0
    assert not widened_result.measurement_report.wrap_violations

    shrink_style = StyleConfiguration.model_validate(
        {
            "auto_layout": {
                "fit_mode": "shrink_only",
                "sidebar_width_mode": "fixed",
                "sidebar_width_percent": 32,
                "no_wrap_strategy": "shrink_level_only",
            }
        }
    )
    shrunk_result = solver.solve(_sample_document(), shrink_style, {}, resolver)
    assert shrunk_result.parameters.level_scale("heading_2") < 1.0
    assert not shrunk_result.measurement_report.wrap_violations
