"""Declarative media pipeline for HEIC/raster cropping, focal framing, and DPI."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pillow_heif
from PIL import Image, ImageOps

from cv_studio.core.document_models import ImageElement

__all__ = ["MediaProcessor"]

_HEIF_REGISTERED: bool = False


def _ensure_heif_support() -> None:
    """Register the HEIF/HEIC Pillow opener lazily once per process."""
    global _HEIF_REGISTERED
    if not _HEIF_REGISTERED:
        pillow_heif.register_heif_opener()
        _HEIF_REGISTERED = True


def _compute_focal_crop_box(
    source_width: int,
    source_height: int,
    target_aspect_ratio: float,
    focus_x: float,
    focus_y: float,
    zoom: float,
) -> tuple[int, int, int, int]:
    """Compute pixel crop bounds centered near ``(focus_x, focus_y)``."""
    source_aspect_ratio = source_width / source_height
    if source_aspect_ratio > target_aspect_ratio:
        base_crop_height = float(source_height)
        base_crop_width = base_crop_height * target_aspect_ratio
    else:
        base_crop_width = float(source_width)
        base_crop_height = base_crop_width / target_aspect_ratio

    crop_width = max(1, int(round(base_crop_width / zoom)))
    crop_height = max(1, int(round(base_crop_height / zoom)))

    center_x = focus_x * source_width
    center_y = focus_y * source_height

    left = int(round(center_x - crop_width / 2.0))
    top = int(round(center_y - crop_height / 2.0))

    left = max(0, min(left, source_width - crop_width))
    top = max(0, min(top, source_height - crop_height))
    return (left, top, left + crop_width, top + crop_height)


class MediaProcessor:
    """Prepares and caches cropped, print-optimized images for PDF rendering."""

    def __init__(self, cache_directory: Path) -> None:
        """Initialize the media processor backed by ``cache_directory``."""
        self._cache_directory = cache_directory.resolve()

    def prepare_image(
        self,
        source_path: Path,
        element: ImageElement,
        target_width_points: float,
        dpi: int = 300,
        *,
        default_aspect_ratio: float = 0.78,
        default_grayscale: bool = False,
    ) -> Path:
        """Crop, optionally grayscale, downscale to target DPI, and cache an image."""
        if source_path.suffix.lower() == ".svg":
            return source_path

        _ensure_heif_support()
        self._cache_directory.mkdir(parents=True, exist_ok=True)

        effective_aspect_ratio = (
            element.aspect_ratio
            if element.aspect_ratio is not None
            else default_aspect_ratio
        )
        effective_grayscale = (
            element.grayscale if element.grayscale is not None else default_grayscale
        )

        source_stat = source_path.stat()
        target_pixel_width = max(
            120,
            int(round((target_width_points / 72.0) * dpi)),
        )
        cache_key_payload = "|".join(
            [
                str(source_path.resolve()),
                str(source_stat.st_mtime_ns),
                str(source_stat.st_size),
                f"{effective_aspect_ratio:.4f}",
                f"{element.crop_focus_x:.4f}",
                f"{element.crop_focus_y:.4f}",
                f"{element.zoom:.4f}",
                str(effective_grayscale),
                str(target_pixel_width),
            ]
        )
        digest = hashlib.sha256(cache_key_payload.encode("utf-8")).hexdigest()[:16]

        with Image.open(source_path) as raw_image:
            oriented = ImageOps.exif_transpose(raw_image)
            has_alpha = "A" in oriented.getbands()
            extension = "png" if has_alpha else "jpg"
            cached_output = (
                self._cache_directory / f"{source_path.stem}_{digest}.{extension}"
            )
            if cached_output.is_file():
                return cached_output

            crop_box = _compute_focal_crop_box(
                source_width=oriented.width,
                source_height=oriented.height,
                target_aspect_ratio=effective_aspect_ratio,
                focus_x=element.crop_focus_x,
                focus_y=element.crop_focus_y,
                zoom=element.zoom,
            )
            cropped = oriented.crop(crop_box)

            if cropped.width > target_pixel_width:
                target_pixel_height = max(
                    1,
                    int(round(target_pixel_width / effective_aspect_ratio)),
                )
                resized = cropped.resize(
                    (target_pixel_width, target_pixel_height),
                    resample=Image.Resampling.LANCZOS,
                )
            else:
                resized = cropped

            if effective_grayscale:
                if has_alpha:
                    alpha_channel = resized.getchannel("A")
                    grayscale_image = resized.convert("L").convert("RGBA")
                    grayscale_image.putalpha(alpha_channel)
                    final_image = grayscale_image
                else:
                    final_image = resized.convert("L").convert("RGB")
            elif has_alpha:
                final_image = resized.convert("RGBA")
            else:
                final_image = resized.convert("RGB")

            if extension == "png":
                final_image.save(cached_output, format="PNG", optimize=True)
            else:
                final_image.save(
                    cached_output,
                    format="JPEG",
                    quality=92,
                    optimize=True,
                )
            return cached_output
