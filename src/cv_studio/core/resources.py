"""Layered resource resolution across project-local and shared root folders."""

from __future__ import annotations

import re
from pathlib import Path

__all__ = [
    "ResourceResolver",
    "discover_workspace_root",
    "get_bundled_resources_directory",
]

_STROKE_REPLACEMENT_PATTERN = re.compile(
    r'stroke="(?:#3B424A|currentColor)"',
    flags=re.IGNORECASE,
)
_FILL_REPLACEMENT_PATTERN = re.compile(
    r'fill="(?:#3B424A|currentColor)"',
    flags=re.IGNORECASE,
)

_CURATED_TEXLIVE_FONT_FAMILIES: tuple[str, ...] = (
    "cm-unicode",
    "montserrat",
    "inter",
    "fira",
    "ebgaramond",
    "libertinus-fonts",
    "xcharter",
    "newcomputermodern",
)

_MACOS_FONT_DIRECTORIES: tuple[Path, ...] = (
    Path("/System/Library/Fonts"),
    Path("/System/Library/Fonts/Supplemental"),
    Path("/Library/Fonts"),
    Path.home() / "Library" / "Fonts",
)


def get_bundled_resources_directory() -> Path:
    """Return the package-bundled default ``resources`` directory."""
    return (Path(__file__).resolve().parent.parent / "resources").resolve()


def discover_workspace_root(starting_path: Path) -> Path:
    """Walk upward from ``starting_path`` to locate the repository root directory."""
    resolved = starting_path.resolve()
    search_start = resolved if resolved.is_dir() else resolved.parent
    for candidate in (search_start, *search_start.parents):
        if (candidate / "pyproject.toml").is_file():
            return candidate
    return search_start


class ResourceResolver:
    """Resolves assets, vector symbols, and font folders using consistent layering.

    Lookup order for assets, symbols, and fonts:
    1. ``<project_directory>/resources/{assets,fonts,symbols}``
    2. ``<shared_resources_directory>/{assets,fonts,symbols}``
    3. ``<bundled_resources_directory>/{assets,fonts,symbols}`` (packaged defaults)
    4. Curated TeX Live OpenType directories and macOS system font directories.
    """

    def __init__(
        self,
        project_directory: Path,
        shared_resources_directory: Path | None = None,
        bundled_resources_directory: Path | None = None,
    ) -> None:
        """Initialize the resolver for a specific CV project directory."""
        self._project_directory = project_directory.resolve()
        workspace_root = discover_workspace_root(self._project_directory)
        self._shared_resources_directory = (
            shared_resources_directory.resolve()
            if shared_resources_directory is not None
            else (workspace_root / "resources").resolve()
        )
        self._bundled_resources_directory = (
            bundled_resources_directory.resolve()
            if bundled_resources_directory is not None
            else get_bundled_resources_directory()
        )
        self._workspace_root = workspace_root

    @property
    def project_directory(self) -> Path:
        """Return the active CV project directory."""
        return self._project_directory

    @property
    def shared_resources_directory(self) -> Path:
        """Return the shared root ``resources`` directory."""
        return self._shared_resources_directory

    @property
    def bundled_resources_directory(self) -> Path:
        """Return the package-bundled default ``resources`` directory."""
        return self._bundled_resources_directory

    @property
    def workspace_root(self) -> Path:
        """Return the enclosing workspace root directory."""
        return self._workspace_root

    def resolve_asset(self, asset_path: str) -> Path:
        """Resolve an image or asset path against project and shared asset folders."""
        candidate_input = Path(asset_path)
        if candidate_input.is_absolute():
            if candidate_input.is_file():
                return candidate_input
            raise FileNotFoundError(f"Absolute asset path does not exist: {asset_path}")

        search_candidates = [
            self._project_directory / "resources" / "assets" / candidate_input,
            self._project_directory / candidate_input,
            self._shared_resources_directory / "assets" / candidate_input,
            self._workspace_root / candidate_input,
            self._bundled_resources_directory / "assets" / candidate_input,
        ]
        for candidate in search_candidates:
            if candidate.is_file():
                return candidate.resolve()

        searched_display = ", ".join(str(path) for path in search_candidates)
        raise FileNotFoundError(
            f"Asset {asset_path!r} could not be found. Searched: {searched_display}"
        )

    def resolve_symbol_svg(
        self,
        symbol_name: str,
        stroke_color: str | None = None,
    ) -> str:
        """Load an SVG symbol by name and optionally recolor its strokes."""
        normalized_name = symbol_name.strip()
        filename = (
            normalized_name
            if normalized_name.lower().endswith(".svg")
            else f"{normalized_name}.svg"
        )
        search_candidates = [
            self._project_directory / "resources" / "symbols" / filename,
            self._shared_resources_directory / "symbols" / filename,
            self._bundled_resources_directory / "symbols" / filename,
        ]
        resolved_path: Path | None = None
        for candidate in search_candidates:
            if candidate.is_file():
                resolved_path = candidate
                break

        if resolved_path is None:
            searched_display = ", ".join(str(path) for path in search_candidates)
            raise FileNotFoundError(
                f"Symbol {symbol_name!r} could not be found. "
                f"Searched: {searched_display}"
            )

        svg_content = resolved_path.read_text(encoding="utf-8")
        if stroke_color is not None:
            svg_content = _STROKE_REPLACEMENT_PATTERN.sub(
                f'stroke="{stroke_color}"',
                svg_content,
            )
            svg_content = _FILL_REPLACEMENT_PATTERN.sub(
                f'fill="{stroke_color}"',
                svg_content,
            )
        return svg_content

    def collect_font_directories(self) -> list[str]:
        """Collect all available project, shared, bundled, TeX Live, and system dirs."""
        directories: list[Path] = [
            self._project_directory / "resources" / "fonts",
            self._shared_resources_directory / "fonts",
            self._bundled_resources_directory / "fonts",
        ]

        texlive_root = Path("/usr/local/texlive")
        if texlive_root.is_dir():
            for year_directory in sorted(texlive_root.iterdir(), reverse=True):
                opentype_public = (
                    year_directory / "texmf-dist" / "fonts" / "opentype" / "public"
                )
                if not opentype_public.is_dir():
                    continue
                for family_folder in _CURATED_TEXLIVE_FONT_FAMILIES:
                    candidate_dir = opentype_public / family_folder
                    if candidate_dir.is_dir():
                        directories.append(candidate_dir)
                break

        directories.extend(_MACOS_FONT_DIRECTORIES)

        unique_existing: list[str] = []
        seen: set[str] = set()
        for directory in directories:
            if directory.is_dir():
                resolved = str(directory.resolve())
                if resolved not in seen:
                    seen.add(resolved)
                    unique_existing.append(resolved)
        return unique_existing
