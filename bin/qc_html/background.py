"""Background subtraction, before and after."""

from __future__ import annotations

from typing import Any

from qc_html.fmt import esc
from qc_html.overview import core_label
from qc_html.page import CoreContext, SlideContext, Tab, table


def backsub_section(cores: list[dict[str, Any]]) -> str:
    """Render zero-pixel fraction before and after background subtraction, per core.

    Returns an empty string unless the metrics carry a "before" block.
    """
    have = [c for c in cores if "before" in c]
    if not have:
        return ""
    names = [
        n
        for n in have[0]["channels"]["table_names"]
        if all("before" in c["channels"]["per_channel"].get(n, {}) for c in have)
    ]
    if not names:
        return ""
    rows = []
    for n in names:
        per_core = []
        for c in have:
            m = c["channels"]["per_channel"][n]
            per_core.append(f"{m['before']['fraction_zero'] * 100:.1f}% → {m['fraction_zero'] * 100:.1f}%")
        rows.append([esc(n), esc(have[0]["channels"]["per_channel"][n].get("role", "—")), *per_core])
    return f"""
<section>
  <h2>Background subtraction, before and after</h2>
  <p class="note">Zero-valued pixels before and after subtraction, per channel per core.
  Subtraction clips at zero, so pixels driven to zero are signal it removed. A channel
  used only as background is never subtracted and should not move at all. A channel
  driven almost entirely to zero has been subtracted away rather than corrected &mdash;
  and seeing that on every core at once is what separates a wrong exposure in the marker
  sheet from one bad core.</p>
  {table(["Channel", "Role", *[esc(core_label(c)) for c in have]], rows)}
</section>
"""


def core(ctx: CoreContext) -> Tab | None:  # noqa: ARG001
    # Nothing per core yet: the metrics hold only the slide's zero-pixel fractions.
    return None


def slide(ctx: SlideContext) -> Tab | None:
    body = backsub_section(ctx.cores)
    return Tab("background", "Background", body) if body else None
