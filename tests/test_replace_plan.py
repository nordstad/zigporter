"""Tests for replace-device: plan from a snapshot, apply through the journal, undo."""

import pytest

from tests.fake_ha import FakeHA
from zigporter.rename_plan import HASnapshot
from zigporter.replace_plan import build_replace_plan, execute_replace
from zigporter.undo import execute_undo, plan_undo

PAIRS = [("switch.old", "switch.new"), ("sensor.old_power", "sensor.new_power")]


@pytest.fixture
def ha():
    fake = FakeHA()
    fake.entities = ["switch.old", "sensor.old_power", "switch.new", "sensor.new_power"]
    fake.devices = {
        "old": {"name_by_user": "Heater plug", "area_id": "kitchen", "labels": ["a", "b"]},
        "new": {"name_by_user": None, "area_id": None, "labels": []},
    }
    fake.entity_settings = {
        "switch.old": {"name": "Heater", "aliases": ["heater"], "icon": "mdi:radiator"},
        "sensor.old_power": {"name": None, "aliases": [], "icon": None},
        "switch.new": {"name": None, "aliases": [], "icon": "mdi:power"},
        "sensor.new_power": {"name": "Power now", "aliases": [], "icon": None},
    }
    fake.configs = {
        ("automation", "a1"): {
            "id": "a1",
            "alias": "Both",
            "trigger": [{"entity_id": "switch.old"}, {"entity_id": "sensor.old_power"}],
        },
        ("script", "s1"): {"id": "s1", "alias": "One", "sequence": [{"entity_id": "switch.old"}]},
        ("script", "s2"): {"id": "s2", "alias": "None", "sequence": [{"entity_id": "light.x"}]},
        ("lovelace", ""): {"views": [{"cards": [{"entity": "sensor.old_power"}]}]},
        ("config_entry", "e1"): {"entity_ids": ["switch.old"]},
    }
    return fake


async def _snapshot(ha):
    return HASnapshot(
        entity_registry=await ha.get_entity_registry(),
        automations=await ha.get_automation_configs(),
        scripts=await ha.get_scripts(),
        scenes=await ha.get_scenes(),
        url_paths=[None],
        titles={None: "Overview"},
        lovelace_configs=[await ha.get_lovelace_config()],
        config_entries=await ha.get_config_entries(),
    )


async def _plan(ha, pairs=PAIRS):
    devices = {d["id"]: d for d in await ha.get_device_registry()}
    entries = {e: await ha.get_entity_entry(e) for p in pairs for e in p}
    return build_replace_plan(await _snapshot(ha), pairs, devices["old"], devices["new"], entries)


async def test_one_config_mentioning_two_old_entities_is_rewritten_once(ha):
    plan = await _plan(ha)

    by_item = {(r.context, r.item_id): r for r in plan.rewrites}
    assert set(by_item) == {
        ("automation", "a1"),
        ("script", "s1"),
        ("lovelace", ""),
        ("config_entry", "e1"),
    }
    assert by_item[("automation", "a1")].pairs == PAIRS
    assert by_item[("automation", "a1")].occurrences == 2
    assert plan.total_occurrences == 5


async def test_the_plan_has_no_registry_step_and_renames_nothing(ha):
    plan = await _plan(ha)
    assert "registry" not in {r.context for r in plan.rewrites}

    await execute_replace(ha, plan)

    assert sorted(ha.entities) == sorted(
        ["switch.old", "sensor.old_power", "switch.new", "sensor.new_power"]
    )


async def test_references_move_to_the_new_entities(ha):
    await execute_replace(ha, await _plan(ha))

    assert ha.configs[("automation", "a1")]["trigger"] == [
        {"entity_id": "switch.new"},
        {"entity_id": "sensor.new_power"},
    ]
    assert ha.configs[("script", "s1")]["sequence"] == [{"entity_id": "switch.new"}]
    assert ha.configs[("lovelace", "")]["views"][0]["cards"] == [{"entity": "sensor.new_power"}]
    assert ha.configs[("config_entry", "e1")] == {"entity_ids": ["switch.new"]}
    assert ha.configs[("script", "s2")]["sequence"] == [{"entity_id": "light.x"}]


async def test_settings_move_only_where_the_new_side_has_none(ha):
    plan = await _plan(ha)
    assert plan.device_settings == {
        "name_by_user": "Heater plug",
        "area_id": "kitchen",
        "labels": ["a", "b"],
    }
    # switch.new keeps its icon; sensor.new_power keeps its name
    assert plan.entity_settings == {"switch.new": {"name": "Heater", "aliases": ["heater"]}}

    await execute_replace(ha, plan)

    assert ha.devices["new"] == {
        "name_by_user": "Heater plug",
        "area_id": "kitchen",
        "labels": ["a", "b"],
    }
    assert ha.entity_settings["switch.new"] == {
        "name": "Heater",
        "aliases": ["heater"],
        "icon": "mdi:power",
    }
    assert ha.entity_settings["sensor.new_power"]["name"] == "Power now"
    assert ha.devices["old"]["area_id"] == "kitchen"  # the old device is left alone


async def test_nothing_is_copied_when_the_new_side_is_already_set(ha):
    ha.devices["new"] = {"name_by_user": "Mine", "area_id": "hall", "labels": ["z"]}

    plan = await _plan(ha)

    assert plan.device_settings == {}


async def test_apply_then_undo_leaves_the_instance_as_it_was(ha):
    before = ha.snapshot()
    journal, warnings = await execute_replace(ha, await _plan(ha))
    assert warnings == []
    assert ha.snapshot() != before

    steps = await plan_undo(ha, journal.changeset)
    result = await execute_undo(ha, journal.changeset, steps, journal._dir)

    assert (result.failed, result.skipped) == (0, 0)
    assert ha.snapshot() == before
    assert journal.changeset.status == "undone"


async def test_an_unknown_new_entity_is_rejected(ha):
    entries = {"switch.old": {}, "switch.nope": {}}
    with pytest.raises(ValueError, match="switch.nope"):
        build_replace_plan(
            await _snapshot(ha),
            [("switch.old", "switch.nope")],
            {"id": "old"},
            {"id": "new"},
            entries,
        )


async def test_a_read_only_dashboard_is_a_warning_not_a_failure(ha):
    ha.fail_writes_for = {("lovelace", "")}

    _, warnings = await execute_replace(ha, await _plan(ha))

    assert len(warnings) == 1 and "dashboard" in warnings[0]
    assert ha.configs[("automation", "a1")]["trigger"][0] == {"entity_id": "switch.new"}
