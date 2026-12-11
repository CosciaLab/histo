"""Page furniture: palette, CSS, JS and the small HTML building blocks."""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from qc_html.fmt import esc
from qc_html.images import NOTE, ImageBudget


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
}


# Always paired with a glyph and word: two are below 3:1 contrast on the light surface.
STATUS = {"good": "#0ca30c", "warning": "#fab219", "critical": "#d03b3b"}


GLYPH = {"good": "&#10003;", "warning": "&#9888;", "critical": "&#10007;"}


def status_row(label: str, ok: bool, detail: str, warn: bool = False) -> str:
    """A check's row; `warn` draws a failure as a warning, for a run that goes on regardless."""
    state = "good" if ok else "warning" if warn else "critical"
    return (
        f'<div class="statusrow"><span class="badge" style="color:{STATUS[state]}">'
        f'{GLYPH[state]}</span><span class="statuslabel">{esc(label)}</span>'
        f'<span class="statusdetail">{esc(detail)}</span></div>'
    )


def error_row(label: str, error: str) -> str:
    """An optional section that qc_images.py or qc_metrics.py could not produce."""
    return status_row(label, False, error, warn=True)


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
/* A fixed column, so details line up; long labels wrap, and it shrinks on narrow screens. */
.statuslabel {{ flex: 0 1 340px; }}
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
figure {{ margin: 0; }}
figure img {{ width: 100%; height: auto; display: block; border-radius: 6px;
  border: 1px solid var(--border); background: #000; }}
figcaption {{ color: var(--ink2); font-size: 12px; margin-top: 5px; }}
.figsub {{ color: var(--muted); font-size: 11px; font-variant-numeric: tabular-nums; }}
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
.tabradio {{ position: absolute; opacity: 0; pointer-events: none; }}
.tabbar {{ display: flex; flex-wrap: wrap; gap: 4px; margin-top: 18px;
  border-bottom: 1px solid var(--axis); }}
.tabbar label {{
  padding: 7px 14px; cursor: pointer; color: var(--ink2); border: 1px solid transparent;
  border-bottom: 0; border-radius: 8px 8px 0 0; margin-bottom: -1px;
}}
.tabbar label:hover {{ color: var(--ink); }}
.panel {{ display: none; }}
@media print {{ body {{ background: #fff; }} details {{ display: block; }}
  .panel {{ display: block !important; }} .tabbar {{ display: none; }} }}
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

  // Tabs are radios and work without script; this only ties them to the URL hash.
  function fromHash() {
    var r = document.getElementById('tab-' + location.hash.slice(1));
    if (r && r.classList.contains('tabradio')) r.checked = true;
  }
  fromHash();
  window.addEventListener('hashchange', fromHash);
  document.addEventListener('change', function (ev) {
    var r = ev.target;
    if (r.classList.contains('tabradio')) history.replaceState(null, '', '#' + r.id.slice(4));
  });

  var btn = document.getElementById('theme');
  btn.addEventListener('click', function () {
    var root = document.documentElement;
    var dark = getComputedStyle(root).colorScheme.indexOf('dark') === 0;
    root.setAttribute('data-theme', dark ? 'light' : 'dark');
  });
})();
"""


def inline_png(path: Path) -> str:
    """Return a PNG or JPEG file as a base64 data URI."""
    import base64

    mime = "image/jpeg" if path.suffix.lower() in (".jpg", ".jpeg") else "image/png"
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def figure(src: str, caption: str, sub: str = "") -> str:
    subline = f'<div class="figsub">{sub}</div>' if sub else ""
    return (
        f'<figure><img src="{src}" alt="{esc(caption)}" loading="lazy">'
        f"<figcaption>{caption}{subline}</figcaption></figure>"
    )


@dataclass
class Tab:
    key: str  # "overview", "preprocessing", "dearray", "background", "segmentation", "he", "features"
    title: str
    body: str
    checks: list[str] = field(default_factory=list)  # status_row HTML, shown in Overview's integrity list


TITLES = {
    "overview": "Overview",
    "preprocessing": "Preprocessing",
    "dearray": "Dearray",
    "background": "Background",
    "segmentation": "Segmentation",
    "he": "H&E",
    "features": "Features",
}


def guarded(key: str, render: Callable[[], Tab | None], also: list[str] | None = None) -> Tab | None:
    """One tab's render; an exception costs that tab only: a panel saying so and a critical row.

    `also`: rows the fallback panel shows too, so a failed Overview still lists the other tabs' checks.
    """
    try:
        return render()
    except Exception as e:
        msg = f"{type(e).__name__}: {e}"
        title = TITLES[key]
        print(f"[qc_html] {title} tab could not be rendered: {msg}", file=sys.stderr)
        row = status_row(f"{title} tab rendered", False, msg)
        body = (
            f'<section><h2>{esc(title)}</h2><p class="note">This tab could not be rendered: {esc(msg)}</p>'
            f"{row}{''.join(also or [])}</section>"
        )
        return Tab(key, title, body, [row])


@dataclass
class CoreContext:
    """Everything a core (or whole-slide) report's tabs read."""

    metrics: dict[str, Any]
    images: dict[str, Any] | None = None
    asset_dir: Path | None = None
    registration: dict[str, Any] | None = None
    he: dict[str, Any] | None = None
    basic: list[tuple[Path, Path]] = field(default_factory=list)  # (dfp, ffp) per cycle
    slide_report: str | None = None  # href to the slide report, TMA cores only
    comparison: str | None = None  # href to {sample}_comparison.html
    budget: ImageBudget = field(default_factory=ImageBudget)


@dataclass
class SlideContext:
    """Everything a TMA slide report's tabs read."""

    slide: str
    cores: list[dict[str, Any]]
    registration: dict[str, Any] | None = None
    basic: list[tuple[Path, Path]] = field(default_factory=list)
    files: Any = None  # the slide's dearray and H&E files, from --slide-dir
    budget: ImageBudget = field(default_factory=ImageBudget)


def render_page(title: str, header: str, tabs: list[Tab], footer: str, budget: ImageBudget) -> str:
    """One self-contained page: header, a tab bar, one panel per tab, images resolved last."""
    radios = "".join(
        f'<input class="tabradio" type="radio" name="tab" id="tab-{t.key}"{" checked" if i == 0 else ""}>'
        for i, t in enumerate(tabs)
    )
    labels = "".join(f'<label for="tab-{t.key}">{esc(t.title)}</label>' for t in tabs)
    panels = "\n".join(f'<div class="panel" id="panel-{t.key}">{t.body}</div>' for t in tabs)
    # Per key, since a selector cannot pair an input with its own panel generically.
    tab_css = "".join(
        f"#tab-{k}:checked ~ #panel-{k} {{ display: block; }}"
        f'#tab-{k}:checked ~ .tabbar label[for="tab-{k}"] {{ color: var(--ink); font-weight: 600;'
        " background: var(--surface); border-color: var(--axis); }"
        f'#tab-{k}:focus-visible ~ .tabbar label[for="tab-{k}"] {{ outline: 2px solid var(--series); }}'
        for k in (t.key for t in tabs)
    )
    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>{css()}{tab_css}</style>
</head>
<body>
<div id="tip" role="status" aria-live="polite"></div>
<div id="lightbox" role="dialog" aria-label="Enlarged image">
  <button id="lbclose" type="button" aria-label="Close">&times;</button>
  <img alt=""><figcaption></figcaption>
</div>
<div class="wrap">
<header>
  <div>{header}</div>
  <button id="theme" type="button">Toggle theme</button>
</header>
{NOTE}
<main>
{radios}
<nav class="tabbar">{labels}</nav>
{panels}
</main>
<footer>{footer}</footer>
</div>
<script>{JS}</script>
</body>
</html>
"""
    return budget.resolve(page)
