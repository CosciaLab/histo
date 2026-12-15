"""Text and number formatting shared by every report section."""

from __future__ import annotations

import html
import math
from typing import Any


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


def or_dash(v: float | None, spec: str = ".2f", unit: str = "") -> str:
    return "–" if v is None else f"{format(v, spec)}{unit}"
