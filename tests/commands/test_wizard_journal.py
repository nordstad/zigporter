"""The migrate wizards and fix-device record what they change, for undo."""

from unittest.mock import AsyncMock, MagicMock

from tests.fake_ha import FakeHA, add_removal_support
from zigporter.commands.fix_device import StalePair, apply_fix
from zigporter.history import list_changesets
from zigporter.journal import Journal, RecordingHAClient


async def test_run_wizard_gives_steps_a_recording_client_and_reports_the_changeset(
    mocker, tmp_path
):
    from zigporter.commands import migrate

    ha = MagicMock()
    ha.remove_device = AsyncMock()
    seen = {}

    async def remove_from_zha(device, client):
        seen["client"] = client
        await client.remove_device("zha-dev")
        return False  # the user cancelled

    mocker.patch.object(migrate, "show_device_dependencies", new=AsyncMock())
    mocker.patch.object(migrate, "step_remove_from_zha", new=remove_from_zha)
    mocker.patch.object(migrate, "mark_in_progress")
    mocker.patch.object(migrate, "mark_pending")
    mocker.patch.object(migrate, "save_state")
    con = mocker.patch.object(migrate, "console")
    device = MagicMock()
    device.name = "Kitchen Plug"

    await migrate.run_wizard(device, MagicMock(), tmp_path / "s.json", ha, MagicMock())

    assert isinstance(seen["client"], RecordingHAClient)
    ha.remove_device.assert_awaited_once_with("zha-dev")
    changeset = list_changesets(tmp_path / "history")[0]
    assert (changeset.command, changeset.description) == ("migrate", "Kitchen Plug: ZHA → Z2M")
    assert [op.kind for op in changeset.ops] == ["irreversible"]
    printed = " ".join(str(c.args[0]) for c in con.print.call_args_list if c.args)
    assert f"Recorded as {changeset.id}" in printed


async def test_run_wizard_without_changes_records_nothing(mocker, tmp_path):
    from zigporter.commands import migrate

    mocker.patch.object(migrate, "show_device_dependencies", new=AsyncMock())
    mocker.patch.object(migrate, "step_remove_from_zha", new=AsyncMock(return_value=False))
    mocker.patch.object(migrate, "mark_in_progress")
    mocker.patch.object(migrate, "mark_pending")
    mocker.patch.object(migrate, "save_state")
    con = mocker.patch.object(migrate, "console")
    device = MagicMock()
    device.name = "Kitchen Plug"

    await migrate.run_wizard(device, MagicMock(), tmp_path / "s.json", MagicMock(), MagicMock())

    assert list_changesets(tmp_path / "history") == []
    printed = " ".join(str(c.args[0]) for c in con.print.call_args_list if c.args)
    assert "Recorded as" not in printed


async def test_run_reverse_wizard_records_a_z2m_to_zha_changeset(mocker, tmp_path):
    from zigporter.commands import migrate_reverse as rev

    z2m = MagicMock()
    z2m.remove_device = AsyncMock()
    seen = {}

    async def remove_from_z2m(device, client):
        seen["client"] = client
        await client.remove_device("kitchen_plug")
        return False

    mocker.patch.object(rev, "step_remove_from_z2m", new=remove_from_z2m)
    mocker.patch.object(rev, "mark_in_progress")
    mocker.patch.object(rev, "mark_pending")
    mocker.patch.object(rev, "save_state")
    mocker.patch.object(rev, "console")
    mocker.patch.object(rev, "_device_display_name", return_value="Kitchen Plug")
    device = MagicMock()

    await rev.run_reverse_wizard(device, MagicMock(), tmp_path / "s.json", MagicMock(), z2m)

    z2m.remove_device.assert_awaited_once()
    changeset = list_changesets(tmp_path / "history")[0]
    assert changeset.description == "Kitchen Plug: Z2M → ZHA"
    assert [op.kind for op in changeset.ops] == ["irreversible"]


async def test_apply_fix_records_deletions_removal_and_renames(tmp_path):
    ha = FakeHA()
    ha.entities = ["switch.plug", "switch.plug_2"]
    add_removal_support(ha)
    journal = Journal(ha, "fix-device", "Plug", tmp_path)
    pair = StalePair(
        ieee="0011223344556677",
        name="Plug",
        zha_device_id="zha-dev",
        z2m_device_id="z2m-dev",
        stale_entity_ids=["switch.plug"],
        suffix_renames=[("switch.plug_2", "switch.plug")],
    )

    await apply_fix(pair, RecordingHAClient(ha, journal))

    assert [op.kind for op in journal.changeset.ops] == [
        "irreversible",
        "irreversible",
        "entity_id",
    ]
    assert ha.entities == ["switch.plug"]
    assert ha.removed == ["zha-dev"]
