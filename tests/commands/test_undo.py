"""Tests for the undo command: choosing, confirming, dry run, exit status."""

from unittest.mock import AsyncMock

import pytest
from typer.testing import CliRunner

from tests.fake_ha import FakeHA
from zigporter.commands.undo import run_undo
from zigporter.history import Changeset, EntityIdOp, list_changesets, save_changeset
from zigporter.journal import Journal
from zigporter.main import app


@pytest.fixture
def ha(mocker):
    fake = FakeHA()
    fake.entities = ["light.old", "sensor.other"]
    mocker.patch("zigporter.commands.undo.HAClient", return_value=fake)
    return fake


async def _recorded_rename(ha, tmp_path, cid_command="rename-entity"):
    journal = Journal(ha, cid_command, "light.old → light.new", tmp_path / "history")
    await journal.rename_entity_id("light.old", "light.new")
    return journal


async def _run(tmp_path, **kwargs):
    return await run_undo("url", "tok", False, history_dir=tmp_path / "history", **kwargs)


async def test_undo_latest_with_yes(ha, tmp_path):
    await _recorded_rename(ha, tmp_path)

    assert await _run(tmp_path, yes=True) is True

    assert "light.old" in ha.entities
    assert list_changesets(tmp_path / "history")[0].status == "undone"


async def test_dry_run_changes_nothing(ha, tmp_path, mocker):
    await _recorded_rename(ha, tmp_path)
    con = mocker.patch("zigporter.commands.undo.console")

    assert await _run(tmp_path, dry_run=True) is True

    assert "light.new" in ha.entities
    assert list_changesets(tmp_path / "history")[0].status == "applied"
    assert "Dry run" in str(con.print.call_args.args[0])


async def test_non_interactive_without_yes_refuses(ha, tmp_path, mocker):
    await _recorded_rename(ha, tmp_path)
    mocker.patch("zigporter.commands.undo.sys.stdin.isatty", return_value=False)

    assert await _run(tmp_path) is False

    assert "light.new" in ha.entities


async def test_declining_the_confirmation_changes_nothing(ha, tmp_path, mocker):
    await _recorded_rename(ha, tmp_path)
    mocker.patch("zigporter.commands.undo.sys.stdin.isatty", return_value=True)
    confirm = mocker.patch("zigporter.commands.undo.questionary.confirm")
    confirm.return_value.unsafe_ask_async = AsyncMock(return_value=False)

    assert await _run(tmp_path) is True

    assert "light.new" in ha.entities
    assert confirm.call_args.kwargs["default"] is False


async def test_default_picks_the_latest_change_that_is_not_already_undone(ha, tmp_path):
    older = await _recorded_rename(ha, tmp_path)
    # a newer changeset that is already fully undone must be passed over
    done = Changeset(
        id="99999999-999999-rename-entity",
        command="rename-entity",
        description="done",
        ops=[EntityIdOp(old="a", new="b", undone=True)],
    )
    save_changeset(done, tmp_path / "history")

    await _run(tmp_path, yes=True)

    assert older.changeset.id in [
        c.id for c in list_changesets(tmp_path / "history") if c.status == "undone"
    ]
    assert "light.old" in ha.entities


async def test_undo_a_named_change(ha, tmp_path):
    journal = await _recorded_rename(ha, tmp_path)

    assert await _run(tmp_path, changeset_id=journal.changeset.id, yes=True) is True

    assert "light.old" in ha.entities


async def test_unknown_id_is_an_error(ha, tmp_path):
    assert await _run(tmp_path, changeset_id="nope", yes=True) is False


async def test_nothing_to_undo_is_not_an_error(ha, tmp_path):
    assert await _run(tmp_path, yes=True) is True


async def test_a_failed_reversal_gives_a_failing_exit_status(ha, tmp_path):
    await _recorded_rename(ha, tmp_path)

    async def boom(old, new):
        raise RuntimeError("HA says no")

    ha.rename_entity_id = boom

    assert await _run(tmp_path, yes=True) is False


def test_undo_is_registered_on_the_cli(mocker):
    mocker.patch("zigporter.main._get_config", return_value=("url", "tok", True))
    run = mocker.patch("zigporter.commands.undo.undo_command")

    result = CliRunner().invoke(app, ["undo", "some-id", "--dry-run", "--force", "-y"])

    assert result.exit_code == 0
    kwargs = run.call_args.kwargs
    assert (kwargs["changeset_id"], kwargs["dry_run"], kwargs["force"], kwargs["yes"]) == (
        "some-id",
        True,
        True,
        True,
    )
