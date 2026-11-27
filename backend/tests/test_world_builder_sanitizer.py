import pytest

from backend.services.world_builder_sanitizer import parse_seed, sanitize_world_config
from backend.services.world_config import WorldConfig


def _sanitize(**kwargs):
    kwargs.setdefault("world_name", "w")
    return sanitize_world_config(WorldConfig(**kwargs))


def test_unknown_autoplace_control_is_dropped():
    config, errors = _sanitize(settings={"autoplace_controls": {
        "bogus": {"frequency": 1, "size": 1, "richness": 1},
        "coal": {"frequency": 2, "size": 1, "richness": 1},
    }})
    assert errors == []
    assert set(config.settings["autoplace_controls"]) == {"coal"}


def test_space_age_controls_are_kept():
    config, _ = _sanitize(planet="vulcanus", settings={"autoplace_controls": {"tungsten_ore": {"frequency": 6}}})
    assert config.settings["autoplace_controls"]["tungsten_ore"] == {"frequency": 6.0}


@pytest.mark.parametrize("raw,expected", [(-1, 0.0), (0, 0.0), (0.166666667, 0.166666667), (6, 6.0), (10, 6.0), ("2", 2.0)])
def test_autoplace_values_are_clamped_to_gui_range(raw, expected):
    config, _ = _sanitize(settings={"autoplace_controls": {"iron-ore": {"size": raw}}})
    assert config.settings["autoplace_controls"]["iron-ore"]["size"] == pytest.approx(expected)


@pytest.mark.parametrize("raw", [0, -3])
def test_autoplace_frequency_never_reaches_zero(raw):
    # water.frequency=0 makes Factorio abort compiling the noise programs.
    config, _ = _sanitize(settings={"autoplace_controls": {"water": {"frequency": raw, "size": 0}}})
    assert config.settings["autoplace_controls"]["water"] == {"frequency": pytest.approx(0.166666667), "size": 0.0}


def test_autoplace_non_numeric_values_are_dropped():
    config, _ = _sanitize(settings={"autoplace_controls": {"iron-ore": {"size": "big", "frequency": None, "richness": True}}})
    assert config.settings["autoplace_controls"]["iron-ore"] == {}


@pytest.mark.parametrize("raw,expected", [(0, 0.166666667), (1, 1.0), (50, 6.0)])
def test_starting_area_is_clamped(raw, expected):
    config, _ = _sanitize(settings={"starting_area": raw})
    assert config.settings["starting_area"] == pytest.approx(expected)


def test_starting_area_non_numeric_is_dropped():
    config, _ = _sanitize(settings={"starting_area": "medium"})
    assert "starting_area" not in config.settings


def test_property_expressions_are_normalized():
    config, _ = _sanitize(settings={"property_expression_names": {
        "control:moisture:frequency": "6",
        "control:aux:frequency": 0.01,
        "control:moisture:bias": "-0.80",
        "control:aux:bias": "0.25",
        "control:aux:size": "1",
        "elevation": "",
    }})
    assert config.settings["property_expression_names"] == {
        "control:moisture:frequency": "6",
        "control:aux:frequency": "0.166666667",
        "control:moisture:bias": "-0.5",
        "control:aux:bias": "0.25",
    }


@pytest.mark.parametrize("elevation", ["elevation_lakes", "elevation_island"])
def test_official_elevation_presets_are_kept(elevation):
    config, _ = _sanitize(settings={"property_expression_names": {"elevation": elevation}})
    assert config.settings["property_expression_names"] == {"elevation": elevation}


def test_unknown_elevation_and_empty_expressions_are_removed():
    config, _ = _sanitize(settings={"property_expression_names": {"elevation": "rm -rf"}})
    assert "property_expression_names" not in config.settings


def test_map_size_is_integer():
    config, _ = _sanitize(settings={"width": 100.6, "height": -5})
    assert config.settings["width"] == 101
    assert config.settings["height"] == 0


def test_seed_inside_settings_is_ignored():
    config, _ = _sanitize(settings={"seed": 42})
    assert "seed" not in config.settings


@pytest.mark.parametrize("raw,expected", [(0, 0.001), (0.5, 0.5), (1001, 1000.0)])
def test_technology_price_multiplier_respects_factorio_limits(raw, expected):
    config, _ = _sanitize(map_settings={"difficulty_settings": {"technology_price_multiplier": raw}})
    assert config.map_settings["difficulty_settings"]["technology_price_multiplier"] == pytest.approx(expected)


def test_integer_map_settings_are_rounded():
    config, _ = _sanitize(map_settings={"enemy_expansion": {"max_expansion_distance": 7.6}})
    assert config.map_settings["enemy_expansion"]["max_expansion_distance"] == 8


def test_evolution_factors_keep_small_floats():
    config, _ = _sanitize(map_settings={"enemy_evolution": {"time_factor": 4e-06, "pollution_factor": 9e-07}})
    assert config.map_settings["enemy_evolution"] == {"time_factor": 4e-06, "pollution_factor": 9e-07}


def test_invalid_map_setting_values_are_dropped():
    config, _ = _sanitize(map_settings={"pollution": {"enabled": "yes", "ageing": "x", "diffusion_ratio": 0.05}})
    assert config.map_settings["pollution"] == {"diffusion_ratio": 0.05}


def test_settler_group_max_raised_to_min():
    config, _ = _sanitize(map_settings={"enemy_expansion": {"settler_group_min_size": 30, "settler_group_max_size": 10}})
    section = config.map_settings["enemy_expansion"]
    assert section["settler_group_min_size"] == 30
    assert section["settler_group_max_size"] == 30


def test_cooldown_pair_uses_default_when_only_one_side_sent():
    # max default is 216000 ticks; a min above it must lift the max.
    config, _ = _sanitize(map_settings={"enemy_expansion": {"min_expansion_cooldown": 300000}})
    assert config.map_settings["enemy_expansion"]["max_expansion_cooldown"] == 300000


def test_valid_pair_is_untouched():
    config, _ = _sanitize(map_settings={"enemy_expansion": {"min_expansion_cooldown": 14400, "max_expansion_cooldown": 216000}})
    assert config.map_settings["enemy_expansion"] == {"min_expansion_cooldown": 14400, "max_expansion_cooldown": 216000}


@pytest.mark.parametrize("raw,expected", [("123", 123), (123, 123), ("  7 ", 7), (None, None), ("", None), ("4294967295", 4294967295)])
def test_parse_seed_accepts_uint32(raw, expected):
    assert parse_seed(raw) == (expected, None)


@pytest.mark.parametrize("raw", ["abc", "-1", "4294967296", "1.5"])
def test_parse_seed_rejects_invalid(raw):
    value, error = parse_seed(raw)
    assert value is None
    assert "seed" in error


def test_invalid_seed_is_reported_as_validation_error():
    _, errors = _sanitize(seed="abc", random_seed=False)
    assert any("seed" in e for e in errors)


def test_seed_is_normalized_and_disables_random():
    config, errors = _sanitize(seed=" 0042 ", random_seed=False)
    assert errors == []
    assert config.seed == "42"
    assert config.random_seed is False


def test_empty_seed_means_random():
    config, _ = _sanitize(seed="", random_seed=False)
    assert config.seed is None
    assert config.random_seed is True


def test_world_config_errors_are_kept():
    _, errors = _sanitize(world_name="", planet="mars")
    assert "world_name is required" in errors
    assert any("unsupported planet" in e for e in errors)


def test_input_config_is_not_mutated():
    settings = {"autoplace_controls": {"coal": {"size": 50}}}
    _sanitize(settings=settings)
    assert settings == {"autoplace_controls": {"coal": {"size": 50}}}
