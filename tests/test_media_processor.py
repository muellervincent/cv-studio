"""Tests for declarative image cropping, focal framing, grayscale, and caching."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from cv_studio.core.document_models import ImageElement
from cv_studio.core.media import MediaProcessor


def test_media_processor_crops_resizes_and_caches(tmp_path: Path) -> None:
    """Raster images crop to target aspect ratio and reuse deterministic cache."""
    source_image_path = tmp_path / "portrait_raw.jpg"
    Image.new("RGB", (1200, 1600), color=(40, 80, 120)).save(source_image_path)

    processor = MediaProcessor(cache_directory=tmp_path / ".cache")
    element = ImageElement(
        path="portrait_raw.jpg",
        aspect_ratio=0.75,
        crop_focus_x=0.5,
        crop_focus_y=0.3,
        zoom=1.5,
        grayscale=True,
    )

    output_first = processor.prepare_image(
        source_path=source_image_path,
        element=element,
        target_width_points=144.0,
        dpi=300,
    )
    output_second = processor.prepare_image(
        source_path=source_image_path,
        element=element,
        target_width_points=144.0,
        dpi=300,
    )

    assert output_first == output_second
    assert output_first.is_file()
    with Image.open(output_first) as processed:
        assert processed.width == 600
        assert round(processed.width / processed.height, 2) == 0.75


def test_media_processor_svg_passthrough(tmp_path: Path) -> None:
    """Vector SVG images pass through untouched without rasterization."""
    svg_path = tmp_path / "avatar.svg"
    svg_path.write_text('<svg xmlns="http://www.w3.org/2000/svg"/>', encoding="utf-8")
    processor = MediaProcessor(cache_directory=tmp_path / ".cache")
    result = processor.prepare_image(
        source_path=svg_path,
        element=ImageElement(path="avatar.svg"),
        target_width_points=150.0,
    )
    assert result == svg_path
