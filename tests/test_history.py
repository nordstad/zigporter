"""Tests for the undo-log changesets and their storage."""

import stat
from datetime import UTC, datetime

from zigporter.history import (
    Changeset,
    ConfigWriteOp,
    EntityIdOp,
    IrreversibleOp,
    list_changesets,
    load_changeset,
    new_changeset_id,
    save_changeset,
)


def _changeset(cid="20261226-141500-rename-entity", ops=None):
    return Changeset(id=cid, command="rename-entity", description="a to b", ops=ops or [])


def test_new_changeset_id_is_sortable_and_names_the_command():
    early = new_changeset_id("rename-entity", datetime(2026, 12, 26, 9, 0, 0, tzinfo=UTC))
    late = new_changeset_id("rename-device", datetime(2026, 12, 26, 14, 15, 0, tzinfo=UTC))
    assert early == "20261226-090000-rename-entity"
    assert early < late


def test_status_applied_partly_undone_and_undone():
    ops = [EntityIdOp(old="a", new="b"), EntityIdOp(old="c", new="d")]
    cs = _changeset(ops=ops)
    assert cs.status == "applied"
    ops[0].undone = True
    assert cs.status == "partly-undone"
    ops[1].undone = True
    assert cs.status == "undone"


def test_status_ignores_irreversible_operations():
    cs = _changeset(ops=[EntityIdOp(old="a", new="b"), IrreversibleOp(description="removed")])
    assert cs.status == "applied"
    cs.ops[0].undone = True
    assert cs.status == "undone"


def test_status_with_only_irreversible_operations_is_undone():
    assert _changeset(ops=[IrreversibleOp(description="paired")]).status == "undone"


def test_save_and_load_round_trip_every_operation_kind(tmp_path):
    ops = [
        EntityIdOp(old="a", new="b"),
        ConfigWriteOp(context="automation", item_id="1", before={"x": [1]}, after={"x": [2]}),
        IrreversibleOp(description="device removed"),
    ]
    save_changeset(_changeset(ops=ops), tmp_path)

    loaded = load_changeset(tmp_path, "20261226-141500-rename-entity")

    assert [type(op) for op in loaded.ops] == [EntityIdOp, ConfigWriteOp, IrreversibleOp]
    assert loaded.ops[1].before == {"x": [1]}


def test_files_are_private_and_no_temp_file_is_left(tmp_path):
    history = tmp_path / "history"
    path = save_changeset(_changeset(), history)

    assert stat.S_IMODE(history.stat().st_mode) == 0o700
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert [p.name for p in history.iterdir()] == [path.name]


def test_list_changesets_newest_first_and_skips_unreadable_files(tmp_path):
    save_changeset(_changeset("20261226-090000-rename-entity"), tmp_path)
    save_changeset(_changeset("20261226-140000-rename-device"), tmp_path)
    (tmp_path / "20261226-150000-broken.json").write_text("{not json")

    ids = [cs.id for cs in list_changesets(tmp_path)]

    assert ids == ["20261226-140000-rename-device", "20261226-090000-rename-entity"]


def test_list_changesets_without_a_history_dir_is_empty(tmp_path):
    assert list_changesets(tmp_path / "missing") == []
