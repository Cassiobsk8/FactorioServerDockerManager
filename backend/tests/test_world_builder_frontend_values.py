"""The World Builder JS must convert GUI units into the values map-settings/map-gen-settings expect."""
import re

from frontend_assets import read_world_builder_js


def _js():
    return read_world_builder_js()


def test_evolution_sliders_convert_to_factorio_units():
    js = _js()
    assert re.search(r"'evolution_time_factor':\s*\{[^}]*enemy_evolution\.time_factor[^}]*1e-7", js)
    assert re.search(r"'evolution_destroy_factor':\s*\{[^}]*enemy_evolution\.destroy_factor[^}]*1e-5", js)
    assert re.search(r"'evolution_pollution_factor':\s*\{[^}]*enemy_evolution\.pollution_factor[^}]*1e-7", js)


def test_evolution_sliders_use_step_one_so_default_is_reachable():
    js = _js()
    for control in ("evolution_time_factor", "evolution_destroy_factor", "evolution_pollution_factor"):
        assert re.search(rf"createNumericSlider\('{control}', 0, 1000, 1, \d+\)", js), control


def test_expansion_cooldown_minutes_become_ticks():
    js = _js()
    assert "TICKS_PER_MINUTE = 3600" in js
    for control in ("expansion_min_cooldown", "expansion_max_cooldown"):
        assert re.search(rf"'{control}':\s*\{{[^}}]*TICKS_PER_MINUTE", js), control


def test_paired_slider_adjustment_is_saved_to_model():
    js = _js()
    body = js.split("function syncNumericSliderPair", 1)[1].split("function updateMapGenSetting", 1)[0]
    assert "updateEnemyNumericModel(pairControl, newPairValue)" in body


def test_numeric_inputs_keep_decimals():
    js = _js()
    for handler in ("handleNumericInputChange", "handleAdvancedNumericInputChange"):
        body = js.split(f"function {handler}", 1)[1].split("\n        function ", 1)[0]
        assert "parseFloat(input.value)" in body, handler
        assert "parseInt(input.value" not in body, handler


def test_technology_multiplier_input_respects_factorio_limits():
    assert "'world_builder.advanced.technology.price_multiplier', 0.001, 1000," in _js()


def test_moisture_listeners_are_scoped_to_their_rows():
    js = _js()
    body = js.split("function renderMoistureTerrain", 1)[1].split("function handleMoistureTerrainChange", 1)[0]
    assert "panel.querySelectorAll('.wb-table-discrete-input')" not in body
    assert "[moistureRow, terrainRow].forEach(row => {\n                row.querySelectorAll" in body


def test_terrain_scale_is_inverse_of_frequency():
    js = _js()
    assert "function scaleToFrequency" in js
    assert "indexToControlValue(resourceId, control, index)" in js
    handler = js.split("function handleMoistureTerrainChange", 1)[1].split("function handleResourceChange", 1)[0]
    assert "scaleToFrequency(factorioIndexToValue(index))" in handler
    for control in ("water", "trees", "rocks", "fulgora_islands"):
        assert f"'{control}'" in js.split("TERRAIN_SCALE_CONTROLS = new Set(", 1)[1].split(");", 1)[0]


def test_cliff_continuity_shows_real_size():
    js = _js()
    body = js.split("function renderCliffs", 1)[1].split("function renderMoistureTerrain", 1)[0]
    assert "['nauvis_cliff', 'gleba_cliff', 'fulgora_cliff'].includes(resourceId) ? 1.0" not in body
    assert "const continuity = effective.size != null ? effective.size : controlDefaults.size;" in body


def test_map_type_select_sets_official_elevation():
    js = _js()
    assert "'lake': 'elevation_lakes'" in js
    assert "'island': 'elevation_island'" in js
    assert "initMapTypeSelect();" in js
