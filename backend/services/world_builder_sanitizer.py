"""Normalize World Builder input into values the Factorio binary accepts.

Every value that reaches ``map-gen-settings.json`` / ``map-settings.json`` passes
through here, so the frontend can never produce a file the binary rejects
(unknown autoplace control names, technology multiplier out of [0.001, 1000],
non-numeric values, min > max pairs, ...). Limits were checked against the
Factorio 2.0 headless binary.
"""
from __future__ import annotations

import math
from copy import deepcopy
from dataclasses import replace
from typing import Any

from backend.services.world_builder_schema import (
    AUTOPLACE_MAX,
    AUTOPLACE_MIN,
    ELEVATION_PRESETS,
    KNOWN_AUTOPLACE_CONTROLS,
    STARTING_AREA_MAX,
    STARTING_AREA_MIN,
    get_field_by_id,
)
from backend.services.world_config import WorldConfig

SEED_MAX = 4_294_967_295
AUTOPLACE_KEYS = ("frequency", "size", "richness")
AUTOPLACE_FREQUENCY_MIN = STARTING_AREA_MIN  # 17%, the GUI minimum
EXPRESSION_FREQUENCY_KEYS = ("control:moisture:frequency", "control:aux:frequency")
EXPRESSION_BIAS_KEYS = ("control:moisture:bias", "control:aux:bias")
EXPRESSION_BIAS_RANGE = (-0.5, 0.5)
MAP_SIZE_MAX = 2_000_000
INTEGER_TYPES = {"uint32", "int32"}

# (min field, max field): the max is raised to the min when they cross.
MAP_SETTINGS_ORDERED_PAIRS = (
    ("enemy_expansion.settler_group_min_size", "enemy_expansion.settler_group_max_size"),
    ("enemy_expansion.min_expansion_cooldown", "enemy_expansion.max_expansion_cooldown"),
    ("unit_group.min_group_gathering_time", "unit_group.max_group_gathering_time"),
    ("unit_group.min_group_radius", "unit_group.max_group_radius"),
)


def _to_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        try:
            number = float(value.strip())
        except ValueError:
            return None
    else:
        return None
    return number if math.isfinite(number) else None


def _clamp(value: float, low: float | None, high: float | None) -> float:
    if low is not None:
        value = max(low, value)
    if high is not None:
        value = min(high, value)
    return value


def _format_expression_number(value: float) -> str:
    return format(value, ".9g")


def parse_seed(seed: Any) -> tuple[int | None, str | None]:
    if seed is None or (isinstance(seed, str) and not seed.strip()):
        return None, None
    number = _to_number(seed)
    if number is None or not number.is_integer():
        return None, f"seed must be an integer between 0 and {SEED_MAX}"
    if not 0 <= number <= SEED_MAX:
        return None, f"seed must be an integer between 0 and {SEED_MAX}"
    return int(number), None


def _sanitize_autoplace_controls(controls: Any) -> dict[str, Any]:
    if not isinstance(controls, dict):
        return {}
    result: dict[str, Any] = {}
    for control_id, values in controls.items():
        if control_id not in KNOWN_AUTOPLACE_CONTROLS or not isinstance(values, dict):
            continue
        clean: dict[str, float] = {}
        for key in AUTOPLACE_KEYS:
            number = _to_number(values.get(key))
            if number is not None:
                # size/richness 0 disables a control; frequency 0 divides by zero in the
                # noise programs (water.frequency=0 aborts map generation).
                low = AUTOPLACE_FREQUENCY_MIN if key == "frequency" else AUTOPLACE_MIN
                clean[key] = _clamp(number, low, AUTOPLACE_MAX)
        result[control_id] = clean
    return result


def _sanitize_property_expressions(expressions: Any) -> dict[str, str]:
    if not isinstance(expressions, dict):
        return {}
    result: dict[str, str] = {}
    for key in EXPRESSION_FREQUENCY_KEYS:
        number = _to_number(expressions.get(key))
        if number is not None and number > 0:
            result[key] = _format_expression_number(_clamp(number, STARTING_AREA_MIN, STARTING_AREA_MAX))
    for key in EXPRESSION_BIAS_KEYS:
        number = _to_number(expressions.get(key))
        if number is not None:
            result[key] = _format_expression_number(_clamp(number, *EXPRESSION_BIAS_RANGE))
    elevation = expressions.get("elevation")
    if isinstance(elevation, str) and elevation in ELEVATION_PRESETS:
        result["elevation"] = elevation
    return result


def _sanitize_map_gen_settings(settings: Any) -> dict[str, Any]:
    if not isinstance(settings, dict):
        return {}
    result = deepcopy(settings)

    if "autoplace_controls" in result:
        result["autoplace_controls"] = _sanitize_autoplace_controls(result["autoplace_controls"])

    if "property_expression_names" in result:
        expressions = _sanitize_property_expressions(result["property_expression_names"])
        if expressions:
            result["property_expression_names"] = expressions
        else:
            del result["property_expression_names"]

    if "starting_area" in result:
        number = _to_number(result["starting_area"])
        if number is None:
            del result["starting_area"]
        else:
            result["starting_area"] = _clamp(number, STARTING_AREA_MIN, STARTING_AREA_MAX)

    for key in ("width", "height"):
        if key in result:
            number = _to_number(result[key])
            if number is None:
                del result[key]
            else:
                result[key] = int(_clamp(round(number), 0, MAP_SIZE_MAX))

    for key in ("peaceful_mode", "no_enemies_mode"):
        if key in result and not isinstance(result[key], bool):
            del result[key]

    # The seed travels in WorldConfig.seed; a stray value here would override it.
    result.pop("seed", None)
    return result


def _sanitize_map_setting_value(field_id: str, value: Any) -> Any:
    field = get_field_by_id(field_id)
    if field is None or field.get("source_file") != "map-settings.json":
        return value
    type_ = field.get("type")
    if type_ == "boolean":
        return value if isinstance(value, bool) else None
    if type_ in INTEGER_TYPES or type_ == "double":
        number = _to_number(value)
        if number is None:
            return None
        number = _clamp(number, field.get("min"), field.get("max"))
        return int(round(number)) if type_ in INTEGER_TYPES else number
    return value


def _sanitize_map_settings(map_settings: Any) -> dict[str, Any]:
    if not isinstance(map_settings, dict):
        return {}
    result: dict[str, Any] = {}
    for key, value in map_settings.items():
        if isinstance(value, dict):
            section: dict[str, Any] = {}
            for prop, prop_value in value.items():
                clean = _sanitize_map_setting_value(f"{key}.{prop}", prop_value)
                if clean is not None:
                    section[prop] = clean
            result[key] = section
        else:
            clean = _sanitize_map_setting_value(key, value)
            if clean is not None:
                result[key] = clean

    for min_id, max_id in MAP_SETTINGS_ORDERED_PAIRS:
        section_name, min_prop = min_id.split(".", 1)
        _, max_prop = max_id.split(".", 1)
        section = result.get(section_name)
        if not isinstance(section, dict):
            continue
        min_value = section.get(min_prop, get_field_by_id(min_id)["default"])
        max_value = section.get(max_prop, get_field_by_id(max_id)["default"])
        if min_value > max_value:
            section[max_prop] = min_value
    return result


def sanitize_world_config(config: WorldConfig) -> tuple[WorldConfig, list[str]]:
    """Return a copy of ``config`` with values the Factorio binary accepts, plus errors."""
    errors = config.validate()
    seed, seed_error = parse_seed(config.seed)
    if seed_error:
        errors.append(seed_error)

    sanitized = replace(
        config,
        seed=str(seed) if seed is not None else None,
        random_seed=config.random_seed or seed is None,
        settings=_sanitize_map_gen_settings(config.settings),
        map_settings=_sanitize_map_settings(config.map_settings),
    )
    return sanitized, errors
