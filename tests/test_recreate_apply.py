"""Tests for applying a recreate-entity-ids plan: rename, rewrite, undo."""

import pytest

from tests.fake_ha import FakeHA
from zigporter.journal import Journal
from zigporter.recreate_plan import build_recreate_plan, execute_recreate
from zigporter.rename_plan import HASnapshot
from zigporter.undo import execute_undo, plan_undo


@pytest.fixture
def ha():
    fake = FakeHA()
    fake.entities = ["light.a", "light.b", "sensor.a", "sensor.b", "switch.keep"]
    fake.configs = {
        ("automation", "a1"): {"id": "a1", "alias": "Both", "t": ["light.a", "light.b"]},
        ("automation", "a2"): {"id": "a2", "alias": "Text", "t": "{{ states('light.a') }}"},
        ("script", "s1"): {"id": "s1", "alias": "Chain", "seq": ["sensor.a", "sensor.b"]},
        ("lovelace", ""): {"views": [{"cards": [{"entity": "light.b"}]}]},
        ("config_entry", "e1"): {"entity_ids": ["switch.keep"]},
    }
    return fake


async def _plan(ha, suggestions):
    snapshot = HASnapshot(
        entity_registry=await ha.get_entity_registry(),
        automations=await ha.get_automation_configs(),
        scripts=await ha.get_scripts(),
        scenes=await ha.get_scenes(),
        url_paths=[None],
        titles={None: "Overview"},
        lovelace_configs=[await ha.get_lovelace_config()],
        config_entries=await ha.get_config_entries(),
    )
    return build_recreate_plan(snapshot, suggestions, list(suggestions))


SUGGESTIONS = {
    "light.a": "light.hall_a",
    "light.b": "light.hall_b",
    "sensor.a": "sensor.b",  # a chain: sensor.b moves on to sensor.c first
    "sensor.b": "sensor.c",
}


async def _undo(ha, journal, history):
    steps = await plan_undo(ha, journal.changeset)
    return await execute_undo(ha, journal.changeset, steps, history)


async def test_apply_renames_and_rewrites_every_reference(ha):
    journal, warnings = await execute_recreate(ha, await _plan(ha, SUGGESTIONS))

    assert warnings == []
    assert sorted(ha.entities) == sorted(
        ["light.hall_a", "light.hall_b", "sensor.b", "sensor.c", "switch.keep"]
    )
    assert ha.configs[("automation", "a1")]["t"] == ["light.hall_a", "light.hall_b"]
    assert ha.configs[("script", "s1")]["seq"] == ["sensor.b", "sensor.c"]  # chain: not a → c
    assert ha.configs[("lovelace", "")]["views"][0]["cards"] == [{"entity": "light.hall_b"}]
    assert ha.configs[("automation", "a2")]["t"] == "{{ states('light.a') }}"  # text is left
    assert ha.configs[("config_entry", "e1")] == {"entity_ids": ["switch.keep"]}
    assert len([op for op in journal.changeset.ops if op.kind == "entity_id"]) == 4
    assert len([op for op in journal.changeset.ops if op.kind == "config_write"]) == 3


async def test_apply_then_undo_leaves_the_instance_as_it_was(ha, tmp_path):
    before = ha.snapshot()
    journal, _ = await execute_recreate(ha, await _plan(ha, SUGGESTIONS))
    assert ha.snapshot() != before

    result = await _undo(ha, journal, journal._dir)

    assert (result.undone, result.failed, result.skipped) == (7, 0, 0)
    assert ha.snapshot() == before
    assert journal.changeset.status == "undone"


async def test_a_read_only_dashboard_is_a_warning(ha):
    ha.fail_writes_for = {("lovelace", "")}

    _, warnings = await execute_recreate(ha, await _plan(ha, SUGGESTIONS))

    assert len(warnings) == 1 and "Overview" in warnings[0]
    assert ha.configs[("automation", "a1")]["t"] == ["light.hall_a", "light.hall_b"]


async def test_a_failure_part_way_is_recorded_and_can_be_undone(ha):
    before = ha.snapshot()
    ha.fail_writes_for = {("script", "s1")}  # a config that is not a dashboard fails

    plan = await _plan(ha, SUGGESTIONS)
    journal = Journal(ha, "recreate-entity-ids", "failing")
    with pytest.raises(RuntimeError):
        await execute_recreate(ha, plan, journal)

    assert any(op.kind == "entity_id" for op in journal.changeset.ops)
    assert ha.snapshot() != before

    result = await _undo(ha, journal, journal._dir)

    assert result.failed == 0
    assert ha.snapshot() == before


async def test_a_thousand_renames_are_applied_and_undone(ha):
    ids = [f"sensor.s{i}" for i in range(1000)]
    ha.entities = ids + ["switch.keep"]
    ha.configs = {("automation", "big"): {"id": "big", "alias": "Big", "t": ids}}
    before = ha.snapshot()

    journal, _ = await execute_recreate(ha, await _plan(ha, {i: i + "_x" for i in ids}))
    assert ha.configs[("automation", "big")]["t"][0] == "sensor.s0_x"

    result = await _undo(ha, journal, journal._dir)

    assert result.undone == 1001
    assert ha.snapshot() == before
