"""The legend of each layer stays within two lines, and says something only when the data is not fine."""

import time

import pytest

from terrascope.api import View
from terrascope.api import CFG  # noqa: F401  (settings are loaded)
from terrascope_br.sources import iag, inpe


def _layers():
    fires = inpe.FireLayer()
    fires.items = [{"lat": -23.5, "lon": -46.6, "satellite": "NOAA-21", "epoch": time.time() - 60}]
    quakes = iag.QuakeLayer()
    quakes.items = [{"id": "x", "epoch": time.time(), "lat": -23.0, "lon": -46.0, "depth": 10.0,
                     "magnitude": 2.0, "mag_type": "mb", "place": "Test", }]
    return [fires, quakes]


@pytest.mark.parametrize("layer", _layers(), ids=lambda layer: layer.name)
def test_fresh_layer_has_title_and_at_most_one_key_line(layer):
    layer.data_time = time.time()
    layer.error = ""
    lines = layer.legend_lines()
    assert len(lines) <= 2
    assert lines[0].text == layer.source_name and lines[0].bold
    assert all(line.text != "updated" for line in lines)  # "updated" is not repeated in the legend


@pytest.mark.parametrize("layer", _layers(), ids=lambda layer: layer.name)
def test_problem_replaces_the_key_with_one_message(layer):
    layer.data_time = time.time() - 365 * 24 * 3600 if layer.name == "br_ufs" else None
    layer.error = "HTTP 503"
    lines = layer.legend_lines()
    assert len(lines) == 2
    assert lines[1].text == layer.status




# ---- the switch and the map's own symbols (#64) ---------------------------------------

@pytest.mark.parametrize("layer", _layers(), ids=lambda layer: layer.name)
@pytest.mark.parametrize("by_key", (True, False), ids=("key", "legend"))
def test_the_switch_works_from_the_key_and_the_legend(layer, by_key, monkeypatch):
    def flip():
        if by_key:
            assert layer.handle_key(ord(layer.toggle_key))
        else:
            layer.press_legend(layer.legend_lines()[0].action)

    layer.enabled, layer.data_time = True, time.time()
    layer.shown = True
    layer.selected = layer.items[0]
    view = View(-46.5, -23.5, 16, 120, 40)
    assert layer.legend_lines()[0].choice_index == 0 and layer.render(view).markers
    flip()
    assert layer.enabled and not layer.shown and layer.selected is None
    [title] = layer.legend_lines()                    # off: the title line alone, to switch it back on
    assert title.choice_index == 1 and title.text == layer.source_name
    assert not layer.render(view).markers and not layer.credits()
    monkeypatch.setattr(layer, "fetch", lambda: pytest.fail("a layer that is off asked for data"))
    assert not layer.refresh_if_due(force=True)
    flip()
    assert layer.shown and layer.render(view).markers


def test_the_legend_shows_the_symbols_the_map_draws():
    view = View(-46.5, -23.5, 16, 120, 40)
    fires, quakes = _layers()
    fires.items = [dict(fires.items[0], epoch=time.time() - age) for age in (60, 5400, 9000)]
    quakes.items = [dict(quakes.items[0], id=str(size), magnitude=size) for size in (2.0, 3.5, 5.0, 6.5)]
    for layer in (fires, quakes):
        drawn = [(marker.glyph, marker.color) for marker in layer.build(view).markers]
        assert [(glyph, colour) for glyph, colour, _label in layer.legend_key()] == drawn


def test_the_fallback_title_keeps_the_switch():
    quakes = _layers()[1]
    quakes.data_time, quakes.source_used = time.time(), iag.SOURCE_USGS
    title = quakes.legend_lines()[0]
    assert "USGS" in title.text and title.choices and title.action == quakes.switch_action
