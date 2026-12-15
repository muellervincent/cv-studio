"""Structured document IR models for generic block-based CV definitions.

All models represent pure declarative YAML structures without Markdown parsing.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

__all__ = [
    "BlockElement",
    "ContactElement",
    "ContactItem",
    "CvDocument",
    "DividerElement",
    "DocumentMetadata",
    "GenericBlock",
    "HeadingElement",
    "ImageElement",
    "ListElement",
    "ParagraphElement",
    "ProfileDefinition",
    "RegionMappingDocument",
    "SplitRowElement",
]


class _StrictDocumentModel(BaseModel):
    """Base Pydantic configuration forbidding unexpected YAML keys."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class HeadingElement(_StrictDocumentModel):
    """Heading element supporting levels 1 through 4."""

    type: Literal["heading"] = "heading"
    level: Literal[1, 2, 3, 4]
    text: str = Field(min_length=1)
    language: str | None = None
    rule_below: bool | None = None
    no_wrap: bool | None = None


class ParagraphElement(_StrictDocumentModel):
    """Plain prose paragraph element."""

    type: Literal["paragraph"] = "paragraph"
    text: str = Field(min_length=1)
    language: str | None = None
    no_wrap: bool = False


class ListElement(_StrictDocumentModel):
    """Ordered vertical list of concise items."""

    type: Literal["list"] = "list"
    items: list[str] = Field(min_length=1)
    bullet_style: Literal["none", "disc", "dash"] | None = None
    language: str | None = None
    no_wrap_items: bool = False


class ContactItem(_StrictDocumentModel):
    """Single contact or external profile entry."""

    text: str = Field(min_length=1)
    symbol: str | None = None
    url: str | None = None
    language: str | None = None
    no_wrap: bool = False


class ContactElement(_StrictDocumentModel):
    """Group of contact entries rendered vertically or inline."""

    type: Literal["contact"] = "contact"
    items: list[ContactItem] = Field(min_length=1)
    orientation: Literal["vertical", "inline"] | None = None


class SplitRowElement(_StrictDocumentModel):
    """Single horizontal row pairing left-aligned and right-aligned text."""

    type: Literal["split_row"] = "split_row"
    left_text: str = Field(min_length=1)
    right_text: str = Field(min_length=1)
    left_emphasis: Literal["regular", "semibold", "bold", "italic"] = "semibold"
    right_emphasis: Literal["regular", "semibold", "bold", "italic"] = "italic"
    language: str | None = None
    no_wrap: bool = False


class ImageElement(_StrictDocumentModel):
    """Image element with declarative focal-point cropping and framing."""

    type: Literal["image"] = "image"
    path: str = Field(min_length=1)
    aspect_ratio: float | None = Field(default=None, gt=0.1, le=5.0)
    crop_focus_x: float = Field(default=0.5, ge=0.0, le=1.0)
    crop_focus_y: float = Field(default=0.25, ge=0.0, le=1.0)
    zoom: float = Field(default=1.0, ge=1.0, le=4.0)
    radius_points: float | None = Field(default=None, ge=0.0, le=200.0)
    grayscale: bool | None = None
    border: bool | None = None
    max_width_percent: float = Field(default=100.0, gt=5.0, le=100.0)


class DividerElement(_StrictDocumentModel):
    """Standalone horizontal rule element independent of any heading."""

    type: Literal["divider"] = "divider"
    thickness_points: float | None = Field(default=None, gt=0.1, le=10.0)
    length_percent: float | None = Field(default=None, gt=1.0, le=100.0)
    color: str | None = None
    rounded_caps: bool | None = None
    bleed_to_sidebar: bool | None = None


BlockElement = Annotated[
    HeadingElement
    | ParagraphElement
    | ListElement
    | ContactElement
    | SplitRowElement
    | ImageElement
    | DividerElement,
    Field(discriminator="type"),
]


class GenericBlock(_StrictDocumentModel):
    """Generic ordered container of typed elements placed into a layout region."""

    identifier: str = Field(alias="id", min_length=1)
    elements: list[BlockElement] = Field(min_length=1)
    keep_together: bool = True
    tags: list[str] = Field(default_factory=list)
    language: str | None = None
    space_before_points: float | None = Field(default=None, ge=0.0)
    space_after_points: float | None = Field(default=None, ge=0.0)


class ProfileDefinition(_StrictDocumentModel):
    """Named profile override for filtering blocks and toggling presentation flags."""

    include_tags: list[str] = Field(default_factory=list)
    exclude_tags: list[str] = Field(default_factory=list)
    hide_images: bool | None = None
    show_symbols: bool | None = None
    paper: str | None = None
    language_override: str | None = None


class DocumentMetadata(_StrictDocumentModel):
    """PDF document metadata properties."""

    title: str | None = None
    author: str | None = None
    subject: str | None = None


class RegionMappingDocument(_StrictDocumentModel):
    """Template mapping defining regions and display elements with data refs."""

    regions: dict[str, list[dict[str, object]]] = Field(min_length=1)


class CvDocument(_StrictDocumentModel):
    """Top-level validated CV document model parsed from YAML.

    Supports either pre-rendered ``regions`` or pure structured ``content``
    data combined with a template mapping file via ``--mapping``.
    """

    language: str = Field(default="de", min_length=2, max_length=10)
    metadata: DocumentMetadata = Field(default_factory=DocumentMetadata)
    profiles: dict[str, ProfileDefinition] = Field(default_factory=dict)
    regions: dict[str, list[GenericBlock]] = Field(default_factory=dict)
    content: dict[str, object] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_content_or_regions(self) -> CvDocument:
        """Ensure either ``regions`` or ``content`` is populated."""
        if not self.regions and not self.content:
            raise ValueError(
                "CvDocument must define either non-empty 'regions' or 'content'."
            )
        if self.regions and self.content:
            raise ValueError(
                "CvDocument cannot define both 'regions' and 'content' simultaneously."
            )
        return self
