"""The Features tab: channel intensities, cycle ratios, nuclei per cell, Nimbus and VirTues,
per core and compared across a slide's cores."""

from __future__ import annotations

import math
from typing import Any

from qc_html.charts import column_chart, dumbbell_chart, hbar_chart, sparkline, two_key_legend
from qc_html.fmt import esc, thousands
from qc_html.overview import core_label
from qc_html.page import CoreContext, SlideContext, Tab, details, table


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


def channel_comparison_section(cores: list[dict[str, Any]]) -> str:
    """Render mean intensity per channel, one column per core, with max/min spread."""
    names = cores[0]["channels"]["table_names"]
    # Intersection only: a mismatch is already reported by the integrity check.
    shared = [n for n in names if all(n in c["channels"]["per_channel"] for c in cores)]
    if not shared:
        return ""

    first = cores[0]["channels"]["per_channel"]
    rows = []
    for n in shared:
        means = [c["channels"]["per_channel"][n]["mean"] for c in cores]
        lo, hi = min(means), max(means)
        spread = hi / lo if lo > 0 else float("inf")
        rows.append(
            [
                esc(n),
                esc(first[n].get("role", "—")),
                *[f"{m:,.0f}" for m in means],
                "—" if spread == float("inf") else f"{spread:.1f}×",
            ]
        )

    headers = ["Channel", "Role", *[esc(core_label(c)) for c in cores], "Spread"]
    dropped = [n for n in names if n not in shared]
    note = (
        f" {len(dropped)} channel(s) absent from at least one core are left out: "
        f"{', '.join(esc(d) for d in dropped[:6])}."
        if dropped
        else ""
    )
    return f"""
<section>
  <h2>Channels across cores</h2>
  <p class="note">Mean intensity per channel, one column per core &mdash; the comparison a
  single core's report cannot make. Its own page shows a channel against its own
  histogram, which says whether that channel has signal, not whether it has the same
  signal as the rest of the slide. Staining that failed on one core is a per-core
  failure with a slide-level cause, and only shows up side by side. Spread is the
  largest core mean over the smallest: near 1× the cores agree, and how much
  disagreement is expected depends on what is on the array, which this file cannot
  know.{note}</p>
  {table(headers, rows)}
</section>
"""


def cycle_section(cores: list[dict[str, Any]]) -> str:
    """Render the cross-cycle nuclear stain ratio per core."""
    have = [c for c in cores if (c.get("cycle_ratio") or {}).get("available")]
    if not have:
        return ""
    first = have[0]["cycle_ratio"]
    rows = [
        [
            esc(core_label(c)),
            f"{c['cycle_ratio']['median_log2_ratio']:+.3f}",
            f"{c['cycle_ratio']['fraction_below_half'] * 100:.2f}%",
            thousands(c["cycle_ratio"]["n_usable"]),
        ]
        for c in have
    ]
    return f"""
<section>
  <h2>Nuclear stain across cycles</h2>
  <p class="note">Per cell, the last cycle's nuclear stain over the first cycle's, as log2,
  summarised per core: &minus;1 is half. Comparing
  <strong>{esc(first["first_channel"])}</strong> with
  <strong>{esc(first["last_channel"])}</strong>, identified by
  {esc(first.get("nuclear_selected_by", "the marker sheet"))}. Photobleaching belongs to
  the acquisition rather than to one core, so these should agree: one core drifting
  away points at that core, all of them drifting together points at the run.</p>
  {table(["Core", "Median log2 ratio", "Cells at least halved", "Cells compared"], rows)}
</section>
"""


def core(ctx: CoreContext) -> Tab:
    m = ctx.metrics
    body = (
        channel_section(m["channels"])
        + (cycle_ratio_section(m["cycle_ratio"]) if m.get("cycle_ratio") else "")
        + (linking_section(m["linking"]) if m.get("linking") else "")
        + (nimbus_section(m["nimbus"]) if "nimbus" in m else "")
        + (virtues_section(m["virtues"]) if "virtues" in m else "")
    )
    return Tab("features", "Features", body)


def slide(ctx: SlideContext) -> Tab | None:
    body = channel_comparison_section(ctx.cores) + cycle_section(ctx.cores)
    return Tab("features", "Features", body) if body else None
