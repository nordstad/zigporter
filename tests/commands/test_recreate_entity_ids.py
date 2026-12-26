"""Tests for the recreate-entity-ids command: scopes, flags, JSON output, undo."""

import json

import pytest

from tests.fake_ha import FakeHA
from zigporter.commands.recreate_entity_ids import run_recreate
from zigporter.history import list_changesets
from zigporter.undo import execute_undo, plan_undo


@pytest.fixture
def history(tmp_path):
    return tmp_path / "history"


@pytest.fixture
def ha(mocker):
    fake = FakeHA()
    fake.entities = ["light.plug", "sensor.plug_power", "sensor.hall_temp", "switch.keep"]
    fake.devices = {
        "dev-plug": {"name": "Plug", "name_by_user": None, "area_id": "kitchen"},
        "dev-hall": {"name": "Hall sensor", "name_by_user": None, "area_id": "hall"},
    }
    fake.areas = [
        {"area_id": "kitchen", "name": "Kitchen"},
        {"area_id": "hall", "name": "Hall"},
        {"area_id": "hall_up", "name": "Hall upstairs"},
    ]
    fake.entity_info = {
        "light.plug": {"device_id": "dev-plug"},
        "sensor.plug_power": {"device_id": "dev-plug"},
        "sensor.hall_temp": {"device_id": "dev-hall"},
        "switch.keep": {"device_id": None},
    }
    fake.automatic_ids = {
        "light.plug": "light.kitchen_plug",
        "sensor.plug_power": "sensor.kitchen_plug_power",
        "sensor.hall_temp": "sensor.hall_hall_sensor_temp",
        "switch.keep": "switch.keep",
    }
    fake.configs = {
        ("automation", "a1"): {
            "id": "a1",
            "alias": "Plug",
            "t": ["light.plug", "sensor.hall_temp"],
        },
        ("automation", "a2"): {"id": "a2", "alias": "Text", "t": "{{ states('light.plug') }}"},
    }
    mocker.patch("zigporter.commands.recreate_entity_ids.HAClient", return_value=fake)
    return fake


async def _run(**kwargs):
    return await run_recreate("url", "tok", False, **kwargs)


async def _undo_latest(ha, history):
    changeset = list_changesets(history)[0]
    steps = await plan_undo(ha, changeset)
    return await execute_undo(ha, changeset, steps, history)


async def test_a_device_scope_renames_its_entities_and_rewrites_references(ha):
    assert await _run(devices=["Plug"], apply=True) is True

    assert "light.kitchen_plug" in ha.entities and "sensor.kitchen_plug_power" in ha.entities
    assert "sensor.hall_temp" in ha.entities  # another device: untouched
    assert ha.configs[("automation", "a1")]["t"] == ["light.kitchen_plug", "sensor.hall_temp"]
    assert ha.configs[("automation", "a2")]["t"] == "{{ states('light.plug') }}"


async def test_apply_then_undo_restores_everything(ha, history):
    before = ha.snapshot()

    assert await _run(everything=True, apply=True) is True
    assert ha.snapshot() != before

    result = await _undo_latest(ha, history)

    assert (result.failed, result.skipped) == (0, 0)
    assert ha.snapshot() == before


async def test_an_area_is_found_by_name_and_selects_through_the_device(ha):
    assert await _run(areas=["kitchen"], apply=True) is True

    assert "light.kitchen_plug" in ha.entities
    assert "sensor.hall_temp" in ha.entities


async def test_entity_domain_and_exclude_narrow_the_scope(ha, capsys):
    assert await _run(everything=True, domains=["sensor"], excludes=["*power"], json_output=True)

    out = json.loads(capsys.readouterr().out)
    assert [r["old"] for r in out["renames"]] == ["sensor.hall_temp"]


async def test_no_scope_is_an_error_and_changes_nothing(ha, capsys):
    before = ha.snapshot()

    assert await _run(json_output=True, apply=True) is False

    assert "scope" in json.loads(capsys.readouterr().out)["error"]
    assert ha.snapshot() == before


@pytest.mark.parametrize(
    "kwargs",
    [{"devices": ["Nope"]}, {"areas": ["Nope"]}, {"areas": ["all"]}, {"entities": ["x.y"]}],
)
async def test_an_unknown_or_ambiguous_name_is_an_error(ha, kwargs):
    before = ha.snapshot()

    assert await _run(apply=True, **kwargs) is False

    assert ha.snapshot() == before


async def test_a_dry_run_prints_the_plan_as_json_and_changes_nothing(ha, capsys):
    before = ha.snapshot()

    assert await _run(everything=True, json_output=True) is True

    out = json.loads(capsys.readouterr().out)
    assert out["applied"] is False
    assert len(out["renames"]) == 3 and out["unchanged"] == 1
    assert out["rewrites"][0]["name"] == "Plug"
    assert out["templates_to_review"][0]["entities"] == ["light.plug"]
    assert ha.snapshot() == before


async def test_without_apply_and_without_a_terminal_it_refuses(ha):
    before = ha.snapshot()

    assert await _run(everything=True) is False

    assert ha.snapshot() == before


async def test_json_with_apply_reports_the_changeset(ha, capsys, history):
    assert await _run(everything=True, apply=True, json_output=True) is True

    out = json.loads(capsys.readouterr().out)
    assert out["applied"] is True
    assert out["changeset"] == list_changesets(history)[0].id


async def test_a_taken_target_is_skipped_and_listed(ha, capsys):
    ha.entities.append("light.kitchen_plug")
    ha.entity_info["light.kitchen_plug"] = {"device_id": None}

    assert await _run(entities=["light.plug"], apply=True, json_output=True) is True

    out = json.loads(capsys.readouterr().out)
    assert out["renames"] == []
    assert out["skipped"][0]["entity"] == "light.plug"
    assert "light.plug" in ha.entities


async def test_nothing_to_do_is_not_an_error_and_writes_nothing(ha, history):
    assert await _run(entities=["switch.keep"], apply=True) is True

    assert list_changesets(history) == []


async def test_a_long_plan_is_shortened_on_screen_but_complete_in_json(ha, capsys):
    ids = [f"sensor.s{i}" for i in range(60)]
    ha.entities = ids
    ha.entity_info = {}
    ha.automatic_ids = {i: i + "_x" for i in ids}
    ha.configs = {}

    assert await _run(everything=True) is False  # no terminal: shows the plan, then refuses
    assert "35 more" in capsys.readouterr().out.replace("\n", " ")

    assert await _run(everything=True, json_output=True) is True
    assert len(json.loads(capsys.readouterr().out)["renames"]) == 60


async def test_json_lists_what_could_not_be_scanned(ha, capsys):
    ha.unreadable = {"automation": ["automation.yaml_one"], "script": [], "scene": []}

    assert await _run(everything=True, json_output=True) is True

    out = json.loads(capsys.readouterr().out)
    assert out["not_scanned"]["automation"] == ["automation.yaml_one"]
