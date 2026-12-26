"""Tests for the history command."""

import json

from typer.testing import CliRunner

from zigporter.commands.history import history_command
from zigporter.history import Changeset, EntityIdOp, IrreversibleOp, save_changeset
from zigporter.main import app


def _save(tmp_path, cid, ops, description="a → b"):
    save_changeset(
        Changeset(id=cid, command="rename-entity", description=description, ops=ops), tmp_path
    )


def test_history_empty(mocker, tmp_path):
    con = mocker.patch("zigporter.commands.history.console")

    history_command(history_dir=tmp_path)

    assert "No changes recorded" in str(con.print.call_args.args[0])


def test_history_json_lists_newest_first_and_counts_irreversible_separately(tmp_path, capsys):
    _save(tmp_path, "20261226-090000-rename-entity", [EntityIdOp(old="a", new="b")])
    _save(
        tmp_path,
        "20261226-140000-rename-entity",
        [EntityIdOp(old="c", new="d"), IrreversibleOp(description="removed")],
    )

    history_command(json_output=True, history_dir=tmp_path)

    rows = json.loads(capsys.readouterr().out)
    assert [r["id"] for r in rows] == [
        "20261226-140000-rename-entity",
        "20261226-090000-rename-entity",
    ]
    assert (rows[0]["changes"], rows[0]["irreversible"], rows[0]["status"]) == (1, 1, "applied")


def test_history_table_shows_id_and_status(mocker, tmp_path):
    _save(tmp_path, "20261226-090000-rename-entity", [EntityIdOp(old="a", new="b")])
    con = mocker.patch("zigporter.commands.history.console")

    history_command(history_dir=tmp_path)

    table = con.print.call_args.args[0]
    assert table.row_count == 1


def test_history_is_registered_on_the_cli(mocker):
    run = mocker.patch("zigporter.commands.history.history_command")

    result = CliRunner().invoke(app, ["history", "--json"])

    assert result.exit_code == 0
    run.assert_called_once_with(json_output=True)
