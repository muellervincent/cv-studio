"""High-level orchestration engine coordinating loading, media, solver, and render."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cv_studio.backends.protocol import DocumentBackend, RenderArtifacts
from cv_studio.backends.typst_backend import TypstBackend
from cv_studio.core.document_models import (
    ContactElement,
    CvDocument,
    ImageElement,
)
from cv_studio.core.loader import (
    apply_profile,
    apply_region_mapping,
    load_cv_document,
    load_region_mapping,
    load_style_configuration,
)
from cv_studio.core.media import MediaProcessor
from cv_studio.core.resources import ResourceResolver, discover_workspace_root
from cv_studio.core.style_models import StyleConfiguration, parse_paper_format
from cv_studio.layout.auto_layout_solver import AutoLayoutResult, AutoLayoutSolver

__all__ = [
    "BuildOutcome",
    "BuildRequest",
    "CheckReport",
    "CvStudioEngine",
]


@dataclass(frozen=True, slots=True)
class BuildRequest:
    """Explicit parameters for building a CV document."""

    cv_yaml_path: Path
    style_yaml_path: Path | None = None
    mapping_yaml_path: Path | None = None
    preset_override: str | None = None
    paper_override: str | None = None
    profile_name: str | None = None
    backend_name: str = "typst"
    output_directory: Path | None = None
    output_stem: str | None = None
    render_preview_pngs: bool = False
    preview_ppi: int = 144
    debug_overlay: bool | None = None
    hide_images: bool | None = None
    show_symbols: bool | None = None
    fit_mode: str | None = None
    scale_spacings: bool | None = None
    scale_fonts: bool | None = None


@dataclass(frozen=True, slots=True)
class BuildOutcome:
    """Complete result returned after solving and rendering a CV."""

    document: CvDocument
    style: StyleConfiguration
    solver_result: AutoLayoutResult
    artifacts: RenderArtifacts


@dataclass(frozen=True, slots=True)
class CheckReport:
    """Validation and layout-readiness diagnostics for a CV project."""

    is_valid: bool
    errors: tuple[str, ...]
    warnings: tuple[str, ...]
    solver_result: AutoLayoutResult | None = None


class CvStudioEngine:
    """Facade orchestrating schema validation, media prep, solving, and rendering."""

    def __init__(self) -> None:
        """Initialize the engine with default rendering backends."""
        self._backends: dict[str, DocumentBackend] = {
            "typst": TypstBackend(),
        }

    def register_backend(self, backend: DocumentBackend) -> None:
        """Register an additional rendering backend (e.g. HTML or LaTeX)."""
        self._backends[backend.backend_name] = backend

    def get_backend(self, backend_name: str) -> DocumentBackend:
        """Return the registered backend matching ``backend_name``."""
        normalized = backend_name.strip().lower()
        if normalized not in self._backends:
            available = ", ".join(sorted(self._backends))
            raise KeyError(
                f"Unknown backend {backend_name!r}. Registered backends: {available}"
            )
        return self._backends[normalized]

    def build(self, request: BuildRequest) -> BuildOutcome:
        """Validate, optimize auto-layout, and render outputs for ``request``."""
        document, style, resolver = self._load_resolved_inputs(request)
        backend = self.get_backend(request.backend_name)
        prepared_images = self._prepare_all_images(
            document=document,
            style=style,
            resolver=resolver,
        )

        solver = AutoLayoutSolver(backend=backend)
        solver_result = solver.solve(
            document=document,
            style=style,
            prepared_images=prepared_images,
            resolver=resolver,
        )

        output_directory = (
            request.output_directory
            if request.output_directory is not None
            else request.cv_yaml_path.resolve().parent / "output"
        )
        paper_slug = solver_result.parameters.paper_format.slug
        output_stem = request.output_stem or f"{request.cv_yaml_path.stem}_{paper_slug}"

        artifacts = backend.render_outputs(
            document=document,
            style=style,
            parameters=solver_result.parameters,
            prepared_images=prepared_images,
            resolver=resolver,
            output_directory=output_directory,
            output_stem=output_stem,
            render_preview_pngs=request.render_preview_pngs,
            preview_ppi=request.preview_ppi,
        )
        return BuildOutcome(
            document=document,
            style=style,
            solver_result=solver_result,
            artifacts=artifacts,
        )

    def check(self, request: BuildRequest) -> CheckReport:
        """Validate YAML, referenced resources/symbols, and layout fit."""
        errors: list[str] = []
        warnings: list[str] = []

        try:
            document, style, resolver = self._load_resolved_inputs(request)
        except Exception as exc:  # noqa: BLE001
            return CheckReport(
                is_valid=False,
                errors=(str(exc),),
                warnings=(),
                solver_result=None,
            )

        for region_name, blocks in document.regions.items():
            for block in blocks:
                for element in block.elements:
                    if isinstance(element, ImageElement) and not style.hide_images:
                        try:
                            resolver.resolve_asset(element.path)
                        except FileNotFoundError as exc:
                            errors.append(f"[{region_name}/{block.identifier}] {exc}")
                    elif isinstance(element, ContactElement) and style.show_symbols:
                        for item in element.items:
                            if item.symbol:
                                try:
                                    resolver.resolve_symbol_svg(item.symbol)
                                except FileNotFoundError as exc:
                                    errors.append(
                                        f"[{region_name}/{block.identifier}] {exc}"
                                    )

        if errors:
            return CheckReport(
                is_valid=False,
                errors=tuple(errors),
                warnings=tuple(warnings),
                solver_result=None,
            )

        try:
            backend = self.get_backend(request.backend_name)
            prepared_images = self._prepare_all_images(
                document=document,
                style=style,
                resolver=resolver,
            )
            solver = AutoLayoutSolver(backend=backend)
            solver_result = solver.solve(
                document=document,
                style=style,
                prepared_images=prepared_images,
                resolver=resolver,
            )
            warnings.extend(solver_result.warnings)
            return CheckReport(
                is_valid=True,
                errors=(),
                warnings=tuple(warnings),
                solver_result=solver_result,
            )
        except Exception as exc:  # noqa: BLE001
            return CheckReport(
                is_valid=False,
                errors=(str(exc),),
                warnings=tuple(warnings),
                solver_result=None,
            )

    def _load_resolved_inputs(
        self,
        request: BuildRequest,
    ) -> tuple[CvDocument, StyleConfiguration, ResourceResolver]:
        """Load YAML files, apply CLI overrides, and initialize resource resolver."""
        cv_path = request.cv_yaml_path.resolve()
        project_directory = cv_path.parent
        workspace_root = discover_workspace_root(project_directory)
        resolver = ResourceResolver(
            project_directory=project_directory,
            shared_resources_directory=workspace_root / "resources",
        )

        document = load_cv_document(cv_path)
        mapping = (
            load_region_mapping(request.mapping_yaml_path.resolve())
            if request.mapping_yaml_path is not None
            else None
        )
        document = apply_region_mapping(document, mapping)
        style = load_style_configuration(
            style_path=request.style_yaml_path.resolve()
            if request.style_yaml_path is not None
            else None,
            preset_override=request.preset_override,
        )
        document, style = apply_profile(
            document=document,
            style=style,
            profile_name=request.profile_name,
        )

        style_updates: dict[str, Any] = {}
        if request.paper_override is not None:
            style_updates["paper"] = request.paper_override
        if request.debug_overlay is not None:
            style_updates["debug_overlay"] = request.debug_overlay
        if request.hide_images is not None:
            style_updates["hide_images"] = request.hide_images
        if request.show_symbols is not None:
            style_updates["show_symbols"] = request.show_symbols

        auto_updates: dict[str, Any] = {}
        if request.fit_mode is not None:
            auto_updates["fit_mode"] = request.fit_mode
        if request.scale_spacings is not None:
            auto_updates["scale_spacings"] = request.scale_spacings
        if request.scale_fonts is not None:
            auto_updates["scale_fonts"] = request.scale_fonts
        if auto_updates:
            style_updates["auto_layout"] = style.auto_layout.model_copy(
                update=auto_updates
            )

        if style_updates:
            style = style.model_copy(update=style_updates)

        return document, style, resolver

    def _prepare_all_images(
        self,
        document: CvDocument,
        style: StyleConfiguration,
        resolver: ResourceResolver,
    ) -> dict[str, Path]:
        """Crop and cache all active document images at print resolution."""
        if style.hide_images:
            return {}

        paper_format = parse_paper_format(style.paper)
        cache_directory = resolver.workspace_root / ".cv-studio-cache"
        if not str(resolver.project_directory).startswith(str(resolver.workspace_root)):
            cache_directory = resolver.project_directory / ".cv-studio-cache"

        processor = MediaProcessor(cache_directory=cache_directory)
        prepared: dict[str, Path] = {}

        for region_name, blocks in document.regions.items():
            if region_name in ("sidebar", "right"):
                fraction = style.auto_layout.sidebar_width_max_percent / 100.0
                target_width_points = paper_format.width_points * fraction
            else:
                target_width_points = paper_format.width_points * 0.65

            for block in blocks:
                for element in block.elements:
                    if isinstance(element, ImageElement):
                        source_path = resolver.resolve_asset(element.path)
                        prepared[element.path] = processor.prepare_image(
                            source_path=source_path,
                            element=element,
                            target_width_points=target_width_points
                            * (element.max_width_percent / 100.0),
                            default_aspect_ratio=style.image.aspect_ratio,
                            default_grayscale=style.image.grayscale,
                        )

        return prepared
