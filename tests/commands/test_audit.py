"""Tests for the audit command: output, JSON and exit codes."""

import json

import pytest

from tests.fake_ha import FakeHA
from zigporter.commands.audit import run_audit


@pytest.fixture
def ha(mocker):
    fake = FakeHA()
    fake.entities = ["light.ok", "light.off", "light.restored"]
    fake.entity_info = {"light.off": {"disabled_by": "user"}}
    fake.states = [
        {"entity_id": "light.ok", "state": "on", "attributes": {}},
        {"entity_id": "light.restored", "state": "unavailable", "attributes": {"restored": True}},
    ]
    fake.services = {"light.turn_on"}
    fake.configs = {
        ("automation", "a1"): {
            "id": "a1",
            "alias": "Night",
            "actions": [
                {"action": "light.turn_on", "target": {"entity_id": ["light.ok", "light.gone"]}}
            ],
        },
    }
    fake.unreadable = {"automation": ["automation.yaml_one"]}
    mocker.patch("zigporter.commands.audit.HAClient", return_value=fake)
    return fake


async def _run(**kwargs):
    return await run_audit("url", "tok", False, **kwargs)


async def test_json_reports_findings_and_coverage(ha, capsys):
    assert await _run(json_output=True) == 0

    out = json.loads(capsys.readouterr().out)
    assert out["broken"] == 1
    assert out["references_checked"] == 2
    (finding,) = out["findings"]
    assert finding["reference"] == "light.gone"
    assert finding["status"] == "missing"
    assert finding["path"] == "actions[0].target.entity_id[1]"
    assert out["coverage"]["not_audited"] == {"automation": ["automation.yaml_one"]}


async def test_the_table_lists_findings_and_what_was_not_audited(ha, capsys):
    assert await _run() == 0

    out = capsys.readouterr().out
    assert "light.gone" in out
    assert "1 broken" in out
    assert "automation.yaml_one" in out


async def test_a_clean_instance_prints_no_table(ha, capsys):
    ha.configs[("automation", "a1")]["actions"][0]["target"]["entity_id"] = ["light.ok"]

    assert await _run(fail_on_broken=True) == 0

    assert "0 broken" in capsys.readouterr().out


async def test_fail_on_broken_exits_with_2(ha):
    assert await _run(fail_on_broken=True) == 2


async def test_broken_references_do_not_fail_without_the_flag(ha):
    assert await _run() == 0


async def test_warnings_fail_only_with_include_warnings(ha):
    ha.configs[("automation", "a1")]["actions"][0]["target"]["entity_id"] = [
        "light.off",
        "light.restored",
    ]

    assert await _run(fail_on_broken=True) == 0
    assert await _run(fail_on_broken=True, include_warnings=True) == 2
