"""Pipeline-step strip: where a process sits on the metro map."""

import re
from pathlib import Path

from matplotlib.patches import FancyBboxPatch

REPO = Path(__file__).resolve().parents[2]
MMD = REPO / "docs" / "pipeline_paths.mmd"
HIGHLIGHT = "#0072B2"
OTHER = "#e6e6e6"

_SUBGRAPH = re.compile(r"^\s*subgraph\s+\w+\s+\[(.+)\]\s*$")
_NODE = re.compile(r"^\s*([A-Z][A-Z0-9_]*)\(\[(.+)\]\)\s*$")
_GROUP = re.compile(r"^\s*%%\s+([A-Z][A-Z0-9_]*)\s{2,}(\S.*)$")


def _parse(mmd: Path):
    """Return (section labels, node -> (section, label), process -> station node)."""
    secs: list[str] = []
    nodes: dict[str, tuple[str, str]] = {}
    groups: list[tuple[str, str]] = []
    current = ""
    for line in Path(mmd).read_text().splitlines():
        if m := _SUBGRAPH.match(line):
            current = m.group(1).strip()
            secs.append(current)
        elif line.strip() == "end":
            current = ""
        elif m := _NODE.match(line):
            nodes[m.group(1)] = (current, m.group(2).strip())
        elif m := _GROUP.match(line):
            groups.append((m.group(1), m.group(2)))
    owner = {n: n for n in nodes}
    for station, rest in groups:
        if station not in nodes:
            continue
        rest = re.sub(r"\s*\(.*\)\s*$", "", rest)  # drop trailing remark
        for member in rest.split(","):
            owner[member.strip()] = station
    return secs, nodes, owner


def sections(mmd: Path = MMD) -> list[str]:
    return _parse(mmd)[0]


def station_of(process: str, mmd: Path = MMD) -> tuple[str, str]:
    _, nodes, owner = _parse(mmd)
    name = process.split(":")[-1]  # qualified names end in the process
    if name not in owner:
        raise ValueError(f"Unknown process {process!r}. Known stations: {', '.join(sorted(owner))}")
    return nodes[owner[name]]


def draw_strip(ax, process: str, mmd: Path = MMD) -> None:
    section, station = station_of(process, mmd)
    labels = sections(mmd)
    n = len(labels)
    w, h, gap = 1.0, 0.5, 0.06
    for i, label in enumerate(labels):
        on = label == section
        x = i * (w + gap)
        ax.add_patch(
            FancyBboxPatch(
                (x, 0),
                w,
                h,
                boxstyle="round,pad=0,rounding_size=0.05",
                facecolor=HIGHLIGHT if on else OTHER,
                edgecolor="none",
            )
        )
        ax.text(
            x + w / 2,
            h / 2,
            label.replace(" ", "\n", 1),  # two lines so every label fits its box
            ha="center",
            va="center",
            fontsize=7.5,
            color="white" if on else "#444444",
            fontweight="bold" if on else "normal",
        )
        if on:
            ax.text(x + w / 2, -0.12, station, ha="center", va="top", fontsize=9, color=HIGHLIGHT)
    ax.set_xlim(0, n * (w + gap) - gap)
    ax.set_ylim(-0.5, h + 0.05)
    ax.axis("off")
