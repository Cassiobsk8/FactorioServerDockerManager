"""World Builder against the real Factorio binary.

Opt-in (slow): FSM_FACTORIO_INTEGRATION=1 .venv/bin/python -m pytest backend/tests/test_world_builder_binary_integration.py
Needs the headless server installed in factorio/.
"""
from __future__ import annotations

import fcntl
import os
import subprocess

import pytest

from backend.services import world_builder_service as wb
from backend.services.world_builder_sanitizer import sanitize_world_config
from backend.services.world_builder_schema import PLANET_AUTOPLACE_CONTROLS
from backend.services.world_config import WorldConfig

pytestmark = [
    pytest.mark.skipif(os.environ.get("FSM_FACTORIO_INTEGRATION") != "1", reason="set FSM_FACTORIO_INTEGRATION=1"),
    pytest.mark.skipif(not wb.validate_factorio_binary().get("valid"), reason="Factorio binary not installed"),
]

LOW, HIGH = 0.166666667, 6


@pytest.fixture(autouse=True)
def isolated_outputs(tmp_path, monkeypatch):
    monkeypatch.setattr(wb, "PREVIEWS_DIR", tmp_path / "previews")
    monkeypatch.setattr(wb, "SAVE_DIR", tmp_path / "saves")
    monkeypatch.setattr(wb, "PREVIEW_SIZE", 64)
    return tmp_path


def _preview(planet="nauvis", settings=None, map_settings=None):
    config, errors = sanitize_world_config(WorldConfig(
        world_name="it", seed="123", random_seed=False, planet=planet,
        settings=settings or {}, map_settings=map_settings or {},
    ))
    assert errors == []
    result = wb.generate_preview(config)
    assert (wb.PREVIEWS_DIR / f"{result['preview_hash']}.png").exists()
    return config


@pytest.mark.parametrize("planet", sorted(PLANET_AUTOPLACE_CONTROLS))
@pytest.mark.parametrize("value", [0, LOW, HIGH])
def test_every_control_of_planet_at_slider_extremes(planet, value):
    controls = {c: {"frequency": value, "size": value, "richness": value} for c in PLANET_AUTOPLACE_CONTROLS[planet]}
    _preview(planet, {"autoplace_controls": controls})


def test_terrain_expressions_and_map_type():
    _preview(settings={
        "starting_area": HIGH,
        "property_expression_names": {
            "control:moisture:frequency": str(LOW), "control:moisture:bias": "-0.5",
            "control:aux:frequency": str(HIGH), "control:aux:bias": "0.5",
            "elevation": "elevation_island",
        },
    })


def test_values_the_binary_rejects_are_sanitized():
    # Raw, these fail: "Technology price multiplier must be >= 0.001" / "not a valid autoplace control name".
    _preview(
        settings={"autoplace_controls": {"bogus": {"size": 1}}},
        map_settings={"difficulty_settings": {"technology_price_multiplier": 0}},
    )


def test_preview_works_while_install_dir_is_locked():
    """The running game server holds <install>/.lock; previews must not depend on it."""
    lock_path = wb.INSTALL_DIR / ".lock"
    with open(lock_path, "a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            pytest.skip("install dir already locked (game server running?)")
        try:
            default_run = subprocess.run(
                [str(wb._get_factorio_bin()), "--generate-map-preview", "x.png", "--map-preview-size", "64"],
                cwd=str(wb.PREVIEWS_DIR.parent), capture_output=True, text=True, timeout=120,
            )
            assert default_run.returncode != 0
            assert "exclusive lock" in default_run.stdout
            _preview()
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def test_create_world_produces_save():
    config = _preview(map_settings={"enemy_evolution": {"time_factor": 4e-06}})
    result = wb.create_world(config, wb._compute_config_hash(config))
    assert (wb.SAVE_DIR / result["save_file"]).stat().st_size > 0
