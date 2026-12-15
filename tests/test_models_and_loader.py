"""Tests for YAML models, profile filtering, style merging, and resource lookup."""

from __future__ import annotations

from pathlib import Path

import pytest

from cv_studio.core.loader import (
    apply_profile,
    apply_region_mapping,
    export_json_schemas,
    load_cv_document,
    load_region_mapping,
    load_style_configuration,
)
from cv_studio.core.resources import ResourceResolver
from cv_studio.core.style_models import parse_paper_format


def test_parse_paper_format_presets_and_custom() -> None:
    """Built-in presets and custom WxH millimeter dimensions resolve accurately."""
    a4 = parse_paper_format("a4")
    letter = parse_paper_format("us-letter")
    custom = parse_paper_format("200x280")

    assert a4.width_millimeters == 210.0
    assert a4.height_millimeters == 297.0
    assert letter.slug == "us_letter"
    assert custom.width_millimeters == 200.0
    assert custom.height_millimeters == 280.0


def test_profile_filtering_and_style_override(tmp_path: Path) -> None:
    """Named profiles filter blocks by tags and update presentation flags."""
    cv_yaml = tmp_path / "cv.yaml"
    cv_yaml.write_text(
        """
language: de
profiles:
  short:
    include_tags: ["core"]
    exclude_tags: ["extra"]
    hide_images: true
    paper: us-letter
regions:
  main:
    - id: intro
      tags: ["core"]
      elements:
        - type: heading
          level: 1
          text: "Test Person"
    - id: bonus
      tags: ["extra"]
      elements:
        - type: paragraph
          text: "Hidden in short profile"
""",
        encoding="utf-8",
    )
    style_yaml = tmp_path / "style.yaml"
    style_yaml.write_text(
        """
layout_preset: sidebar-modern
show_symbols: false
typography:
  font_families: ["Libertinus Serif"]
""",
        encoding="utf-8",
    )

    document = load_cv_document(cv_yaml)
    style = load_style_configuration(style_yaml)
    filtered_doc, updated_style = apply_profile(document, style, "short")

    assert [block.identifier for block in filtered_doc.regions["main"]] == ["intro"]
    assert updated_style.hide_images is True
    assert updated_style.show_symbols is False
    assert updated_style.paper == "us-letter"
    assert updated_style.typography.font_families == ["Libertinus Serif"]


def test_layered_resource_resolution(tmp_path: Path) -> None:
    """Project-local resources override shared root resources."""
    shared_root = tmp_path / "shared_resources"
    (shared_root / "assets").mkdir(parents=True)
    (shared_root / "symbols").mkdir(parents=True)
    (shared_root / "assets" / "shared.png").write_bytes(b"shared")
    (shared_root / "symbols" / "mail.svg").write_text(
        '<svg stroke="#3B424A"/>',
        encoding="utf-8",
    )

    project_dir = tmp_path / "project"
    (project_dir / "resources" / "assets").mkdir(parents=True)
    (project_dir / "resources" / "symbols").mkdir(parents=True)
    (project_dir / "resources" / "assets" / "shared.png").write_bytes(b"local")
    (project_dir / "resources" / "symbols" / "mail.svg").write_text(
        '<svg stroke="currentColor"/>',
        encoding="utf-8",
    )

    resolver = ResourceResolver(
        project_directory=project_dir,
        shared_resources_directory=shared_root,
    )
    assert resolver.resolve_asset("shared.png").read_bytes() == b"local"
    recolored_svg = resolver.resolve_symbol_svg("mail", stroke_color="#112233")
    assert 'stroke="#112233"' in recolored_svg


def test_export_json_schemas(tmp_path: Path) -> None:
    """JSON schemas for CvDocument, StyleConfiguration, and mappings export cleanly."""
    doc_schema, style_schema = export_json_schemas(tmp_path)
    assert doc_schema.is_file()
    assert style_schema.is_file()
    assert (tmp_path / "region_mapping.schema.json").is_file()
    assert '"regions"' in doc_schema.read_text(encoding="utf-8")
    assert '"layout_preset"' in style_schema.read_text(encoding="utf-8")


def test_content_data_with_template_mapping_and_validation(tmp_path: Path) -> None:
    """Data-only content YAMLs resolve cleanly through template mapping refs."""
    cv_path = tmp_path / "cv.yaml"
    cv_path.write_text(
        """
language: de
content:
  identity:
    name: "Ada Lovelace"
    role: "Mathematician"
  contacts:
    email:
      symbol: mail
      text: "ada@example.org"
  skills:
    languages:
      title: "Languages"
      items:
        - "Python"
        - "Swift"
""",
        encoding="utf-8",
    )
    mapping_path = tmp_path / "mapping.yaml"
    mapping_path.write_text(
        """
regions:
  header:
    - id: identity
      elements:
        - type: heading
          level: 1
          text_ref: "identity.name"
        - type: paragraph
          text_refs:
            - "identity.name"
            - "identity.role"
          join: " · "
    - id: optional_missing_block
      when: "nonexistent.section"
      elements:
        - type: paragraph
          text_ref: "nonexistent.section"
  sidebar:
    - id: contact
      elements:
        - type: contact
          items_ref:
            - "contacts.email"
            - ref: "contacts.phone"
              optional: true
    - id: skills
      elements:
        - type: list
          item_refs:
            - ref: "skills.languages.items"
              prefix: "Sprachen: "
            - ref: "skills.languages.items"
              prefix_ref: "skills.languages.title"
""",
        encoding="utf-8",
    )

    document = load_cv_document(cv_path)
    assert "identity" in document.content
    with pytest.raises(ValueError, match="template mapping"):
        apply_region_mapping(document, None)

    mapping = load_region_mapping(mapping_path)
    routed = apply_region_mapping(document, mapping)
    assert list(routed.regions.keys()) == ["header", "sidebar"]
    assert len(routed.regions["header"]) == 1
    assert routed.regions["header"][0].elements[0].text == "Ada Lovelace"
    assert (
        routed.regions["header"][0].elements[1].text == "Ada Lovelace · Mathematician"
    )
    assert routed.regions["sidebar"][1].elements[0].items == [
        "Sprachen: Python, Swift",
        "Languages: Python, Swift",
    ]

    bad_mapping_path = tmp_path / "bad_mapping.yaml"
    bad_mapping_path.write_text(
        """
regions:
  main:
    - id: broken
      elements:
        - type: paragraph
          text_ref: "missing.path"
""",
        encoding="utf-8",
    )
    with pytest.raises(KeyError, match="missing.path"):
        apply_region_mapping(document, load_region_mapping(bad_mapping_path))


def test_bundled_package_resources_fallback_outside_workspace(tmp_path: Path) -> None:
    """Standalone projects outside the repo resolve bundled symbols and assets."""
    resolver = ResourceResolver(project_directory=tmp_path)
    recolored_svg = resolver.resolve_symbol_svg("mail", stroke_color="#25445C")
    placeholder_path = resolver.resolve_asset("portrait_placeholder.svg")

    assert "<svg" in recolored_svg
    assert 'stroke="#25445C"' in recolored_svg
    assert placeholder_path.is_file()
