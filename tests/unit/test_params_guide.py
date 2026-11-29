"""The histo-params guide points only at files and parameters that exist, and pins no version."""

import json
import re
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
GUIDE = REPO / "skills/histo-params/SKILL.md"
SHEET_SCHEMAS = ["assets/schema_input.json", "assets/schema_input_cycle.json", "assets/schema_marker.json"]

URL_PATH = re.compile(r"CosciaLab/histo/<ref>/([^\s)>`]+)")
SNAKE = re.compile(r"^[a-z][a-z0-9]*(_[a-z0-9]+)+$")


def guide_text():
    return GUIDE.read_text()


def known_names():
    names = set()
    schema = json.loads((REPO / "nextflow_schema.json").read_text())
    for group in schema["$defs"].values():
        names.update(group.get("properties", {}))
    for path in SHEET_SCHEMAS:
        names.update(json.loads((REPO / path).read_text())["items"]["properties"])
    return names


def unknown_names(text):
    tokens = re.findall(r"`([^`\n]+)`", text)
    return sorted({t for t in tokens if SNAKE.match(t)} - known_names())


def test_frontmatter():
    text = guide_text()
    assert text.startswith("---\n")
    meta = yaml.safe_load(text.split("---\n", 2)[1])
    assert meta["name"] == "histo-params" == GUIDE.parent.name
    assert 0 < len(meta["description"].strip()) <= 1024


def test_linked_paths_exist():
    text = guide_text()
    paths = URL_PATH.findall(text)
    assert paths, "no CosciaLab/histo/<ref>/ links found"
    missing = [p for p in paths if not (REPO / p).exists()]
    assert not missing, f"linked paths not in the repo: {missing}"
    assert "docs/usage.md" not in text


def test_no_pinned_version():
    assert not re.findall(r"v\d+\.\d+\.\d+", guide_text())


def test_named_parameters_exist():
    assert not unknown_names(guide_text())


def test_misspelled_parameter_is_caught():
    assert unknown_names("set `use_cellposee` and `use_cellpose`") == ["use_cellposee"]


def section_titles(parameters_md, markers_md, schema):
    headings = set()
    for text in (parameters_md, markers_md):
        headings.update(re.findall(r"^#+\s+(.+?)\s*$", text, re.M))
    return headings | {g["title"] for g in schema["$defs"].values() if "title" in g}


def missing_sections(text, titles):
    return sorted(set(re.findall(r'"([^"\n]+)"', text)) - titles)


def test_quoted_sections_exist():
    titles = section_titles(
        (REPO / "site/inputs/parameters.md").read_text(),
        (REPO / "site/inputs/markers.md").read_text(),
        json.loads((REPO / "nextflow_schema.json").read_text()),
    )
    body = guide_text().split("---\n", 2)[2]  # every quoted phrase in the body is a section name
    assert not missing_sections(body, titles)


def test_renamed_section_is_caught():
    assert missing_sections('see "Patch size" and "Patch sizes"', {"Patch size"}) == ["Patch sizes"]
