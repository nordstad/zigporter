"""Tests for the journal that records changes for undo."""

import pytest

from tests.fake_ha import FakeHA, FakeZ2M
from zigporter.history import ConfigWriteOp, load_changeset
from zigporter.journal import Journal, read_config, write_config


@pytest.fixture
def ha():
    fake = FakeHA()
    fake.entities = ["light.old", "sensor.other"]
    fake.devices = {"dev1": {"name_by_user": "Old name", "area_id": "kitchen"}, "dev2": {}}
    fake.configs = {
        ("automation", "a1"): {"alias": "Evening", "trigger": ["light.old"]},
        ("script", "s1"): {"alias": "Script"},
        ("scene", "sc1"): {"name": "Scene"},
        ("lovelace", ""): {"views": [{"cards": ["light.old"]}]},
        ("config_entry", "e1"): {"entity_ids": ["light.old"]},
    }
    return fake


def _journal(ha, tmp_path, z2m=None):
    return Journal(ha, "rename-entity", "light.old to light.new", tmp_path, z2m_client=z2m)


def _saved(journal, tmp_path):
    return load_changeset(tmp_path, journal.changeset.id)


async def test_rename_entity_id_is_applied_and_recorded(ha, tmp_path):
    journal = _journal(ha, tmp_path)

    await journal.rename_entity_id("light.old", "light.new")

    assert "light.new" in ha.entities
    op = _saved(journal, tmp_path).ops[0]
    assert (op.kind, op.old, op.new) == ("entity_id", "light.old", "light.new")


async def test_rename_device_name_records_the_previous_name(ha, tmp_path):
    journal = _journal(ha, tmp_path)

    await journal.rename_device_name("dev1", "New name")
    await journal.rename_device_name("dev2", "Named")

    ops = _saved(journal, tmp_path).ops
    assert (ops[0].before, ops[0].after) == ("Old name", "New name")
    assert ops[1].before is None  # the device had no user-set name


async def test_update_device_area_records_the_previous_area(ha, tmp_path):
    journal = _journal(ha, tmp_path)

    await journal.update_device_area("dev1", "bedroom")
    await journal.update_device_area("dev2", "bedroom")

    ops = _saved(journal, tmp_path).ops
    assert (ops[0].before, ops[0].after) == ("kitchen", "bedroom")
    assert ops[1].before is None


@pytest.mark.parametrize(
    ("context", "item_id"),
    [
        ("automation", "a1"),
        ("script", "s1"),
        ("scene", "sc1"),
        ("lovelace", ""),
        ("config_entry", "e1"),
    ],
)
async def test_write_config_records_before_and_after(ha, tmp_path, context, item_id):
    journal = _journal(ha, tmp_path)
    before = ha.configs[(context, item_id)]
    after = {**before, "patched": True}

    await journal.write_config(context, item_id, after)

    assert ha.configs[(context, item_id)] == after
    op = _saved(journal, tmp_path).ops[0]
    assert isinstance(op, ConfigWriteOp)
    assert op.before.get("patched") is None
    assert op.after == after


async def test_write_config_reads_before_from_ha_not_from_the_plan(ha, tmp_path):
    """Someone edited the item after the plan was made: the journal remembers what HA had."""
    journal = _journal(ha, tmp_path)
    ha.configs[("automation", "a1")] = {"alias": "Edited after the plan"}

    await journal.write_config("automation", "a1", {"alias": "Patched"})

    # HA lists items with their id, as the plan's configs have too
    assert _saved(journal, tmp_path).ops[0].before == {"id": "a1", "alias": "Edited after the plan"}


async def test_write_config_for_a_missing_item_records_nothing(ha, tmp_path):
    journal = _journal(ha, tmp_path)

    with pytest.raises(RuntimeError, match="not found"):
        await journal.write_config("automation", "nope", {})

    assert journal.changeset.ops == []


async def test_write_config_that_ha_refuses_records_nothing(ha, tmp_path):
    ha.fail_writes_for = {("lovelace", "")}
    journal = _journal(ha, tmp_path)

    with pytest.raises(RuntimeError, match="read-only"):
        await journal.write_config("lovelace", "", {"views": []})

    assert journal.changeset.ops == []


async def test_rename_z2m_device_records_both_names(ha, tmp_path):
    z2m = FakeZ2M()
    z2m.names = ["old_plug"]
    journal = _journal(ha, tmp_path, z2m)

    await journal.rename_z2m_device("old_plug", "kitchen_plug")

    assert z2m.names == ["kitchen_plug"]
    op = _saved(journal, tmp_path).ops[0]
    assert (op.before, op.after) == ("old_plug", "kitchen_plug")


async def test_rename_z2m_device_without_a_client_fails(ha, tmp_path):
    with pytest.raises(RuntimeError, match="no Z2M client"):
        await _journal(ha, tmp_path).rename_z2m_device("a", "b")


async def test_a_crash_part_way_leaves_the_finished_operations_on_disk(ha, tmp_path):
    journal = _journal(ha, tmp_path)
    await journal.rename_entity_id("light.old", "light.new")

    with pytest.raises(ValueError):
        await journal.rename_entity_id("not.there", "x.y")  # list.index fails in the fake

    assert [op.kind for op in _saved(journal, tmp_path).ops] == ["entity_id"]


async def test_record_irreversible_is_saved(ha, tmp_path):
    journal = _journal(ha, tmp_path)

    journal.record_irreversible("Removed device Old bulb")

    assert _saved(journal, tmp_path).ops[0].description == "Removed device Old bulb"


async def test_read_and_write_config_reject_unknown_contexts(ha):
    with pytest.raises(ValueError, match="Unknown config context"):
        await read_config(ha, "dashboardz", "x")
    with pytest.raises(ValueError, match="Unknown config context"):
        await write_config(ha, "dashboardz", "x", {})


# ---------------------------------------------------------------------------
# Recording clients (used by the migrate wizards and fix-device)
# ---------------------------------------------------------------------------


@pytest.fixture
def recording(ha, tmp_path):
    from tests.fake_ha import add_removal_support
    from zigporter.journal import RecordingHAClient

    add_removal_support(ha)
    journal = _journal(ha, tmp_path)
    return RecordingHAClient(ha, journal), journal


async def test_recording_client_records_renames_and_area_changes(recording, ha):
    client, journal = recording

    await client.rename_entity_id("light.old", "light.new")
    await client.rename_device_name("dev1", "Renamed")
    await client.update_device_area("dev1", "bedroom")

    assert [op.kind for op in journal.changeset.ops] == ["entity_id", "device_name", "device_area"]
    assert ha.devices["dev1"] == {"name_by_user": "Renamed", "area_id": "bedroom"}


async def test_recording_client_marks_removals_as_irreversible(recording, ha):
    client, journal = recording

    await client.remove_device("dev1")
    await client.remove_zha_device("00:11:22:33:44:55:66:77")
    await client.delete_entity("sensor.other")

    assert [op.kind for op in journal.changeset.ops] == ["irreversible"] * 3
    assert "dev1" in journal.changeset.ops[0].description
    assert "sensor.other" not in ha.entities


async def test_recording_client_does_not_record_a_failed_removal(recording, ha):
    client, journal = recording

    async def boom(_device_id):
        raise RuntimeError("unknown_command")

    ha.remove_device = boom

    with pytest.raises(RuntimeError):
        await client.remove_device("dev1")

    assert journal.changeset.ops == []


async def test_recording_client_passes_other_calls_through(recording, ha):
    client, _ = recording

    assert await client.get_z2m_config_entry_id() == "z2m-entry"
    assert client.inner is ha


async def test_recording_z2m_client_records_rename_and_removal(ha, tmp_path):
    from zigporter.journal import RecordingZ2MClient

    class Z2M(FakeZ2M):
        async def remove_device(self, friendly_name, force=True):
            self.names.remove(friendly_name)

    z2m = Z2M()
    z2m.names = ["old_plug", "other"]
    journal = _journal(ha, tmp_path, z2m)
    client = RecordingZ2MClient(z2m, journal)

    await client.rename_device("old_plug", "kitchen_plug")
    await client.remove_device("other")

    assert [op.kind for op in journal.changeset.ops] == ["z2m_name", "irreversible"]
    assert z2m.names == ["kitchen_plug"]


async def test_a_journal_built_on_a_recording_client_does_not_record_twice(recording, ha, tmp_path):
    """Steps that build their own journal (e.g. the post-migrate rename) write through the real
    client; the wizard's journal must not also see those writes."""
    client, outer = recording
    inner = Journal(client, "rename-device", "x", tmp_path)

    await inner.rename_device_name("dev1", "Inner rename")

    assert len(inner.changeset.ops) == 1
    assert outer.changeset.ops == []


async def test_entity_settings_record_only_the_changed_keys_with_their_old_values(ha, tmp_path):
    ha.entity_settings["light.old"] = {"name": "Kitchen", "aliases": ["lamp"], "icon": "mdi:x"}
    journal = _journal(ha, tmp_path)

    await journal.update_entity_settings("light.old", {"name": "Hall", "aliases": []})

    op = _saved(journal, tmp_path).ops[0]
    assert op.kind == "entity_settings"
    assert op.before == {"name": "Kitchen", "aliases": ["lamp"]}
    assert op.after == {"name": "Hall", "aliases": []}
    assert ha.entity_settings["light.old"]["icon"] == "mdi:x"


async def test_device_labels_record_the_previous_labels(ha, tmp_path):
    ha.devices["dev1"]["labels"] = ["a"]
    journal = _journal(ha, tmp_path)

    await journal.set_device_labels("dev1", ["a", "b"])
    await journal.set_device_labels("dev2", ["b"])  # had no labels key at all

    ops = _saved(journal, tmp_path).ops
    assert (ops[0].before, ops[0].after) == (["a"], ["a", "b"])
    assert ops[1].before == []
