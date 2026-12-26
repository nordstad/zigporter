"""Tests for reversing recorded changes: round trips, drift, resuming."""

import pytest

from tests.fake_ha import FakeHA, FakeZ2M
from zigporter.history import load_changeset
from zigporter.journal import Journal
from zigporter.undo import execute_undo, plan_undo


@pytest.fixture
def ha():
    fake = FakeHA()
    fake.entities = ["light.old", "sensor.other"]
    fake.devices = {
        "dev1": {"name_by_user": "Old name", "area_id": "kitchen"},
        "dev2": {"name_by_user": None, "area_id": None},
    }
    fake.configs = {
        ("automation", "a1"): {"id": "a1", "alias": "Evening", "trigger": ["light.old"]},
        ("script", "s1"): {"id": "s1", "alias": "Script", "sequence": ["light.old"]},
        ("lovelace", ""): {"views": [{"cards": ["light.old"]}]},
        ("config_entry", "e1"): {"entity_ids": ["light.old"]},
    }
    return fake


@pytest.fixture
def z2m():
    fake = FakeZ2M()
    fake.names = ["old_plug", "other"]
    return fake


async def _rename_everything(ha, z2m, tmp_path):
    """What rename-device does: names, area, entity ID, every config, and the Z2M name."""
    journal = Journal(ha, "rename-device", "Old name → New name", tmp_path, z2m_client=z2m)
    await journal.rename_device_name("dev1", "New name")
    await journal.rename_device_name("dev2", "Named now")  # had no user-set name
    await journal.update_device_area("dev1", "bedroom")
    await journal.update_device_area("dev2", "bedroom")  # had no area
    await journal.rename_entity_id("light.old", "light.new")
    for (context, item_id), config in list(ha.configs.items()):
        patched = {**config}
        patched["patched"] = True
        await journal.write_config(context, item_id, patched)
    await journal.rename_z2m_device("old_plug", "new_plug")
    return journal


async def _undo(ha, journal, tmp_path, z2m=None, force=False):
    steps = await plan_undo(ha, journal.changeset, z2m)
    result = await execute_undo(ha, journal.changeset, steps, tmp_path, z2m=z2m, force=force)
    return steps, result


async def test_rename_then_undo_leaves_the_instance_as_it_was(ha, z2m, tmp_path):
    before = ha.snapshot()
    z2m_before = list(z2m.names)
    journal = await _rename_everything(ha, z2m, tmp_path)
    assert ha.snapshot() != before

    _, result = await _undo(ha, journal, tmp_path, z2m)

    assert ha.snapshot() == before
    assert z2m.names == z2m_before
    assert (result.undone, result.failed, result.skipped) == (10, 0, 0)
    assert journal.changeset.status == "undone"
    assert load_changeset(tmp_path, journal.changeset.id).status == "undone"


async def test_undo_runs_last_change_first(ha, z2m, tmp_path):
    journal = await _rename_everything(ha, z2m, tmp_path)

    steps, _ = await _undo(ha, journal, tmp_path, z2m)

    assert [s.op for s in steps] == list(reversed(journal.changeset.ops))


async def test_a_config_edited_since_is_skipped_and_the_rest_is_undone(ha, z2m, tmp_path):
    journal = await _rename_everything(ha, z2m, tmp_path)
    ha.configs[("automation", "a1")] = {"id": "a1", "alias": "Edited by hand"}

    steps, result = await _undo(ha, journal, tmp_path, z2m)

    assert result.skipped == 1
    assert ha.configs[("automation", "a1")]["alias"] == "Edited by hand"
    assert ha.devices["dev1"]["name_by_user"] == "Old name"  # other changes were reversed
    assert journal.changeset.status == "partly-undone"
    drift = next(s for s in steps if s.action == "drift")
    assert drift.op.item_id == "a1"
    assert "edited since" in drift.reason


async def test_force_overwrites_a_change_made_since(ha, z2m, tmp_path):
    before = ha.snapshot()
    journal = await _rename_everything(ha, z2m, tmp_path)
    ha.configs[("automation", "a1")] = {"id": "a1", "alias": "Edited by hand"}

    _, result = await _undo(ha, journal, tmp_path, z2m, force=True)

    assert result.skipped == 0
    assert ha.snapshot() == before


async def test_an_entity_renamed_again_since_is_not_undone(ha, z2m, tmp_path):
    journal = await _rename_everything(ha, z2m, tmp_path)
    ha.entities[ha.entities.index("light.new")] = "light.renamed_again"

    steps, _ = await _undo(ha, journal, tmp_path, z2m)

    drift = next(s for s in steps if s.action == "drift")
    assert drift.op.kind == "entity_id"
    assert "light.renamed_again" in ha.entities


async def test_a_device_name_changed_since_is_skipped(ha, tmp_path):
    journal = Journal(ha, "rename-device", "x", tmp_path)
    await journal.rename_device_name("dev1", "New name")
    ha.devices["dev1"]["name_by_user"] = "Someone else's name"

    steps, _ = await _undo(ha, journal, tmp_path)

    assert steps[0].action == "drift"
    assert ha.devices["dev1"]["name_by_user"] == "Someone else's name"


async def test_a_deleted_item_is_reported_not_crashed_on(ha, tmp_path):
    journal = Journal(ha, "rename-entity", "x", tmp_path)
    await journal.write_config("automation", "a1", {"id": "a1", "alias": "Patched"})
    del ha.configs[("automation", "a1")]

    steps, result = await _undo(ha, journal, tmp_path)

    assert steps[0].action == "drift"
    assert "no longer exists" in steps[0].reason
    assert result.skipped == 1


async def test_changes_already_reversed_by_hand_are_marked_done_without_writing(ha, tmp_path):
    journal = Journal(ha, "rename-entity", "x", tmp_path)
    await journal.rename_entity_id("light.old", "light.new")
    ha.entities[ha.entities.index("light.new")] = "light.old"  # put back manually

    steps, result = await _undo(ha, journal, tmp_path)

    assert steps[0].action == "already"
    assert result.undone == 0
    assert journal.changeset.status == "undone"


async def test_an_interrupted_undo_can_be_run_again(ha, z2m, tmp_path):
    before = ha.snapshot()
    journal = await _rename_everything(ha, z2m, tmp_path)
    ha.fail_writes_for = {("script", "s1")}  # HA refuses one write part-way through

    _, first = await _undo(ha, journal, tmp_path, z2m)

    assert first.failed == 1
    assert journal.changeset.status == "partly-undone"

    ha.fail_writes_for = set()
    reloaded = load_changeset(tmp_path, journal.changeset.id)  # as the next run would
    steps = await plan_undo(ha, reloaded, z2m)
    second = await execute_undo(ha, reloaded, steps, tmp_path, z2m=z2m)

    assert second.failed == 0
    assert ha.snapshot() == before
    assert reloaded.status == "undone"


async def test_undone_changes_are_not_undone_twice(ha, tmp_path):
    journal = Journal(ha, "rename-entity", "x", tmp_path)
    await journal.rename_entity_id("light.old", "light.new")
    await _undo(ha, journal, tmp_path)

    steps, result = await _undo(ha, journal, tmp_path)

    assert [s.action for s in steps] == ["done"]
    assert result.undone == 0


async def test_irreversible_operations_are_listed_and_the_rest_is_undone(ha, tmp_path):
    journal = Journal(ha, "migrate", "x", tmp_path)
    journal.record_irreversible("Removed device dev9 from the registry")
    await journal.rename_entity_id("light.old", "light.new")

    steps, result = await _undo(ha, journal, tmp_path)

    assert [s.action for s in steps] == ["undo", "irreversible"]
    assert result.skipped == 1
    assert "light.old" in ha.entities
    assert journal.changeset.status == "undone"  # everything reversible has been reversed


async def test_z2m_rename_is_skipped_when_there_is_no_z2m_connection(ha, z2m, tmp_path):
    journal = Journal(ha, "rename-device", "x", tmp_path, z2m_client=z2m)
    await journal.rename_z2m_device("old_plug", "new_plug")

    steps, _ = await _undo(ha, journal, tmp_path, z2m=None)

    assert steps[0].action == "drift"
    assert "no Zigbee2MQTT connection" in steps[0].reason


async def _settings_and_labels(ha, tmp_path):
    ha.entity_settings["light.old"] = {"name": "Kitchen", "aliases": ["lamp"], "labels": ["x"]}
    ha.devices["dev1"]["labels"] = ["x"]
    journal = Journal(ha, "replace-device", "move settings", tmp_path)
    await journal.update_entity_settings(
        "light.old", {"name": None, "aliases": ["lamp", "light"], "labels": ["x", "y"]}
    )
    await journal.set_device_labels("dev1", ["y"])
    await journal.set_device_labels("dev2", ["y"])
    return journal


async def test_entity_settings_and_device_labels_round_trip(ha, tmp_path):
    journal = await _settings_and_labels(ha, tmp_path)
    assert ha.entity_settings["light.old"]["name"] is None

    _, result = await _undo(ha, journal, tmp_path)

    assert (result.undone, result.failed, result.skipped) == (3, 0, 0)
    assert ha.devices["dev1"]["labels"] == ["x"]
    assert ha.entity_settings["light.old"] == {
        "name": "Kitchen",
        "aliases": ["lamp"],
        "labels": ["x"],
    }
    assert ha.devices["dev2"]["labels"] == []


async def test_set_order_does_not_count_as_drift(ha, tmp_path):
    journal = await _settings_and_labels(ha, tmp_path)
    ha.entity_settings["light.old"]["labels"] = ["y", "x"]  # HA keeps sets, order is arbitrary

    steps = await plan_undo(ha, journal.changeset)

    assert [s.action for s in steps] == ["undo", "undo", "undo"]


async def test_settings_changed_since_are_skipped(ha, tmp_path):
    journal = await _settings_and_labels(ha, tmp_path)
    ha.entity_settings["light.old"]["aliases"] = ["something else"]
    ha.devices["dev1"]["labels"] = ["z"]

    _, result = await _undo(ha, journal, tmp_path)

    assert (result.undone, result.skipped) == (1, 2)
    assert ha.entity_settings["light.old"]["aliases"] == ["something else"]


async def test_settings_of_a_deleted_entity_are_reported_not_crashed_on(ha, tmp_path):
    journal = await _settings_and_labels(ha, tmp_path)
    ha.entities.remove("light.old")

    steps = await plan_undo(ha, journal.changeset)

    assert [s.action for s in steps] == ["undo", "undo", "drift"]


async def test_a_chain_of_renames_through_a_taken_id_is_undone(ha, tmp_path):
    """--keep-ids: light.old → light.old_old, then sensor.other → light.old."""
    before = ha.snapshot()
    journal = Journal(ha, "replace-device", "chain", tmp_path)
    await journal.rename_entity_id("light.old", "light.old_old")
    await journal.rename_entity_id("sensor.other", "light.old")

    _, result = await _undo(ha, journal, tmp_path)

    assert (result.undone, result.skipped, result.failed) == (2, 0, 0)
    assert ha.snapshot() == before
