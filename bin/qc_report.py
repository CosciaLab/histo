#!/usr/bin/env python3
"""Render a qc_metrics.py JSON (plus optional crop PNGs) as one self-contained HTML page.

Standard library only, inline SVG, no network resources. Colour never identifies a
channel; every chart has a table twin.
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import math
import sys
from pathlib import Path
from typing import Any

# Palette: dark mode re-steps the same hues, not an inversion of light.

LIGHT = {
    "surface": "#fcfcfb",
    "plane": "#f9f9f7",
    "ink": "#0b0b0b",
    "ink2": "#52514e",
    "muted": "#898781",
    "grid": "#e1e0d9",
    "axis": "#c3c2b7",
    "border": "rgba(11,11,11,0.10)",
    "series": "#2a78d6",
    "wash": "#9ec5f4",
    "heat": ["#86b6ef", "#5598e7", "#2a78d6", "#1c5cab", "#104281"],
    "heat_ink": ["#0b0b0b", "#0b0b0b", "#ffffff", "#ffffff", "#ffffff"],
    "div": ["#104281", "#2a78d6", "#9ec5f4", "#f0efec", "#f0a3a3", "#d03b3b", "#8f1f1f"],
    "div_ink": ["#ffffff", "#ffffff", "#0b0b0b", "#0b0b0b", "#0b0b0b", "#ffffff", "#ffffff"],
}

DARK = {
    "surface": "#1a1a19",
    "plane": "#0d0d0d",
    "ink": "#ffffff",
    "ink2": "#c3c2b7",
    "muted": "#898781",
    "grid": "#2c2c2a",
    "axis": "#383835",
    "border": "rgba(255,255,255,0.10)",
    "series": "#3987e5",
    "wash": "#256abf",
    "heat": ["#184f95", "#256abf", "#3987e5", "#6da7ec", "#b7d3f6"],
    "heat_ink": ["#ffffff", "#ffffff", "#0b0b0b", "#0b0b0b", "#0b0b0b"],
    "div": ["#9ec5f4", "#3987e5", "#1c5cab", "#383835", "#8f1f1f", "#d03b3b", "#f0a3a3"],
    "div_ink": ["#0b0b0b", "#0b0b0b", "#ffffff", "#ffffff", "#ffffff", "#ffffff", "#0b0b0b"],
}

# Clustree edges below this share of their source cluster are hidden (count stated in figure).
MIN_TREE_FLOW = 0.05

# Always paired with a glyph and word: two are below 3:1 contrast on the light surface.
STATUS = {"good": "#0ca30c", "warning": "#fab219", "critical": "#d03b3b"}
GLYPH = {"good": "&#10003;", "warning": "&#9888;", "critical": "&#10007;"}


def esc(text: Any) -> str:
    return html.escape(str(text), quote=True)


def method_of(metrics: dict[str, Any]) -> str | None:
    """`cellpose_table` -> `cellpose`; None for metrics from before 2.0, which record no table."""
    table_name = metrics.get("table")
    return str(table_name).removesuffix("_table") if table_name else None


def compact(n: float) -> str:
    """Format a count for a stat tile: 1284 -> 1,284, 142493 -> 142.5K."""
    n = float(n)
    if abs(n) >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if abs(n) >= 10_000:
        return f"{n / 1000:.1f}K"
    if n == int(n):
        return f"{int(n):,}"
    return f"{n:,.1f}"


def thousands(n: float) -> str:
    return f"{int(round(float(n))):,}"


def nice_ticks(upper: float, count: int = 4) -> list[float]:
    """Return round axis ticks from 0 whose last tick is >= `upper`.

    Callers scale marks by `ticks[-1]`, so a last tick below the data overflows the plot.
    """
    if upper <= 0:
        return [0.0]
    raw = upper / count
    magnitude = 10 ** math.floor(math.log10(raw))
    for step in (1, 2, 2.5, 5, 10):
        if raw <= step * magnitude:
            nice = step * magnitude
            break
    else:
        nice = 10 * magnitude
    ticks = [0.0]
    while ticks[-1] < upper - nice * 1e-9:
        ticks.append(round(ticks[-1] + nice, 10))
    return ticks


def bar_path(x: float, y: float, width: float, height: float, radius: float = 4.0) -> str:
    """Return an SVG path for a horizontal bar, square at the baseline, rounded at the value end."""
    r = max(0.0, min(radius, width, height / 2))
    if width <= 0:
        return ""
    return (
        f"M{x:.1f},{y:.1f} H{x + width - r:.1f} "
        f"A{r:.1f},{r:.1f} 0 0 1 {x + width:.1f},{y + r:.1f} "
        f"V{y + height - r:.1f} "
        f"A{r:.1f},{r:.1f} 0 0 1 {x + width - r:.1f},{y + height:.1f} "
        f"H{x:.1f} Z"
    )


def column_path(x: float, y: float, width: float, height: float, radius: float = 4.0) -> str:
    """Return an SVG path for a vertical column, square at the baseline, rounded on the cap."""
    r = max(0.0, min(radius, width / 2, height))
    if height <= 0:
        return ""
    return (
        f"M{x:.1f},{y + height:.1f} V{y + r:.1f} "
        f"A{r:.1f},{r:.1f} 0 0 1 {x + r:.1f},{y:.1f} "
        f"H{x + width - r:.1f} "
        f"A{r:.1f},{r:.1f} 0 0 1 {x + width:.1f},{y + r:.1f} "
        f"V{y + height:.1f} Z"
    )


def sparkline(counts: list[int], width: float = 108.0, height: float = 24.0) -> str:
    """Draw one channel's histogram as a square-rooted filled sparkline.

    Square root because the first bin holds about 80% of pixels on real data.
    """
    if not counts or max(counts) == 0:
        return f'<svg class="spark" width="{width}" height="{height}" aria-hidden="true"></svg>'

    scaled = [math.sqrt(c) for c in counts]
    peak = max(scaled)
    step = width / len(scaled)
    points = [f"0,{height:.1f}"]
    for i, v in enumerate(scaled):
        points.append(f"{i * step:.2f},{height - (v / peak) * height:.2f}")
        points.append(f"{(i + 1) * step:.2f},{height - (v / peak) * height:.2f}")
    points.append(f"{width:.1f},{height:.1f}")
    return (
        f'<svg class="spark" width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
        f'aria-hidden="true"><polygon points="{" ".join(points)}" fill="var(--wash)"/></svg>'
    )


def hbar_chart(
    rows: list[tuple[str, float]],
    unit: str,
    fmt,
    label_extreme: bool = True,
) -> str:
    """Draw single-hue horizontal bars, one per row, labelling only the largest."""
    if not rows:
        return ""
    label_w, right_pad, row_h, bar_h = 96.0, 44.0, 22.0, 13.0
    axis_band = 26.0
    plot_w = 700.0
    height = row_h * len(rows) + axis_band
    total_w = label_w + plot_w + right_pad
    upper = max((v for _, v in rows), default=0.0)
    ticks = nice_ticks(upper if upper > 0 else 1.0)
    scale = plot_w / (ticks[-1] if ticks[-1] else 1.0)
    peak = max(range(len(rows)), key=lambda i: rows[i][1]) if label_extreme else -1

    out = [
        f'<svg class="chart" viewBox="0 0 {total_w:.0f} {height:.0f}" width="100%" '
        f'height="{height:.0f}" role="img" preserveAspectRatio="xMinYMid meet">'
    ]
    for t in ticks:
        x = label_w + t * scale
        out.append(
            f'<line x1="{x:.1f}" y1="0" x2="{x:.1f}" y2="{row_h * len(rows):.1f}" '
            f'stroke="var(--grid)" stroke-width="1"/>'
        )
        out.append(
            f'<text class="tick" x="{x:.1f}" y="{row_h * len(rows) + 16:.0f}" '
            f'text-anchor="middle">{esc(fmt(t))}</text>'
        )
    for i, (name, value) in enumerate(rows):
        y = i * row_h + (row_h - bar_h) / 2
        w = max(0.0, value * scale)
        out.append(
            f'<text class="rowlabel" x="{label_w - 8:.0f}" y="{y + bar_h - 2:.1f}" '
            f'text-anchor="end">{esc(name)}</text>'
        )
        out.append(
            f'<path d="{bar_path(label_w, y, w, bar_h)}" fill="var(--series)" '
            f'tabindex="0" data-tip="{esc(name)}: {esc(fmt(value))} {esc(unit)}"/>'
        )
        if i == peak and w > 0:
            out.append(
                f'<text class="valuelabel" x="{label_w + w + 6:.1f}" y="{y + bar_h - 2:.1f}">'
                f"{esc(fmt(value))}</text>"
            )
    out.append("</svg>")
    return "".join(out)


def column_chart(
    counts: list[int],
    bin_width: float,
    x_label: str,
    y_label: str,
    x_min: float = 0.0,
    ref_x: float | None = None,
    ref_label: str = "",
    fmt=None,
    x_ticks: list[float] | None = None,
) -> str:
    """Draw a histogram as columns, linear on both axes.

    `x_min` allows an axis centred on zero; `ref_x` adds one labelled reference line.
    """
    if not counts:
        return ""
    fmt = fmt or (lambda v: compact(v))
    left, bottom, top, right = 54.0, 36.0, 26.0, 8.0
    plot_w, plot_h = 800.0, 170.0
    total_w, total_h = left + plot_w + right, top + plot_h + bottom
    peak = max(counts) or 1
    ticks = nice_ticks(peak, 3)
    slot = plot_w / len(counts)
    bar_w = max(1.0, slot - 2.0)  # the 2px surface gap between adjacent columns
    x_max = x_min + len(counts) * bin_width

    def to_x(value: float) -> float:
        return left + (value - x_min) / (x_max - x_min) * plot_w

    out = [
        f'<svg class="chart" viewBox="0 0 {total_w:.0f} {total_h:.0f}" width="100%" '
        f'height="{total_h:.0f}" role="img" preserveAspectRatio="xMinYMid meet">'
    ]
    for t in ticks:
        y = top + plot_h - (t / ticks[-1]) * plot_h
        out.append(
            f'<line x1="{left:.1f}" y1="{y:.1f}" x2="{left + plot_w:.1f}" y2="{y:.1f}" '
            f'stroke="var(--grid)" stroke-width="1"/>'
        )
        out.append(
            f'<text class="tick" x="{left - 8:.0f}" y="{y + 4:.1f}" text-anchor="end">'
            f"{esc(compact(t))}</text>"
        )
    for i, c in enumerate(counts):
        h = (c / ticks[-1]) * plot_h if ticks[-1] else 0.0
        x = left + i * slot + (slot - bar_w) / 2
        lo, hi = x_min + i * bin_width, x_min + (i + 1) * bin_width
        out.append(
            f'<path d="{column_path(x, top + plot_h - h, bar_w, h, radius=2.0)}" '
            f'fill="var(--series)" tabindex="0" '
            f'data-tip="{esc(f"{fmt(lo)} to {fmt(hi)}")}: {esc(thousands(c))}"/>'
        )
    if ref_x is not None and x_min <= ref_x <= x_max:
        rx = to_x(ref_x)
        out.append(
            f'<line x1="{rx:.1f}" y1="{top:.1f}" x2="{rx:.1f}" y2="{top + plot_h:.1f}" '
            f'stroke="var(--ink2)" stroke-width="1"/>'
        )
        if ref_label:
            anchor = "start" if rx < left + plot_w * 0.75 else "end"
            dx = 4 if anchor == "start" else -4
            out.append(
                f'<text class="valuelabel" x="{rx + dx:.1f}" y="{top + 10:.0f}" '
                f'text-anchor="{anchor}">{esc(ref_label)}</text>'
            )
    out.append(
        f'<line x1="{left:.1f}" y1="{top + plot_h:.1f}" x2="{left + plot_w:.1f}" '
        f'y2="{top + plot_h:.1f}" stroke="var(--axis)" stroke-width="1"/>'
    )
    if x_ticks:
        # On a log2 axis every integer tick is a doubling.
        for t in x_ticks:
            if not x_min <= t <= x_max:
                continue
            tx = to_x(t)
            out.append(
                f'<line x1="{tx:.1f}" y1="{top + plot_h:.1f}" x2="{tx:.1f}" '
                f'y2="{top + plot_h + 4:.1f}" stroke="var(--axis)" stroke-width="1"/>'
                f'<text class="tick" x="{tx:.1f}" y="{top + plot_h + 16:.0f}" '
                f'text-anchor="middle">{esc(fmt(t))}</text>'
            )
        out.append(
            f'<text class="tick" x="{left + plot_w / 2:.0f}" y="{total_h - 2:.0f}" '
            f'text-anchor="middle">{esc(x_label)}</text>'
        )
    else:
        out.append(
            f'<text class="tick" x="{left:.0f}" y="{total_h - 6:.0f}">{esc(fmt(x_min))}</text>'
            f'<text class="tick" x="{left + plot_w:.0f}" y="{total_h - 6:.0f}" text-anchor="end">'
            f"{esc(fmt(x_max))}</text>"
            f'<text class="tick" x="{left + plot_w / 2:.0f}" y="{total_h - 6:.0f}" '
            f'text-anchor="middle">{esc(x_label)}</text>'
        )
    out.append(f'<text class="axistitle" x="0" y="10">{esc(y_label)}</text>')
    out.append("</svg>")
    return "".join(out)


def dumbbell_chart(rows: list[tuple[str, float, float]], unit: str, fmt) -> str:
    """Draw before and after per channel as connected dot pairs, one hue in two shades."""
    if not rows:
        return ""
    label_w, right_pad, row_h = 96.0, 56.0, 22.0
    axis_band, plot_w = 26.0, 680.0
    height = row_h * len(rows) + axis_band
    total_w = label_w + plot_w + right_pad
    upper = max((max(b, a) for _, b, a in rows), default=0.0)
    ticks = nice_ticks(upper if upper > 0 else 1.0)
    scale = plot_w / (ticks[-1] if ticks[-1] else 1.0)

    out = [
        f'<svg class="chart" viewBox="0 0 {total_w:.0f} {height:.0f}" width="100%" '
        f'height="{height:.0f}" role="img" preserveAspectRatio="xMinYMid meet">'
    ]
    for t in ticks:
        x = label_w + t * scale
        out.append(
            f'<line x1="{x:.1f}" y1="0" x2="{x:.1f}" y2="{row_h * len(rows):.1f}" '
            f'stroke="var(--grid)" stroke-width="1"/>'
            f'<text class="tick" x="{x:.1f}" y="{row_h * len(rows) + 16:.0f}" '
            f'text-anchor="middle">{esc(fmt(t))}</text>'
        )
    for i, (name, before, after) in enumerate(rows):
        y = i * row_h + row_h / 2
        xb, xa = label_w + before * scale, label_w + after * scale
        out.append(
            f'<text class="rowlabel" x="{label_w - 8:.0f}" y="{y + 4:.1f}" '
            f'text-anchor="end">{esc(name)}</text>'
        )
        out.append(
            f'<line x1="{min(xb, xa):.1f}" y1="{y:.1f}" x2="{max(xb, xa):.1f}" y2="{y:.1f}" '
            f'stroke="var(--wash)" stroke-width="2" stroke-linecap="round"/>'
        )
        tip = f"{name}: {fmt(before)} before, {fmt(after)} after {unit}"
        out.append(
            f'<circle cx="{xb:.1f}" cy="{y:.1f}" r="4.5" fill="var(--wash)" '
            f'stroke="var(--surface)" stroke-width="2" tabindex="0" data-tip="{esc(tip)}"/>'
            f'<circle cx="{xa:.1f}" cy="{y:.1f}" r="4.5" fill="var(--series)" '
            f'stroke="var(--surface)" stroke-width="2" tabindex="0" data-tip="{esc(tip)}"/>'
        )
        out.append(
            f'<text class="valuelabel" x="{max(xb, xa) + 8:.1f}" y="{y + 4:.1f}">{esc(fmt(after))}</text>'
        )
    out.append("</svg>")
    return "".join(out)


def two_key_legend(before_label: str, after_label: str) -> str:
    """Render the legend for a two-series chart."""
    return (
        f'<div class="legend">'
        f'<span class="key"><span class="dot" style="background:var(--wash)"></span>'
        f"{esc(before_label)}</span>"
        f'<span class="key"><span class="dot" style="background:var(--series)"></span>'
        f"{esc(after_label)}</span></div>"
    )


def heat_class(value: int, upper: int, n: int = 5) -> int:
    """Return the index (0-4) of the sequential heat step for a count."""
    if upper <= 0:
        return 0
    return min(n - 1, int(value / upper * n)) if value < upper else n - 1


def patch_heatmap(counts: list[int], ilocs: list[list[int]] | None) -> str:
    """Draw cells per patch on the tiling grid, with empty patches ringed in the critical colour."""
    if not counts:
        return ""
    if ilocs and len(ilocs) == len(counts):
        cols = max(i[0] for i in ilocs) + 1
        rows_n = max(i[1] for i in ilocs) + 1
        placed = {(i[0], i[1]): c for i, c in zip(ilocs, counts, strict=True)}
    else:
        # No ilocs: fall back to a single row rather than inventing a grid shape.
        cols, rows_n = len(counts), 1
        placed = {(i, 0): c for i, c in enumerate(counts)}

    cell, gap = 44.0, 2.0  # the 2px separation is surface, not a stroke
    width = cols * (cell + gap)
    height = rows_n * (cell + gap)
    upper = max(counts) or 1

    out = [
        f'<svg class="chart" viewBox="0 0 {width:.0f} {height:.0f}" width="100%" '
        f'height="{min(height, 340):.0f}" role="img" preserveAspectRatio="xMinYMin meet">'
    ]
    for (cx, cy), value in sorted(placed.items()):
        x, y = cx * (cell + gap), cy * (cell + gap)
        tip = f"patch ({cx}, {cy}): {thousands(value)} cells"
        if value == 0:
            out.append(
                f'<rect x="{x:.1f}" y="{y:.1f}" width="{cell:.1f}" height="{cell:.1f}" rx="3" '
                f'fill="var(--surface)" stroke="{STATUS["critical"]}" stroke-width="1.5" '
                f'tabindex="0" data-tip="{esc(tip)} — no cells"/>'
                f'<text class="cellzero" x="{x + cell / 2:.1f}" y="{y + cell / 2 + 4:.1f}" '
                f'text-anchor="middle">0</text>'
            )
            continue
        step = heat_class(value, upper)
        # Inline style: the stylesheet's `text { fill }` rule beats a fill attribute.
        out.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{cell:.1f}" height="{cell:.1f}" rx="3" '
            f'fill="var(--heat-{step})" tabindex="0" data-tip="{esc(tip)}"/>'
            f'<text class="cellval" x="{x + cell / 2:.1f}" y="{y + cell / 2 + 4:.1f}" '
            f'text-anchor="middle" style="fill:var(--heat-ink-{step})">'
            f"{esc(compact(value))}</text>"
        )
    out.append("</svg>")
    return "".join(out)


def heat_legend(upper: int) -> str:
    """Render the patch heatmap's scale legend."""
    edges = [round(upper * i / 5) for i in range(6)]
    swatches = "".join(
        f'<span class="key"><span class="sw" style="background:var(--heat-{i})"></span>'
        f"{esc(compact(edges[i]))}&ndash;{esc(compact(edges[i + 1]))}</span>"
        for i in range(5)
    )
    zero = (
        f'<span class="key"><span class="sw" '
        f'style="background:var(--surface);border:1.5px solid {STATUS["critical"]}"></span>'
        f"no cells</span>"
    )
    return f'<div class="legend">{zero}{swatches}</div>'


def status_row(label: str, ok: bool, detail: str, warn: bool = False) -> str:
    """A check's row; `warn` draws a failure as a warning, for a run that goes on regardless."""
    state = "good" if ok else "warning" if warn else "critical"
    return (
        f'<div class="statusrow"><span class="badge" style="color:{STATUS[state]}">'
        f'{GLYPH[state]}</span><span class="statuslabel">{esc(label)}</span>'
        f'<span class="statusdetail">{esc(detail)}</span></div>'
    )


def tile(label: str, value: str, note: str = "") -> str:
    return (
        f'<div class="tile"><div class="tilelabel">{esc(label)}</div>'
        f'<div class="tileval">{esc(value)}</div>'
        f'<div class="tilenote">{esc(note)}</div></div>'
    )


def table(headers: list[str], rows: list[list[str]], caption: str = "") -> str:
    head = "".join(f"<th>{esc(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    cap = f"<caption>{esc(caption)}</caption>" if caption else ""
    return f"<table>{cap}<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def details(summary: str, content: str) -> str:
    """Wrap a chart's table twin in a collapsed <details> element."""
    return f"<details><summary>{esc(summary)}</summary>{content}</details>"


def css() -> str:
    def block(p: dict[str, Any]) -> str:
        heat = "".join(f"--heat-{i}:{c};" for i, c in enumerate(p["heat"]))
        heat += "".join(f"--heat-ink-{i}:{c};" for i, c in enumerate(p["heat_ink"]))
        heat += "".join(f"--div-{i}:{c};" for i, c in enumerate(p["div"]))
        heat += "".join(f"--div-ink-{i}:{c};" for i, c in enumerate(p["div_ink"]))
        return (
            f"--surface:{p['surface']};--plane:{p['plane']};--ink:{p['ink']};"
            f"--ink2:{p['ink2']};--muted:{p['muted']};--grid:{p['grid']};"
            f"--axis:{p['axis']};--border:{p['border']};--series:{p['series']};"
            f"--wash:{p['wash']};{heat}"
        )

    return f"""
:root {{ color-scheme: light; {block(LIGHT)} }}
@media (prefers-color-scheme: dark) {{
  :root:where(:not([data-theme="light"])) {{ color-scheme: dark; {block(DARK)} }}
}}
:root[data-theme="dark"] {{ color-scheme: dark; {block(DARK)} }}
* {{ box-sizing: border-box; }}
body {{
  margin: 0; padding: 28px 24px 64px; background: var(--plane); color: var(--ink);
  font: 14px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif;
}}
.wrap {{ max-width: 1080px; margin: 0 auto; }}
header {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; }}
h1 {{ font-size: 20px; margin: 0 0 4px; font-weight: 600; }}
.sub {{ color: var(--ink2); font-size: 13px; }}
.sub code {{ font-size: 12px; color: var(--muted); overflow-wrap: anywhere; }}
button {{
  font: inherit; color: var(--ink2); background: var(--surface);
  border: 1px solid var(--border); border-radius: 6px; padding: 5px 11px; cursor: pointer;
}}
section {{
  background: var(--surface); border: 1px solid var(--border); border-radius: 10px;
  padding: 18px 20px; margin: 16px 0;
}}
h2 {{ font-size: 15px; margin: 0 0 2px; font-weight: 600; }}
.note {{ color: var(--ink2); font-size: 13px; margin: 0 0 14px; }}
.hero {{ font-size: 52px; line-height: 1.05; font-weight: 600; letter-spacing: -0.02em; }}
.herolabel {{ color: var(--ink2); font-size: 13px; }}
.tiles {{ display: flex; flex-wrap: wrap; gap: 10px; margin-top: 16px; }}
.tile {{
  flex: 1 1 132px; border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px;
}}
.tilelabel {{ color: var(--ink2); font-size: 12px; }}
.tileval {{ font-size: 22px; font-weight: 600; margin-top: 2px; }}
.tilenote {{ color: var(--muted); font-size: 11px; min-height: 15px; }}
.statusrow {{ display: flex; align-items: baseline; gap: 8px; padding: 3px 0; }}
.badge {{ font-size: 14px; width: 16px; }}
.statuslabel {{ min-width: 260px; }}
.statusdetail {{ color: var(--ink2); font-size: 13px; overflow-wrap: anywhere; }}
table {{ border-collapse: collapse; width: 100%; font-size: 13px; margin-top: 8px; }}
caption {{ text-align: left; color: var(--ink2); font-size: 12px; padding-bottom: 6px; }}
th {{
  text-align: right; font-weight: 600; color: var(--ink2); font-size: 12px;
  border-bottom: 1px solid var(--axis); padding: 5px 8px; white-space: nowrap;
}}
th:first-child, td:first-child {{ text-align: left; }}
td {{
  text-align: right; padding: 4px 8px; border-bottom: 1px solid var(--grid);
  font-variant-numeric: tabular-nums; white-space: nowrap;
}}
td.spark {{ padding: 0 8px; text-align: left; white-space: nowrap; }}\n.sparkhi {{ color: var(--muted); font-size: 11px; margin-left: 6px;\n  font-variant-numeric: tabular-nums; }}\n.spark svg {{ vertical-align: middle; }}
.chart {{ display: block; overflow: visible; }}
text {{ font: 11px system-ui, -apple-system, sans-serif; fill: var(--muted); }}
.tick {{ font-variant-numeric: tabular-nums; }}
.rowlabel {{ fill: var(--ink2); }}
.valuelabel {{ fill: var(--ink2); font-variant-numeric: tabular-nums; }}
.axistitle {{ fill: var(--ink2); }}
.cellval, .cellzero {{ font-size: 10px; font-variant-numeric: tabular-nums; }}
.cellzero {{ fill: var(--ink2); font-weight: 600; }}
path[tabindex], rect[tabindex] {{ outline: none; }}
path[tabindex]:focus-visible, rect[tabindex]:focus-visible {{
  stroke: var(--ink); stroke-width: 2;
}}
.legend {{ display: flex; flex-wrap: wrap; gap: 12px; margin: 10px 0 2px; font-size: 12px;
  color: var(--ink2); }}
.key {{ display: inline-flex; align-items: center; gap: 5px; }}
.sw {{ width: 12px; height: 12px; border-radius: 3px; display: inline-block; }}
.dot {{ width: 10px; height: 10px; border-radius: 50%; display: inline-block; }}
.gallery {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  gap: 14px; margin-top: 12px; }}
.gallery.small {{ grid-template-columns: repeat(auto-fit, minmax(140px, 160px)); }}
figure {{ margin: 0; }}
figure img {{ width: 100%; height: auto; display: block; border-radius: 6px;
  border: 1px solid var(--border); background: #000; }}
figcaption {{ color: var(--ink2); font-size: 12px; margin-top: 5px; }}
.figsub {{ color: var(--muted); font-size: 11px; font-variant-numeric: tabular-nums; }}
.snapgroup {{ margin-top: 16px; }}
.snaphead {{ font-size: 13px; font-weight: 600; }}
.muted {{ color: var(--muted); font-weight: 400; }}
details {{ margin-top: 12px; }}
summary {{ cursor: pointer; color: var(--ink2); font-size: 12px; }}
.grid2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 22px; }}
@media (max-width: 860px) {{ .grid2 {{ grid-template-columns: 1fr; }} }}
#lightbox {{
  position: fixed; inset: 0; background: rgba(0,0,0,0.88); z-index: 20;
  display: none; align-items: center; justify-content: center; padding: 24px;
  cursor: zoom-out;
}}
#lightbox.open {{ display: flex; }}
#lightbox img {{
  max-width: 100%; max-height: calc(100vh - 84px); image-rendering: pixelated;
  border-radius: 6px;
}}
#lightbox figcaption {{
  position: absolute; bottom: 18px; left: 0; right: 0; text-align: center;
  color: #fff; font-size: 13px;
}}
#lbclose {{
  position: absolute; top: 14px; right: 18px; color: #fff; background: none;
  border: 0; font-size: 24px; line-height: 1; cursor: pointer; padding: 4px 8px;
}}
figure img {{ cursor: zoom-in; }}
#tip {{
  position: fixed; pointer-events: none; opacity: 0; transition: opacity .1s;
  background: var(--ink); color: var(--surface); font-size: 12px; padding: 4px 8px;
  border-radius: 5px; z-index: 10; font-variant-numeric: tabular-nums;
}}
footer {{ color: var(--muted); font-size: 12px; margin-top: 22px; }}
@media print {{ body {{ background: #fff; }} details {{ display: block; }} }}
"""


JS = """
// Hover and keyboard focus show the same tooltip. Nothing is reachable by hover
// alone: every value here is also in the table under each chart.
(function () {
  var tip = document.getElementById('tip');
  function show(el) {
    var t = el.getAttribute('data-tip');
    if (!t) return;
    var b = el.getBoundingClientRect();
    tip.textContent = t;
    tip.style.opacity = 1;
    var left = b.left + b.width / 2 - tip.offsetWidth / 2;
    tip.style.left = Math.max(4, Math.min(left, innerWidth - tip.offsetWidth - 4)) + 'px';
    tip.style.top = Math.max(4, b.top - tip.offsetHeight - 8) + 'px';
  }
  function hide() { tip.style.opacity = 0; }
  ['mouseover', 'focusin'].forEach(function (e) {
    document.addEventListener(e, function (ev) {
      var el = ev.target.closest('[data-tip]');
      if (el) show(el); else hide();
    });
  });
  ['mouseout', 'focusout', 'scroll'].forEach(function (e) {
    document.addEventListener(e, hide, true);
  });
  // Click any figure image to open it over a dimmed page. Escape or a click closes.
  var box = document.getElementById('lightbox');
  var boxImg = box.querySelector('img');
  var boxCap = box.querySelector('figcaption');
  document.addEventListener('click', function (ev) {
    var img = ev.target.closest('figure img');
    if (img) {
      boxImg.src = img.src;
      var cap = img.closest('figure').querySelector('figcaption');
      boxCap.innerHTML = cap ? cap.innerHTML : '';
      box.classList.add('open');
      return;
    }
    if (ev.target.closest('#lightbox')) box.classList.remove('open');
  });
  document.addEventListener('keydown', function (ev) {
    if (ev.key === 'Escape') box.classList.remove('open');
  });

  var btn = document.getElementById('theme');
  btn.addEventListener('click', function () {
    var root = document.documentElement;
    var dark = getComputedStyle(root).colorScheme.indexOf('dark') === 0;
    root.setAttribute('data-theme', dark ? 'light' : 'dark');
  });
})();
"""


def channel_section(channels: dict[str, Any]) -> str:
    per = channels["per_channel"]
    names = list(per)

    ceiling = next(iter(per.values()))["dtype_ceiling"]
    shared_upper = channels.get("histogram_upper", ceiling)
    # Only when the marker sheet supplied them.
    has_roles = any("role" in per[n] for n in names)
    has_compartments = any("compartment" in per[n] for n in names)
    headers = [
        "Channel",
        f"Intensity distribution &middot; 0 to {thousands(shared_upper)} &middot; &radic;count",
        *(["Role"] if has_roles else []),
        *(["Expected in"] if has_compartments else []),
        "Mean",
        "Median",
        "p99",
        "p99.99",
        "Zero px",
    ]
    rows = []
    for name in names:
        m = per[name]
        # Shared absolute range so rows are comparable.
        rows.append(
            [
                esc(name),
                sparkline(m["histogram"], width=340.0),
                *([esc(m.get("role", "—"))] if has_roles else []),
                *([esc(m.get("compartment", "—").replace("+", " + "))] if has_compartments else []),
                f"{m['mean']:,.1f}",
                thousands(m["p50"]),
                thousands(m["p99"]),
                thousands(m["p99_99"]),
                f"{m['fraction_zero'] * 100:.2f}%",
            ]
        )
    head_row = "".join(f"<th>{h}</th>" for h in headers)
    body = "".join(
        "<tr>"
        + f"<td>{r[0]}</td><td class='spark'>{r[1]}</td>"
        + "".join(f"<td>{c}</td>" for c in r[2:])
        + "</tr>"
        for r in rows
    )
    # Before/after only when the pre-subtraction image was given.
    has_before = all("before" in per[n] for n in names)
    if has_before:
        zero_chart = two_key_legend("before subtraction", "after subtraction") + dumbbell_chart(
            [(n, per[n]["before"]["fraction_zero"] * 100, per[n]["fraction_zero"] * 100) for n in names],
            "of pixels",
            lambda v: f"{v:.1f}%",
        )
        zero_table = table(
            ["Channel", "Before", "After", "Change"],
            [
                [
                    esc(n),
                    f"{per[n]['before']['fraction_zero'] * 100:.2f}%",
                    f"{per[n]['fraction_zero'] * 100:.2f}%",
                    f"{(per[n]['fraction_zero'] - per[n]['before']['fraction_zero']) * 100:+.2f} pp",
                ]
                for n in names
            ],
        )
        zero_note = (
            "Background subtraction clips at zero, so pixels driven to zero are signal it "
            "removed. The pair shows how much each channel moved. Channels used only as "
            "background are never subtracted, so their two dots coincide, which is what a "
            "correct run looks like."
        )
    else:
        zero_chart = hbar_chart(
            [(n, per[n]["fraction_zero"] * 100) for n in names],
            "percent of pixels",
            lambda v: f"{v:.0f}%",
        )
        zero_table = table(
            ["Channel", "Zero px"],
            [[esc(n), f"{per[n]['fraction_zero'] * 100:.2f}%"] for n in names],
        )
        zero_note = (
            "Fraction of pixels exactly zero. After background subtraction, which clips at "
            "zero, a high value means signal was subtracted away."
        )

    return f"""
<section>
  <h2>Channels</h2>
  <p class="note">Measured on the full-resolution image, every pixel. Percentiles are
  exact rather than interpolated, so each one is a value that genuinely occurs.
  Every sparkline spans the same absolute range, 0 to {thousands(shared_upper)}, so the
  shapes are directly comparable between rows: two channels that look alike really do
  have the same intensities, and a curve hugging the left is a dim channel. That bound is
  the brightest channel's maximum rather than the dtype's ceiling of
  {thousands(ceiling)}, so dim channels stay distinguishable.
  <code>--histogram-range dtype</code> bins to the ceiling if the detector limit is what
  matters.</p>
  <table><thead><tr>{head_row}</tr></thead><tbody>{body}</tbody></table>
</section>

<section>
  <h2>Zero pixels per channel</h2>
  <p class="note">{zero_note}</p>
  {zero_chart}
  {details("Show as table", zero_table)}
</section>
"""


def cycle_ratio_section(ratio: dict[str, Any]) -> str:
    """Render the cross-cycle nuclear comparison, or state why it was unavailable."""
    if not ratio.get("available"):
        return f"""
<section>
  <h2>Nuclear stain across cycles</h2>
  <p class="note">Not computed: {esc(ratio.get("reason", "unavailable"))}.</p>
</section>
"""
    # Show how the stain was identified: a name fallback is weaker evidence.
    chosen = (
        f'<p class="note">Nuclear channel identified by {esc(ratio["nuclear_selected_by"])}.</p>'
        if ratio.get("nuclear_selected_by")
        else ""
    )
    if "histogram" not in ratio:
        return f"""
<section>
  <h2>Nuclear stain across cycles</h2>
  <p class="note">{esc(ratio.get("note", "no comparable cells"))}.</p>
  {chosen}
</section>
"""

    median = ratio["median_log2_ratio"]
    lost = ratio["fraction_below_half"] * 100
    lo, hi = ratio["histogram_min"], ratio["histogram_max"]
    chart = column_chart(
        ratio["histogram"],
        ratio["histogram_bin_width"],
        f"log2({esc(ratio['last_channel'])} / {esc(ratio['first_channel'])})",
        "cells",
        x_min=lo,
        ref_x=0.0,
        ref_label="no change",
        fmt=lambda v: f"{v:+g}",
        x_ticks=[float(t) for t in range(math.ceil(lo), math.floor(hi) + 1)],
    )
    summary = table(
        ["Statistic", "Value"],
        [
            ["First cycle channel", f"{esc(ratio['first_channel'])} (cycle {ratio['first_cycle']})"],
            ["Last cycle channel", f"{esc(ratio['last_channel'])} (cycle {ratio['last_cycle']})"],
            ["Cells compared", thousands(ratio["n_usable"])],
            ["Cells with no signal in one cycle", thousands(ratio["n_undefined"])],
            ["Median log2 ratio", f"{median:+.3f}"],
            ["Mean log2 ratio", f"{ratio['mean_log2_ratio']:+.3f}"],
            ["p1 / p99 log2 ratio", f"{ratio['p1_log2_ratio']:+.2f} / {ratio['p99_log2_ratio']:+.2f}"],
            [
                "Cells at least halved",
                f"{thousands(ratio['n_below_half'])} ({lost:.2f}%)",
            ],
            [
                "Beyond the drawn range",
                f"{thousands(ratio['n_below_histogram_min'])} below, "
                f"{thousands(ratio['n_above_histogram_max'])} above",
            ],
        ],
    )
    return f"""
<section>
  <h2>Nuclear stain across cycles</h2>
  <p class="note">Per cell, the last cycle's nuclear stain over the first cycle's, as
  log2 &mdash; so &minus;1 is half and +1 is double, at equal distance from no change.
  Every cycle re-images a nuclear stain, so the same structure is present in each
  round and a drop is the sample or the optics rather than the biology. A cell that
  detached or sat under tissue lost in a wash keeps its first-cycle signal and loses
  its last, which shows up as a left-hand shoulder. Here the median is
  <strong>{median:+.2f}</strong> and {lost:.2f}% of cells at least halved. Cells with
  no signal in one of the two cycles are excluded and counted, because their ratio is
  undefined rather than large.</p>
  {chosen}
  {chart}
  {details("Show as table", summary)}
</section>
"""


def linking_section(linking: dict[str, Any]) -> str:
    """Nuclei linked per cell, nuclei left unlinked and cells with no cytoplasm left."""
    by_n = linking["cells_by_n_nuclei"]
    rows = [(f"{k} nuclei" if k != "1" else "1 nucleus", float(v)) for k, v in by_n.items()]
    counts = table(["Nuclei in the cell", "Cells"], [[esc(k), thousands(v)] for k, v in by_n.items()])
    others = table(
        ["Count", "Value"],
        [
            ["Nuclei linked to no cell", thousands(linking["unlinked_nuclei"])],
            ["Cells whose nuclei fill them (no cytoplasm)", thousands(linking["empty_cytoplasm"])],
        ],
    )
    return f"""
<section>
  <h2>Nuclei per cell</h2>
  <p class="note">A nucleus belongs to the cell holding at least half of its area. A cell
  without one has no nucleus or cytoplasm intensities (NaN); several in one cell can be a
  merged cell or a dividing one.</p>
  {hbar_chart(rows, "cells", thousands)}
  {details("Show as table", counts)}
  {others}
</section>
"""


def nimbus_section(nimbus: dict[str, Any]) -> str:
    """Per marker, the share of cells Nimbus calls positive and its median score."""
    rows = [
        [
            esc(marker),
            "n/a" if v["fraction_positive"] is None else f"{v['fraction_positive'] * 100:.1f}%",
            "n/a" if v["median"] is None else f"{v['median']:.2f}",
        ]
        for marker, v in nimbus.items()
    ]
    return f"""
<section>
  <h2>Nimbus marker scores</h2>
  <p class="note">Nimbus scores each cell for each marker from 0 (absent) to 1 (present).
  A cell above 0.5 counts as positive. Cells Nimbus could not score are left out;
  &ldquo;n/a&rdquo; means no cell was scored for that marker.</p>
  {table(["Marker", "Cells positive", "Median score"], rows)}
</section>
"""


def virtues_section(v: dict[str, Any]) -> str:
    """VirTues facts: channels embedded, per-marker statistics, cells and squares counted."""
    rows = [
        [
            esc(m),
            esc(str(e["uniprot_id"])),
            f"{e['cap']:g}",
            f"{e['mean']:.3g}",
            f"{e['sd']:.3g}",
            f"{e['tissue_pixels']:,}",
        ]
        for m, e in v["stats"].items()
    ]
    unembedded = ", ".join(esc(m) for m in v["unembedded"]) or "none"
    return f"""
<section>
  <h2>VirTues embeddings</h2>
  <p class="note">Cells embedded: {v["n_cells"]:,} ({v["n_cells_without_pixel"]:,} without a pixel).
  Tissue squares kept: {v["n_niches_kept"]:,}, dropped: {v["n_niches_dropped"]:,}.
  Channels not embedded: {unembedded}.</p>
  {table(["Marker", "UniProt", "Cap", "Mean", "SD", "Tissue pixels"], rows)}
</section>
"""


def inline_png(path: Path) -> str:
    """Return a PNG or JPEG file as a base64 data URI."""
    import base64

    mime = "image/jpeg" if path.suffix.lower() in (".jpg", ".jpeg") else "image/png"
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode("ascii")


# Ashlar's --qc-output layout (josenimo/ashlar, histo-qc branch); bump with the image.
ASHLAR_QC_SCHEMA = 1


def _num(value: str) -> float | None:
    """Parse a CSV cell from Ashlar's QC tables; empty means not applicable or non-finite."""
    return float(value) if value not in ("", None) else None


def load_registration(qc_dir: Path) -> dict[str, Any]:
    """Read an Ashlar QC directory, or say why it cannot be used."""
    qc_json = qc_dir / "qc.json"
    if not qc_json.exists():
        return {"available": False, "reason": f"no qc.json in {qc_dir.name}"}
    summary = json.loads(qc_json.read_text())
    if summary.get("stub"):
        return {"available": False, "reason": "stub run"}
    if summary.get("schema_version") != ASHLAR_QC_SCHEMA:
        return {
            "available": False,
            "reason": f"Ashlar QC schema {summary.get('schema_version')}, "
            f"this report reads {ASHLAR_QC_SCHEMA}",
        }
    with (qc_dir / "tiles.csv").open(newline="") as f:
        tiles = list(csv.DictReader(f))
    with (qc_dir / "edges.csv").open(newline="") as f:
        edges = list(csv.DictReader(f))
    overlays = [qc_dir / n for n in summary.get("images", {}).get("overlays", [])]
    pdfs = sorted(qc_dir.glob("*_ashlar_report.pdf"))
    return {
        "available": True,
        "name": qc_dir.name,
        "summary": summary,
        "tiles": tiles,
        "edges": edges,
        "overlays": [p for p in overlays if p.exists()],
        "pdf": pdfs[0].name if pdfs else None,
    }


def tile_map_svg(tiles: list[dict[str, str]], edges: list[dict[str, str]], tile_size: list[int]) -> str:
    """Draw cycle-1 tiles at their stitched positions with every neighbour pair.

    Thick lines placed tiles, thin ones were accepted but unused, dashed red ones were
    rejected. Each tooltip states the status in words too.
    """
    cycle0 = [t for t in tiles if t["cycle"] == "0"]
    if not cycle0:
        return ""
    th, tw = tile_size
    ys = [float(t["y"]) for t in cycle0]
    xs = [float(t["x"]) for t in cycle0]
    y0, x0 = min(ys), min(xs)
    extent_h = max(ys) - y0 + th
    extent_w = max(xs) - x0 + tw
    width = 800.0
    scale = width / extent_w
    height = extent_h * scale
    pos = {t["tile"]: (float(t["x"]) - x0, float(t["y"]) - y0) for t in cycle0}
    out = [
        f'<svg class="chart" viewBox="0 0 {width:.0f} {height:.0f}" width="100%" '
        f'height="{min(height, 560):.0f}" role="img" preserveAspectRatio="xMidYMin meet">'
    ]
    for t in cycle0:
        x, y = pos[t["tile"]]
        fg = t["foreground"] == "1"
        tip = (
            f"tile {t['tile']}: {'foreground' if fg else 'background'}, "
            f"{float(t['model_distance_um']):.2f} µm from the stage model, "
            f"component {t['component']}"
        )
        out.append(
            f'<rect x="{x * scale:.1f}" y="{y * scale:.1f}" width="{tw * scale:.1f}" '
            f'height="{th * scale:.1f}" fill="{"var(--wash)" if fg else "var(--plane)"}" '
            f'fill-opacity="0.45" stroke="var(--axis)" stroke-width="1" tabindex="0" '
            f'data-tip="{esc(tip)}"/>'
        )
    for e in edges:
        (ax, ay), (bx, by) = pos[e["t1"]], pos[e["t2"]]
        x1, y1 = (ax + tw / 2) * scale, (ay + th / 2) * scale
        x2, y2 = (bx + tw / 2) * scale, (by + th / 2) * scale
        reason = e["reject_reason"]
        if reason != "none":
            style = f'stroke="{STATUS["critical"]}" stroke-width="2" stroke-dasharray="4 3"'
            status = f"rejected ({reason})"
        elif e["in_tree"] == "1":
            style = 'stroke="var(--series)" stroke-width="3"'
            status = "used to place tiles"
        else:
            style = 'stroke="var(--series)" stroke-width="1" stroke-opacity="0.6"'
            status = "accepted, not needed"
        err = _num(e["error_raw"])
        tip = (
            f"tiles {e['t1']}-{e['t2']}: {status}; error {err:.2f}, "
            if err is not None
            else f"tiles {e['t1']}-{e['t2']}: {status}; "
        ) + f"shift {float(e['shift_um']):.2f} µm"
        out.append(
            f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" {style} '
            f'stroke-linecap="round" tabindex="0" data-tip="{esc(tip)}"/>'
        )
    out.append("</svg>")
    return "".join(out)


def tiles_n(n: int, noun: str = "tile") -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"


def registration_section(reg: dict[str, Any] | None) -> str:
    """Render Ashlar's stitching and registration QC, or state why it is unavailable.

    Ashlar counts cycles from 0; this page counts from 1 like the PDF report.
    """
    if reg is None:
        return ""
    if not reg.get("available"):
        return f"""
<section>
  <h2>Stitching and registration</h2>
  <p class="note">Not computed: {esc(reg.get("reason", "unavailable"))}.</p>
</section>
"""
    summary = reg["summary"]
    st = summary["stitching"]
    cycles = summary["registration"]
    n = 1

    def fmt(v: float | None, spec: str = ".2f") -> str:
        return "–" if v is None else format(v, spec)

    rejected = st["n_edges"] - st["n_edges_accepted"]
    rows = [
        status_row(
            "Every neighbouring tile pair aligned",
            rejected == 0,
            f"all {st['n_edges']} pairs accepted"
            if rejected == 0
            else f"{rejected} of {st['n_edges']} rejected: {st['n_edges_rejected_error']} on error, "
            f"{st['n_edges_rejected_shift']} on shift",
        ),
        status_row(
            "Stitched tiles form one connected mosaic",
            st["n_components"] == 1,
            "one component"
            if st["n_components"] == 1
            else f"{st['n_components']} components; "
            f"{tiles_n(st['n_tiles_outside_largest_component'])} placed by the stage model alone",
        ),
    ]
    for c in cycles:
        failed = c["n_discard_error"] + c["n_discard_shift"] + c["n_kept_like_null"]
        rows.append(
            status_row(
                f"Cycle {c['cycle'] + n}: every foreground tile registered",
                failed == 0,
                f"{tiles_n(c['n_discard_background'], 'background tile')} skipped"
                if failed == 0
                else f"{c['n_discard_error']} failed, {c['n_discard_shift']} too far from the model, "
                f"{c['n_kept_like_null']} kept but no better than chance; "
                f"{c['n_discard_background']} background skipped",
            )
        )
    warnings = summary.get("warnings") or []
    rows.append(
        status_row(
            "Ashlar raised no data warnings",
            not warnings,
            "none" if not warnings else "; ".join(warnings[:3]) + ("…" if len(warnings) > 3 else ""),
        )
    )

    res_p95 = [c["residual_um_percentiles"]["p95"] for c in cycles]
    res_p95 = [v for v in res_p95 if v is not None]
    angles = [abs(c["cycle_angle"]) for c in cycles if c["cycle_angle"] is not None]
    tiles_html = [
        tile("Tiles", thousands(st["n_tiles"]), f"{len(cycles) + 1} cycles"),
        tile(
            "Pairs accepted",
            f"{st['n_edges_accepted']} / {st['n_edges']}",
            f"error threshold {fmt(st['max_error'])}",
        ),
        tile(
            "Worst cycle residual",
            f"{max(res_p95):.2f} µm" if res_p95 else "–",
            "p95 distance from the rigid model",
        ),
        tile("Largest rotation", f"{max(angles):.2f}°" if angles else "–", "between cycles"),
    ]

    cycle_rows = []
    for c in cycles:
        off = c["cycle_offset_um"]
        res = c["residual_um_percentiles"]
        cycle_rows.append(
            [
                str(c["cycle"] + n),
                f"{fmt(off[0], '.1f')}, {fmt(off[1], '.1f')}",
                fmt(c["cycle_angle"]),
                fmt(c["tile_angle_mad"]),
                f"{c['n_discard']} / {c['n_tiles']}",
                f"{c['n_discard_error']} / {c['n_discard_background']} / {c['n_discard_shift']}",
                str(c["n_kept_like_null"]),
                f"{fmt(res['p50'])} / {fmt(res['p95'])}",
            ]
        )
    cycle_table = (
        table(
            [
                "Cycle",
                "Offset y, x (µm)",
                "Angle (°)",
                "Tile angle MAD (°)",
                "Discarded",
                "Failed / background / shift",
                "Kept, no better than chance",
                "Residual p50 / p95 (µm)",
            ],
            cycle_rows,
        )
        if cycles
        else ""
    )
    discard_chart = hbar_chart(
        [(f"cycle {c['cycle'] + n}", c["discard_fraction"] * 100) for c in cycles],
        "% of tiles",
        lambda v: f"{v:.0f}%",
    )

    errors = [e for e in (_num(e["error_raw"]) for e in reg["edges"]) if e is not None]
    error_chart = ""
    if errors and st["max_error"] is not None:
        upper = max(max(errors), st["max_error"]) * 1.05
        bins = 30
        width = upper / bins
        counts = [0] * bins
        for e in errors:
            counts[min(bins - 1, int(e / width))] += 1
        error_chart = column_chart(
            counts,
            width,
            "alignment error (−log NCC, lower is better)",
            "tile pairs",
            ref_x=st["max_error"],
            ref_label="rejection threshold",
            fmt=lambda v: f"{v:.1f}",
        )

    figs = "".join(
        figure(
            inline_png(p),
            f"cycle {n} (magenta) and cycle {int(p.stem.removeprefix('overlay_cycle')) + n} (green)",
            "white where they agree",
        )
        for p in reg["overlays"]
    )
    gallery = f'<div class="gallery">{figs}</div>' if figs else ""
    pdf = (
        f"""<p class="note">Full detail, with per-tile maps and Ashlar's own plots:
  <a href="../preprocessing/registration/{esc(reg["name"])}/{esc(reg["pdf"])}">{esc(reg["pdf"])}</a>,
  beside <code>qc.json</code>, <code>tiles.csv</code> and <code>edges.csv</code>.</p>"""
        if reg.get("pdf")
        else ""
    )
    sm = st["stage_model"]
    stitch_table = table(
        ["Statistic", "Value"],
        [
            ["Pairs accepted / total", f"{st['n_edges_accepted']} / {st['n_edges']}"],
            [
                "Rejected on error / on shift",
                f"{st['n_edges_rejected_error']} / {st['n_edges_rejected_shift']}",
            ],
            ["Error threshold (null distribution percentile)", fmt(st["max_error"])],
            [
                "Pair error p50 / random strips p50",
                f"{fmt(st['edge_error_percentiles']['p50'])} / {fmt(st['null_error_percentiles']['p50'])}",
            ],
            [
                "Pairs no better than random",
                "–" if st["edges_like_null_fraction"] is None else f"{st['edges_like_null_fraction']:.0%}",
            ],
            ["Spanning tree components", str(st["n_components"])],
            ["Foreground tiles", f"{st['n_foreground_tiles']} / {st['n_tiles']}"],
            ["Stage scale y / x", f"{fmt(sm['scale_y'], '.4f')} / {fmt(sm['scale_x'], '.4f')}"],
            [
                "Stage rotation / shear (°)",
                f"{fmt(sm['rotation_deg'], '.3f')} / {fmt(sm['shear_deg'], '.3f')}",
            ],
            [
                "Tile distance from stage model p50 / p95 (µm)",
                f"{fmt(st['model_residual_um_percentiles']['p50'])} / "
                f"{fmt(st['model_residual_um_percentiles']['p95'])}",
            ],
            ["Ashlar", esc(summary["ashlar_version"])],
        ],
    )
    return f"""
<section>
  <h2>Stitching and registration</h2>
  <p class="note">From Ashlar's own alignment state. Cycle {n} tiles are stitched to each
  other; every later cycle is registered tile by tile to cycle {n}. A tile Ashlar could not
  trust is placed by the stage model instead, which is usually fine at the tissue edge and a
  problem in its middle. Errors are &minus;log normalised cross-correlation, judged against
  random non-overlapping strips of the same images.</p>
  <div class="tiles">{"".join(tiles_html)}</div>
  {"".join(rows)}
</section>

<section>
  <h3>Cycle {n}: tile pairs</h3>
  <p class="note">Tiles at their stitched positions, shaded when Ashlar counts them as
  foreground. Thick lines placed the tiles, thin lines agreed but were not needed, dashed
  red lines were rejected. A cluster of red lines inside tissue is where stitching failed.</p>
  {tile_map_svg(reg["tiles"], reg["edges"], summary["tile_size"])}
  {error_chart}
  {details("Show as table", stitch_table)}
</section>

<section>
  <h3>Later cycles against cycle {n}</h3>
  <p class="note">Discarded tiles were placed by the model: <em>failed</em> found no
  overlap, <em>background</em> had a background reference tile, <em>shift</em> registered
  too far from the model. <em>No better than chance</em> counts kept tiles whose error is
  worse than the cycle {n} rejection threshold. Residual is each usable tile's distance from
  the rigid prediction; a large one means local misalignment.</p>
  {discard_chart}
  {cycle_table}
  {gallery}
  {pdf}
</section>
"""


def load_he(he_dir: Path) -> dict[str, Any]:
    """Read one store's H&E QC as the QC subworkflow stages it; registration_qc/ is absent when HE_REGISTER did not finish."""

    def read(name: str) -> dict[str, Any] | None:
        p = he_dir / name
        return json.loads(p.read_text()) if p.exists() else None

    images = {
        "overlay": he_dir / "he_qc" / "overlay.jpg",
        "overview": he_dir / "registration_qc" / "overview.jpg",
        "crops": he_dir / "registration_qc" / "crops.jpg",
    }
    return {
        "grandqc": read("he_qc/he_qc.json"),
        "registration_qc": read("registration_qc/summary.json"),
        "warp": read("he_warp.json"),
        "placement": read("placement.json"),
        # Stub images are empty files.
        "images": {k: str(p) for k, p in images.items() if p.exists() and p.stat().st_size},
    }


def he_stage(he: dict[str, Any]) -> str:
    """The map the warped H&E went through, as a reader should see it."""
    stage = (he.get("warp") or {}).get("stage_used") or (he.get("registration_qc") or {}).get("stage_used")
    return "placement only" if stage == "placement" else str(stage or "unknown")


def he_status(he: dict[str, Any]) -> tuple[str, str | None]:
    """Registration status (ok, failed or did_not_finish) and its error."""
    reg = he.get("registration_qc") or {}
    return (he.get("warp") or {}).get("registration") or reg.get("status") or "unknown", reg.get("error")


def he_landmarks(he: dict[str, Any]) -> tuple[float | None, str | None]:
    """Auto-landmark median (µm) and "n of N" landmarks found at the stage used."""
    reg = he.get("registration_qc") or {}
    stage = reg.get("stage_used")
    return (reg.get("auto_landmark_median_um") or {}).get(stage), landmarks_found(reg, stage)


def landmarks_found(reg: dict[str, Any], stage: str | None) -> str | None:
    """Landmarks found of those tried at one stage, as "n of N"; None if not measured."""
    n = (reg.get("auto_landmark_n") or {}).get(stage)
    tried = (reg.get("auto_landmark_tried") or {}).get(stage)
    if n is None:
        return None
    return f"{n} of {tried}" if tried is not None else str(n)


def or_dash(v: float | None, spec: str = ".2f", unit: str = "") -> str:
    return "–" if v is None else f"{format(v, spec)}{unit}"


def he_section(he: dict[str, Any] | None) -> str:
    """Render the H&E: GrandQC, coarse placement, registration and its automatic QC."""
    if he is None:
        return ""
    reg = he.get("registration_qc") or {}
    place = he.get("placement") or {}
    gqc = he.get("grandqc")
    images = he.get("images") or {}
    stage = he_stage(he)
    status, error = he_status(he)

    status_detail = {
        "ok": "finished",
        "failed": f"failed: {error or 'no error recorded'}; the stages that finished are kept",
        "did_not_finish": "did not finish (killed or crashed; see the HE_REGISTER task log)",
    }.get(status, status)
    rows = [
        status_row("Registration finished", status == "ok", status_detail),
        status_row(
            "H&E registered to this image, not only placed",
            stage != "placement only",
            f"finest map used: {stage}"
            if stage != "placement only"
            else "placement only: the H&E follows the coarse whole-slide placement, with no correction for this image",
            warn=True,
        ),
    ]
    if place:
        ambiguous = bool(place.get("ambiguous"))
        rows.append(
            status_row(
                "Coarse placement is unambiguous",
                not ambiguous,
                f"gap {place['gap']:.2f}: the next distinct pose scored {place['gap']:.0%} below the best"
                + ("; ambiguous" if ambiguous else "")
                + (", check the overview below" if ambiguous and "overview" in images else ""),
                warn=True,
            )
        )

    median, n = he_landmarks(he)
    tiles_html = [
        tile("Map used", stage, "finest stage available"),
        tile(
            "Auto-landmark median",
            or_dash(median, unit=" µm"),
            f"{n} landmarks found" if n is not None else "not measured",
        ),
        tile("Round trip p95", or_dash(reg.get("round_trip_p95_um"), unit=" µm"), "mIF → H&E → mIF"),
        tile(
            "Folded tissue", or_dash(reg.get("folded_tissue_percent"), unit="%"), "where the map folds over"
        ),
    ]
    landmark_rows = [
        [esc(s), or_dash(v, unit=" µm"), landmarks_found(reg, s) or "–"]
        for s, v in (reg.get("auto_landmark_median_um") or {}).items()
    ]
    landmark_table = (
        details(
            "Auto-landmark median per stage", table(["Stage", "Median", "Landmarks found"], landmark_rows)
        )
        if landmark_rows
        else ""
    )
    figs = []
    if "overview" in images:
        figs.append(
            figure(
                inline_png(Path(images["overview"])),
                "mIF DNA (inverted) &middot; H&amp;E on the mIF grid &middot; checkerboard of the two",
                "edges should run on across the squares",
            )
        )
    if "crops" in images:
        figs.append(
            figure(
                inline_png(Path(images["crops"])), "160 µm windows at full resolution", "same three panels"
            )
        )
    gallery = f'<div class="gallery">{"".join(figs)}</div>' if figs else ""

    grandqc = ""
    if gqc:
        class_rows = [
            [esc(c["name"]), or_dash(c["area_percent_of_tissue"], ".1f", "%")] for c in gqc.get("classes", [])
        ]
        overlay = (
            # Capped: the whole slide, repeated in every core's report.
            f'<div class="gallery" style="max-width:560px">'
            f"{figure(inline_png(Path(images['overlay'])), 'GrandQC classes over the H&amp;E')}</div>"
            if "overlay" in images
            else ""
        )
        grandqc = f"""
<section>
  <h3>H&amp;E artefacts (GrandQC)</h3>
  <p class="note">Over the whole H&amp;E slide, so every core of a TMA shows the same.
  Tissue covers {or_dash(gqc.get("tissue_fraction"), ".0%")} of the slide.
  Advisory only: GrandQC is not validated on Zeiss scans or post-mIF H&amp;E (a grey or tinted
  background inflates tissue and artefacts), so check the overlay; nothing is dropped on it.</p>
  {table(["Class", "Share of tissue"], class_rows)}
  {overlay}
</section>
"""

    return f"""
<section>
  <h2>H&amp;E registration</h2>
  <p class="note">The H&amp;E is placed on the whole mIF slide, then VALIS registers it to
  this image in stages (rigid, non-rigid, and micro on a whole slide); the warped H&amp;E in the store uses the
  finest stage that finished. Automatic landmarks match mIF nuclei to hematoxylin and cannot
  see errors larger than their search window, so these numbers are indicators; only
  hand-drawn landmarks (<code>tools/he_landmark_error.py</code>) measure accuracy.</p>
  <div class="tiles">{"".join(tiles_html)}</div>
  {"".join(rows)}
  {landmark_table}
  {gallery}
</section>
{grandqc}
"""


def figure(src: str, caption: str, sub: str = "") -> str:
    subline = f'<div class="figsub">{sub}</div>' if sub else ""
    return (
        f'<figure><img src="{src}" alt="{esc(caption)}" loading="lazy">'
        f"<figcaption>{caption}{subline}</figcaption></figure>"
    )


def crops_section(images: dict[str, Any], asset_dir: Path) -> str:
    """Render the segmentation crops, densest first."""
    crops = images.get("crops") or []
    if not crops:
        return ""
    total = crops[0].get("n_nonempty_windows", 0)
    figs = []
    for c in crops:
        path = asset_dir / c["file"]
        if not path.exists():
            continue
        figs.append(
            figure(
                inline_png(path),
                f"{esc(c['density_band'])} &middot; {thousands(c['n_cells'])} cells",
                f"({c['x0']:,}, {c['y0']:,}) &middot; {c['width']}&times;{c['height']} px "
                f"&middot; rank {c['density_rank']} of {total} "
                f"&middot; {c['n_outlines']} outlines drawn",
            )
        )
    if not figs:
        return ""
    first = crops[0]
    return f"""
<section>
  <h2>Segmentation overlay</h2>
  <p class="note">{first["width"]}&times;{first["height"]} px windows at full
  resolution, showing <strong>{esc(first["channel"])}</strong> in grey with the
  segmentation boundary drawn in
  <span style="color:#d03b3b"><strong>red</strong></span> at 80% opacity, outline only so
  the pixels under the mask stay visible. Click any crop to enlarge it in place. Windows are chosen across the density range rather than
  at random, because segmentation fails differently in packed tissue than at a sparse
  edge, and a random sample of a mostly-empty slide is mostly background. All crops
  share one display range, {thousands(first["display_min"])}&ndash;{thousands(first["display_max"])},
  so a dim region looks dim instead of being brightened to match. Outline counts exceed
  cell counts because a cell straddling the frame is still drawn, and a window at the
  image's right or bottom edge is clipped to what exists, so its stated size is smaller
  than the rest.</p>
  <div class="gallery">{"".join(figs)}</div>
</section>
"""


def cluster_heatmap(clustering: dict[str, Any]) -> str:
    """Draw clusters against markers as z-scores on a diverging ramp."""
    matrix = clustering.get("matrix") or []
    markers = clustering.get("channels_used") or []
    clusters = clustering.get("clusters") or []
    if not matrix or not markers:
        return ""

    peak = max((abs(v) for row in matrix for v in row), default=1.0) or 1.0
    cell_w, cell_h, gap = 66.0, 26.0, 2.0
    # Horizontal labels: rotated ones were clipped.
    label_w, top_band = 112.0, 26.0
    width = label_w + len(markers) * (cell_w + gap)
    height = top_band + len(clusters) * (cell_h + gap)

    out = [
        f'<svg class="chart" viewBox="0 0 {width:.0f} {height:.0f}" width="100%" '
        f'height="{height:.0f}" role="img" preserveAspectRatio="xMinYMin meet">'
    ]
    for j, marker in enumerate(markers):
        x = label_w + j * (cell_w + gap) + cell_w / 2
        out.append(
            f'<text class="rowlabel" x="{x:.1f}" y="{top_band - 9:.0f}" '
            f'text-anchor="middle">{esc(marker)}</text>'
        )
    for i, cluster in enumerate(clusters):
        y = top_band + i * (cell_h + gap)
        size = clustering["cluster_sizes"][i]
        out.append(
            f'<text class="rowlabel" x="{label_w - 8:.0f}" y="{y + cell_h / 2 + 4:.1f}" '
            f'text-anchor="end">{esc(cluster)} ({esc(compact(size))})</text>'
        )
        for j, marker in enumerate(markers):
            value = matrix[i][j]
            x = label_w + j * (cell_w + gap)
            step = diverging_step(value, peak)
            out.append(
                f'<rect x="{x:.1f}" y="{y:.1f}" width="{cell_w:.1f}" height="{cell_h:.1f}" '
                f'rx="3" fill="var(--div-{step})" tabindex="0" '
                f'data-tip="cluster {esc(cluster)} &middot; {esc(marker)}: {value:+.2f}"/>'
                f'<text class="cellval" x="{x + cell_w / 2:.1f}" y="{y + cell_h / 2 + 4:.1f}" '
                f'text-anchor="middle" style="fill:var(--div-ink-{step})">{value:+.1f}</text>'
            )
    out.append("</svg>")
    return "".join(out)


def diverging_step(value: float, peak: float) -> int:
    """Return the index (0-6) of the diverging step for a signed value; 3 is the midpoint."""
    if peak <= 0:
        return 3
    fraction = max(-1.0, min(1.0, value / peak))
    return max(0, min(6, int(round(fraction * 3)) + 3))


def diverging_legend() -> str:
    keys = "".join(
        f'<span class="key"><span class="sw" style="background:var(--div-{i})"></span>'
        f"{['much lower', 'lower', 'slightly lower', 'average', 'slightly higher', 'higher', 'much higher'][i]}"
        f"</span>"
        for i in range(7)
    )
    return f'<div class="legend">{keys}</div>'


def cluster_tree_svg(tree: dict[str, Any], chosen: float) -> str:
    """Draw a clustree: one row per resolution, edges where cells move between clusters.

    Node area and edge width scale with the square root of cell counts.
    """
    levels = tree.get("levels") or []
    edges = [e for e in (tree.get("edges") or []) if e["fraction_of_source"] >= MIN_TREE_FLOW]
    if not levels:
        return ""

    row_h, top_pad, left_pad, plot_w = 74.0, 26.0, 74.0, 780.0
    height = top_pad + row_h * len(levels) + 16
    width = left_pad + plot_w

    # Position each level, ordering by the dominant parent so branches stay untangled.
    positions: list[dict[str, float]] = []
    for i, level in enumerate(levels):
        if i == 0:
            order = sorted(
                level["clusters"],
                key=lambda c: -level["sizes"][level["clusters"].index(c)],
            )
        else:
            parent_x = positions[i - 1]
            best_parent = {}
            for e in edges:
                if e["level"] != i - 1:
                    continue
                key = e["to"]
                if key not in best_parent or e["n_cells"] > best_parent[key][1]:
                    best_parent[key] = (e["from"], e["n_cells"])
            order = sorted(
                level["clusters"],
                key=lambda c: (
                    parent_x.get(best_parent.get(c, ("", 0))[0], plot_w / 2),
                    -level["sizes"][level["clusters"].index(c)],
                ),
            )
        step = plot_w / (len(order) + 1)
        positions.append({c: step * (j + 1) for j, c in enumerate(order)})

    peak_size = max((max(level["sizes"]) for level in levels), default=1) or 1
    peak_flow = max((e["n_cells"] for e in edges), default=1) or 1

    out = [
        f'<svg class="chart" viewBox="0 0 {width:.0f} {height:.0f}" width="100%" '
        f'height="{height:.0f}" role="img" preserveAspectRatio="xMinYMin meet">'
    ]
    for e in edges:
        i = e["level"]
        x1 = left_pad + positions[i][e["from"]]
        x2 = left_pad + positions[i + 1][e["to"]]
        y1 = top_pad + row_h * i
        y2 = top_pad + row_h * (i + 1)
        stroke = 0.6 + 5.0 * math.sqrt(e["n_cells"] / peak_flow)
        out.append(
            f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'stroke="var(--wash)" stroke-width="{stroke:.1f}" stroke-linecap="round" '
            f'opacity="0.65"/>'
        )
    for i, level in enumerate(levels):
        y = top_pad + row_h * i
        is_chosen = abs(level["resolution"] - chosen) < 1e-9
        label = f"{level['resolution']:g}"
        # Outside the f-string: nested same-type quotes need Python 3.12; we support 3.11.
        weight = ' font-weight="600"' if is_chosen else ""
        marker = " &#9666;" if is_chosen else ""
        out.append(
            f'<text class="rowlabel" x="{left_pad - 12:.0f}" y="{y + 4:.1f}" '
            f'text-anchor="end"{weight}>{esc(label)}{marker}</text>'
        )
        for c, size in zip(level["clusters"], level["sizes"], strict=True):
            x = left_pad + positions[i][c]
            r = 4.0 + 10.0 * math.sqrt(size / peak_size)
            out.append(
                f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="var(--series)" '
                f'stroke="var(--surface)" stroke-width="2" tabindex="0" '
                f'data-tip="resolution {esc(label)} &middot; cluster {esc(c)} &middot; '
                f'{esc(thousands(size))} cells"/>'
            )
    out.append(f'<text class="axistitle" x="0" y="{top_pad - 14:.0f}">resolution</text>')
    out.append("</svg>")
    return "".join(out)


def sweep_table(sweep: list[dict[str, Any]], chosen: float) -> str:
    rows = []
    for row in sweep:
        mark = " &#9666; used" if abs(row["resolution"] - chosen) < 1e-9 else ""
        rows.append(
            [
                f"{row['resolution']:g}{mark}",
                str(row["n_clusters"]),
                "&mdash;" if row["silhouette"] is None else f"{row['silhouette']:.3f}",
                "&mdash;" if row.get("stability") is None else f"{row['stability']:.3f}",
            ]
        )
    return table(["Resolution", "Clusters", "Mean silhouette", "Stability (ARI)"], rows)


def clustering_section(images: dict[str, Any], asset_dir: Path) -> str:
    clustering = images.get("clustering")
    if not clustering:
        return ""
    excluded = clustering.get("excluded_channels") or []
    # Per-channel exclusion reasons, when qc_images recorded them.
    excluded_why = clustering.get("excluded_channels_why") or {}
    if excluded_why:
        excluded_note = (
            "Excluded from clustering: "
            + esc(", ".join(f"{name} ({why})" for name, why in excluded_why.items()))
            + (
                " &mdash; none of these separates cell types, so all would pull the graph "
                "toward staining intensity instead."
            )
        )
    elif excluded:
        excluded_note = (
            f"Excluded from clustering: {esc(', '.join(excluded))} &mdash; background channels are an "
            f"instrument reading rather than a phenotype, and nuclear stain is in every cell by "
            f"construction, so neither separates cell types."
        )
    else:
        excluded_note = ""

    rows = [
        [
            esc(c),
            thousands(clustering["cluster_sizes"][i]),
            f"{clustering['cluster_sizes'][i] / max(1, clustering['n_cells_clustered']) * 100:.1f}%",
            esc(clustering["top_marker"][i])
            if clustering.get("top_marker_above_average", [True] * 99)[i]
            else "none above average",
        ]
        for i, c in enumerate(clustering["clusters"])
    ]
    unmeasured = clustering.get("n_cells_unmeasured", 0)
    subsample_note = (
        f" Clustered on a random {thousands(clustering['n_cells_clustered'])}-cell subsample of the "
        f"{thousands(clustering['n_cells_total'] - unmeasured)} measured cells, because the neighbour graph "
        f"costs minutes at full size and cluster structure does not sharpen past a few tens of thousands."
        if clustering.get("subsampled")
        else ""
    )
    if unmeasured:
        subsample_note += f" {thousands(unmeasured)} cells cover no pixel centre, so have no intensities, and are not clustered."

    tree_block = ""
    if clustering.get("tree") and clustering.get("sweep"):
        chosen = clustering["resolution"]
        by_word = clustering.get("resolution_chosen_by", "stability")
        floor = clustering.get("stability_floor", 0.9)
        all_edges = clustering["tree"].get("edges") or []
        n_all = len(all_edges)
        n_thin = sum(1 for e in all_edges if e["fraction_of_source"] < MIN_TREE_FLOW)
        best_stab = max(
            (r["stability"] for r in clustering["sweep"] if r.get("stability") is not None),
            default=None,
        )
        if by_word == "requested":
            how = f"pinned to {chosen:g} by hand"
        elif by_word == "stability_fallback":
            how = (
                f"set to {chosen:g}, the most stable resolution on offer &mdash; but note that "
                f"<strong>no resolution here cleared the bar</strong>. The best agreement across "
                f"seeds was {best_stab:.3f} against a floor of {floor:g}, so no partition of this "
                f"slide is reproducible: read these clusters as a summary of the staining, not as "
                f"cell types"
            )
        else:
            how = (
                f"chosen as {chosen:g}: the finest resolution whose partition still agrees with "
                f"itself across a change of random seed, at an adjusted Rand of {floor:g} or better"
            )
        tree_block = f"""
<h3>How resolution changes the answer</h3>
<p class="note">Each row is one Leiden resolution over the same neighbour graph, and an
edge is cells moving from a cluster to a cluster below it. Clean branching means a
resolution is subdividing groups that already existed; edges that cross and re-merge mean
membership is being rearranged, which is where the extra clusters stop refining anything.
Resolution was {how}.</p>
<p class="note">Two criteria are reported and only one decides. <strong>Silhouette</strong>
measures how separated the clusters are, and on real data it falls monotonically as
resolution rises, so maximising it would always return the coarsest option and it is shown for
reference only. <strong>Stability</strong> is how much the partition agrees with itself when
the random seed changes, as adjusted Rand: a resolution reflecting real structure lands on
the same answer regardless, while one that has gone too fine is cutting an arbitrary line
through a continuum and the line moves. Taking the finest resolution that is still stable
answers &ldquo;how much detail does the data support&rdquo; without either criterion's bias.
It is still a default, not a verdict &mdash; pin one with <code>--resolution</code>.</p>
{cluster_tree_svg(clustering["tree"], chosen)}
<p class="figsub">Edges carrying under {MIN_TREE_FLOW:.0%} of their source cluster are not
drawn: {n_thin} of {n_all} would be, and at high resolution they bury the branching.</p>
{details("Show the sweep as a table", sweep_table(clustering["sweep"], chosen))}
<h3>Marker profile at resolution {chosen:g}</h3>
"""

    snapshots = images.get("snapshots") or []
    by_cluster: dict[str, list[dict[str, Any]]] = {}
    for s in snapshots:
        by_cluster.setdefault(str(s["cluster"]), []).append(s)

    snap_blocks = []
    for i, cluster in enumerate(clustering["clusters"]):
        figs = []
        for s in by_cluster.get(str(cluster), []):
            path = asset_dir / s["file"]
            if path.exists():
                figs.append(
                    figure(
                        inline_png(path),
                        f"cell {thousands(s['cell_index'])}",
                        f"{s['width']}&times;{s['height']} px",
                    )
                )
        if figs:
            snap_blocks.append(
                f'<div class="snapgroup"><div class="snaphead">Cluster '
                f"{esc(cluster)} &middot; "
                + (
                    f"{esc(clustering['top_marker'][i])}"
                    if clustering.get("top_marker_above_average", [True] * 99)[i]
                    else f"no marker above average, showing {esc(clustering['top_marker'][i])}"
                )
                + f' <span class="muted">({esc(compact(clustering["cluster_sizes"][i]))} cells)'
                f'</span></div><div class="gallery small">{"".join(figs)}</div></div>'
            )

    counts = [len(v) for v in by_cluster.values()]
    per_cluster = f"{max(counts)} cells" if counts else "Cells"
    snap_section = ""
    if snap_blocks:
        snap_section = f"""
<section>
  <h2>Representative cells per cluster</h2>
  <p class="note">{per_cluster} per cluster, each among the nearest to its cluster's centre
  in marker space rather than the brightest &mdash; the brightest cell is usually the most
  extreme, which is the opposite of representative. Each is shown in its cluster's own
  top marker (<span style="color:#b5179e"><strong>magenta</strong></span>) &mdash; or,
  where no marker is above the slide average, its least-negative one, said so &mdash; over the
  nuclear stain (<span style="color:#1a7f37"><strong>green</strong></span>), with the
  segmentation boundary in white &mdash; except the cell the row is about, which is
  outlined in <span style="color:#a68000"><strong>yellow</strong></span> and drawn thicker,
  because otherwise every outlined cell in the frame looks equally like the subject. Click
  any image to enlarge it. If a cluster's cells do not look like its marker profile claims,
  the cluster is an artefact.</p>
  {"".join(snap_blocks)}
</section>
"""

    return f"""
<section>
  <h2>Cell clusters by marker intensity</h2>
  <p class="note">Leiden on arcsinh-transformed mean intensities, then scaled per marker.
  {
        f"One cofactor of {clustering['arcsinh_cofactor']:g} for every channel."
        if clustering.get("arcsinh_cofactor")
        else "The arcsinh cofactor is derived per channel from the median of its positive "
        "values, which is where that channel's noise ends: channels can differ by orders of "
        "magnitude in absolute intensity, so a single cofactor would compress some almost not "
        "at all and others into a straight line, biasing the distances before Leiden starts."
    }
  arcsinh rather than log because background subtraction leaves many exact zeros and log
  would need an invented pseudocount. No spatial information is used, so these groups are
  a statement about the staining alone: a run whose markers did not work collapses into
  one undifferentiated cluster, which nothing else in this report would show. Values are
  standard deviations from each marker's slide-wide mean.{subsample_note}
  {excluded_note}</p>
  {tree_block}
  {diverging_legend()}
  {cluster_heatmap(clustering)}
  {
        details(
            "Show as table",
            table(["Cluster", "Cells", "Share", "Top marker"], rows),
        )
    }
</section>
{snap_section}
"""


def build(
    metrics: dict[str, Any],
    images: dict[str, Any] | None = None,
    asset_dir: Path | None = None,
    registration: dict[str, Any] | None = None,
    he: dict[str, Any] | None = None,
) -> str:
    img = metrics["image"]
    cells = metrics["cells"]
    channels = metrics["channels"]
    patches = metrics.get("patches")
    c, h, w = img["shape_cyx"]
    # The method tells apart the reports of two methods.
    heading = " &middot; ".join(esc(part) for part in (metrics["sample"], method_of(metrics)) if part)

    integrity = [
        status_row(
            "Table and image agree on channel names",
            channels["table_matches_image"],
            "identical" if channels["table_matches_image"] else "they differ, so intensities are ambiguous",
        )
    ]
    if "matches_marker_sheet" in channels:
        integrity.append(
            status_row(
                "Image matches the marker sheet",
                channels["matches_marker_sheet"],
                "identical"
                if channels["matches_marker_sheet"]
                else f"sheet says {', '.join(channels['marker_sheet_names'][:4])}…",
            )
        )
    # Skipped, not passed, when the sheet has no roles.
    if "roles" in channels:
        unroled = channels.get("channels_without_role") or []
        integrity.append(
            status_row(
                "Every channel has a channel_role",
                not unroled,
                "all declared"
                if not unroled
                else f"{len(unroled)} without one: {', '.join(unroled[:4])}"
                + ("…" if len(unroled) > 4 else ""),
            )
        )
        dna = channels["roles"].get("dna") or []
        integrity.append(
            status_row(
                "A nuclear stain is declared",
                bool(dna),
                f"{len(dna)} channel(s): {', '.join(dna[:4])}"
                if dna
                else "no channel_role 'dna'; the cross-cycle check falls back to matching a channel name",
            )
        )
    degenerate_ok = cells["n_below_min_cell_area"] == 0
    integrity.append(
        status_row(
            f"No cells below {compact(cells['min_cell_area'])} px²",
            degenerate_ok,
            "none"
            if degenerate_ok
            else f"{thousands(cells['n_below_min_cell_area'])} cells "
            f"({cells['fraction_below_min_cell_area'] * 100:.3f}%), smallest {cells['min']:.1f} px²",
        )
    )
    if patches:
        empty_ok = patches["n_empty_patches"] == 0
        integrity.append(
            status_row(
                "Every patch produced cells",
                empty_ok,
                "all "
                + thousands(patches["n_patches"])
                + " patches"
                + ("" if empty_ok else f"; {patches['n_empty_patches']} empty"),
            )
        )

    tiles = [
        tile("Channels", str(channels["n_channels"]), f"{img['dtype']}, {img['n_pyramid_levels']} levels"),
        tile("Image", f"{w:,} × {h:,}", f"{w * h / 1e6:,.0f} megapixels per channel"),
        tile(
            "Median cell area",
            f"{cells['p50']:,.0f} px²",
            f"p1 {cells['p1']:,.0f} · p99 {cells['p99']:,.0f}",
        ),
        tile(
            "Below min area",
            thousands(cells["n_below_min_cell_area"]),
            f"under {compact(cells['min_cell_area'])} px²",
        ),
    ]
    if patches:
        tiles.append(
            tile(
                "Patches",
                thousands(patches["n_patches"]),
                f"{patches['n_empty_patches']} with no cells",
            )
        )

    area_chart = column_chart(
        cells["histogram"],
        cells["histogram_bin_width"],
        "cell area (px²)",
        "cells",
    )
    area_note = (
        f"Binned to p99 ({cells['histogram_upper']:,.0f} px&sup2;). "
        f"{thousands(cells['n_above_histogram_upper'])} cells fall above that and are not drawn; "
        f"the largest is {cells['max']:,.0f} px&sup2;."
    )
    area_table = table(
        ["Statistic", "px²"],
        [
            ["Minimum", f"{cells['min']:,.1f}"],
            ["p1", f"{cells['p1']:,.0f}"],
            ["p25", f"{cells['p25']:,.0f}"],
            ["Median", f"{cells['p50']:,.0f}"],
            ["p75", f"{cells['p75']:,.0f}"],
            ["p99", f"{cells['p99']:,.0f}"],
            ["p99.9", f"{cells['p99_9']:,.0f}"],
            ["Maximum", f"{cells['max']:,.0f}"],
            ["Mean", f"{cells['mean']:,.0f}"],
        ],
    )

    patch_block = ""
    if patches and patches.get("cells_per_patch"):
        counts = patches["cells_per_patch"]
        ilocs = patches.get("ilocs")
        rows = []
        for i, n in enumerate(counts):
            pos = f"({ilocs[i][0]}, {ilocs[i][1]})" if ilocs else str(i)
            rows.append([pos, thousands(n)])
        patch_block = f"""
<section>
  <h2>Cells per patch</h2>
  <p class="note">Laid out as the tiling grid, so an empty patch can be read against
  its neighbours: at the slide's edge that is background, in the middle of tissue it
  is a failure. Patches overlap by design, so the counts sum to
  {thousands(patches["centroid_assignments"])} against
  {thousands(patches["n_cells"])} cells &mdash; a cell in an overlap is counted by both
  patches it lands in.</p>
  {heat_legend(max(counts))}
  {patch_heatmap(counts, ilocs)}
  {details("Show as table", table(["Patch (x, y)", "Cells"], rows))}
</section>
"""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>QC report &middot; {heading}</title>
<style>{css()}</style>
</head>
<body>
<div id="tip" role="status" aria-live="polite"></div>
<div id="lightbox" role="dialog" aria-label="Enlarged image">
  <button id="lbclose" type="button" aria-label="Close">&times;</button>
  <img alt=""><figcaption></figcaption>
</div>
<div class="wrap">
<header>
  <div>
    <h1>QC report &middot; {heading}</h1>
    <div class="sub">Image element <strong>{esc(metrics["image_element"])}</strong>,
      {c} channels, {w:,} &times; {h:,} px<br>
      <code>{esc(metrics["store"])}</code></div>
  </div>
  <button id="theme" type="button">Toggle theme</button>
</header>

<section>
  <div class="herolabel">Cells segmented</div>
  <div class="hero">{esc(thousands(cells["n_cells"]))}</div>
  <div class="tiles">{"".join(tiles)}</div>
</section>

<section>
  <h2>Integrity checks</h2>
  <p class="note">Observations, not a verdict. This report sets no thresholds and
  returns no exit code: the numbers that would justify a threshold need more than
  one dataset behind them.</p>
  {"".join(integrity)}
</section>

{channel_section(channels)}

{cycle_ratio_section(metrics["cycle_ratio"]) if metrics.get("cycle_ratio") else ""}

{registration_section(registration)}{he_section(he)}

<section>
  <h2>Cell area distribution</h2>
  <p class="note">{area_note}</p>
  {area_chart}
  {details("Show as table", area_table)}
</section>

{linking_section(metrics["linking"]) if metrics.get("linking") else ""}

{nimbus_section(metrics["nimbus"]) if "nimbus" in metrics else ""}
{virtues_section(metrics["virtues"]) if "virtues" in metrics else ""}

{patch_block}

{crops_section(images, asset_dir) if images and asset_dir else ""}

{clustering_section(images, asset_dir) if images and asset_dir else ""}

<footer>Rendered by <code>bin/qc_report.py</code> from
<code>{esc(metrics["sample"])}</code> metrics. Self-contained: no external scripts,
fonts or network access.</footer>
</div>
<script>{JS}</script>
</body>
</html>
"""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--metrics", required=True, type=Path, help="qc metrics JSON")
    ap.add_argument("--out", required=True, type=Path, help="HTML file to write")
    ap.add_argument(
        "--images",
        type=Path,
        help="qc_images.json from qc_images.py. Its PNGs are read from the same directory "
        "and inlined as base64, so the output stays a single self-contained file.",
    )
    ap.add_argument(
        "--registration",
        type=Path,
        help="Ashlar --qc-output directory; its overlays are inlined like the crops.",
    )
    ap.add_argument(
        "--he",
        type=Path,
        help="the store's H&E QC: he_qc/, registration_qc/ (absent when HE_REGISTER did not finish), he_warp.json, placement.json.",
    )
    args = ap.parse_args()

    metrics = json.loads(args.metrics.read_text())
    images = json.loads(args.images.read_text()) if args.images else None
    asset_dir = args.images.parent if args.images else None
    registration = load_registration(args.registration) if args.registration else None
    he = load_he(args.he) if args.he else None
    page = build(metrics, images, asset_dir, registration, he)
    args.out.write_text(page)

    print(f"[qc_report] {args.out} ({len(page.encode()) / 1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
