# cv-studio

A generic, block-based Curriculum Vitae engine written in Python with a backend-agnostic multi-stage auto-layout solver, declarative media/HEIC cropping, and Typst PDF rendering.

## Highlights

- **Strict Separation of Content, Mapping & Style (3-File Workflow) + Compact 2-File Mode:**
  - **3-File Mode (Recommended):** Keep pure structured data in `content:` YAML (no layout or formatting directives), define display structure (`heading`, `paragraph`, `list`, `split_row`, `divider`, `contact`, `image`) with `text_ref` / `items_ref` / `prefix_ref` / `image_ref` / `when` / `optional` in a `--mapping` template YAML, and reuse design tokens freely via `--style` YAML.
  - **Compact 2-File Mode:** Place blocks directly under `regions:` inside a single CV YAML (used by `showcase_top_banner_split`).
- **Pure Structured YAML (No Markdown):** Ordered typed elements (`heading` levels 1–4, `paragraph`, `list`, `contact`, `split_row`, `image`, `divider`), with per-block and per-element `language` overrides for multi-language hyphenation and typography (`de`, `en`, `fr`, etc.).
- **Multi-Stage Auto-Layout Solver:**
  1. Automatic sidebar width balancing (`sidebar_width_mode: auto`).
  2. Elastic spacing compression and optional page-filling expansion (`fit_mode: fill_page | shrink_only`, `scale_spacings: true | false`) applied uniformly across all regions.
  3. Coupled proportional font scaling across all regions (`scale_fonts: true | false`).
  4. Element-level `no_wrap: true` protection (widens the enclosing region first, or uniformly scales down all elements of that heading/text level).
  5. Explicit overflow policies (`spill`, `report_error`, `force_fit`).
- **Conflict-Free Outer & Seam Margins:** Flat `margins` (`top_points`, `bottom_points`, `left_points`, `right_points`) plus dedicated inner seam margins (`main_inner_points`, `sidebar_inner_points`) where `main` meets `sidebar`.
- **Declarative Media Pipeline:** Native `.HEIC`, `.JPG`, `.PNG`, `.WebP`, and `.SVG` support via Pillow + `pillow-heif`, automatic EXIF orientation, focal-point cropping (`aspect_ratio`, `crop_focus_x`, `crop_focus_y`, `zoom`), and 300-DPI print optimization cached under `.cv-studio-cache/`.
- **Multi-Format & Built-in Presets:** First-class support for `a4`, `us-letter`, `a5`, and custom `WxH` millimeter formats across 3 built-in layouts (`sidebar-modern`, `editorial-classic`, `top-banner-split`).
- **Backend-Agnostic Architecture:** The layout solver communicates strictly through the `DocumentBackend` protocol (`src/cv_studio/backends/protocol.py`). `TypstBackend` is bundled by default; future HTML/CSS or LaTeX backends can be registered via `CvStudioEngine.register_backend(...)`.

## Project Structure

```text
cv-studio/
├── pyproject.toml
├── src/cv_studio/
│   ├── core/          # YAML/Pydantic document, mapping & style models, loader, resources, media
│   ├── presets/       # Built-in layout presets (sidebar-modern, editorial-classic, top-banner-split)
│   ├── backends/      # DocumentBackend protocol + TypstBackend
│   ├── layout/        # Backend-agnostic 4-stage AutoLayoutSolver
│   ├── engine.py      # High-level CvStudioEngine facade
│   ├── cli/           # argparse CLI (build, watch, check, schema)
│   └── resources/     # Bundled default assets and vector SVG symbols
├── examples/          # Self-contained CV projects (each with YAML + resources/ + local output/)
│   ├── showcase_sidebar_modern/    # 3-file mode: cv_de.yaml + sidebar_mapping.yaml + sidebar_style.yaml
│   ├── showcase_editorial_classic/ # 3-file mode + profiles: cv_en.yaml + editorial_mapping.yaml + editorial_style.yaml
│   └── showcase_top_banner_split/  # Compact 2-file mode: cv_en.yaml (regions) + style.yaml
└── tests/             # Unit and integration tests (pytest)
```

> **Resource Lookup Order:** For every CV project, `cv-studio` resolves `assets/`, `fonts/`, and `symbols/` first from `<project_dir>/resources/`, then from an enclosing workspace `resources/` directory (if present), then from the package-bundled `src/cv_studio/resources/` defaults, and finally from installed MacTeX OpenType and macOS system font directories.

## Global CLI Installation (`uv tool`)

Install `cv-studio` globally into `~/.local/bin` so you can run it from any standalone CV repository:

```zsh
# Editable install (picks up local engine edits immediately)
uv tool install --editable /path/to/cv-studio

# Or non-editable install
uv tool install /path/to/cv-studio
```

## Quick Start

All commands run inside the isolated `uv` environment—no global `pip` installation required.

### 1. Build a CV to PDF

```zsh
# 3-file workflow (content + mapping + style; outputs to <cv_dir>/output/ by default)
uv run cv-studio build examples/showcase_sidebar_modern/cv_de.yaml \
  --style examples/showcase_sidebar_modern/sidebar_style.yaml \
  --mapping examples/showcase_sidebar_modern/sidebar_mapping.yaml

# Compact 2-file workflow (regions defined directly inside cv_en.yaml)
uv run cv-studio build examples/showcase_top_banner_split/cv_en.yaml \
  --style examples/showcase_top_banner_split/style.yaml
```

### 2. Switch Paper Format, Profile, or Auto-Layout Options

```zsh
# Render the exact same CV for US Letter
uv run cv-studio build examples/showcase_sidebar_modern/cv_de.yaml \
  --style examples/showcase_sidebar_modern/sidebar_style.yaml \
  --mapping examples/showcase_sidebar_modern/sidebar_mapping.yaml \
  --paper us-letter

# Apply a named profile defined in the CV YAML (e.g. academic vs. industry)
uv run cv-studio build examples/showcase_editorial_classic/cv_en.yaml \
  --style examples/showcase_editorial_classic/editorial_style.yaml \
  --mapping examples/showcase_editorial_classic/editorial_mapping.yaml \
  --profile industry

# Override layout options on the fly
uv run cv-studio build path/to/cv.yaml \
  --style path/to/style.yaml \
  --mapping path/to/mapping.yaml \
  --paper a4 \
  --fit-mode fill_page \
  --no-symbols \
  --hide-images \
  --debug \
  --output-name my_custom_cv
```

### 3. Live Watch Mode (Auto-Rebuild on Save)

```zsh
uv run cv-studio watch examples/showcase_sidebar_modern/cv_de.yaml \
  --style examples/showcase_sidebar_modern/sidebar_style.yaml \
  --mapping examples/showcase_sidebar_modern/sidebar_mapping.yaml \
  --output-name cv_de_preview
```

Keep the generated PDF open in Preview, Skim, or VS Code—every save to the CV YAML, mapping YAML, style YAML, or local assets triggers an automatic re-solve and rebuild. Press `Ctrl+C` to stop watching.

### 4. Validate Schema, Resources & Layout Fit

```zsh
uv run cv-studio check examples/showcase_editorial_classic/cv_en.yaml \
  --style examples/showcase_editorial_classic/editorial_style.yaml \
  --mapping examples/showcase_editorial_classic/editorial_mapping.yaml
```

### 5. Export JSON Schemas for VS Code Autocomplete

```zsh
uv run cv-studio schema --output-dir resources/schemas
```

## Declarative Image Cropping

Original photos (including Apple `.HEIC` files) remain untouched. Set focal-point crop metadata in your CV YAML (`content.portrait` or inline `image` elements), and visual framing (`aspect_ratio`, `radius_points`, `grayscale`, `border`) either per element or globally in your style YAML:

```yaml
# Inside content YAML:
portrait:
  path: "portrait.HEIC"       # Resolved from <project>/resources/assets/, workspace resources/, or bundled defaults
  crop_focus_x: 0.50          # Horizontal focal center (0.0 = left, 1.0 = right)
  crop_focus_y: 0.30          # Vertical focal center (0.0 = top, 1.0 = bottom)
  zoom: 1.2                   # Zoom factor >= 1.0
```

## Development & Verification

```zsh
# Lint and format check
uv run ruff check src tests
uv run ruff format --check src tests

# Run full test suite (unit + backend-agnostic solver + Typst integration)
uv run pytest -v
```
