"""Typst implementation of the backend-agnostic DocumentBackend protocol."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path

import typst

from cv_studio.backends.protocol import (
    LayoutMeasurementReport,
    RegionMeasurement,
    RenderArtifacts,
    ResolvedLayoutParameters,
    WrapViolation,
)
from cv_studio.core.document_models import (
    BlockElement,
    ContactElement,
    CvDocument,
    DividerElement,
    GenericBlock,
    HeadingElement,
    ImageElement,
    ListElement,
    ParagraphElement,
    SplitRowElement,
)
from cv_studio.core.resources import ResourceResolver
from cv_studio.core.style_models import HeadingStyle, StyleConfiguration

__all__ = ["TypstBackend", "escape_typst_string_literal", "escape_typst_text"]

_TYPST_WEIGHT_MAP: dict[str, str] = {
    "regular": "regular",
    "medium": "medium",
    "semibold": "semibold",
    "bold": "bold",
    "extrabold": "extrabold",
}


def escape_typst_text(raw_text: str) -> str:
    """Escape characters that carry markup significance in Typst content blocks."""
    escaped = raw_text.replace("\\", "\\\\")
    for special_character in ("#", "$", "@", "*", "_", "<", ">", "[", "]", "`", "~"):
        escaped = escaped.replace(special_character, f"\\{special_character}")
    return escaped


def escape_typst_string_literal(raw_text: str) -> str:
    """Escape a Python string for safe embedding in a Typst literal."""
    return raw_text.replace("\\", "\\\\").replace('"', '\\"')


class TypstBackend:
    """Fast, typographically accurate Typst PDF and measurement backend."""

    @property
    def backend_name(self) -> str:
        """Return the backend identifier."""
        return "typst"

    def supports_adjustable_sidebar(self, style: StyleConfiguration) -> bool:
        """Return True for two-column presets that support sidebar width tuning."""
        return style.layout_preset in ("sidebar-modern", "top-banner-split")

    def measure_layout(
        self,
        document: CvDocument,
        style: StyleConfiguration,
        parameters: ResolvedLayoutParameters,
        prepared_images: dict[str, Path],
        resolver: ResourceResolver,
    ) -> LayoutMeasurementReport:
        """Compile in-memory Typst source and query region & wrap probes."""
        typst_root, mapped_images = self._prepare_typst_root(
            resolver=resolver,
            prepared_images=prepared_images,
        )
        source, top_offsets = self._build_typst_source(
            document=document,
            style=style,
            parameters=parameters,
            mapped_images=mapped_images,
            resolver=resolver,
        )
        raw_query_output = typst.query(
            input=source.encode("utf-8"),
            selector="<layout_probe>",
            field="value",
            root=str(typst_root),
            font_paths=resolver.collect_font_directories(),
        )
        parsed_entries = (
            json.loads(raw_query_output)
            if isinstance(raw_query_output, str)
            else raw_query_output
        )

        margins = style.margins

        measurements: dict[str, RegionMeasurement] = {}
        wrap_violations: list[WrapViolation] = []
        max_page_number = 1

        for entry in parsed_entries:
            kind = str(entry.get("kind", "region"))
            if kind == "wrap_violation":
                wrap_violations.append(
                    WrapViolation(
                        element_key=str(entry["element_key"]),
                        region_name=str(entry["region"]),
                        level_group=str(entry["level_group"]),
                        natural_width_points=float(entry["natural_width_pt"]),
                        available_width_points=float(entry["available_width_pt"]),
                    )
                )
                continue

            region_name = str(entry["region"])
            page_number = int(entry["page"])
            bottom_y_points = float(entry["y_pt"])
            max_page_number = max(max_page_number, page_number)
            top_offset = top_offsets.get(region_name, margins.top_points)
            usable_height_points = (
                parameters.paper_format.height_points
                - margins.top_points
                - margins.bottom_points
            )
            measurements[region_name] = RegionMeasurement(
                region_name=region_name,
                page_number=page_number,
                bottom_y_points=bottom_y_points,
                top_offset_points=top_offset,
                usable_height_points=usable_height_points,
            )

        return LayoutMeasurementReport(
            region_measurements=measurements,
            total_page_count=max_page_number,
            wrap_violations=tuple(wrap_violations),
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
        """Render final PDF and optional page PNG previews to ``output_directory``."""
        output_directory.mkdir(parents=True, exist_ok=True)
        typst_root, mapped_images = self._prepare_typst_root(
            resolver=resolver,
            prepared_images=prepared_images,
        )
        source, _ = self._build_typst_source(
            document=document,
            style=style,
            parameters=parameters,
            mapped_images=mapped_images,
            resolver=resolver,
        )

        source_path = output_directory / f"{output_stem}.typ"
        pdf_path = output_directory / f"{output_stem}.pdf"
        source_path.write_text(source, encoding="utf-8")

        font_directories = resolver.collect_font_directories()
        typst.compile(
            input=source.encode("utf-8"),
            output=str(pdf_path),
            root=str(typst_root),
            font_paths=font_directories,
            pdf_tags=True,
        )

        preview_pngs: list[Path] = []
        if render_preview_pngs:
            png_template = output_directory / f"{output_stem}_page_{{n}}.png"
            single_png = output_directory / f"{output_stem}.png"
            compiled_pages = typst.compile(
                input=source.encode("utf-8"),
                output=None,
                root=str(typst_root),
                font_paths=font_directories,
                format="png",
                ppi=preview_ppi,
            )
            if isinstance(compiled_pages, list):
                if len(compiled_pages) == 1:
                    single_png.write_bytes(compiled_pages[0])
                    preview_pngs.append(single_png)
                else:
                    for page_index, page_bytes in enumerate(compiled_pages, start=1):
                        page_path = Path(
                            str(png_template).replace("{n}", str(page_index))
                        )
                        page_path.write_bytes(page_bytes)
                        preview_pngs.append(page_path)
            elif isinstance(compiled_pages, bytes):
                single_png.write_bytes(compiled_pages)
                preview_pngs.append(single_png)

        return RenderArtifacts(
            pdf_path=pdf_path,
            preview_png_paths=tuple(preview_pngs),
            backend_source_path=source_path,
        )

    def _prepare_typst_root(
        self,
        resolver: ResourceResolver,
        prepared_images: dict[str, Path],
    ) -> tuple[Path, dict[str, str]]:
        """Ensure all referenced image paths resolve under a single Typst root."""
        typst_root = resolver.workspace_root
        if not str(resolver.project_directory).startswith(str(typst_root)):
            typst_root = resolver.project_directory

        staged_cache = typst_root / ".cv-studio-cache" / "typst_staged"
        mapped_paths: dict[str, str] = {}

        for original_key, image_path in prepared_images.items():
            resolved = image_path.resolve()
            try:
                relative = resolved.relative_to(typst_root)
                typst_relative = "/" + relative.as_posix()
            except ValueError:
                staged_cache.mkdir(parents=True, exist_ok=True)
                digest = hashlib.sha256(str(resolved).encode("utf-8")).hexdigest()[:12]
                staged_file = staged_cache / f"{digest}_{resolved.name}"
                if not staged_file.is_file():
                    shutil.copy2(resolved, staged_file)
                relative = staged_file.relative_to(typst_root)
                typst_relative = "/" + relative.as_posix()

            mapped_paths[original_key] = typst_relative

        return typst_root, mapped_paths

    def _build_typst_source(
        self,
        document: CvDocument,
        style: StyleConfiguration,
        parameters: ResolvedLayoutParameters,
        mapped_images: dict[str, str],
        resolver: ResourceResolver,
    ) -> tuple[str, dict[str, float]]:
        """Generate complete Typst source for the active layout preset."""
        metadata_lines = self._build_metadata_preamble(document)
        page_preamble = self._build_page_and_text_preamble(
            document=document,
            style=style,
            parameters=parameters,
        )

        if style.layout_preset == "sidebar-modern":
            body_markup, top_offsets = self._build_sidebar_modern_body(
                document=document,
                style=style,
                parameters=parameters,
                mapped_images=mapped_images,
                resolver=resolver,
            )
        elif style.layout_preset == "editorial-classic":
            body_markup, top_offsets = self._build_editorial_classic_body(
                document=document,
                style=style,
                parameters=parameters,
                mapped_images=mapped_images,
                resolver=resolver,
            )
        elif style.layout_preset == "top-banner-split":
            body_markup, top_offsets = self._build_top_banner_split_body(
                document=document,
                style=style,
                parameters=parameters,
                mapped_images=mapped_images,
                resolver=resolver,
            )
        else:
            raise ValueError(f"Unsupported layout preset: {style.layout_preset!r}")

        full_source = "\n\n".join(
            part for part in (metadata_lines, page_preamble, body_markup) if part
        )
        return full_source + "\n", top_offsets

    def _build_metadata_preamble(self, document: CvDocument) -> str:
        """Emit Typst PDF metadata attributes."""
        fields: list[str] = []
        if document.metadata.title:
            fields.append(
                f'title: "{escape_typst_string_literal(document.metadata.title)}"'
            )
        if document.metadata.author:
            fields.append(
                f'author: "{escape_typst_string_literal(document.metadata.author)}"'
            )
        if document.metadata.subject:
            subject_escaped = escape_typst_string_literal(document.metadata.subject)
            fields.append(f'description: "{subject_escaped}"')
        if not fields:
            return ""
        joined = ", ".join(fields)
        return f"#set document({joined})"

    def _build_page_and_text_preamble(
        self,
        document: CvDocument,
        style: StyleConfiguration,
        parameters: ResolvedLayoutParameters,
    ) -> str:
        """Emit page geometry, background tinting, and shared baseline typography."""
        typography = style.typography
        effective_body_scale = parameters.font_scale * parameters.level_scale("body")
        body_size_points = typography.scale_size(
            typography.body_size_points,
            effective_body_scale,
            is_heading=False,
        )
        font_list = ", ".join(
            f'"{escape_typst_string_literal(family)}"'
            for family in typography.font_families
        )

        margins = style.margins
        page_top = margins.top_points
        page_bottom = margins.bottom_points
        if style.layout_preset == "sidebar-modern":
            margin_left = "0pt"
            margin_right = "0pt"
        else:
            margin_left = f"{margins.left_points:.2f}pt"
            margin_right = f"{margins.right_points:.2f}pt"

        background_clause = "none"
        if style.layout_preset == "sidebar-modern":
            alignment = (
                "top + left" if style.sidebar_position == "left" else "top + right"
            )
            sidebar_fill = escape_typst_string_literal(style.colors.sidebar_background)
            sidebar_width = parameters.sidebar_width_percent
            if style.sidebar_continuation == "first_page_only":
                background_clause = (
                    f"context {{ if here().page() == 1 {{ "
                    f"place({alignment}, rect(width: {sidebar_width}%, "
                    f'height: 100%, fill: rgb("{sidebar_fill}"), stroke: none)) '
                    f"}} }}"
                )
            else:
                background_clause = (
                    f"place({alignment}, rect(width: {sidebar_width}%, "
                    f'height: 100%, fill: rgb("{sidebar_fill}"), stroke: none))'
                )

        default_par_spacing = (
            style.spacing.default_element_gap_points * parameters.spacing_scale
        )
        page_fill = escape_typst_string_literal(style.colors.page_background)
        body_fill = escape_typst_string_literal(typography.body_color)
        document_lang = escape_typst_string_literal(document.language)
        body_hyphenate = str(typography.hyphenate_body).lower()

        return f"""#set page(
  width: {parameters.paper_format.width_points:.3f}pt,
  height: {parameters.paper_format.height_points:.3f}pt,
  fill: rgb("{page_fill}"),
  margin: (
    top: {page_top:.2f}pt,
    bottom: {page_bottom:.2f}pt,
    left: {margin_left},
    right: {margin_right},
  ),
  background: {background_clause},
)

#set text(
  font: ({font_list}),
  size: {body_size_points:.3f}pt,
  fill: rgb("{body_fill}"),
  lang: "{document_lang}",
  hyphenate: {body_hyphenate},
)

#set par(
  leading: {typography.line_leading_em:.3f}em,
  spacing: {default_par_spacing:.3f}pt,
  justify: false,
)"""

    def _build_sidebar_modern_body(
        self,
        document: CvDocument,
        style: StyleConfiguration,
        parameters: ResolvedLayoutParameters,
        mapped_images: dict[str, str],
        resolver: ResourceResolver,
    ) -> tuple[str, dict[str, float]]:
        """Render two-column sidebar layout with shared typography rules."""
        main_blocks = list(document.regions.get("main", []))
        sidebar_blocks = list(document.regions.get("sidebar", []))

        margins = style.margins

        if style.sidebar_position == "left":
            bleed_left = margins.main_inner_points
            bleed_right = 0.0
        else:
            bleed_left = 0.0
            bleed_right = margins.main_inner_points

        main_markup = self._render_region_blocks(
            blocks=main_blocks,
            region_name="main",
            document_language=document.language,
            style=style,
            parameters=parameters,
            mapped_images=mapped_images,
            resolver=resolver,
            allow_heading_2_rule=True,
            bleed_left_points=bleed_left,
            bleed_right_points=bleed_right,
        )
        sidebar_markup = self._render_region_blocks(
            blocks=sidebar_blocks,
            region_name="sidebar",
            document_language=document.language,
            style=style,
            parameters=parameters,
            mapped_images=mapped_images,
            resolver=resolver,
            allow_heading_2_rule=style.sidebar_heading_2_rule,
            bleed_left_points=0.0,
            bleed_right_points=0.0,
        )

        if style.sidebar_position == "left":
            columns_spec = f"({parameters.sidebar_width_percent}%, 1fr)"
            first_column = self._wrap_column_cell(
                region_name="sidebar",
                markup=sidebar_markup,
                left_inset=margins.left_points,
                right_inset=margins.sidebar_inner_points,
                top_inset=0.0,
                debug_overlay=style.debug_overlay,
            )
            second_column = self._wrap_column_cell(
                region_name="main",
                markup=main_markup,
                left_inset=margins.main_inner_points,
                right_inset=margins.right_points,
                top_inset=0.0,
                debug_overlay=style.debug_overlay,
            )
        else:
            columns_spec = f"(1fr, {parameters.sidebar_width_percent}%)"
            first_column = self._wrap_column_cell(
                region_name="main",
                markup=main_markup,
                left_inset=margins.left_points,
                right_inset=margins.main_inner_points,
                top_inset=0.0,
                debug_overlay=style.debug_overlay,
            )
            second_column = self._wrap_column_cell(
                region_name="sidebar",
                markup=sidebar_markup,
                left_inset=margins.sidebar_inner_points,
                right_inset=margins.right_points,
                top_inset=0.0,
                debug_overlay=style.debug_overlay,
            )

        markup = (
            f"#grid(\n"
            f"  columns: {columns_spec},\n"
            f"  column-gutter: 0pt,\n"
            f"{first_column},\n"
            f"{second_column},\n"
            f")"
        )
        top_offsets = {
            "main": margins.top_points,
            "sidebar": margins.top_points,
        }
        return markup, top_offsets

    def _build_editorial_classic_body(
        self,
        document: CvDocument,
        style: StyleConfiguration,
        parameters: ResolvedLayoutParameters,
        mapped_images: dict[str, str],
        resolver: ResourceResolver,
    ) -> tuple[str, dict[str, float]]:
        """Render single-column layout with optional right-aligned header portrait."""
        header_blocks = list(document.regions.get("header", []))
        body_blocks: list[GenericBlock] = []
        for region_key in ("main", "left", "right", "sidebar"):
            body_blocks.extend(document.regions.get(region_key, []))

        header_image: ImageElement | None = None
        cleaned_header_blocks: list[GenericBlock] = []
        if not style.hide_images:
            for block in header_blocks:
                non_image_elements: list[BlockElement] = []
                for element in block.elements:
                    if isinstance(element, ImageElement) and header_image is None:
                        header_image = element
                    else:
                        non_image_elements.append(element)
                if non_image_elements:
                    cleaned_header_blocks.append(
                        block.model_copy(update={"elements": non_image_elements})
                    )

        stroke_clause = (
            'stroke: (paint: rgb("#2563EB"), thickness: 0.5pt, dash: "dashed"), '
            if style.debug_overlay
            else ""
        )
        margins = style.margins

        if header_image is not None:
            header_text_markup = self._render_region_blocks(
                blocks=cleaned_header_blocks,
                region_name="header",
                document_language=document.language,
                style=style,
                parameters=parameters,
                mapped_images=mapped_images,
                resolver=resolver,
                allow_heading_2_rule=False,
                bleed_left_points=0.0,
                bleed_right_points=0.0,
            )
            photo_width = round(
                style.header_image_width_points
                * (header_image.max_width_percent / 100.0)
                * parameters.font_scale,
                2,
            )
            full_width_image = header_image.model_copy(
                update={"max_width_percent": 100.0}
            )
            photo_markup = self._render_image(
                element=full_width_image,
                mapped_images=mapped_images,
                style=style,
                after_gap_points=0.0,
            )
            header_gap = round(
                style.spacing.block_gap_points * parameters.spacing_scale,
                2,
            )
            body_markup = self._render_region_blocks(
                blocks=body_blocks,
                region_name="main",
                document_language=document.language,
                style=style,
                parameters=parameters,
                mapped_images=mapped_images,
                resolver=resolver,
                allow_heading_2_rule=True,
                bleed_left_points=0.0,
                bleed_right_points=0.0,
            )
            markup = (
                f"#block(width: 100%, {stroke_clause}inset: 0pt)[\n"
                f"  #block(width: 100%, above: 0pt, below: {header_gap:.2f}pt)[\n"
                f"    #grid(\n"
                f"      columns: (1fr, {photo_width:.2f}pt),\n"
                f"      column-gutter: 16pt,\n"
                f"      align: (left + top, right + top),\n"
                f"      block(width: 100%)[\n{header_text_markup}\n      ],\n"
                f"      block(width: 100%)[\n        {photo_markup}\n      ],\n"
                f"    )\n"
                f"  ]\n"
                f"{body_markup}\n"
                f"{self._measurement_marker('main')}\n"
                f"]"
            )
            return markup, {"main": margins.top_points}

        combined_blocks = [*header_blocks, *body_blocks]
        main_markup = self._render_region_blocks(
            blocks=combined_blocks,
            region_name="main",
            document_language=document.language,
            style=style,
            parameters=parameters,
            mapped_images=mapped_images,
            resolver=resolver,
            allow_heading_2_rule=True,
            bleed_left_points=0.0,
            bleed_right_points=0.0,
        )
        markup = (
            f"#block(width: 100%, {stroke_clause}inset: 0pt)[\n"
            f"{main_markup}\n"
            f"{self._measurement_marker('main')}\n"
            f"]"
        )
        return markup, {"main": margins.top_points}

    def _build_top_banner_split_body(
        self,
        document: CvDocument,
        style: StyleConfiguration,
        parameters: ResolvedLayoutParameters,
        mapped_images: dict[str, str],
        resolver: ResourceResolver,
    ) -> tuple[str, dict[str, float]]:
        """Render full-width tinted header banner above a two-column split body."""
        header_blocks = list(document.regions.get("header", []))
        left_blocks = list(
            document.regions.get("left") or document.regions.get("main", [])
        )
        right_blocks = list(
            document.regions.get("right") or document.regions.get("sidebar", [])
        )

        if not header_blocks and left_blocks:
            header_blocks = [left_blocks[0]]
            left_blocks = left_blocks[1:]

        banner_fill = escape_typst_string_literal(style.colors.sidebar_background)
        header_markup = self._render_region_blocks(
            blocks=header_blocks,
            region_name="header",
            document_language=document.language,
            style=style,
            parameters=parameters,
            mapped_images=mapped_images,
            resolver=resolver,
            allow_heading_2_rule=False,
            bleed_left_points=0.0,
            bleed_right_points=0.0,
        )

        left_markup = self._render_region_blocks(
            blocks=left_blocks,
            region_name="main",
            document_language=document.language,
            style=style,
            parameters=parameters,
            mapped_images=mapped_images,
            resolver=resolver,
            allow_heading_2_rule=True,
            bleed_left_points=0.0,
            bleed_right_points=0.0,
        )
        right_markup = self._render_region_blocks(
            blocks=right_blocks,
            region_name="sidebar",
            document_language=document.language,
            style=style,
            parameters=parameters,
            mapped_images=mapped_images,
            resolver=resolver,
            allow_heading_2_rule=style.sidebar_heading_2_rule,
            bleed_left_points=0.0,
            bleed_right_points=0.0,
        )

        banner_padding = round(12.0 * parameters.spacing_scale, 2)
        banner_gap = round(style.spacing.block_gap_points * parameters.spacing_scale, 2)
        gutter = style.margins.main_inner_points + style.margins.sidebar_inner_points

        left_cell = self._wrap_column_cell(
            region_name="main",
            markup=left_markup,
            left_inset=0.0,
            right_inset=0.0,
            top_inset=0.0,
            debug_overlay=style.debug_overlay,
        )
        right_cell = self._wrap_column_cell(
            region_name="sidebar",
            markup=right_markup,
            left_inset=0.0,
            right_inset=0.0,
            top_inset=0.0,
            debug_overlay=style.debug_overlay,
        )

        markup = f"""#block(
  width: 100%,
  fill: rgb("{banner_fill}"),
  radius: 6pt,
  inset: {banner_padding:.2f}pt,
  below: {banner_gap:.2f}pt,
)[
{header_markup}
]
#grid(
  columns: (1fr, {parameters.sidebar_width_percent}%),
  column-gutter: {gutter:.2f}pt,
{left_cell},
{right_cell},
)"""
        top_offsets = {
            "main": style.margins.top_points,
            "sidebar": style.margins.top_points,
        }
        return markup, top_offsets

    def _wrap_column_cell(
        self,
        region_name: str,
        markup: str,
        left_inset: float,
        right_inset: float,
        top_inset: float,
        debug_overlay: bool,
    ) -> str:
        """Wrap rendered region blocks in a column cell with measurement marker."""
        stroke_clause = (
            '    stroke: (paint: rgb("#2563EB"), thickness: 0.45pt, dash: "dashed"),\n'
            if debug_overlay
            else ""
        )
        return (
            f"  block(\n"
            f"    width: 100%,\n"
            f"{stroke_clause}"
            f"    inset: (left: {left_inset:.2f}pt, right: {right_inset:.2f}pt, "
            f"top: {top_inset:.2f}pt, bottom: 0pt),\n"
            f"  )[\n"
            f"{markup}\n"
            f"{self._measurement_marker(region_name)}\n"
            f"  ]"
        )

    def _measurement_marker(self, region_name: str) -> str:
        """Emit Typst context metadata marking a region's final page and y-offset."""
        escaped_region = escape_typst_string_literal(region_name)
        return (
            f"    #context {{\n"
            f"      let position = here().position()\n"
            f'      [#metadata((kind: "region", region: "{escaped_region}", '
            f"page: position.page, y_pt: position.y.pt())) <layout_probe>]\n"
            f"    }}"
        )

    def _render_region_blocks(
        self,
        blocks: list[GenericBlock],
        region_name: str,
        document_language: str,
        style: StyleConfiguration,
        parameters: ResolvedLayoutParameters,
        mapped_images: dict[str, str],
        resolver: ResourceResolver,
        *,
        allow_heading_2_rule: bool,
        bleed_left_points: float,
        bleed_right_points: float,
    ) -> str:
        """Render all generic blocks in a single region."""
        rendered_blocks: list[str] = []
        active_blocks: list[GenericBlock] = []

        for block in blocks:
            filtered_elements = [
                element
                for element in block.elements
                if not (style.hide_images and isinstance(element, ImageElement))
            ]
            if filtered_elements:
                active_blocks.append(
                    block.model_copy(update={"elements": filtered_elements})
                )

        total_blocks = len(active_blocks)
        region_spacing_scale = parameters.spacing_scale

        for block_index, block in enumerate(active_blocks):
            is_first = block_index == 0
            is_last = block_index == total_blocks - 1
            first_element = block.elements[0]
            starts_with_h2 = (
                isinstance(first_element, HeadingElement) and first_element.level == 2
            )
            previous_ends_with_divider = block_index > 0 and isinstance(
                active_blocks[block_index - 1].elements[-1],
                DividerElement,
            )
            is_section_header_block = starts_with_h2 and isinstance(
                block.elements[-1],
                DividerElement,
            )

            is_divider_only = len(block.elements) == 1 and isinstance(
                block.elements[0],
                DividerElement,
            )
            leading_spacer = ""
            if is_first:
                if (
                    block.space_before_points is not None
                    and block.space_before_points > 0
                ):
                    spacer_points = block.space_before_points * region_spacing_scale
                    leading_spacer = f"    #v({spacer_points:.3f}pt, weak: false)\n"
                above_points = 0.0
            elif block.space_before_points is not None:
                above_points = block.space_before_points * region_spacing_scale
            elif is_divider_only:
                above_points = (
                    style.spacing.block_gap_points * 0.65 * region_spacing_scale
                )
            elif starts_with_h2:
                above_points = (
                    style.spacing.section_heading_before_points * region_spacing_scale
                )
            elif previous_ends_with_divider:
                above_points = style.spacing.rule_gap_points * region_spacing_scale
            else:
                above_points = style.spacing.block_gap_points * region_spacing_scale

            below_points = (
                0.0
                if is_last or block.space_after_points is None
                else block.space_after_points * region_spacing_scale
            )

            block_language = block.language or document_language
            element_lines = self._render_block_elements(
                block_id=block.identifier,
                elements=block.elements,
                region_name=region_name,
                block_language=block_language,
                style=style,
                parameters=parameters,
                mapped_images=mapped_images,
                resolver=resolver,
                allow_heading_2_rule=allow_heading_2_rule,
                bleed_left_points=bleed_left_points,
                bleed_right_points=bleed_right_points,
            )
            joined_elements = "\n".join(f"      {line}" for line in element_lines)
            debug_stroke = (
                '      stroke: (paint: rgb("#EA580C"), thickness: 0.35pt, '
                'dash: "dotted"),\n'
                if style.debug_overlay
                else ""
            )
            sticky_clause = "      sticky: true,\n" if is_section_header_block else ""

            rendered_blocks.append(
                f"{leading_spacer}"
                f"    #block(\n"
                f"      width: 100%,\n"
                f"{debug_stroke}"
                f"{sticky_clause}"
                f"      breakable: {str(not block.keep_together).lower()},\n"
                f"      above: {above_points:.3f}pt,\n"
                f"      below: {below_points:.3f}pt,\n"
                f"    )[\n"
                f"{joined_elements}\n"
                f"    ]"
            )

        return "\n".join(rendered_blocks)

    def _render_block_elements(
        self,
        block_id: str,
        elements: list[BlockElement],
        region_name: str,
        block_language: str,
        style: StyleConfiguration,
        parameters: ResolvedLayoutParameters,
        mapped_images: dict[str, str],
        resolver: ResourceResolver,
        *,
        allow_heading_2_rule: bool,
        bleed_left_points: float,
        bleed_right_points: float,
    ) -> list[str]:
        """Render ordered typed elements inside a single generic block."""
        lines: list[str] = []
        element_count = len(elements)
        region_spacing_scale = parameters.spacing_scale

        for index, element in enumerate(elements):
            next_element = elements[index + 1] if index + 1 < element_count else None
            after_gap = (
                0.0
                if next_element is None
                else self._compute_pair_gap(element, next_element, style)
                * region_spacing_scale
            )
            element_language = getattr(element, "language", None) or block_language
            element_key = f"{region_name}.{block_id}.{index}"

            if isinstance(element, HeadingElement):
                lines.append(
                    self._render_heading(
                        element_key=element_key,
                        element=element,
                        region_name=region_name,
                        language=element_language,
                        style=style,
                        parameters=parameters,
                        after_gap_points=after_gap,
                        allow_heading_2_rule=allow_heading_2_rule,
                        bleed_left_points=bleed_left_points,
                        bleed_right_points=bleed_right_points,
                    )
                )
            elif isinstance(element, ParagraphElement):
                lines.append(
                    self._render_paragraph(
                        element_key=element_key,
                        element=element,
                        region_name=region_name,
                        language=element_language,
                        style=style,
                        parameters=parameters,
                        after_gap_points=after_gap,
                    )
                )
            elif isinstance(element, ListElement):
                lines.append(
                    self._render_list(
                        element_key=element_key,
                        element=element,
                        region_name=region_name,
                        language=element_language,
                        style=style,
                        parameters=parameters,
                        after_gap_points=after_gap,
                    )
                )
            elif isinstance(element, ContactElement):
                lines.append(
                    self._render_contact(
                        element_key=element_key,
                        element=element,
                        region_name=region_name,
                        default_language=element_language,
                        style=style,
                        parameters=parameters,
                        resolver=resolver,
                        after_gap_points=after_gap,
                    )
                )
            elif isinstance(element, SplitRowElement):
                lines.append(
                    self._render_split_row(
                        element_key=element_key,
                        element=element,
                        region_name=region_name,
                        language=element_language,
                        style=style,
                        parameters=parameters,
                        after_gap_points=after_gap,
                    )
                )
            elif isinstance(element, ImageElement):
                lines.append(
                    self._render_image(
                        element=element,
                        mapped_images=mapped_images,
                        style=style,
                        after_gap_points=after_gap,
                    )
                )
            elif isinstance(element, DividerElement):
                effective_color = (
                    element.color or style.divider.color or style.colors.rule
                )
                effective_thickness = (
                    element.thickness_points
                    if element.thickness_points is not None
                    else style.divider.thickness_points
                )
                effective_length = (
                    element.length_percent
                    if element.length_percent is not None
                    else style.divider.length_percent
                )
                effective_rounded_caps = (
                    element.rounded_caps
                    if element.rounded_caps is not None
                    else style.divider.rounded_caps
                )
                effective_bleed = (
                    element.bleed_to_sidebar
                    if element.bleed_to_sidebar is not None
                    else style.divider.bleed_to_sidebar
                )
                divider_color = escape_typst_string_literal(effective_color)
                cap_clause = ', cap: "round"' if effective_rounded_caps else ""
                line_expr = (
                    f"#line(length: {effective_length:.1f}%, "
                    f'stroke: (paint: rgb("{divider_color}"), '
                    f"thickness: {effective_thickness:.2f}pt{cap_clause}))"
                )
                if effective_bleed and (
                    bleed_left_points > 0.0 or bleed_right_points > 0.0
                ):
                    line_expr = (
                        f"#pad(left: -{bleed_left_points:.2f}pt, "
                        f"right: -{bleed_right_points:.2f}pt)[{line_expr}]"
                    )
                previous_is_heading = index > 0 and isinstance(
                    elements[index - 1],
                    HeadingElement,
                )
                sticky_clause = "sticky: true, " if previous_is_heading else ""
                lines.append(
                    f"#block(width: 100%, {sticky_clause}above: 0pt, "
                    f"below: {after_gap:.3f}pt)[{line_expr}]"
                )

        return lines

    def _compute_pair_gap(
        self,
        current_element: BlockElement,
        next_element: BlockElement,
        style: StyleConfiguration,
    ) -> float:
        """Select contextual spacing between adjacent element types."""
        spacing = style.spacing
        if isinstance(current_element, DividerElement) or isinstance(
            next_element,
            DividerElement,
        ):
            return spacing.rule_gap_points

        if isinstance(current_element, HeadingElement):
            if current_element.level == 1:
                return spacing.heading_1_after_points
            if current_element.level == 2:
                return spacing.heading_2_after_points
            if current_element.level == 3:
                return spacing.heading_3_after_points
            if isinstance(next_element, HeadingElement):
                if next_element.level == 4:
                    return spacing.heading_4_after_heading_4_points
                if next_element.level == 3:
                    return spacing.heading_4_after_heading_3_points
            return spacing.heading_3_after_points

        if isinstance(current_element, ImageElement):
            return spacing.block_gap_points

        return spacing.default_element_gap_points

    def _effective_body_color(
        self,
        region_name: str,
        style: StyleConfiguration,
    ) -> str:
        """Return body text color for ``region_name``."""
        if region_name == "sidebar" and style.typography.sidebar_body_color:
            return style.typography.sidebar_body_color
        return style.typography.body_color

    def _wrap_no_wrap_probe(
        self,
        *,
        element_key: str,
        region_name: str,
        level_group: str,
        measure_code: str,
        render_markup: str,
    ) -> str:
        """Wrap an element with a single-line width probe for ``no_wrap`` solving."""
        key_escaped = escape_typst_string_literal(element_key)
        region_escaped = escape_typst_string_literal(region_name)
        group_escaped = escape_typst_string_literal(level_group)
        return (
            f"#layout(available => context {{\n"
            f"        let probe_target = {measure_code}\n"
            f"        let natural = measure(probe_target)\n"
            f"        if natural.width > available.width + 0.5pt {{\n"
            f'          [#metadata((kind: "wrap_violation", '
            f'element_key: "{key_escaped}", '
            f'region: "{region_escaped}", '
            f'level_group: "{group_escaped}", '
            f"natural_width_pt: natural.width.pt(), "
            f"available_width_pt: available.width.pt())) <layout_probe>]\n"
            f"        }}\n"
            f"        [{render_markup}]\n"
            f"      }})"
        )

    def _render_heading(
        self,
        element_key: str,
        element: HeadingElement,
        region_name: str,
        language: str,
        style: StyleConfiguration,
        parameters: ResolvedLayoutParameters,
        after_gap_points: float,
        *,
        allow_heading_2_rule: bool,
        bleed_left_points: float,
        bleed_right_points: float,
    ) -> str:
        """Render heading levels 1..4 with optional ``no_wrap`` & bleed rule."""
        level_group = f"heading_{element.level}"
        heading_style: HeadingStyle = style.typography.heading_style_for_level(
            element.level
        )
        effective_scale = parameters.font_scale * parameters.level_scale(level_group)
        size_points = style.typography.scale_size(
            heading_style.size_points,
            effective_scale,
            is_heading=True,
        )
        display_text = element.text.upper() if heading_style.uppercase else element.text
        escaped_text = escape_typst_text(display_text)
        lang_escaped = escape_typst_string_literal(language)
        heading_color = (
            style.typography.sidebar_heading_color
            if region_name == "sidebar"
            and style.typography.sidebar_heading_color is not None
            else heading_style.color
        )
        color_escaped = escape_typst_string_literal(heading_color)
        weight = _TYPST_WEIGHT_MAP[heading_style.weight]
        style_clause = 'style: "italic", ' if heading_style.italic else ""
        tracking_clause = (
            f"tracking: {heading_style.letter_spacing_em:.4f}em, "
            if heading_style.letter_spacing_em != 0.0
            else ""
        )

        effective_no_wrap = (
            element.no_wrap if element.no_wrap is not None else heading_style.no_wrap
        )
        if effective_no_wrap:
            should_hyphenate = False
        elif heading_style.hyphenate is not None:
            should_hyphenate = heading_style.hyphenate
        elif region_name == "sidebar" and element.level == 2:
            should_hyphenate = style.typography.hyphenate_sidebar_headings
        else:
            should_hyphenate = style.typography.hyphenate_headings

        hyphenate_clause = f"hyphenate: {str(should_hyphenate).lower()}, "
        text_code = (
            f'text(size: {size_points:.3f}pt, weight: "{weight}", '
            f"{style_clause}{tracking_clause}{hyphenate_clause}"
            f'lang: "{lang_escaped}", fill: rgb("{color_escaped}"))[{escaped_text}]'
        )
        text_expr = f"#{text_code}"

        show_rule = (
            element.rule_below
            if element.rule_below is not None
            else (
                heading_style.rule_below
                and (element.level != 2 or allow_heading_2_rule)
            )
        )

        inner_markup = text_expr
        if effective_no_wrap:
            inner_markup = self._wrap_no_wrap_probe(
                element_key=element_key,
                region_name=region_name,
                level_group=level_group,
                measure_code=text_code,
                render_markup=text_expr,
            )

        if show_rule:
            rule_color = escape_typst_string_literal(heading_style.rule_color)
            rule_thickness = heading_style.rule_thickness_points
            rule_offset = (
                heading_style.rule_offset_top_points * parameters.spacing_scale
            )
            cap_clause = ', cap: "round"' if heading_style.rule_rounded_caps else ""
            line_expr = (
                f"#line(length: 100%, "
                f'stroke: (paint: rgb("{rule_color}"), '
                f"thickness: {rule_thickness:.2f}pt{cap_clause}))"
            )
            if heading_style.rule_bleed_to_sidebar and (
                bleed_left_points > 0.0 or bleed_right_points > 0.0
            ):
                line_expr = (
                    f"#pad(left: -{bleed_left_points:.2f}pt, "
                    f"right: -{bleed_right_points:.2f}pt)[{line_expr}]"
                )
            return (
                f"#block(width: 100%, sticky: true, above: 0pt, "
                f"below: {after_gap_points:.3f}pt)["
                f"{inner_markup} #v({rule_offset:.2f}pt, weak: false) {line_expr}]"
            )

        return (
            f"#block(width: 100%, sticky: true, above: 0pt, "
            f"below: {after_gap_points:.3f}pt)[{inner_markup}]"
        )

    def _render_paragraph(
        self,
        element_key: str,
        element: ParagraphElement,
        region_name: str,
        language: str,
        style: StyleConfiguration,
        parameters: ResolvedLayoutParameters,
        after_gap_points: float,
    ) -> str:
        """Render a prose paragraph sharing unified body typography."""
        effective_scale = parameters.font_scale * parameters.level_scale("body")
        body_points = style.typography.scale_size(
            style.typography.body_size_points,
            effective_scale,
        )
        escaped_lines = [escape_typst_text(line) for line in element.text.split("\n")]
        escaped_text = " \\\n".join(escaped_lines)
        lang_escaped = escape_typst_string_literal(language)
        color_escaped = escape_typst_string_literal(
            self._effective_body_color(region_name, style)
        )
        hyphenate_clause = (
            "hyphenate: false, "
            if element.no_wrap
            else f"hyphenate: {str(style.typography.hyphenate_body).lower()}, "
        )
        text_code = (
            f"text(size: {body_points:.3f}pt, {hyphenate_clause}"
            f'lang: "{lang_escaped}", fill: rgb("{color_escaped}"))[{escaped_text}]'
        )
        inner = (
            self._wrap_no_wrap_probe(
                element_key=element_key,
                region_name=region_name,
                level_group="body",
                measure_code=text_code,
                render_markup=f"#{text_code}",
            )
            if element.no_wrap
            else f"#{text_code}"
        )
        return (
            f"#block(width: 100%, above: 0pt, below: {after_gap_points:.3f}pt)[{inner}]"
        )

    def _render_list(
        self,
        element_key: str,
        element: ListElement,
        region_name: str,
        language: str,
        style: StyleConfiguration,
        parameters: ResolvedLayoutParameters,
        after_gap_points: float,
    ) -> str:
        """Render a list with item spacing exceeding wrapped-line leading."""
        effective_scale = parameters.font_scale * parameters.level_scale("body")
        body_points = style.typography.scale_size(
            style.typography.body_size_points,
            effective_scale,
        )
        leading_points = body_points * style.typography.line_leading_em
        region_spacing_scale = parameters.spacing_scale
        effective_item_gap = max(
            style.spacing.list_item_gap_points * region_spacing_scale,
            leading_points * 1.05,
        )
        lang_escaped = escape_typst_string_literal(language)
        color_escaped = escape_typst_string_literal(
            self._effective_body_color(region_name, style)
        )
        hyphenate_clause = (
            "hyphenate: false, "
            if element.no_wrap_items
            else f"hyphenate: {str(style.typography.hyphenate_body).lower()}, "
        )

        effective_bullet_style = (
            element.bullet_style
            if element.bullet_style is not None
            else style.default_bullet_style
        )
        bullet_prefix = ""
        if effective_bullet_style == "disc":
            bullet_prefix = "•"
        elif effective_bullet_style == "dash":
            bullet_prefix = "–"
        bullet_indent_points = round(body_points * 0.95, 2)

        rendered_items: list[str] = []
        total_items = len(element.items)
        for index, item_text in enumerate(element.items):
            item_below = 0.0 if index == total_items - 1 else effective_item_gap
            escaped_item = escape_typst_text(item_text)
            if bullet_prefix:
                item_content = (
                    f"#box(width: {bullet_indent_points:.2f}pt)"
                    f"[{escape_typst_text(bullet_prefix)}]{escaped_item}"
                )
            else:
                item_content = escaped_item
            text_code = (
                f"text(size: {body_points:.3f}pt, {hyphenate_clause}"
                f'lang: "{lang_escaped}", fill: rgb("{color_escaped}"))[{item_content}]'
            )
            par_wrapped = (
                f"#par(hanging-indent: {bullet_indent_points:.2f}pt)[#{text_code}]"
                if bullet_prefix
                else f"#{text_code}"
            )
            inner = (
                self._wrap_no_wrap_probe(
                    element_key=f"{element_key}.item{index}",
                    region_name=region_name,
                    level_group="body",
                    measure_code=text_code,
                    render_markup=par_wrapped,
                )
                if element.no_wrap_items
                else par_wrapped
            )
            rendered_items.append(
                f"#block(width: 100%, above: 0pt, below: {item_below:.3f}pt)[{inner}]"
            )

        joined_items = " ".join(rendered_items)
        return (
            f"#block(width: 100%, above: 0pt, below: {after_gap_points:.3f}pt)"
            f"[{joined_items}]"
        )

    def _render_contact(
        self,
        element_key: str,
        element: ContactElement,
        region_name: str,
        default_language: str,
        style: StyleConfiguration,
        parameters: ResolvedLayoutParameters,
        resolver: ResourceResolver,
        after_gap_points: float,
    ) -> str:
        """Render contact entries vertically or inline with optional SVG symbols."""
        effective_scale = parameters.font_scale * parameters.level_scale("body")
        body_points = style.typography.scale_size(
            style.typography.body_size_points,
            effective_scale,
        )
        leading_points = body_points * style.typography.line_leading_em
        region_spacing_scale = parameters.spacing_scale
        effective_item_gap = max(
            style.spacing.contact_item_gap_points * region_spacing_scale,
            leading_points * 1.15,
        )
        symbol_size_points = round(body_points * 0.88, 3)
        symbol_gap_points = 4.0
        symbol_baseline_percent = 12
        color_escaped = escape_typst_string_literal(
            self._effective_body_color(region_name, style)
        )

        effective_orientation = (
            element.orientation
            if element.orientation is not None
            else style.contact_orientation_by_region.get(region_name, "vertical")
        )
        if effective_orientation == "inline":
            inline_chunks: list[str] = []
            for item in element.items:
                item_lang = escape_typst_string_literal(
                    item.language or default_language
                )
                text_escaped = escape_typst_text(item.text)
                text_node = (
                    f"#text(size: {body_points:.3f}pt, hyphenate: false, "
                    f'lang: "{item_lang}", '
                    f'fill: rgb("{color_escaped}"))[{text_escaped}]'
                )
                if item.url:
                    url_escaped = escape_typst_string_literal(item.url)
                    text_node = f'#link("{url_escaped}")[{text_node}]'

                if style.show_symbols and item.symbol:
                    svg_content = resolver.resolve_symbol_svg(
                        item.symbol,
                        stroke_color=style.colors.accent,
                    )
                    svg_literal = escape_typst_string_literal(svg_content)
                    inline_chunks.append(
                        f"#box[#box(width: {symbol_size_points:.2f}pt, "
                        f"baseline: {symbol_baseline_percent}%)"
                        f'[#align(center)[#image(bytes("{svg_literal}"), '
                        f"width: {symbol_size_points:.2f}pt, "
                        f"height: {symbol_size_points:.2f}pt)]]"
                        f"#h({symbol_gap_points:.1f}pt){text_node}]"
                    )
                else:
                    inline_chunks.append(f"#box[{text_node}]")

            separator = (
                '#h(7pt)#text(fill: rgb("'
                + escape_typst_string_literal(style.typography.muted_color)
                + '"))[·]#h(7pt)'
            )
            return (
                f"#block(width: 100%, above: 0pt, below: {after_gap_points:.3f}pt)["
                f"{separator.join(inline_chunks)}]"
            )

        rows: list[str] = []
        total_items = len(element.items)
        for index, item in enumerate(element.items):
            item_below = 0.0 if index == total_items - 1 else effective_item_gap
            item_lang = escape_typst_string_literal(item.language or default_language)
            text_escaped = escape_typst_text(item.text)
            hyphenate_flag = (
                "false"
                if item.no_wrap
                else str(style.typography.hyphenate_body).lower()
            )
            raw_text_code = (
                f"text(size: {body_points:.3f}pt, hyphenate: {hyphenate_flag}, "
                f'lang: "{item_lang}", fill: rgb("{color_escaped}"))[{text_escaped}]'
            )
            text_code = raw_text_code
            if item.url:
                url_escaped = escape_typst_string_literal(item.url)
                text_code = f'link("{url_escaped}")[#{raw_text_code}]'

            if style.show_symbols and item.symbol:
                svg_content = resolver.resolve_symbol_svg(
                    item.symbol,
                    stroke_color=style.colors.accent,
                )
                svg_literal = escape_typst_string_literal(svg_content)
                hanging_indent = round(symbol_size_points + symbol_gap_points, 2)
                row_markup = (
                    f"#par(hanging-indent: {hanging_indent:.2f}pt)["
                    f"#box(width: {symbol_size_points:.2f}pt, "
                    f"baseline: {symbol_baseline_percent}%)"
                    f'[#align(center)[#image(bytes("{svg_literal}"), '
                    f"width: {symbol_size_points:.2f}pt, "
                    f"height: {symbol_size_points:.2f}pt)]]"
                    f"#h({symbol_gap_points:.1f}pt)#{text_code}]"
                )
                measure_code = (
                    f'box[#image(bytes("{svg_literal}"), '
                    f"width: {symbol_size_points:.2f}pt, "
                    f"height: {symbol_size_points:.2f}pt)"
                    f"#h({symbol_gap_points:.1f}pt)#{raw_text_code}]"
                )
            else:
                row_markup = f"#{text_code}"
                measure_code = raw_text_code

            if item.no_wrap:
                row_markup = self._wrap_no_wrap_probe(
                    element_key=f"{element_key}.contact{index}",
                    region_name=region_name,
                    level_group="body",
                    measure_code=measure_code,
                    render_markup=row_markup,
                )

            rows.append(
                f"#block(width: 100%, above: 0pt, below: {item_below:.3f}pt)"
                f"[{row_markup}]"
            )

        return (
            f"#block(width: 100%, above: 0pt, below: {after_gap_points:.3f}pt)"
            f"[{' '.join(rows)}]"
        )

    def _render_split_row(
        self,
        element_key: str,
        element: SplitRowElement,
        region_name: str,
        language: str,
        style: StyleConfiguration,
        parameters: ResolvedLayoutParameters,
        after_gap_points: float,
    ) -> str:
        """Render a two-sided horizontal row (e.g. role on left, dates on right)."""
        h3_scale = parameters.font_scale * parameters.level_scale("heading_3")
        h4_scale = parameters.font_scale * parameters.level_scale("heading_4")
        left_size = style.typography.scale_size(
            style.typography.heading_3.size_points,
            h3_scale,
            is_heading=True,
        )
        right_size = style.typography.scale_size(
            style.typography.heading_4.size_points,
            h4_scale,
            is_heading=True,
        )
        lang_escaped = escape_typst_string_literal(language)
        left_escaped = escape_typst_text(element.left_text)
        right_escaped = escape_typst_text(element.right_text)

        left_style = self._format_inline_emphasis(
            text_escaped=left_escaped,
            emphasis=element.left_emphasis,
            size_points=left_size,
            color_hex=style.typography.heading_3.color,
            lang_escaped=lang_escaped,
            hyphenate=False if element.no_wrap else style.typography.hyphenate_headings,
        )
        right_style = self._format_inline_emphasis(
            text_escaped=right_escaped,
            emphasis=element.right_emphasis,
            size_points=right_size,
            color_hex=style.typography.muted_color,
            lang_escaped=lang_escaped,
            hyphenate=False,
        )

        grid_markup = (
            f"#grid(columns: (1fr, auto), column-gutter: 8pt, "
            f"align: (left + bottom, right + bottom), "
            f"{left_style}, {right_style})"
        )
        if element.no_wrap:
            measure_code = f"box[#{left_style} #h(8pt) #{right_style}]"
            inner = self._wrap_no_wrap_probe(
                element_key=element_key,
                region_name=region_name,
                level_group="heading_3",
                measure_code=measure_code,
                render_markup=grid_markup,
            )
        else:
            inner = grid_markup

        return (
            f"#block(width: 100%, sticky: true, above: 0pt, "
            f"below: {after_gap_points:.3f}pt)[{inner}]"
        )

    def _format_inline_emphasis(
        self,
        text_escaped: str,
        emphasis: str,
        size_points: float,
        color_hex: str,
        lang_escaped: str,
        *,
        hyphenate: bool = False,
    ) -> str:
        """Format a Typst code-mode ``text(...)`` call for split rows."""
        color_escaped = escape_typst_string_literal(color_hex)
        hyphenate_str = str(hyphenate).lower()
        if emphasis == "italic":
            return (
                f'text(size: {size_points:.3f}pt, style: "italic", '
                f'hyphenate: {hyphenate_str}, lang: "{lang_escaped}", '
                f'fill: rgb("{color_escaped}"))[{text_escaped}]'
            )
        weight = _TYPST_WEIGHT_MAP.get(emphasis, "regular")
        return (
            f'text(size: {size_points:.3f}pt, weight: "{weight}", '
            f'hyphenate: {hyphenate_str}, lang: "{lang_escaped}", '
            f'fill: rgb("{color_escaped}"))[{text_escaped}]'
        )

    def _render_image(
        self,
        element: ImageElement,
        mapped_images: dict[str, str],
        style: StyleConfiguration,
        after_gap_points: float,
    ) -> str:
        """Render a cropped image sized proportionally to its container width."""
        typst_path = mapped_images.get(element.path, element.path)
        escaped_path = escape_typst_string_literal(typst_path)
        width_percent = element.max_width_percent
        effective_aspect_ratio = (
            element.aspect_ratio
            if element.aspect_ratio is not None
            else style.image.aspect_ratio
        )
        effective_radius = (
            element.radius_points
            if element.radius_points is not None
            else style.image.radius_points
        )
        effective_border = (
            element.border if element.border is not None else style.image.border
        )
        stroke_clause = (
            f'stroke: 0.4pt + rgb("{escape_typst_string_literal(style.colors.rule)}"), '
            if effective_border
            else "stroke: none, "
        )

        return (
            f"#block(width: {width_percent:.1f}%, above: 0pt, "
            f"below: {after_gap_points:.3f}pt)["
            f"#layout(available => {{ "
            f"let target_height = available.width / {effective_aspect_ratio:.4f}; "
            f"block(width: 100%, height: target_height, clip: true, "
            f"radius: {effective_radius:.2f}pt, {stroke_clause})["
            f'#image("{escaped_path}", width: 100%, height: 100%, fit: "cover")'
            f"] }})]"
        )


def compute_common_ancestor(paths: list[Path]) -> Path:
    """Return the deepest directory common to all provided paths."""
    resolved_strings = [str(path.resolve()) for path in paths]
    return Path(os.path.commonpath(resolved_strings))
