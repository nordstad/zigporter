"""Tests for choosing which entities recreate-entity-ids looks at."""

import pytest

from zigporter.recreate_plan import select_entities

ENTITIES = [
    {"entity_id": "light.kitchen", "device_id": "d1", "area_id": None},
    {"entity_id": "sensor.kitchen_temp", "device_id": "d1", "area_id": None},
    {"entity_id": "sensor.hall_temp", "device_id": "d2", "area_id": "kitchen"},  # own area
    {"entity_id": "switch.hall", "device_id": "d2", "area_id": None},
    {"entity_id": "sensor.sun_next", "device_id": None, "area_id": None},
    {"entity_id": "sensor.off", "device_id": "d1", "area_id": None, "disabled_by": "user"},
]
DEVICES = [
    {"id": "d1", "area_id": "kitchen"},
    {"id": "d2", "area_id": "hall"},
]


def _select(**kwargs):
    return select_entities(ENTITIES, DEVICES, **kwargs)


def test_a_scope_is_required():
    with pytest.raises(ValueError, match="scope"):
        _select()


def test_a_device_selects_its_entities_including_disabled_ones():
    assert _select(device_ids=["d1"]) == ["light.kitchen", "sensor.kitchen_temp", "sensor.off"]


def test_an_area_selects_by_the_entity_area_or_else_by_the_device_area():
    # sensor.hall_temp has its own area (kitchen) although its device is in the hall
    assert _select(area_ids=["kitchen"]) == [
        "light.kitchen",
        "sensor.kitchen_temp",
        "sensor.hall_temp",
        "sensor.off",
    ]
    assert _select(area_ids=["hall"]) == ["switch.hall"]


def test_devices_areas_and_entities_add_up_without_duplicates():
    result = _select(device_ids=["d2"], area_ids=["hall"], entity_ids=["sensor.sun_next"])
    assert result == ["sensor.hall_temp", "switch.hall", "sensor.sun_next"]


def test_everything_selects_all_entities():
    assert len(_select(everything=True)) == len(ENTITIES)


def test_an_unknown_entity_is_an_error():
    with pytest.raises(ValueError, match="sensor.nope"):
        _select(entity_ids=["sensor.nope"])


def test_domains_narrow_the_scope():
    assert _select(everything=True, domains=["light", "switch"]) == ["light.kitchen", "switch.hall"]


def test_exclude_globs_remove_entities_after_the_scope_is_chosen():
    result = _select(device_ids=["d1"], excludes=["sensor.kitchen_*", "*.off"])
    assert result == ["light.kitchen"]


def test_an_entity_in_no_area_is_not_selected_by_area():
    assert "sensor.sun_next" not in _select(area_ids=["kitchen", "hall"])
