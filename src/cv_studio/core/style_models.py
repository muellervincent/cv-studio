"""Style, typography, spacing, paper format, and auto-layout configuration models."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

__all__ = [
    "AutoLayoutConfiguration",
    "ColorPalette",
    "DividerStyle",
    "HeadingStyle",
    "ImageStyle",
    "PageMargins",
    "PaperFormat",
    "SpacingConfiguration",
    "StyleConfiguration",
    "TypographyConfiguration",
    "parse_paper_format",
]

POINTS_PER_INCH: float = 72.0
MILLIMETERS_PER_INCH: float = 25.4
POINTS_PER_MILLIMETER: float = POINTS_PER_INCH / MILLIMETERS_PER_INCH

_CUSTOM_PAPER_PATTERN = re.compile(
    r"^(?:custom:)?\s*(\d+(?:\.\d+)?)\s*[xX]\s*(\d+(?:\.\d+)?)\s*(?:mm)?$"
)


@dataclass(frozen=True, slots=True)
class PaperFormat:
    """Physical page dimensions in millimeters with typographic point helpers."""

    name: str
    slug: str
    width_millimeters: float
    height_millimeters: float

    @property
    def width_points(self) -> float:
        """Return the page width in typographic points."""
        return self.width_millimeters * POINTS_PER_MILLIMETER

    @property
    def height_points(self) -> float:
        """Return the page height in typographic points."""
        return self.height_millimeters * POINTS_PER_MILLIMETER


_BUILT_IN_PAPERS: dict[str, PaperFormat] = {
    "a4": PaperFormat(
        name="DIN A4",
        slug="a4",
        width_millimeters=210.0,
        height_millimeters=297.0,
    ),
    "us-letter": PaperFormat(
        name="US Letter",
        slug="us_letter",
        width_millimeters=215.9,
        height_millimeters=279.4,
    ),
    "letter": PaperFormat(
        name="US Letter",
        slug="us_letter",
        width_millimeters=215.9,
        height_millimeters=279.4,
    ),
    "a5": PaperFormat(
        name="DIN A5",
        slug="a5",
        width_millimeters=148.0,
        height_millimeters=210.0,
    ),
}


def parse_paper_format(specification: str) -> PaperFormat:
    """Resolve a named paper preset or custom ``WxH`` millimeter specification."""
    normalized = specification.strip().lower().replace("_", "-")
    if normalized in _BUILT_IN_PAPERS:
        return _BUILT_IN_PAPERS[normalized]

    match = _CUSTOM_PAPER_PATTERN.match(normalized)
    if match is None:
        supported = ", ".join(sorted(_BUILT_IN_PAPERS))
        raise ValueError(
            f"Unsupported paper format {specification!r}. "
            f"Use one of ({supported}) or 'WxH' in millimeters (e.g. '200x280')."
        )

    width_millimeters = float(match.group(1))
    height_millimeters = float(match.group(2))
    if width_millimeters <= 20.0 or height_millimeters <= 20.0:
        raise ValueError(
            "Paper dimensions must exceed 20mm: "
            f"{width_millimeters}x{height_millimeters}"
        )

    return PaperFormat(
        name=f"Custom ({width_millimeters:g}x{height_millimeters:g} mm)",
        slug=f"custom_{width_millimeters:g}x{height_millimeters:g}".replace(".", "_"),
        width_millimeters=width_millimeters,
        height_millimeters=height_millimeters,
    )


class _StrictStyleModel(BaseModel):
    """Base Pydantic configuration forbidding unexpected style keys."""

    model_config = ConfigDict(extra="forbid")


class PageMargins(_StrictStyleModel):
    """Global outer page margins plus inner seam margins between main and sidebar."""

    top_points: float = Field(default=20.0, ge=0.0, le=120.0)
    bottom_points: float = Field(default=20.0, ge=0.0, le=120.0)
    left_points: float = Field(default=22.0, ge=0.0, le=120.0)
    right_points: float = Field(default=22.0, ge=0.0, le=120.0)
    main_inner_points: float = Field(default=16.0, ge=0.0, le=120.0)
    sidebar_inner_points: float = Field(default=16.0, ge=0.0, le=120.0)


class ColorPalette(_StrictStyleModel):
    """Theme color palette expressed in CSS hex notation."""

    page_background: str = "#FFFFFF"
    sidebar_background: str = "#F1F3F5"
    accent: str = "#25445C"
    text_primary: str = "#161B22"
    text_secondary: str = "#4B5563"
    rule: str = "#D5DCE3"


class HeadingStyle(_StrictStyleModel):
    """Visual specification for a single heading hierarchy level."""

    size_points: float = Field(gt=4.0, le=140.0)
    weight: Literal["regular", "medium", "semibold", "bold", "extrabold"] = "bold"
    italic: bool = False
    uppercase: bool = False
    letter_spacing_em: float = Field(default=0.0, ge=-0.05, le=0.25)
    color: str = "#15181C"
    rule_below: bool = False
    rule_color: str = "#D0D4D9"
    rule_thickness_points: float = Field(default=0.55, ge=0.1, le=8.0)
    rule_offset_top_points: float = Field(default=5.0, ge=0.0, le=30.0)
    rule_bleed_to_sidebar: bool = False
    rule_rounded_caps: bool = False
    hyphenate: bool | None = None
    no_wrap: bool = False


class DividerStyle(_StrictStyleModel):
    """Default presentation settings for standalone divider elements."""

    thickness_points: float = Field(default=0.6, gt=0.1, le=10.0)
    length_percent: float = Field(default=100.0, gt=1.0, le=100.0)
    color: str | None = None
    rounded_caps: bool = False
    bleed_to_sidebar: bool = False


class ImageStyle(_StrictStyleModel):
    """Default framing settings for image elements."""

    aspect_ratio: float = Field(default=0.80, gt=0.1, le=5.0)
    radius_points: float = Field(default=4.0, ge=0.0, le=200.0)
    grayscale: bool = False
    border: bool = False


class TypographyConfiguration(_StrictStyleModel):
    """Unified typography rules applied identically across all document regions."""

    font_families: list[str] = Field(
        default_factory=lambda: ["Montserrat", "Avenir Next", "Helvetica Neue", "Arial"]
    )
    heading_1: HeadingStyle = Field(
        default_factory=lambda: HeadingStyle(
            size_points=21.0,
            weight="bold",
            uppercase=False,
            letter_spacing_em=0.0,
            color="#121417",
        )
    )
    heading_2: HeadingStyle = Field(
        default_factory=lambda: HeadingStyle(
            size_points=11.8,
            weight="bold",
            uppercase=True,
            letter_spacing_em=0.04,
            color="#1A1D21",
            rule_below=False,
        )
    )
    heading_3: HeadingStyle = Field(
        default_factory=lambda: HeadingStyle(
            size_points=9.8,
            weight="bold",
            uppercase=False,
            letter_spacing_em=0.0,
            color="#15181C",
        )
    )
    heading_4: HeadingStyle = Field(
        default_factory=lambda: HeadingStyle(
            size_points=9.3,
            weight="regular",
            italic=True,
            uppercase=False,
            letter_spacing_em=0.0,
            color="#353B42",
        )
    )
    body_size_points: float = Field(default=9.3, gt=4.0, le=72.0)
    body_color: str = "#22262B"
    sidebar_heading_color: str | None = None
    sidebar_body_color: str | None = None
    muted_color: str = "#4A525A"
    line_leading_em: float = Field(default=0.64, ge=0.2, le=1.5)
    hyphenate_body: bool = False
    hyphenate_headings: bool = False
    hyphenate_sidebar_headings: bool = True
    minimum_body_points: float = Field(default=7.2, gt=4.0, le=30.0)
    maximum_body_points: float = Field(default=13.0, gt=4.0, le=72.0)
    heading_scale_exponent: float = Field(default=1.0, ge=0.5, le=1.5)

    @property
    def minimum_font_scale(self) -> float:
        """Compute the proportional lower font-scale bound from minimum body size."""
        return min(1.0, self.minimum_body_points / self.body_size_points)

    @property
    def maximum_font_scale(self) -> float:
        """Compute the proportional upper font-scale bound from maximum body size."""
        return max(1.0, self.maximum_body_points / self.body_size_points)

    def scale_size(
        self,
        baseline_points: float,
        font_scale: float,
        *,
        is_heading: bool = False,
    ) -> float:
        """Scale a baseline font size proportionally by ``font_scale``."""
        effective_scale = (
            font_scale**self.heading_scale_exponent if is_heading else font_scale
        )
        return round(baseline_points * effective_scale, 3)

    def heading_style_for_level(self, level: int) -> HeadingStyle:
        """Return the ``HeadingStyle`` matching heading level 1..4."""
        mapping: dict[int, HeadingStyle] = {
            1: self.heading_1,
            2: self.heading_2,
            3: self.heading_3,
            4: self.heading_4,
        }
        return mapping[level]


class SpacingConfiguration(_StrictStyleModel):
    """Contextual inter-block and intra-block spacing rules shared across regions."""

    block_gap_points: float = Field(default=10.0, ge=0.0, le=60.0)
    section_heading_before_points: float = Field(default=14.0, ge=0.0, le=60.0)
    rule_gap_points: float = Field(default=7.0, ge=0.0, le=30.0)
    default_element_gap_points: float = Field(default=5.5, ge=0.0, le=40.0)
    heading_1_after_points: float = Field(default=8.0, ge=0.0, le=40.0)
    heading_2_after_points: float = Field(default=7.0, ge=0.0, le=40.0)
    heading_3_after_points: float = Field(default=5.5, ge=0.0, le=30.0)
    heading_4_after_heading_4_points: float = Field(default=3.5, ge=0.0, le=30.0)
    heading_4_after_heading_3_points: float = Field(default=5.5, ge=0.0, le=30.0)
    list_item_gap_points: float = Field(default=5.5, ge=0.0, le=30.0)
    contact_item_gap_points: float = Field(default=10.0, ge=0.0, le=36.0)
    minimum_spacing_scale: float = Field(default=0.68, gt=0.2, le=1.0)
    maximum_spacing_scale: float = Field(default=1.55, ge=1.0, le=3.0)


class AutoLayoutConfiguration(_StrictStyleModel):
    """Solver configuration controlling automatic width, spacing, and font fit."""

    enabled: bool = True
    fit_mode: Literal["shrink_only", "fill_page"] = "fill_page"
    scale_spacings: bool = True
    scale_fonts: bool = True
    no_wrap_strategy: Literal[
        "widen_region_then_shrink_level",
        "shrink_level_only",
        "widen_region_only",
    ] = "widen_region_then_shrink_level"
    target_pages: int = Field(default=1, ge=1, le=20)
    sidebar_width_mode: Literal["auto", "fixed"] = "auto"
    sidebar_width_percent: int = Field(default=34, ge=18, le=50)
    sidebar_width_min_percent: int = Field(default=29, ge=18, le=48)
    sidebar_width_max_percent: int = Field(default=38, ge=20, le=52)
    sidebar_width_step_percent: int = Field(default=1, ge=1, le=5)
    fill_target_min: float = Field(default=0.93, ge=0.5, le=1.0)
    fill_target_max: float = Field(default=0.985, ge=0.7, le=1.0)
    overflow_policy: Literal["spill", "report_error", "force_fit"] = "spill"
    binary_search_steps: int = Field(default=9, ge=4, le=20)


class StyleConfiguration(_StrictStyleModel):
    """Complete style and layout configuration loaded from presets and overrides."""

    layout_preset: Literal[
        "sidebar-modern",
        "editorial-classic",
        "top-banner-split",
    ] = "sidebar-modern"
    paper: str = "a4"
    sidebar_position: Literal["left", "right"] = "right"
    sidebar_continuation: Literal["all_pages", "first_page_only"] = "all_pages"
    sidebar_heading_2_rule: bool = False
    show_symbols: bool = True
    hide_images: bool = False
    header_image_width_points: float = Field(default=94.0, ge=40.0, le=220.0)
    default_bullet_style: Literal["none", "disc", "dash"] = "none"
    contact_orientation_by_region: dict[str, Literal["vertical", "inline"]] = Field(
        default_factory=lambda: {
            "header": "inline",
            "main": "vertical",
            "sidebar": "vertical",
        }
    )
    divider: DividerStyle = Field(default_factory=DividerStyle)
    image: ImageStyle = Field(default_factory=ImageStyle)
    debug_overlay: bool = False
    margins: PageMargins = Field(default_factory=PageMargins)
    colors: ColorPalette = Field(default_factory=ColorPalette)
    typography: TypographyConfiguration = Field(default_factory=TypographyConfiguration)
    spacing: SpacingConfiguration = Field(default_factory=SpacingConfiguration)
    auto_layout: AutoLayoutConfiguration = Field(
        default_factory=AutoLayoutConfiguration
    )
