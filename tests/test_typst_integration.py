"""Integration tests building showcase examples through TypstBackend."""

from __future__ import annotations

from pathlib import Path

from cv_studio.core.resources import discover_workspace_root
from cv_studio.engine import BuildRequest, CvStudioEngine


def _repo_root() -> Path:
    return discover_workspace_root(Path(__file__))


def test_showcase_sidebar_modern_builds_a4_and_us_letter(tmp_path: Path) -> None:
    """Two-column sidebar preset compiles cleanly for A4 and US Letter."""
    engine = CvStudioEngine()
    example_dir = _repo_root() / "examples" / "showcase_sidebar_modern"

    for paper in ("a4", "us-letter"):
        outcome = engine.build(
            BuildRequest(
                cv_yaml_path=example_dir / "cv_de.yaml",
                style_yaml_path=example_dir / "sidebar_style.yaml",
                mapping_yaml_path=example_dir / "sidebar_mapping.yaml",
                paper_override=paper,
                output_directory=tmp_path / paper,
            )
        )
        assert outcome.artifacts.pdf_path.is_file()
        assert outcome.artifacts.pdf_path.stat().st_size > 5_000
        assert outcome.solver_result.measurement_report.total_page_count == 1


def test_showcase_editorial_classic_and_profile_filter(tmp_path: Path) -> None:
    """Editorial classic preset builds US-Letter EB Garamond CV with profiles."""
    engine = CvStudioEngine()
    example_dir = _repo_root() / "examples" / "showcase_editorial_classic"

    outcome = engine.build(
        BuildRequest(
            cv_yaml_path=example_dir / "cv_en.yaml",
            style_yaml_path=example_dir / "editorial_style.yaml",
            mapping_yaml_path=example_dir / "editorial_mapping.yaml",
            profile_name="industry",
            output_directory=tmp_path,
        )
    )
    assert outcome.artifacts.pdf_path.is_file()
    assert outcome.solver_result.measurement_report.total_page_count == 1
    assert "teaching" not in [
        block.identifier for block in outcome.document.regions["main"]
    ]


def test_showcase_top_banner_split_and_symbol_toggle(tmp_path: Path) -> None:
    """Top-banner-split builds and toggling show_symbols=False omits SVGs."""
    engine = CvStudioEngine()
    example_dir = _repo_root() / "examples" / "showcase_top_banner_split"

    with_symbols = engine.build(
        BuildRequest(
            cv_yaml_path=example_dir / "cv_en.yaml",
            style_yaml_path=example_dir / "style.yaml",
            output_directory=tmp_path / "with_symbols",
            show_symbols=True,
        )
    )
    without_symbols = engine.build(
        BuildRequest(
            cv_yaml_path=example_dir / "cv_en.yaml",
            style_yaml_path=example_dir / "style.yaml",
            output_directory=tmp_path / "without_symbols",
            show_symbols=False,
        )
    )

    assert with_symbols.artifacts.pdf_path.is_file()
    assert without_symbols.artifacts.pdf_path.is_file()
    typ_with = with_symbols.artifacts.backend_source_path.read_text(encoding="utf-8")
    typ_without = without_symbols.artifacts.backend_source_path.read_text(
        encoding="utf-8"
    )
    assert "image(bytes(" in typ_with
    assert "image(bytes(" not in typ_without


def test_typst_no_wrap_probe_and_bleed_rule(tmp_path: Path) -> None:
    """Typst no_wrap shrinks only the offending heading level and bleeds H2 rules."""
    cv_yaml = tmp_path / "cv.yaml"
    cv_yaml.write_text(
        """
language: de
regions:
  main:
    - id: intro
      elements:
        - type: heading
          level: 1
          text: "Ada Lovelace"
        - type: heading
          level: 2
          text: "Forschung"
        - type: divider
          thickness_points: 3.0
          length_percent: 100.0
          color: "#E2E8F0"
          rounded_caps: true
          bleed_to_sidebar: true
        - type: paragraph
          text: "Wissenschaftliche Textverarbeitung mit sauberer Typografie."
  sidebar:
    - id: long_heading
      elements:
        - type: heading
          level: 2
          text: "INTERDISZIPLINÄRE FORSCHUNG"
          no_wrap: true
        - type: list
          items:
            - "Mathematik"
            - "Algorithmen"
""",
        encoding="utf-8",
    )
    style_yaml = tmp_path / "style.yaml"
    style_yaml.write_text(
        """
layout_preset: sidebar-modern
auto_layout:
  fit_mode: shrink_only
  sidebar_width_mode: fixed
  sidebar_width_percent: 30
""",
        encoding="utf-8",
    )

    engine = CvStudioEngine()
    outcome = engine.build(
        BuildRequest(
            cv_yaml_path=cv_yaml,
            style_yaml_path=style_yaml,
            output_directory=tmp_path / "out",
        )
    )
    assert outcome.artifacts.pdf_path.is_file()
    assert outcome.solver_result.parameters.level_scale("heading_2") < 1.0
    assert not outcome.solver_result.measurement_report.wrap_violations
    typ_source = outcome.artifacts.backend_source_path.read_text(encoding="utf-8")
    assert "#pad(" in typ_source
    assert "hyphenate: false" in typ_source


def test_typst_rounded_divider_and_heading_rule_caps(tmp_path: Path) -> None:
    """DividerElement length, color, and rounded caps emit clean Typst strokes."""
    cv_yaml = tmp_path / "cv.yaml"
    cv_yaml.write_text(
        """
language: de
regions:
  main:
    - id: block_one
      elements:
        - type: heading
          level: 2
          text: "Bildung"
        - type: paragraph
          text: "Erster Eintrag"
    - id: partial_div
      elements:
        - type: divider
          thickness_points: 1.5
          length_percent: 30.0
          color: "#E2E8F0"
          rounded_caps: true
    - id: block_two
      elements:
        - type: paragraph
          text: "Zweiter Eintrag"
""",
        encoding="utf-8",
    )

    engine = CvStudioEngine()
    outcome = engine.build(
        BuildRequest(
            cv_yaml_path=cv_yaml,
            preset_override="sidebar-modern",
            output_directory=tmp_path / "out",
        )
    )
    typ_source = outcome.artifacts.backend_source_path.read_text(encoding="utf-8")
    assert "length: 30.0%" in typ_source
    assert 'cap: "round"' in typ_source
    assert "#E2E8F0" in typ_source


def test_typst_first_block_space_before_uses_non_collapsing_v_spacer(
    tmp_path: Path,
) -> None:
    """First block space_before_points emits weak: false vertical spacer."""
    cv_yaml = tmp_path / "cv.yaml"
    cv_yaml.write_text(
        """
language: de
regions:
  main:
    - id: intro
      space_before_points: 8.0
      elements:
        - type: heading
          level: 1
          text: "Test Name"
""",
        encoding="utf-8",
    )
    engine = CvStudioEngine()
    outcome = engine.build(
        BuildRequest(
            cv_yaml_path=cv_yaml,
            preset_override="sidebar-modern",
            output_directory=tmp_path / "out",
        )
    )
    typ_source = outcome.artifacts.backend_source_path.read_text(encoding="utf-8")
    assert "weak: false)" in typ_source


def test_typst_global_and_inner_seam_margins(tmp_path: Path) -> None:
    """Global outer margins and inner seam margins map cleanly for main and sidebar."""
    cv_yaml = tmp_path / "cv.yaml"
    cv_yaml.write_text(
        """
language: de
regions:
  main:
    - id: intro
      elements:
        - type: heading
          level: 1
          text: "Test Name"
  sidebar:
    - id: side
      elements:
        - type: paragraph
          text: "Sidebar text"
""",
        encoding="utf-8",
    )
    style_yaml = tmp_path / "style.yaml"
    style_yaml.write_text(
        """
layout_preset: sidebar-modern
sidebar_position: right
margins:
  top_points: 22.0
  bottom_points: 18.0
  left_points: 24.0
  right_points: 19.0
  main_inner_points: 12.0
  sidebar_inner_points: 15.0
""",
        encoding="utf-8",
    )
    engine = CvStudioEngine()
    outcome = engine.build(
        BuildRequest(
            cv_yaml_path=cv_yaml,
            style_yaml_path=style_yaml,
            output_directory=tmp_path / "out",
        )
    )
    typ_source = outcome.artifacts.backend_source_path.read_text(encoding="utf-8")
    assert "top: 22.00pt," in typ_source
    assert "bottom: 18.00pt," in typ_source
    assert "left: 24.00pt, right: 12.00pt, top: 0.00pt" in typ_source
    assert "left: 15.00pt, right: 19.00pt, top: 0.00pt" in typ_source


def test_typst_editorial_classic_header_with_portrait_image(tmp_path: Path) -> None:
    """Editorial-classic renders a two-column top header when header has an image."""
    assets_dir = tmp_path / "resources" / "assets"
    assets_dir.mkdir(parents=True)
    (assets_dir / "portrait.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 120">'
        '<rect width="100" height="120" fill="#CCCCCC"/></svg>',
        encoding="utf-8",
    )
    cv_yaml = tmp_path / "cv.yaml"
    cv_yaml.write_text(
        """
language: de
regions:
  header:
    - id: identity
      elements:
        - type: heading
          level: 1
          text: "Ada Lovelace"
        - type: image
          path: "portrait.svg"
          aspect_ratio: 0.78
  main:
    - id: bio
      elements:
        - type: paragraph
          text: "Mathematische Analyse und Rechenmaschinen."
""",
        encoding="utf-8",
    )
    engine = CvStudioEngine()
    outcome = engine.build(
        BuildRequest(
            cv_yaml_path=cv_yaml,
            preset_override="editorial-classic",
            output_directory=tmp_path / "out",
        )
    )
    assert outcome.artifacts.pdf_path.is_file()
    typ_source = outcome.artifacts.backend_source_path.read_text(encoding="utf-8")
    assert "columns: (1fr," in typ_source


def test_external_project_uses_bundled_symbols_and_placeholder(tmp_path: Path) -> None:
    """External CV directories without local resources resolve bundled SVGs cleanly."""
    cv_yaml = tmp_path / "cv.yaml"
    cv_yaml.write_text(
        """
language: en
regions:
  header:
    - id: identity
      elements:
        - type: heading
          level: 1
          text: "Grace Hopper"
        - type: contact
          orientation: inline
          items:
            - symbol: mail
              text: "grace@example.org"
            - symbol: github
              text: "github.com/ghopper"
        - type: image
          path: "portrait_placeholder.svg"
  main:
    - id: bio
      elements:
        - type: paragraph
          text: "Compiler pioneer and computer scientist."
""",
        encoding="utf-8",
    )
    engine = CvStudioEngine()
    outcome = engine.build(
        BuildRequest(
            cv_yaml_path=cv_yaml,
            preset_override="editorial-classic",
            show_symbols=True,
        )
    )
    assert outcome.artifacts.pdf_path.is_file()
    typ_source = outcome.artifacts.backend_source_path.read_text(encoding="utf-8")
    assert "image(bytes(" in typ_source
