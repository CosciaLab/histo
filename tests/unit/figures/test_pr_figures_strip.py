import pytest
from matplotlib.colors import to_rgba
from matplotlib.figure import Figure
from pr_figures.strip import sections, station_of
from pr_figures import draw_strip


def test_station_of_plain():
    assert station_of("PROJECT_CHANNELS") == ("Segmentation", "Channel projection")


def test_station_of_qualified_and_grouped():
    assert station_of("HISTO_PIPELINE:HISTO:SEGMENTATION:RESOLVE") == (
        "Cell features",
        "Quantify per cell",
    )


def test_station_of_group_in_other_section():
    assert station_of("SET_CHANNEL_NAMES") == ("SpatialData", "SpatialData")


def test_sections_order():
    assert sections()[:3] == ["Preprocessing", "SpatialData", "Segmentation"]


def test_unknown_process_lists_stations():
    with pytest.raises(ValueError, match="PROJECT_CHANNELS"):
        station_of("NOT_A_PROCESS")


def test_draw_strip_highlights_current():
    ax = Figure().subplots()
    draw_strip(ax, "PROJECT_CHANNELS")
    hl = to_rgba("#0072B2")
    lit = [p for p in ax.patches if to_rgba(p.get_facecolor()) == hl]
    assert len(lit) == 1
    cx = lit[0].get_x() + lit[0].get_width() / 2
    cy = lit[0].get_y() + lit[0].get_height() / 2
    inside = [t.get_text() for t in ax.texts if t.get_position() == (cx, cy)]
    assert inside == ["Segmentation"]
    assert "Channel projection" in [t.get_text() for t in ax.texts]
