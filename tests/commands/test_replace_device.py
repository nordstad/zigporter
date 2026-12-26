"""Tests for the replace-device command: matching, flags, JSON output, undo."""

import json

import pytest

from tests.fake_ha import FakeHA, add_removal_support
from zigporter.commands.replace_device import run_replace
from zigporter.history import IrreversibleOp, list_changesets
from zigporter.undo import execute_undo, plan_undo


@pytest.fixture
def history(tmp_path):
    return tmp_path / "history"


@pytest.fixture
def ha(mocker):
    fake = FakeHA()
    add_removal_support(fake)
    fake.entities = [
        "switch.old",
        "sensor.old_power",
        "sensor.old_extra",
        "switch.new",
        "sensor.new_power",
    ]
    fake.devices = {
        "dev-old": {"name": "Old plug", "name_by_user": None, "area_id": "kitchen", "labels": []},
        "dev-new": {"name": "New plug", "name_by_user": None, "area_id": None, "labels": []},
    }
    fake.entity_info = {
        "switch.old": {"device_id": "dev-old", "unique_id": "0xaaa_switch_zigbee2mqtt"},
        "sensor.old_power": {"device_id": "dev-old", "device_class": "power"},
        "sensor.old_extra": {"device_id": "dev-old"},
        "switch.new": {"device_id": "dev-new", "unique_id": "0xbbb_switch_zigbee2mqtt"},
        "sensor.new_power": {"device_id": "dev-new", "device_class": "power"},
    }
    fake.entity_settings = {e: {"name": None, "aliases": [], "icon": None} for e in fake.entities}
    fake.configs = {
        ("automation", "a1"): {
            "id": "a1",
            "alias": "Heat",
            "trigger": [{"entity_id": "switch.old"}],
        },
        ("script", "s1"): {
            "id": "s1",
            "alias": "Extra",
            "sequence": [{"entity_id": "sensor.old_extra"}],
        },
    }
    mocker.patch("zigporter.commands.replace_device.HAClient", return_value=fake)
    return fake


async def _run(old="Old plug", new="New plug", **kwargs):
    return await run_replace("url", "tok", False, old, new, **kwargs)


async def _undo_latest(ha, history):
    changeset = list_changesets(history)[0]
    steps = await plan_undo(ha, changeset)
    return await execute_undo(ha, changeset, steps, history)


async def test_apply_moves_references_and_settings_and_undo_restores_them(ha, history):
    before = ha.snapshot()

    assert await _run(apply=True, skip_unmatched=True) is True

    assert ha.configs[("automation", "a1")]["trigger"] == [{"entity_id": "switch.new"}]
    assert ha.configs[("script", "s1")]["sequence"] == [{"entity_id": "sensor.old_extra"}]
    assert ha.devices["dev-new"]["area_id"] == "kitchen"
    assert ha.devices["dev-old"]["area_id"] == "kitchen"  # the old device is left alone
    assert ha.removed == []

    result = await _undo_latest(ha, history)
    assert (result.failed, result.skipped) == (0, 0)
    assert ha.snapshot() == before


async def test_without_a_terminal_unmatched_entities_stop_the_command(ha, capsys, history):
    before = ha.snapshot()

    assert await _run(apply=True, json_output=True) is False

    out = json.loads(capsys.readouterr().out)
    assert out["unmatched_old"] == ["sensor.old_extra"]
    assert "--skip-unmatched" in out["error"]
    assert ha.snapshot() == before
    assert list_changesets(history) == []


async def test_map_overrides_the_matching(ha):
    assert await _run(apply=True, skip_unmatched=True, maps=["sensor.old_extra=sensor.new_power"])

    assert ha.configs[("script", "s1")]["sequence"] == [{"entity_id": "sensor.new_power"}]


@pytest.mark.parametrize(
    "bad", ["sensor.old_extra", "sensor.nope=sensor.new_power", "sensor.old_extra=sensor.old_power"]
)
async def test_a_bad_map_stops_before_anything_is_written(ha, bad):
    before = ha.snapshot()

    assert await _run(apply=True, maps=[bad]) is False

    assert ha.snapshot() == before


async def test_a_dry_run_without_a_terminal_shows_the_plan_and_changes_nothing(ha, capsys):
    before = ha.snapshot()

    assert await _run(skip_unmatched=True, json_output=True) is True

    out = json.loads(capsys.readouterr().out)
    assert out["applied"] is False
    assert {(p["old"], p["new"]) for p in out["pairs"]} == {
        ("switch.old", "switch.new"),
        ("sensor.old_power", "sensor.new_power"),
    }
    assert out["rewrites"][0]["name"] == "Heat"
    assert ha.snapshot() == before


async def test_without_apply_and_without_a_terminal_it_refuses(ha):
    before = ha.snapshot()

    assert await _run(skip_unmatched=True) is False

    assert ha.snapshot() == before


async def test_json_with_apply_reports_the_changeset(ha, capsys, history):
    assert await _run(apply=True, skip_unmatched=True, json_output=True) is True

    out = json.loads(capsys.readouterr().out)
    assert out["applied"] is True
    assert out["changeset"] == list_changesets(history)[0].id


async def test_keep_ids_gives_the_new_entities_the_old_ids(ha, history):
    before = ha.snapshot()

    assert await _run(apply=True, skip_unmatched=True, keep_ids=True)

    assert {"switch.old", "switch.old_old", "sensor.old_power"} <= set(ha.entities)
    assert "switch.new" not in ha.entities
    assert ha.configs[("automation", "a1")]["trigger"] == [{"entity_id": "switch.old"}]

    result = await _undo_latest(ha, history)
    assert (result.failed, result.skipped) == (0, 0)
    assert ha.snapshot() == before


async def test_keep_ids_refuses_when_the_old_name_is_taken(ha):
    ha.entities.append("switch.old_old")

    assert await _run(apply=True, skip_unmatched=True, keep_ids=True) is False

    assert "switch.new" in ha.entities


async def test_remove_old_removes_the_device_and_records_it_as_irreversible(ha, history):
    assert await _run(apply=True, skip_unmatched=True, remove_old=True)

    assert ha.removed == ["dev-old"]
    ops = list_changesets(history)[0].ops
    assert any(isinstance(op, IrreversibleOp) for op in ops)


async def test_the_same_device_twice_is_an_error(ha):
    assert await _run(old="Old plug", new="dev-old", apply=True) is False


async def test_an_ambiguous_name_is_an_error_without_a_terminal(ha):
    assert await _run(old="plug", apply=True) is False


async def test_an_unknown_device_is_an_error(ha):
    assert await _run(old="Nope", apply=True) is False


async def test_a_terminal_user_picks_a_partner_for_a_leftover_entity(ha, mocker):
    mocker.patch("zigporter.commands.replace_device.sys.stdin.isatty", return_value=True)
    prompt = mocker.patch(
        "zigporter.commands.replace_device._prompt_partner", return_value="sensor.new_power"
    )
    # old_power has its partner by class; make both sensors leftovers so a question is asked
    ha.entity_info["sensor.old_power"].pop("device_class")
    ha.entity_info["sensor.new_power"].pop("device_class")
    mocker.patch("zigporter.commands.replace_device._confirm", return_value=True)

    assert await _run(skip_unmatched=False)

    prompt.assert_called()


async def test_json_lists_what_could_not_be_scanned(ha, capsys):
    ha.unreadable = {"automation": ["automation.yaml_one"], "script": [], "scene": []}

    assert await _run(skip_unmatched=True, json_output=True) is True

    out = json.loads(capsys.readouterr().out)
    assert out["not_scanned"]["automation"] == ["automation.yaml_one"]
