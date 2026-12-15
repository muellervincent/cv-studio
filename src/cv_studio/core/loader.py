"""YAML loading, preset deep-merging, profile filtering, and schema export."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

from cv_studio.core.document_models import (
    CvDocument,
    GenericBlock,
    RegionMappingDocument,
)
from cv_studio.core.style_models import StyleConfiguration
from cv_studio.presets.built_in_styles import get_preset_dictionary

__all__ = [
    "apply_profile",
    "apply_region_mapping",
    "deep_merge_dictionaries",
    "export_json_schemas",
    "load_cv_document",
    "load_region_mapping",
    "load_style_configuration",
]


def deep_merge_dictionaries(
    base: dict[str, Any],
    overrides: dict[str, Any],
) -> dict[str, Any]:
    """Recursively merge ``overrides`` on top of ``base`` without mutating inputs."""
    merged: dict[str, Any] = dict(base)
    for key, override_value in overrides.items():
        base_value = merged.get(key)
        if isinstance(base_value, dict) and isinstance(override_value, dict):
            merged[key] = deep_merge_dictionaries(base_value, override_value)
        else:
            merged[key] = override_value
    return merged


def _read_yaml_mapping(yaml_path: Path) -> dict[str, Any]:
    """Load a YAML file and verify that its top-level node is a mapping."""
    if not yaml_path.is_file():
        raise FileNotFoundError(f"YAML file not found: {yaml_path}")
    loaded = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    if loaded is None:
        return {}
    if not isinstance(loaded, dict):
        raise ValueError(
            f"Expected top-level mapping in {yaml_path}, got {type(loaded).__name__}"
        )
    return loaded


def load_cv_document(yaml_path: Path) -> CvDocument:
    """Parse and validate a structured CV YAML document."""
    raw_data = _read_yaml_mapping(yaml_path)
    return CvDocument.model_validate(raw_data)


def load_region_mapping(yaml_path: Path) -> RegionMappingDocument:
    """Parse and validate a declarative block-ID-to-region mapping YAML file."""
    raw_data = _read_yaml_mapping(yaml_path)
    return RegionMappingDocument.model_validate(raw_data)


def _lookup_content_path(
    content: dict[str, Any],
    dotted_path: str,
) -> tuple[bool, Any]:
    """Resolve a dotted key path (e.g. ``education.university.title``)."""
    current: Any = content
    for segment in dotted_path.split("."):
        if isinstance(current, dict) and segment in current:
            current = current[segment]
        else:
            return False, None
    if current is None or current == "" or current == []:
        return False, None
    return True, current


def _format_text_value(
    value: object,
    *,
    join_separator: str = ", ",
    prefix: str = "",
) -> str:
    """Convert a resolved content string or string list into display text."""
    if isinstance(value, list):
        body = join_separator.join(str(item) for item in value)
    else:
        body = str(value)
    return f"{prefix}{body}" if prefix else body


def _resolve_template_element(
    raw_element: dict[str, Any],
    content: dict[str, Any],
    *,
    block_id: str,
) -> dict[str, Any] | None:
    """Resolve data references in a single mapping template element."""
    element = dict(raw_element)
    is_optional = bool(element.pop("optional", False))
    element_type = str(element.get("type", ""))
    join_separator = str(element.pop("join", ", "))
    prefix = str(element.pop("prefix", ""))
    text_transform = str(element.pop("transform", "none")).lower()

    left_join_separator = str(element.pop("left_join", " – "))
    right_join_separator = str(element.pop("right_join", ", "))

    def _apply_transform(text: str) -> str:
        if text_transform == "uppercase":
            return text.upper()
        if text_transform == "lowercase":
            return text.lower()
        return text

    def _resolve_joined_refs(
        ref_paths: object,
        *,
        field_name: str,
        separator: str,
        text_prefix: str = "",
    ) -> str | None:
        if not isinstance(ref_paths, list) or not ref_paths:
            raise ValueError(
                f"Block {block_id!r} requires a non-empty list for {field_name!r}."
            )
        parts: list[str] = []
        for entry in ref_paths:
            if isinstance(entry, str):
                entry_path = entry
                entry_optional = is_optional
            elif isinstance(entry, dict):
                entry_path = str(entry["ref"])
                entry_optional = bool(entry.get("optional", is_optional))
            else:
                raise ValueError(
                    f"Invalid {field_name} entry {entry!r} in block {block_id!r}."
                )
            found, value = _lookup_content_path(content, entry_path)
            if not found:
                if entry_optional:
                    continue
                raise KeyError(
                    f"Block {block_id!r} references missing {field_name} path "
                    f"{entry_path!r}."
                )
            parts.append(_format_text_value(value, join_separator=separator))
        if not parts:
            return None
        combined = separator.join(parts)
        return f"{text_prefix}{combined}" if text_prefix else combined

    if "text_ref" in element:
        ref_path = str(element.pop("text_ref"))
        found, value = _lookup_content_path(content, ref_path)
        if not found:
            if is_optional:
                return None
            raise KeyError(
                f"Block {block_id!r} references missing content path {ref_path!r}."
            )
        element["text"] = _apply_transform(
            _format_text_value(
                value,
                join_separator=join_separator,
                prefix=prefix,
            )
        )
    elif "text_refs" in element:
        resolved_text = _resolve_joined_refs(
            element.pop("text_refs"),
            field_name="text_refs",
            separator=join_separator,
            text_prefix=prefix,
        )
        if resolved_text is None:
            return None
        element["text"] = _apply_transform(resolved_text)

    if element_type == "split_row":
        if "left_ref" in element:
            left_path = str(element.pop("left_ref"))
            found, value = _lookup_content_path(content, left_path)
            if not found:
                if is_optional:
                    return None
                raise KeyError(
                    f"Block {block_id!r} references missing left_ref {left_path!r}."
                )
            element["left_text"] = _format_text_value(
                value,
                join_separator=left_join_separator,
            )
        elif "left_refs" in element:
            resolved_left = _resolve_joined_refs(
                element.pop("left_refs"),
                field_name="left_refs",
                separator=left_join_separator,
            )
            if resolved_left is None:
                return None
            element["left_text"] = resolved_left
        if "right_ref" in element:
            right_path = str(element.pop("right_ref"))
            found, value = _lookup_content_path(content, right_path)
            if not found:
                if is_optional:
                    return None
                raise KeyError(
                    f"Block {block_id!r} references missing right_ref {right_path!r}."
                )
            element["right_text"] = _format_text_value(
                value,
                join_separator=right_join_separator,
            )
        elif "right_refs" in element:
            resolved_right = _resolve_joined_refs(
                element.pop("right_refs"),
                field_name="right_refs",
                separator=right_join_separator,
            )
            if resolved_right is None:
                return None
            element["right_text"] = resolved_right

    if element_type == "list":
        if "items_ref" in element:
            items_path = str(element.pop("items_ref"))
            found, value = _lookup_content_path(content, items_path)
            if not found:
                if is_optional:
                    return None
                raise KeyError(
                    f"Block {block_id!r} references missing items_ref {items_path!r}."
                )
            element["items"] = (
                [str(item) for item in value]
                if isinstance(value, list)
                else [str(value)]
            )
        elif "item_refs" in element:
            raw_item_refs = element.pop("item_refs")
            resolved_items: list[str] = []
            for entry in raw_item_refs:
                if isinstance(entry, str):
                    entry_path = entry
                    entry_prefix = ""
                    entry_join = ", "
                    entry_optional = is_optional
                elif isinstance(entry, dict):
                    entry_path = str(entry["ref"])
                    entry_join = str(entry.get("join", ", "))
                    entry_optional = bool(entry.get("optional", is_optional))
                    if "prefix_ref" in entry:
                        prefix_path = str(entry["prefix_ref"])
                        prefix_found, prefix_value = _lookup_content_path(
                            content,
                            prefix_path,
                        )
                        if not prefix_found:
                            if not entry_optional:
                                raise KeyError(
                                    f"Block {block_id!r} references missing "
                                    f"prefix_ref {prefix_path!r}."
                                )
                            entry_prefix = ""
                        else:
                            prefix_sep = str(entry.get("prefix_separator", ": "))
                            entry_prefix = (
                                f"{_format_text_value(prefix_value)}{prefix_sep}"
                            )
                    else:
                        entry_prefix = str(entry.get("prefix", ""))
                else:
                    raise ValueError(
                        f"Invalid item_refs entry {entry!r} in block {block_id!r}."
                    )
                found, value = _lookup_content_path(content, entry_path)
                if not found:
                    if entry_optional:
                        continue
                    raise KeyError(
                        f"Block {block_id!r} references missing item ref "
                        f"{entry_path!r}."
                    )
                resolved_items.append(
                    _format_text_value(
                        value,
                        join_separator=entry_join,
                        prefix=entry_prefix,
                    )
                )
            if not resolved_items:
                return None
            element["items"] = resolved_items

    if element_type == "contact" and "items_ref" in element:
        raw_contact_refs = element.pop("items_ref")
        contact_items: list[dict[str, Any]] = []
        if isinstance(raw_contact_refs, str):
            found, value = _lookup_content_path(content, raw_contact_refs)
            if not found:
                if is_optional:
                    return None
                raise KeyError(
                    f"Block {block_id!r} references missing contact items_ref "
                    f"{raw_contact_refs!r}."
                )
            if isinstance(value, list):
                contact_items = [dict(item) for item in value]
            elif isinstance(value, dict):
                contact_items = [dict(value)]
        elif isinstance(raw_contact_refs, list):
            for ref_entry in raw_contact_refs:
                if isinstance(ref_entry, str):
                    ref_path = ref_entry
                    entry_optional = is_optional
                elif isinstance(ref_entry, dict):
                    ref_path = str(ref_entry["ref"])
                    entry_optional = bool(ref_entry.get("optional", is_optional))
                else:
                    raise ValueError(
                        f"Invalid contact items_ref entry {ref_entry!r} "
                        f"in {block_id!r}."
                    )
                found, value = _lookup_content_path(content, ref_path)
                if not found:
                    if entry_optional:
                        continue
                    raise KeyError(
                        f"Block {block_id!r} references missing contact ref "
                        f"{ref_path!r}."
                    )
                if isinstance(value, dict):
                    contact_items.append(dict(value))
                else:
                    contact_items.append({"text": str(value)})
        if not contact_items:
            return None
        element["items"] = contact_items

    if element_type == "image" and "image_ref" in element:
        image_path = str(element.pop("image_ref"))
        found, value = _lookup_content_path(content, image_path)
        if not found:
            if is_optional:
                return None
            raise KeyError(
                f"Block {block_id!r} references missing image_ref {image_path!r}."
            )
        if not isinstance(value, dict):
            raise ValueError(
                f"image_ref {image_path!r} in block {block_id!r} must resolve to a "
                "mapping with at least 'path'."
            )
        merged_image = dict(value)
        merged_image.update(element)
        element = merged_image

    return element


def apply_region_mapping(
    document: CvDocument,
    mapping: RegionMappingDocument | None = None,
) -> CvDocument:
    """Resolve a data-only ``document.content`` through a template ``mapping``."""
    if mapping is None:
        if document.content and not document.regions:
            raise ValueError(
                "CV document defines pure 'content' without 'regions'. "
                "Provide a template mapping file via --mapping / -m."
            )
        return document

    if not document.content:
        raise ValueError(
            "A template mapping file requires a CV document with a 'content:' section."
        )

    resolved_regions: dict[str, list[GenericBlock]] = {}
    for region_name, raw_blocks in mapping.regions.items():
        region_blocks: list[GenericBlock] = []
        for raw_block in raw_blocks:
            block_dict = dict(raw_block)
            block_id = str(block_dict.get("id", "<unnamed>"))
            when_path = block_dict.pop("when", None)
            if when_path is not None:
                found, _ = _lookup_content_path(document.content, str(when_path))
                if not found:
                    continue

            raw_elements = block_dict.get("elements", [])
            if not isinstance(raw_elements, list):
                raise ValueError(
                    f"Block {block_id!r} in region {region_name!r} must have a list "
                    "of 'elements'."
                )
            resolved_elements: list[dict[str, Any]] = []
            for raw_element in raw_elements:
                if not isinstance(raw_element, dict):
                    raise ValueError(
                        f"Invalid element {raw_element!r} in block {block_id!r}."
                    )
                resolved_element = _resolve_template_element(
                    raw_element,
                    document.content,
                    block_id=block_id,
                )
                if resolved_element is not None:
                    resolved_elements.append(resolved_element)

            if not resolved_elements:
                continue

            block_dict["elements"] = resolved_elements
            region_blocks.append(GenericBlock.model_validate(block_dict))

        if region_blocks:
            resolved_regions[region_name] = region_blocks

    return document.model_copy(update={"regions": resolved_regions, "content": {}})


def load_style_configuration(
    style_path: Path | None = None,
    preset_override: str | None = None,
) -> StyleConfiguration:
    """Load style overrides on top of a built-in preset configuration."""
    override_data: dict[str, Any] = (
        _read_yaml_mapping(style_path) if style_path is not None else {}
    )
    selected_preset = preset_override or str(
        override_data.get("layout_preset", "sidebar-modern")
    )
    base_preset_data = get_preset_dictionary(selected_preset)
    merged_data = deep_merge_dictionaries(base_preset_data, override_data)
    if preset_override is not None:
        merged_data["layout_preset"] = preset_override
    return StyleConfiguration.model_validate(merged_data)


def _block_matches_profile(
    block: GenericBlock,
    include_tags: set[str],
    exclude_tags: set[str],
) -> bool:
    """Return True if a block passes profile include/exclude tag constraints."""
    block_tags = set(block.tags)
    if exclude_tags and block_tags.intersection(exclude_tags):
        return False
    if include_tags:
        return not block_tags or bool(block_tags.intersection(include_tags))
    return True


def apply_profile(
    document: CvDocument,
    style: StyleConfiguration,
    profile_name: str | None = None,
) -> tuple[CvDocument, StyleConfiguration]:
    """Apply a named CV profile to filter blocks and adjust style overrides."""
    if profile_name is None:
        return document, style

    if profile_name not in document.profiles:
        available = ", ".join(sorted(document.profiles)) or "<none>"
        raise KeyError(
            f"Profile {profile_name!r} is not defined in document. "
            f"Available profiles: {available}"
        )

    profile = document.profiles[profile_name]
    include_tags = set(profile.include_tags)
    exclude_tags = set(profile.exclude_tags)

    filtered_regions: dict[str, list[GenericBlock]] = {}
    for region_name, blocks in document.regions.items():
        kept_blocks = [
            block
            for block in blocks
            if _block_matches_profile(block, include_tags, exclude_tags)
        ]
        if kept_blocks:
            filtered_regions[region_name] = kept_blocks

    updated_document = document.model_copy(
        update={
            "language": profile.language_override or document.language,
            "regions": filtered_regions,
        }
    )

    style_updates: dict[str, Any] = {}
    if profile.hide_images is not None:
        style_updates["hide_images"] = profile.hide_images
    if profile.show_symbols is not None:
        style_updates["show_symbols"] = profile.show_symbols
    if profile.paper is not None:
        style_updates["paper"] = profile.paper

    updated_style = style.model_copy(update=style_updates) if style_updates else style
    return updated_document, updated_style


def export_json_schemas(output_directory: Path) -> tuple[Path, Path]:
    """Write JSON Schema files for documents, styles, and region mappings."""
    output_directory.mkdir(parents=True, exist_ok=True)
    document_schema_path = output_directory / "cv_document.schema.json"
    style_schema_path = output_directory / "style_configuration.schema.json"
    mapping_schema_path = output_directory / "region_mapping.schema.json"

    document_schema_path.write_text(
        json.dumps(CvDocument.model_json_schema(), indent=2) + "\n",
        encoding="utf-8",
    )
    style_schema_path.write_text(
        json.dumps(StyleConfiguration.model_json_schema(), indent=2) + "\n",
        encoding="utf-8",
    )
    mapping_schema_path.write_text(
        json.dumps(RegionMappingDocument.model_json_schema(), indent=2) + "\n",
        encoding="utf-8",
    )
    return document_schema_path, style_schema_path
