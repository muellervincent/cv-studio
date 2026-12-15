"""Standard-library argparse command-line interface for cv-studio."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from watchfiles import watch

from cv_studio.core.loader import export_json_schemas
from cv_studio.engine import BuildOutcome, BuildRequest, CvStudioEngine

__all__ = ["create_argument_parser", "run_cli"]


def _print_build_summary(outcome: BuildOutcome) -> None:
    """Print an aligned plain-text telemetry summary for a completed build.

    Args:
        outcome: Completed build outcome returned by ``CvStudioEngine.build``.
    """
    solver_result = outcome.solver_result
    parameters = solver_result.parameters
    typography = outcome.style.typography

    effective_heading_1_points = typography.scale_size(
        typography.heading_1.size_points,
        parameters.font_scale,
        is_heading=True,
    )
    effective_body_points = typography.scale_size(
        typography.body_size_points,
        parameters.font_scale,
    )

    telemetry_rows: list[tuple[str, str]] = [
        ("Paper", parameters.paper_format.name),
        ("Preset", outcome.style.layout_preset),
        ("Fit Mode", outcome.style.auto_layout.fit_mode),
        ("Fonts", ", ".join(typography.font_families)),
    ]
    if "sidebar" in solver_result.measurement_report.region_measurements:
        telemetry_rows.append(("Sidebar Width", f"{parameters.sidebar_width_percent}%"))
    telemetry_rows.append(("Spacing Scale", f"{parameters.spacing_scale:.3f}x"))
    telemetry_rows.append(
        (
            "Font Scale",
            (
                f"{parameters.font_scale:.3f}x "
                f"(H1={effective_heading_1_points:.2f}pt, "
                f"body={effective_body_points:.2f}pt)"
            ),
        )
    )
    if parameters.level_font_scales:
        level_summary = ", ".join(
            f"{level_name}={scale_factor:.3f}x"
            for level_name, scale_factor in parameters.level_font_scales
        )
        telemetry_rows.append(("Level Scales", level_summary))

    fill_parts = [
        f"{region_name}: {measurement.fill_ratio * 100:.1f}% "
        f"(p.{measurement.page_number})"
        for region_name, measurement in (
            solver_result.measurement_report.region_measurements.items()
        )
    ]
    telemetry_rows.append(("Region Fill", " | ".join(fill_parts)))
    telemetry_rows.append(
        (
            "Solver",
            (
                f"{solver_result.iteration_count} iterations in "
                f"{solver_result.elapsed_milliseconds:.1f} ms"
            ),
        )
    )
    telemetry_rows.append(("PDF", str(outcome.artifacts.pdf_path)))
    if outcome.artifacts.preview_png_paths:
        telemetry_rows.append(
            (
                "Preview PNG",
                ", ".join(
                    str(preview_path)
                    for preview_path in outcome.artifacts.preview_png_paths
                ),
            )
        )

    label_width = max(len(label) for label, _value in telemetry_rows)
    print("cv-studio Build Telemetry")
    for label, value in telemetry_rows:
        print(f"  {label.ljust(label_width)}  {value}")

    for warning in solver_result.warnings:
        print(f"Warning: {warning}", file=sys.stderr)


def _add_shared_document_arguments(subparser: argparse.ArgumentParser) -> None:
    """Register common CV document, style, mapping, and variant options.

    Args:
        subparser: Subcommand parser receiving the shared arguments.
    """
    subparser.add_argument(
        "cv_yaml",
        type=Path,
        help="Path to CV YAML file.",
    )
    subparser.add_argument(
        "-s",
        "--style",
        type=Path,
        default=None,
        help="Optional style override YAML.",
    )
    subparser.add_argument(
        "-m",
        "--mapping",
        type=Path,
        default=None,
        help="Optional block-ID-to-region mapping YAML for flat 'blocks' CVs.",
    )
    subparser.add_argument(
        "--preset",
        type=str,
        default=None,
        help="Built-in layout preset override.",
    )
    subparser.add_argument(
        "--paper",
        type=str,
        default=None,
        help="Paper format (a4, us-letter, a5, WxH).",
    )
    subparser.add_argument(
        "--profile",
        type=str,
        default=None,
        help="Named CV profile to apply.",
    )


def _handle_build_command(parsed_arguments: argparse.Namespace) -> int:
    """Execute the ``build`` subcommand.

    Args:
        parsed_arguments: Parsed CLI namespace for the ``build`` subcommand.

    Returns:
        Process exit status code (``0`` on success).
    """
    engine = CvStudioEngine()
    request = BuildRequest(
        cv_yaml_path=parsed_arguments.cv_yaml,
        style_yaml_path=parsed_arguments.style,
        mapping_yaml_path=parsed_arguments.mapping,
        preset_override=parsed_arguments.preset,
        paper_override=parsed_arguments.paper,
        profile_name=parsed_arguments.profile,
        backend_name=parsed_arguments.backend,
        output_directory=parsed_arguments.output_dir,
        output_stem=parsed_arguments.output_name,
        render_preview_pngs=parsed_arguments.preview_png,
        debug_overlay=parsed_arguments.debug,
        hide_images=parsed_arguments.hide_images,
        show_symbols=parsed_arguments.show_symbols,
        fit_mode=parsed_arguments.fit_mode,
        scale_spacings=parsed_arguments.scale_spacings,
        scale_fonts=parsed_arguments.scale_fonts,
    )
    outcome = engine.build(request)
    _print_build_summary(outcome)
    return 0


def _handle_watch_command(parsed_arguments: argparse.Namespace) -> int:
    """Execute the ``watch`` subcommand for live rebuilds on file saves.

    Args:
        parsed_arguments: Parsed CLI namespace for the ``watch`` subcommand.

    Returns:
        Process exit status code (``0`` on clean interruption).
    """
    engine = CvStudioEngine()
    request = BuildRequest(
        cv_yaml_path=parsed_arguments.cv_yaml,
        style_yaml_path=parsed_arguments.style,
        mapping_yaml_path=parsed_arguments.mapping,
        preset_override=parsed_arguments.preset,
        paper_override=parsed_arguments.paper,
        profile_name=parsed_arguments.profile,
        output_stem=parsed_arguments.output_name,
        render_preview_pngs=parsed_arguments.preview_png,
    )

    def _run_single_build() -> None:
        try:
            outcome = engine.build(request)
            _print_build_summary(outcome)
        except Exception as error:  # noqa: BLE001
            print(f"Build failed: {error}", file=sys.stderr)

    _run_single_build()
    watch_paths: list[Path] = [parsed_arguments.cv_yaml.resolve().parent]
    for extra_path in (parsed_arguments.style, parsed_arguments.mapping):
        if extra_path is not None:
            resolved_parent = extra_path.resolve().parent
            if resolved_parent not in watch_paths:
                watch_paths.append(resolved_parent)

    print("Watching for changes... Press Ctrl+C to stop.")
    try:
        for _changes in watch(*watch_paths):
            _run_single_build()
    except KeyboardInterrupt:
        print("\nStopped watching.")
    return 0


def _handle_check_command(parsed_arguments: argparse.Namespace) -> int:
    """Execute the ``check`` subcommand to validate schema, resources, and layout.

    Args:
        parsed_arguments: Parsed CLI namespace for the ``check`` subcommand.

    Returns:
        ``0`` if validation passes, ``1`` if any errors are reported.
    """
    engine = CvStudioEngine()
    report = engine.check(
        BuildRequest(
            cv_yaml_path=parsed_arguments.cv_yaml,
            style_yaml_path=parsed_arguments.style,
            mapping_yaml_path=parsed_arguments.mapping,
            preset_override=parsed_arguments.preset,
            paper_override=parsed_arguments.paper,
            profile_name=parsed_arguments.profile,
        )
    )

    for warning in report.warnings:
        print(f"Warning: {warning}", file=sys.stderr)

    if not report.is_valid:
        for error in report.errors:
            print(f"Error: {error}", file=sys.stderr)
        return 1

    print("Check passed: schema, resources, and layout OK.")
    return 0


def _handle_schema_command(parsed_arguments: argparse.Namespace) -> int:
    """Execute the ``schema`` subcommand to export JSON Schema files.

    Args:
        parsed_arguments: Parsed CLI namespace for the ``schema`` subcommand.

    Returns:
        Process exit status code (``0`` on success).
    """
    document_schema_path, style_schema_path = export_json_schemas(
        parsed_arguments.output_dir
    )
    print(f"Exported document schema: {document_schema_path}")
    print(f"Exported style schema: {style_schema_path}")
    return 0


def create_argument_parser() -> argparse.ArgumentParser:
    """Construct the top-level ``argparse`` parser for ``cv-studio``.

    Returns:
        Configured ``ArgumentParser`` with ``build``, ``watch``, ``check``,
        and ``schema`` subcommands.
    """
    argument_parser = argparse.ArgumentParser(
        prog="cv-studio",
        description=(
            "Generic block-based CV engine with advanced multi-stage auto-layout."
        ),
    )
    subparsers = argument_parser.add_subparsers(
        dest="command",
        title="commands",
    )

    build_parser = subparsers.add_parser(
        "build",
        help="Build a CV document into PDF (and optional PNG previews).",
        description="Build a CV document into PDF (and optional PNG previews).",
    )
    _add_shared_document_arguments(build_parser)
    build_parser.add_argument(
        "-b",
        "--backend",
        type=str,
        default="typst",
        help="Rendering backend name (default: typst).",
    )
    build_parser.add_argument(
        "-o",
        "--output-dir",
        type=Path,
        default=None,
        help="Custom output directory.",
    )
    build_parser.add_argument(
        "--output-name",
        type=str,
        default=None,
        help="Custom output filename stem.",
    )
    build_parser.add_argument(
        "--preview-png",
        action="store_true",
        default=False,
        help="Also render 144 PPI PNG previews.",
    )
    build_parser.add_argument(
        "--debug",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Render layout debug boxes.",
    )
    image_visibility_group = build_parser.add_mutually_exclusive_group()
    image_visibility_group.add_argument(
        "--hide-images",
        dest="hide_images",
        action="store_true",
        default=None,
        help="Hide image elements.",
    )
    image_visibility_group.add_argument(
        "--show-images",
        dest="hide_images",
        action="store_false",
        help="Show image elements.",
    )
    symbol_visibility_group = build_parser.add_mutually_exclusive_group()
    symbol_visibility_group.add_argument(
        "--show-symbols",
        dest="show_symbols",
        action="store_true",
        default=None,
        help="Show contact symbols.",
    )
    symbol_visibility_group.add_argument(
        "--no-symbols",
        dest="show_symbols",
        action="store_false",
        help="Hide contact symbols.",
    )
    build_parser.add_argument(
        "--fit-mode",
        type=str,
        default=None,
        help="Auto-layout fit mode (fill_page|shrink_only).",
    )
    build_parser.add_argument(
        "--scale-spacings",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Scale spacings.",
    )
    build_parser.add_argument(
        "--scale-fonts",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Scale fonts.",
    )
    build_parser.set_defaults(handler=_handle_build_command)

    watch_parser = subparsers.add_parser(
        "watch",
        help="Watch CV YAML, style YAML, mapping YAML, and project resources.",
        description="Watch CV YAML, style YAML, mapping YAML, and project resources.",
    )
    _add_shared_document_arguments(watch_parser)
    watch_parser.add_argument(
        "--output-name",
        type=str,
        default=None,
        help="Custom output filename stem.",
    )
    watch_parser.add_argument(
        "--preview-png",
        action="store_true",
        default=False,
        help="Also render 144 PPI PNG previews.",
    )
    watch_parser.set_defaults(handler=_handle_watch_command)

    check_parser = subparsers.add_parser(
        "check",
        help="Validate YAML schema, referenced resources, and auto-layout fit.",
        description="Validate YAML schema, referenced resources, and auto-layout fit.",
    )
    _add_shared_document_arguments(check_parser)
    check_parser.set_defaults(handler=_handle_check_command)

    schema_parser = subparsers.add_parser(
        "schema",
        help="Export JSON Schemas for VS Code YAML validation and autocomplete.",
        description="Export JSON Schemas for VS Code YAML validation and autocomplete.",
    )
    schema_parser.add_argument(
        "-o",
        "--output-dir",
        type=Path,
        default=Path("resources/schemas"),
        help="Directory for JSON Schema files (default: resources/schemas).",
    )
    schema_parser.set_defaults(handler=_handle_schema_command)

    return argument_parser


def run_cli(argv: Sequence[str] | None = None) -> None:
    """Parse command-line arguments and dispatch the selected subcommand.

    Args:
        argv: Optional argument sequence for programmatic invocation or testing.
            Defaults to ``sys.argv[1:]`` when ``None``.
    """
    argument_parser = create_argument_parser()
    parsed_arguments = argument_parser.parse_args(argv)
    if parsed_arguments.command is None:
        argument_parser.print_help()
        return

    exit_code: int = parsed_arguments.handler(parsed_arguments)
    if exit_code != 0:
        raise SystemExit(exit_code)
