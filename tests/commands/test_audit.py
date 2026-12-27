"""Tests for the audit command: output, JSON and exit codes."""

import json

import pytest

from tests.fake_ha import FakeHA
from zigporter.commands.audit import run_audit
from zigporter.history import list_changesets
from zigporter.undo import execute_undo, plan_undo


@pytest.fixture
def ha(mocker):
    fake = FakeHA()
    fake.entities = ["light.ok", "light.off", "light.restored", "light.gone_2"]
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


@pytest.fixture
def terminal(mocker):
    mocker.patch("zigporter.commands.audit.sys.stdin.isatty", return_value=True)
    return mocker.patch("zigporter.commands.audit._ask", side_effect=lambda _msg: True)


async def test_json_carries_the_suggestion(ha, capsys):
    await _run(json_output=True)

    assert json.loads(capsys.readouterr().out)["findings"][0]["suggestion"] == "light.gone_2"


async def test_fix_replaces_the_reference_with_the_suggestion(ha, terminal):
    assert await _run(fix=True) == 0

    targets = ha.configs[("automation", "a1")]["actions"][0]["target"]["entity_id"]
    assert targets == ["light.ok", "light.gone_2"]


async def test_fix_can_be_undone(ha, terminal, tmp_path):
    before = ha.snapshot()
    await _run(fix=True)
    assert ha.snapshot() != before

    changeset = list_changesets(tmp_path / "history")[0]
    assert changeset.command == "audit"
    steps = await plan_undo(ha, changeset)
    result = await execute_undo(ha, changeset, steps, tmp_path / "history")

    assert (result.failed, result.skipped) == (0, 0)
    assert ha.snapshot() == before


async def test_a_declined_suggestion_changes_nothing(ha, terminal):
    terminal.side_effect = lambda _msg: False
    before = ha.snapshot()

    await _run(fix=True)

    assert ha.snapshot() == before


async def test_declining_the_final_confirmation_changes_nothing(ha, terminal):
    answers = iter([True, False])
    terminal.side_effect = lambda _msg: next(answers)
    before = ha.snapshot()

    assert await _run(fix=True) == 1

    assert ha.snapshot() == before


async def test_fix_without_a_terminal_does_nothing(ha, mocker):
    mocker.patch("zigporter.commands.audit.sys.stdin.isatty", return_value=False)
    before = ha.snapshot()

    assert await _run(fix=True) == 1

    assert ha.snapshot() == before


async def test_fix_with_json_does_nothing(ha, terminal):
    before = ha.snapshot()

    assert await _run(fix=True, json_output=True) == 1

    assert ha.snapshot() == before


async def test_a_reference_only_quoted_in_text_is_not_offered(ha, terminal):
    ha.configs[("automation", "a1")]["actions"] = [{"if": "{{ states('light.gone') }}"}]

    await _run(fix=True)

    terminal.assert_not_called()


async def test_json_lists_similar_names(ha, capsys):
    ha.entities.append("light.gone_extra")
    await _run(json_output=True)

    finding = json.loads(capsys.readouterr().out)["findings"][0]
    assert finding["suggestion"] == "light.gone_2"
    assert finding["similar"] == ["light.gone_extra"]


async def test_the_output_explains_each_status_and_how_to_edit(ha, capsys):
    ha.configs[("automation", "a1")]["actions"][0]["target"]["entity_id"] = [
        "light.gone",
        "light.off",
        "light.restored",
    ]

    await _run()

    out = " ".join(capsys.readouterr().out.split())
    assert "missing: nothing with this ID exists" in out
    assert "orphaned: the integration that created it is gone" in out
    assert "disabled: the entity exists but is disabled" in out
    assert "Edit in YAML" in out
    assert "audit --fix" in out


async def test_a_clean_result_prints_no_hints(ha, capsys):
    ha.configs[("automation", "a1")]["actions"][0]["target"]["entity_id"] = ["light.ok"]

    await _run()

    assert "Edit by hand" not in capsys.readouterr().out
