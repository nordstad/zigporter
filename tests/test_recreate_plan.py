"""Tests for choosing which entities recreate-entity-ids looks at."""

import pytest

from zigporter.recreate_plan import (
    build_recreate_plan,
    deep_replace_map,
    order_renames,
    scan_ids,
    select_entities,
)
from zigporter.rename_plan import HASnapshot

ENTITIES = [
    {"entity_id": "light.kitchen", "device_id": "d1", "area_id": None},
    {"entity_id": "sensor.kitchen_temp", "device_id": "d1", "area_id": None},
    {"entity_id": "sensor.hall_temp", "device_id": "d2", "area_id": "kitchen"},  # own area
    {"entity_id": "switch.hall", "device_id": "d2", "area_id": None},
    {"entity_id": "sensor.sun_next", "device_id": None, "area_id": None},
    {"entity_id": "sensor.off", "device_id": "d1", "area_id": None, "disabled_by": "user"},
]
DEVICES = [
    {"id": "d1", "area_id": "kitchen"},
    {"id": "d2", "area_id": "hall"},
]


def _select(**kwargs):
    return select_entities(ENTITIES, DEVICES, **kwargs)


def test_a_scope_is_required():
    with pytest.raises(ValueError, match="scope"):
        _select()


def test_a_device_selects_its_entities_including_disabled_ones():
    assert _select(device_ids=["d1"]) == ["light.kitchen", "sensor.kitchen_temp", "sensor.off"]


def test_an_area_selects_by_the_entity_area_or_else_by_the_device_area():
    # sensor.hall_temp has its own area (kitchen) although its device is in the hall
    assert _select(area_ids=["kitchen"]) == [
        "light.kitchen",
        "sensor.kitchen_temp",
        "sensor.hall_temp",
        "sensor.off",
    ]
    assert _select(area_ids=["hall"]) == ["switch.hall"]


def test_devices_areas_and_entities_add_up_without_duplicates():
    result = _select(device_ids=["d2"], area_ids=["hall"], entity_ids=["sensor.sun_next"])
    assert result == ["sensor.hall_temp", "switch.hall", "sensor.sun_next"]


def test_everything_selects_all_entities():
    assert len(_select(everything=True)) == len(ENTITIES)


def test_an_unknown_entity_is_an_error():
    with pytest.raises(ValueError, match="sensor.nope"):
        _select(entity_ids=["sensor.nope"])


def test_domains_narrow_the_scope():
    assert _select(everything=True, domains=["light", "switch"]) == ["light.kitchen", "switch.hall"]


def test_exclude_globs_remove_entities_after_the_scope_is_chosen():
    result = _select(device_ids=["d1"], excludes=["sensor.kitchen_*", "*.off"])
    assert result == ["light.kitchen"]


def test_an_entity_in_no_area_is_not_selected_by_area():
    assert "sensor.sun_next" not in _select(area_ids=["kitchen", "hall"])


def _order(candidates, extra=()):
    existing = set(candidates) | set(extra)
    return order_renames(candidates, existing)


def test_independent_renames_keep_their_order():
    ordered, skipped = _order({"sensor.a": "sensor.x", "sensor.b": "sensor.y"})
    assert ordered == [("sensor.a", "sensor.x"), ("sensor.b", "sensor.y")]
    assert skipped == []


def test_a_chain_is_done_from_the_end():
    ordered, skipped = _order({"sensor.a": "sensor.b", "sensor.b": "sensor.c"})
    assert ordered == [("sensor.b", "sensor.c"), ("sensor.a", "sensor.b")]
    assert skipped == []


def test_a_cycle_is_skipped_and_listed():
    ordered, skipped = _order({"sensor.a": "sensor.b", "sensor.b": "sensor.a"})
    assert ordered == []
    assert {s.entity_id for s in skipped} == {"sensor.a", "sensor.b"}
    assert all("cycle" in s.reason for s in skipped)


def test_a_chain_that_ends_in_a_cycle_is_skipped_too():
    ordered, skipped = _order(
        {"sensor.x": "sensor.a", "sensor.a": "sensor.b", "sensor.b": "sensor.a"}
    )
    assert ordered == []
    assert len(skipped) == 3


def test_a_target_held_by_an_entity_that_stays_is_skipped():
    ordered, skipped = _order({"sensor.a": "sensor.b"}, extra=["sensor.b"])
    assert ordered == []
    assert skipped[0].entity_id == "sensor.a"
    assert "sensor.b" in skipped[0].reason


def test_two_entities_wanting_the_same_id_are_both_skipped():
    ordered, skipped = _order(
        {"sensor.a": "sensor.x", "sensor.b": "sensor.x", "sensor.c": "sensor.y"}
    )
    assert ordered == [("sensor.c", "sensor.y")]
    assert {s.entity_id for s in skipped} == {"sensor.a", "sensor.b"}


def test_dropping_one_rename_can_block_the_next():
    # b → c is dropped (c is held), so a → b has nowhere to go either
    ordered, skipped = _order({"sensor.a": "sensor.b", "sensor.b": "sensor.c"}, extra=["sensor.c"])
    assert ordered == []
    assert {s.entity_id for s in skipped} == {"sensor.a", "sensor.b"}


def _snapshot(entity_ids, automations=(), lovelace=None, config_entries=()):
    return HASnapshot(
        entity_registry=[{"entity_id": e} for e in entity_ids],
        automations=list(automations),
        scripts=[],
        scenes=[],
        url_paths=[None],
        titles={None: "Overview"},
        lovelace_configs=[lovelace],
        config_entries=list(config_entries),
    )


def test_a_replacement_map_does_not_chain():
    config = {"a": ["sensor.a", "sensor.b"], "sensor.a": 1}

    result = deep_replace_map(config, {"sensor.a": "sensor.b", "sensor.b": "sensor.c"})

    assert result == {"a": ["sensor.b", "sensor.c"], "sensor.b": 1}


def test_scan_counts_exact_matches_and_finds_ids_inside_text():
    config = {
        "trigger": [{"entity_id": "light.a"}, {"entity_id": "light.a_2"}],
        "scene": {"light.b": {"state": "on"}},
        "value": "{{ states('light.a') }} and light.a_2x",
    }

    exact, embedded = scan_ids(config, {"light.a", "light.b"})

    assert exact == {"light.a": 1, "light.b": 1}
    assert embedded == {"light.a"}


def test_the_plan_rewrites_each_config_once_with_all_its_ids():
    snapshot = _snapshot(
        ["light.a", "light.b", "sensor.a"],
        automations=[
            {
                "id": "1",
                "alias": "Both",
                "t": ["light.a", "light.b"],
                "u": "{{ states('sensor.a') }}",
            },
            {"id": "2", "alias": "None", "t": ["light.zzz"]},
        ],
        lovelace={"views": [{"cards": [{"entity": "light.b"}]}]},
    )
    suggestions = {"light.a": "light.hall_a", "light.b": "light.hall_b", "sensor.a": "sensor.a"}

    plan = build_recreate_plan(snapshot, suggestions, ["light.a", "light.b", "sensor.a"])

    assert plan.renames == [("light.a", "light.hall_a"), ("light.b", "light.hall_b")]
    assert plan.unchanged == 1
    by_name = {r.name: r for r in plan.rewrites}
    assert set(by_name) == {"Both", "Overview"}
    assert by_name["Both"].mapping == {"light.a": "light.hall_a", "light.b": "light.hall_b"}
    assert by_name["Both"].occurrences == 2
    assert plan.total_occurrences == 3
    assert plan.templates == []  # sensor.a is not being renamed


def test_templates_are_listed_not_rewritten():
    snapshot = _snapshot(
        ["light.a"], automations=[{"id": "1", "alias": "T", "x": "{{ is_state('light.a', 'on') }}"}]
    )

    plan = build_recreate_plan(snapshot, {"light.a": "light.hall_a"}, ["light.a"])

    assert plan.rewrites == []
    assert plan.templates == [("automation", "T", ["light.a"])]


def test_a_skipped_rename_leaves_its_references_alone():
    snapshot = _snapshot(
        ["light.a", "light.taken"], automations=[{"id": "1", "alias": "A", "t": "light.a"}]
    )

    plan = build_recreate_plan(snapshot, {"light.a": "light.taken"}, ["light.a"])

    assert plan.renames == [] and plan.rewrites == []
    assert plan.skipped[0].entity_id == "light.a"


def test_a_chain_rewrites_every_reference_to_its_own_new_id():
    snapshot = _snapshot(
        ["sensor.a", "sensor.b"],
        automations=[{"id": "1", "alias": "C", "t": ["sensor.a", "sensor.b"]}],
    )

    plan = build_recreate_plan(
        snapshot, {"sensor.a": "sensor.b", "sensor.b": "sensor.c"}, ["sensor.a", "sensor.b"]
    )

    assert plan.renames == [("sensor.b", "sensor.c"), ("sensor.a", "sensor.b")]
    rewrite = plan.rewrites[0]
    assert deep_replace_map(rewrite.raw_config, rewrite.mapping)["t"] == ["sensor.b", "sensor.c"]


def test_a_large_scope_is_scanned_once_per_config():
    ids = [f"sensor.s{i}" for i in range(1000)]
    config = {"t": ids}
    snapshot = _snapshot(ids, automations=[{"id": "1", "alias": "Big", **config}])

    plan = build_recreate_plan(snapshot, {i: i + "_x" for i in ids}, ids)

    assert len(plan.rewrites) == 1 and plan.rewrites[0].occurrences == 1000
