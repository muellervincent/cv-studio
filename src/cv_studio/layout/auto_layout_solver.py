"""Backend-agnostic multi-stage auto-layout optimization solver."""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

from cv_studio.backends.protocol import (
    DocumentBackend,
    LayoutMeasurementReport,
    ResolvedLayoutParameters,
)
from cv_studio.core.document_models import CvDocument
from cv_studio.core.resources import ResourceResolver
from cv_studio.core.style_models import StyleConfiguration, parse_paper_format

__all__ = ["AutoLayoutResult", "AutoLayoutSolver", "LayoutOverflowError"]


class LayoutOverflowError(RuntimeError):
    """Raised when ``overflow_policy`` is ``report_error`` and content overflows."""


@dataclass(frozen=True, slots=True)
class AutoLayoutResult:
    """Solved layout parameters, per-region fill telemetry, and solver diagnostics."""

    parameters: ResolvedLayoutParameters
    measurement_report: LayoutMeasurementReport
    iteration_count: int
    elapsed_milliseconds: float
    warnings: tuple[str, ...]


class AutoLayoutSolver:
    """Optimizes sidebar width, spacings, proportional fonts, and ``no_wrap`` rules."""

    def __init__(self, backend: DocumentBackend) -> None:
        """Initialize the solver against an arbitrary ``DocumentBackend``."""
        self._backend = backend

    def solve(
        self,
        document: CvDocument,
        style: StyleConfiguration,
        prepared_images: dict[str, Path],
        resolver: ResourceResolver,
    ) -> AutoLayoutResult:
        """Find optimal layout parameters for ``document`` and ``style``."""
        start_time = time.perf_counter()
        paper_format = parse_paper_format(style.paper)
        auto_config = style.auto_layout

        if not auto_config.enabled:
            fixed_params = ResolvedLayoutParameters(
                paper_format=paper_format,
                sidebar_width_percent=auto_config.sidebar_width_percent,
                spacing_scale=1.0,
                font_scale=1.0,
            )
            report = self._backend.measure_layout(
                document=document,
                style=style,
                parameters=fixed_params,
                prepared_images=prepared_images,
                resolver=resolver,
            )
            elapsed_ms = (time.perf_counter() - start_time) * 1000.0
            warnings = self._collect_warnings(
                report=report,
                target_pages=auto_config.target_pages,
                font_scale=1.0,
                minimum_font_scale=style.typography.minimum_font_scale,
            )
            if warnings and auto_config.overflow_policy == "report_error":
                raise LayoutOverflowError(" | ".join(warnings))
            return AutoLayoutResult(
                parameters=fixed_params,
                measurement_report=report,
                iteration_count=1,
                elapsed_milliseconds=elapsed_ms,
                warnings=warnings,
            )

        iteration_count = 0
        target_ceiling = (
            float(auto_config.target_pages - 1) + auto_config.fill_target_max
        )
        target_floor = float(auto_config.target_pages - 1) + auto_config.fill_target_min

        # Stage 1: Evaluate sidebar width candidates at baseline scales (1.0, 1.0).
        candidate_widths = self._candidate_sidebar_widths(style)
        best_params = ResolvedLayoutParameters(
            paper_format=paper_format,
            sidebar_width_percent=candidate_widths[0],
            spacing_scale=1.0,
            font_scale=1.0,
        )
        best_report = LayoutMeasurementReport(
            region_measurements={}, total_page_count=1
        )
        best_score = (10_000, float("inf"), float("inf"))

        for width_percent in candidate_widths:
            iteration_count += 1
            candidate_params = ResolvedLayoutParameters(
                paper_format=paper_format,
                sidebar_width_percent=width_percent,
                spacing_scale=1.0,
                font_scale=1.0,
            )
            report = self._backend.measure_layout(
                document=document,
                style=style,
                parameters=candidate_params,
                prepared_images=prepared_images,
                resolver=resolver,
            )
            score = (
                len(report.wrap_violations),
                report.bottleneck_fill_ratio,
                report.spread_ratio,
            )
            if score < best_score:
                best_score = score
                best_params = candidate_params
                best_report = report

        best_params, best_report, wrap_iters = self._resolve_no_wrap(
            document=document,
            style=style,
            candidate_widths=candidate_widths,
            current_params=best_params,
            current_report=best_report,
            target_pages=auto_config.target_pages,
            prepared_images=prepared_images,
            resolver=resolver,
        )
        iteration_count += wrap_iters

        # Stage 2: Overflow compression (spacings first, then proportional font scale).
        if not self._fits_within(best_report, auto_config.target_pages, target_ceiling):
            if auto_config.scale_spacings:
                best_params, best_report, space_iters = self._binary_search_spacing(
                    document=document,
                    style=style,
                    base_params=best_params,
                    low=style.spacing.minimum_spacing_scale,
                    high=1.0,
                    target_pages=auto_config.target_pages,
                    target_ceiling=target_ceiling,
                    prepared_images=prepared_images,
                    resolver=resolver,
                )
                iteration_count += space_iters

            if (
                not self._fits_within(
                    best_report,
                    auto_config.target_pages,
                    target_ceiling,
                )
                and auto_config.scale_fonts
            ):
                min_font_scale = style.typography.minimum_font_scale
                best_params, best_report, font_iters = self._binary_search_font_scale(
                    document=document,
                    style=style,
                    base_params=best_params,
                    low=min_font_scale,
                    high=1.0,
                    target_pages=auto_config.target_pages,
                    target_ceiling=target_ceiling,
                    prepared_images=prepared_images,
                    resolver=resolver,
                )
                iteration_count += font_iters

                best_params, best_report, wrap_iters = self._resolve_no_wrap(
                    document=document,
                    style=style,
                    candidate_widths=candidate_widths,
                    current_params=best_params,
                    current_report=best_report,
                    target_pages=auto_config.target_pages,
                    prepared_images=prepared_images,
                    resolver=resolver,
                )
                iteration_count += wrap_iters

                if (
                    not self._fits_within(
                        best_report,
                        auto_config.target_pages,
                        target_ceiling,
                    )
                    and auto_config.overflow_policy == "force_fit"
                ):
                    best_params, best_report, force_iters = (
                        self._binary_search_font_scale(
                            document=document,
                            style=style,
                            base_params=best_params,
                            low=0.55,
                            high=min_font_scale,
                            target_pages=auto_config.target_pages,
                            target_ceiling=target_ceiling,
                            prepared_images=prepared_images,
                            resolver=resolver,
                        )
                    )
                    iteration_count += force_iters

        # Stage 3: Bidirectional page-filling expansion when under target_floor.
        elif (
            auto_config.fit_mode == "fill_page"
            and best_report.total_page_count <= auto_config.target_pages
            and best_report.bottleneck_fill_ratio < target_floor
        ):
            if auto_config.scale_spacings:
                pre_boost_cap = (
                    min(style.spacing.maximum_spacing_scale, 1.18)
                    if auto_config.scale_fonts
                    else style.spacing.maximum_spacing_scale
                )
                if pre_boost_cap > best_params.spacing_scale:
                    best_params, best_report, boost_iters = self._binary_search_spacing(
                        document=document,
                        style=style,
                        base_params=best_params,
                        low=best_params.spacing_scale,
                        high=pre_boost_cap,
                        target_pages=auto_config.target_pages,
                        target_ceiling=target_ceiling,
                        prepared_images=prepared_images,
                        resolver=resolver,
                    )
                    iteration_count += boost_iters

            if (
                auto_config.scale_fonts
                and best_report.bottleneck_fill_ratio < target_floor
                and style.typography.maximum_font_scale > best_params.font_scale
            ):
                best_params, best_report, grow_iters = self._binary_search_font_scale(
                    document=document,
                    style=style,
                    base_params=best_params,
                    low=best_params.font_scale,
                    high=style.typography.maximum_font_scale,
                    target_pages=auto_config.target_pages,
                    target_ceiling=target_ceiling,
                    prepared_images=prepared_images,
                    resolver=resolver,
                )
                iteration_count += grow_iters

                best_params, best_report, wrap_iters = self._resolve_no_wrap(
                    document=document,
                    style=style,
                    candidate_widths=candidate_widths,
                    current_params=best_params,
                    current_report=best_report,
                    target_pages=auto_config.target_pages,
                    prepared_images=prepared_images,
                    resolver=resolver,
                )
                iteration_count += wrap_iters

                # If resolving no_wrap widened a column and slightly spilled, trim font.
                if not self._fits_within(
                    best_report,
                    auto_config.target_pages,
                    target_ceiling,
                ):
                    best_params, best_report, trim_iters = (
                        self._binary_search_font_scale(
                            document=document,
                            style=style,
                            base_params=best_params,
                            low=1.0,
                            high=best_params.font_scale,
                            target_pages=auto_config.target_pages,
                            target_ceiling=target_ceiling,
                            prepared_images=prepared_images,
                            resolver=resolver,
                        )
                    )
                    iteration_count += trim_iters

            if (
                auto_config.scale_spacings
                and best_report.bottleneck_fill_ratio < target_floor
                and style.spacing.maximum_spacing_scale > best_params.spacing_scale
            ):
                best_params, best_report, fill_space_iters = (
                    self._binary_search_spacing(
                        document=document,
                        style=style,
                        base_params=best_params,
                        low=best_params.spacing_scale,
                        high=style.spacing.maximum_spacing_scale,
                        target_pages=auto_config.target_pages,
                        target_ceiling=target_ceiling,
                        prepared_images=prepared_images,
                        resolver=resolver,
                    )
                )
                iteration_count += fill_space_iters

        if len(candidate_widths) > 1 and self._fits_within(
            best_report,
            auto_config.target_pages,
            target_ceiling,
        ):
            best_params, best_report, refine_iters = self._refine_sidebar_balance(
                document=document,
                style=style,
                candidate_widths=candidate_widths,
                current_params=best_params,
                current_report=best_report,
                target_pages=auto_config.target_pages,
                target_ceiling=target_ceiling,
                prepared_images=prepared_images,
                resolver=resolver,
            )
            iteration_count += refine_iters

        elapsed_ms = (time.perf_counter() - start_time) * 1000.0
        warnings = self._collect_warnings(
            report=best_report,
            target_pages=auto_config.target_pages,
            font_scale=best_params.font_scale,
            minimum_font_scale=style.typography.minimum_font_scale,
        )
        if warnings and auto_config.overflow_policy == "report_error":
            overflow_only = [
                warning
                for warning in warnings
                if "exceeds" in warning or "dropped below" in warning
            ]
            if overflow_only:
                raise LayoutOverflowError(" | ".join(overflow_only))

        return AutoLayoutResult(
            parameters=best_params,
            measurement_report=best_report,
            iteration_count=iteration_count,
            elapsed_milliseconds=elapsed_ms,
            warnings=warnings,
        )

    def _candidate_sidebar_widths(self, style: StyleConfiguration) -> list[int]:
        """Return candidate sidebar percentages to evaluate."""
        auto_config = style.auto_layout
        if (
            auto_config.sidebar_width_mode == "fixed"
            or not self._backend.supports_adjustable_sidebar(style)
        ):
            return [auto_config.sidebar_width_percent]

        return list(
            range(
                auto_config.sidebar_width_min_percent,
                auto_config.sidebar_width_max_percent + 1,
                auto_config.sidebar_width_step_percent,
            )
        )

    def _fits_within(
        self,
        report: LayoutMeasurementReport,
        target_pages: int,
        target_ceiling: float,
    ) -> bool:
        """Return True if rendered regions fit within target pages and fill ceiling."""
        return (
            report.total_page_count <= target_pages
            and report.bottleneck_fill_ratio <= target_ceiling
        )

    def _resolve_no_wrap(
        self,
        document: CvDocument,
        style: StyleConfiguration,
        candidate_widths: list[int],
        current_params: ResolvedLayoutParameters,
        current_report: LayoutMeasurementReport,
        target_pages: int,
        prepared_images: dict[str, Path],
        resolver: ResourceResolver,
    ) -> tuple[ResolvedLayoutParameters, LayoutMeasurementReport, int]:
        """Resolve ``no_wrap`` violations by widening region or shrinking level."""
        if not current_report.wrap_violations:
            return current_params, current_report, 0

        strategy = style.auto_layout.no_wrap_strategy
        best_params = current_params
        best_report = current_report
        iterations = 0

        # Step A: Widen the violating region within allowed sidebar bounds if permitted.
        if (
            strategy in ("widen_region_then_shrink_level", "widen_region_only")
            and len(candidate_widths) > 1
        ):
            best_score = (
                len(best_report.wrap_violations),
                0 if best_report.total_page_count <= target_pages else 1,
                best_report.bottleneck_fill_ratio,
                best_report.spread_ratio,
            )
            for width_percent in candidate_widths:
                if width_percent == current_params.sidebar_width_percent:
                    continue
                iterations += 1
                candidate_params = ResolvedLayoutParameters(
                    paper_format=current_params.paper_format,
                    sidebar_width_percent=width_percent,
                    spacing_scale=current_params.spacing_scale,
                    font_scale=current_params.font_scale,
                    level_font_scales=current_params.level_font_scales,
                )
                report = self._backend.measure_layout(
                    document=document,
                    style=style,
                    parameters=candidate_params,
                    prepared_images=prepared_images,
                    resolver=resolver,
                )
                score = (
                    len(report.wrap_violations),
                    0 if report.total_page_count <= target_pages else 1,
                    report.bottleneck_fill_ratio,
                    report.spread_ratio,
                )
                if score < best_score:
                    best_score = score
                    best_params = candidate_params
                    best_report = report

        # Step B: Uniformly shrink every element of offending level_groups.
        if (
            best_report.wrap_violations
            and strategy != "widen_region_only"
            and style.auto_layout.scale_fonts
        ):
            scales_by_level = dict(best_params.level_font_scales)
            for _ in range(3):
                if not best_report.wrap_violations:
                    break
                grouped_scales: dict[str, list[float]] = {}
                for violation in best_report.wrap_violations:
                    grouped_scales.setdefault(violation.level_group, []).append(
                        violation.required_scale
                    )

                changed = False
                for level_group, required_scales in grouped_scales.items():
                    current_level_scale = scales_by_level.get(level_group, 1.0)
                    next_level_scale = max(
                        0.55,
                        current_level_scale * min(required_scales) * 0.988,
                    )
                    if next_level_scale < current_level_scale - 1e-4:
                        scales_by_level[level_group] = next_level_scale
                        changed = True

                if not changed:
                    break

                iterations += 1
                best_params = best_params.with_level_scales_dict(scales_by_level)
                best_report = self._backend.measure_layout(
                    document=document,
                    style=style,
                    parameters=best_params,
                    prepared_images=prepared_images,
                    resolver=resolver,
                )

        return best_params, best_report, iterations

    def _binary_search_spacing(
        self,
        document: CvDocument,
        style: StyleConfiguration,
        base_params: ResolvedLayoutParameters,
        low: float,
        high: float,
        target_pages: int,
        target_ceiling: float,
        prepared_images: dict[str, Path],
        resolver: ResourceResolver,
    ) -> tuple[ResolvedLayoutParameters, LayoutMeasurementReport, int]:
        """Binary-search the highest ``spacing_scale`` in ``[low, high]`` that fits."""
        iterations = 1
        low_params = ResolvedLayoutParameters(
            paper_format=base_params.paper_format,
            sidebar_width_percent=base_params.sidebar_width_percent,
            spacing_scale=low,
            font_scale=base_params.font_scale,
            level_font_scales=base_params.level_font_scales,
        )
        best_params = low_params
        best_report = self._backend.measure_layout(
            document=document,
            style=style,
            parameters=low_params,
            prepared_images=prepared_images,
            resolver=resolver,
        )
        if not self._fits_within(best_report, target_pages, target_ceiling):
            return best_params, best_report, iterations

        search_low = low
        search_high = high
        for _ in range(style.auto_layout.binary_search_steps):
            midpoint = (search_low + search_high) / 2.0
            iterations += 1
            candidate_params = ResolvedLayoutParameters(
                paper_format=base_params.paper_format,
                sidebar_width_percent=base_params.sidebar_width_percent,
                spacing_scale=midpoint,
                font_scale=base_params.font_scale,
                level_font_scales=base_params.level_font_scales,
            )
            report = self._backend.measure_layout(
                document=document,
                style=style,
                parameters=candidate_params,
                prepared_images=prepared_images,
                resolver=resolver,
            )
            if self._fits_within(report, target_pages, target_ceiling):
                best_params = candidate_params
                best_report = report
                search_low = midpoint
            else:
                search_high = midpoint

        return best_params, best_report, iterations

    def _binary_search_font_scale(
        self,
        document: CvDocument,
        style: StyleConfiguration,
        base_params: ResolvedLayoutParameters,
        low: float,
        high: float,
        target_pages: int,
        target_ceiling: float,
        prepared_images: dict[str, Path],
        resolver: ResourceResolver,
    ) -> tuple[ResolvedLayoutParameters, LayoutMeasurementReport, int]:
        """Binary-search the largest proportional ``font_scale`` in ``[low, high]``."""
        iterations = 1
        low_params = ResolvedLayoutParameters(
            paper_format=base_params.paper_format,
            sidebar_width_percent=base_params.sidebar_width_percent,
            spacing_scale=base_params.spacing_scale,
            font_scale=low,
            level_font_scales=base_params.level_font_scales,
        )
        best_params = low_params
        best_report = self._backend.measure_layout(
            document=document,
            style=style,
            parameters=low_params,
            prepared_images=prepared_images,
            resolver=resolver,
        )
        if not self._fits_within(best_report, target_pages, target_ceiling):
            return best_params, best_report, iterations

        search_low = low
        search_high = high
        for _ in range(style.auto_layout.binary_search_steps):
            midpoint = (search_low + search_high) / 2.0
            iterations += 1
            candidate_params = ResolvedLayoutParameters(
                paper_format=base_params.paper_format,
                sidebar_width_percent=base_params.sidebar_width_percent,
                spacing_scale=base_params.spacing_scale,
                font_scale=midpoint,
                level_font_scales=base_params.level_font_scales,
            )
            report = self._backend.measure_layout(
                document=document,
                style=style,
                parameters=candidate_params,
                prepared_images=prepared_images,
                resolver=resolver,
            )
            if self._fits_within(report, target_pages, target_ceiling):
                best_params = candidate_params
                best_report = report
                search_low = midpoint
            else:
                search_high = midpoint

        return best_params, best_report, iterations

    def _refine_sidebar_balance(
        self,
        document: CvDocument,
        style: StyleConfiguration,
        candidate_widths: list[int],
        current_params: ResolvedLayoutParameters,
        current_report: LayoutMeasurementReport,
        target_pages: int,
        target_ceiling: float,
        prepared_images: dict[str, Path],
        resolver: ResourceResolver,
    ) -> tuple[ResolvedLayoutParameters, LayoutMeasurementReport, int]:
        """Fine-tune sidebar width at solved scales to balance column fill."""
        best_params = current_params
        best_report = current_report
        iterations = 0
        current_violations = len(current_report.wrap_violations)

        for width_percent in candidate_widths[::2]:
            if width_percent == current_params.sidebar_width_percent:
                continue
            iterations += 1
            candidate_params = ResolvedLayoutParameters(
                paper_format=current_params.paper_format,
                sidebar_width_percent=width_percent,
                spacing_scale=current_params.spacing_scale,
                font_scale=current_params.font_scale,
                level_font_scales=current_params.level_font_scales,
            )
            report = self._backend.measure_layout(
                document=document,
                style=style,
                parameters=candidate_params,
                prepared_images=prepared_images,
                resolver=resolver,
            )
            if (
                self._fits_within(report, target_pages, target_ceiling)
                and len(report.wrap_violations) <= current_violations
                and report.spread_ratio < best_report.spread_ratio
            ):
                best_params = candidate_params
                best_report = report
                current_violations = len(report.wrap_violations)

        return best_params, best_report, iterations

    def _collect_warnings(
        self,
        report: LayoutMeasurementReport,
        target_pages: int,
        font_scale: float,
        minimum_font_scale: float,
    ) -> tuple[str, ...]:
        """Generate human-readable overflow, readability, and wrap diagnostics."""
        warnings: list[str] = []
        if font_scale < minimum_font_scale - 1e-4:
            warnings.append(
                f"Forced font scale ({font_scale:.3f}x) dropped below configured "
                f"readability floor ({minimum_font_scale:.3f}x)."
            )

        for region_name, measurement in report.region_measurements.items():
            overflow_mm = measurement.overflow_millimeters(target_pages)
            if overflow_mm > 0.2 or measurement.page_number > target_pages:
                estimated_lines = max(1, round(overflow_mm / 4.2))
                warnings.append(
                    f"Region '{region_name}' exceeds {target_pages} page(s) by "
                    f"+{overflow_mm:.1f} mm (~{estimated_lines} lines, "
                    f"pages={measurement.page_number})."
                )

        for violation in report.wrap_violations:
            warnings.append(
                f"no_wrap constraint on '{violation.element_key}' "
                f"({violation.level_group}) exceeds width "
                f"({violation.natural_width_points:.1f}pt > "
                f"{violation.available_width_points:.1f}pt)."
            )

        return tuple(warnings)
