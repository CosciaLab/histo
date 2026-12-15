"""Inline SVG charts: bars, columns, sparklines, dumbbells and heatmaps."""

from __future__ import annotations

import math

from qc_html.fmt import compact, esc, nice_ticks, thousands
from qc_html.page import STATUS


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


def _level(v: float) -> str:
    """An intensity for a tick or tooltip: one decimal below 10, whole numbers above."""
    return "0" if v == 0 else f"{v:.1f}" if v < 10 else thousands(v)


def density_heatmap(hist2d: list[list[int]], upper: float, x_label: str, y_label: str) -> str:
    """Draw a before/after 2D histogram (rows = after bin, cols = before bin) on log1p axes.

    Bin edges are expm1 of an even log1p grid up to `upper`; the last bin is open-ended.
    Counts are log-scaled onto the heat ramp, and the dashed diagonal is no change. A legend
    gives the counts each colour step holds, since dark mode reverses the ramp's lightness.
    """
    n = len(hist2d)
    if not n:
        return ""
    edges = [math.expm1(upper * i / n) for i in range(n + 1)]
    cell = 9  # whole pixels keep a 32 x 32 grid crisp
    plot = n * cell
    left, top, right, bottom = 48, 20, 12, 38
    total_w, total_h = left + plot + right, top + plot + bottom
    peak = max((c for row in hist2d for c in row), default=0)

    def span(i: int) -> str:
        return f" ≥ {_level(edges[i])}" if i == n - 1 else f" {_level(edges[i])} to {_level(edges[i + 1])}"

    out = [
        f'<svg class="chart" viewBox="0 0 {total_w} {total_h}" width="{total_w}" height="{total_h}" role="img">'
    ]
    held: dict[int, list[int]] = {}
    for i, row in enumerate(hist2d):
        for j, c in enumerate(row):
            if not c:
                continue
            step = min(4, int(math.log1p(c) / math.log1p(peak) * 5))
            held.setdefault(step, []).append(c)
            tip = f"before{span(j)}, after{span(i)}: {thousands(c)} cell{'' if c == 1 else 's'}"
            # Hover only: a tab stop per bin would bury the page; the tab's table has per-channel medians, not bins.
            out.append(
                f'<rect x="{left + j * cell}" y="{top + (n - 1 - i) * cell}" width="{cell - 1}" '
                f'height="{cell - 1}" fill="var(--heat-{step})" data-tip="{esc(tip)}"/>'
            )
    out.append(
        f'<line x1="{left}" y1="{top + plot}" x2="{left + plot}" y2="{top}" stroke="var(--ink2)" '
        f'stroke-width="1" stroke-dasharray="3 3" pointer-events="none"/>'
        f'<line x1="{left}" y1="{top + plot}" x2="{left + plot}" y2="{top + plot}" stroke="var(--axis)"/>'
        f'<line x1="{left}" y1="{top}" x2="{left}" y2="{top + plot}" stroke="var(--axis)"/>'
    )
    for k in range(0, n + 1, max(1, n // 4)):
        label = esc(_level(edges[k]) + ("+" if k == n else ""))
        x, y = left + k * cell, top + plot - k * cell
        out.append(
            f'<text class="tick" x="{x}" y="{top + plot + 14}" text-anchor="middle">{label}</text>'
            f'<text class="tick" x="{left - 5}" y="{y + 4}" text-anchor="end">{label}</text>'
        )
    out.append(
        f'<text class="axistitle" x="{left + plot / 2:.0f}" y="{total_h - 4}" text-anchor="middle">'
        f"{esc(x_label)}</text>"
        f'<text class="axistitle" x="0" y="11">{esc(y_label)}</text>'
    )
    out.append("</svg>")
    swatches = "".join(
        f'<span class="key"><span class="sw" style="background:var(--heat-{k})"></span>'
        f"{thousands(min(held[k]))}{'' if min(held[k]) == max(held[k]) else '&ndash;' + thousands(max(held[k]))}"
        "</span>"
        for k in sorted(held)
    )
    legend = f'<div class="legend">cells per square: {swatches}</div>' if held else ""
    return f"<div>{legend}{''.join(out)}</div>"


def matrix_heatmap(
    rows: list[str],
    cols: list[str],
    values: list[list[float | None]],
    fmt,
    row_hrefs: list[str] | None = None,
    upper: float | None = None,
) -> str:
    """Draw a value per row and column on the heat ramp, with its legend; None is an empty outline.

    `upper` fixes the top of the colour scale; by default it is the largest value.

    Cells keep a fixed size and the chart scrolls sideways, so 40+ columns stay legible.
    """
    if not rows or not cols:
        return ""
    cell, gap, char = 22, 2, 6.5  # char: rough 11px glyph width, to fit labels
    label_w = round(max(len(r) for r in rows) * char) + 10
    rise = round(max(len(c) for c in cols) * char * 0.71)  # labels at 45 degrees
    top = rise + 10
    plot_w, plot_h = len(cols) * cell, len(rows) * cell
    total_w = label_w + plot_w + max(0, rise - cell // 2) + 6
    total_h = top + plot_h + 2
    present = [v for row in values for v in row if v is not None]
    upper = max(present, default=0.0) if upper is None else upper

    out = [
        f'<svg class="chart" viewBox="0 0 {total_w} {total_h}" width="{total_w}" height="{total_h}" role="img">'
    ]
    for j, c in enumerate(cols):
        x = label_w + j * cell + cell / 2
        out.append(
            f'<text class="rowlabel" x="{x:.0f}" y="{top - 6}" transform="rotate(-45 {x:.0f} {top - 6})">'
            f"{esc(c)}</text>"
        )
    for i, (r, row) in enumerate(zip(rows, values, strict=True)):
        y = top + i * cell
        label = f'<text class="rowlabel" x="{label_w - 8}" y="{y + cell / 2 + 4:.0f}" text-anchor="end"'
        if row_hrefs:
            out.append(
                f'<a href="{esc(row_hrefs[i])}">{label} style="fill:var(--series)">{esc(r)}</text></a>'
            )
        else:
            out.append(f"{label}>{esc(r)}</text>")
        for j, v in enumerate(row):
            x = label_w + j * cell
            size = cell - gap
            if v is None:
                out.append(
                    f'<rect x="{x}" y="{y}" width="{size}" height="{size}" rx="2" fill="none" '
                    f'stroke="var(--axis)" tabindex="0" data-tip="{esc(f"{r}, {cols[j]}: not measured")}"/>'
                )
                continue
            step = heat_class(v, upper) if upper > 0 else 0
            out.append(
                f'<rect x="{x}" y="{y}" width="{size}" height="{size}" rx="2" fill="var(--heat-{step})" '
                f'tabindex="0" data-tip="{esc(f"{r}, {cols[j]}: {fmt(v)}")}"/>'
            )
    out.append("</svg>")
    swatches = "".join(
        f'<span class="key"><span class="sw" style="background:var(--heat-{i})"></span>'
        f"{esc(fmt(upper * i / 5))}&ndash;{esc(fmt(upper * (i + 1) / 5))}</span>"
        for i in range(5)
    )
    if len(present) < sum(len(row) for row in values):
        swatches += '<span class="key"><span class="sw" style="border:1px solid var(--axis)"></span>not measured</span>'
    return f'<div class="legend">{swatches}</div><div style="overflow-x:auto">{"".join(out)}</div>'
