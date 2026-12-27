from zigporter.audit import DISABLED, MISSING, ORPHANED, audit_references
from zigporter.ha_client import YAML_MODE
from zigporter.rename_plan import HASnapshot


def snapshot(**kwargs):
    base = {
        "entity_registry": [],
        "automations": [],
        "scripts": [],
        "scenes": [],
        "url_paths": [],
        "titles": {},
        "lovelace_configs": [],
        "config_entries": [],
    }
    return HASnapshot(**{**base, **kwargs})


def state(entity_id, restored=False, value="on"):
    attrs = {"restored": True} if restored else {}
    return {"entity_id": entity_id, "state": value, "attributes": attrs}


def automation(**config):
    return {"id": "a1", "alias": "Night", **config}


def audit(snap, states=(), devices=(), services=()):
    return audit_references(snap, list(states), [{"id": d} for d in devices], services)


def statuses(result):
    return [(f.value, f.status) for f in result.findings]


def test_an_entity_in_the_registry_is_fine():
    snap = snapshot(
        entity_registry=[{"entity_id": "light.a"}], automations=[automation(entity_id="light.a")]
    )

    result = audit(snap)

    assert result.findings == []
    assert result.references_checked == 1


def test_an_entity_with_only_a_state_is_fine():
    snap = snapshot(
        entity_registry=[{"entity_id": "light.known"}],
        automations=[automation(entity_id="sensor.yaml")],
    )

    assert audit(snap, states=[state("sensor.yaml")]).findings == []


def test_an_entity_in_no_registry_and_no_state_is_missing():
    snap = snapshot(
        entity_registry=[{"entity_id": "light.known"}],
        automations=[automation(entity_id="light.gone")],
    )

    result = audit(snap)

    assert statuses(result) == [("light.gone", MISSING)]
    assert result.broken == result.findings
    assert result.warnings == []


def test_a_disabled_entity_is_a_warning():
    snap = snapshot(
        entity_registry=[{"entity_id": "light.a", "disabled_by": "user"}],
        automations=[automation(entity_id="light.a")],
    )

    result = audit(snap)

    assert statuses(result) == [("light.a", DISABLED)]
    assert result.broken == []


def test_a_restored_state_is_orphaned_with_or_without_a_registry_entry():
    snap = snapshot(
        entity_registry=[{"entity_id": "light.a"}],
        automations=[automation(entity_id=["light.a", "light.b"])],
    )

    result = audit(snap, states=[state("light.a", restored=True), state("light.b", restored=True)])

    assert statuses(result) == [("light.a", ORPHANED), ("light.b", ORPHANED)]


def test_an_unavailable_entity_is_not_reported():
    snap = snapshot(
        entity_registry=[{"entity_id": "light.a"}], automations=[automation(entity_id="light.a")]
    )

    assert audit(snap, states=[state("light.a", value="unavailable")]).findings == []


def test_a_device_missing_from_the_device_registry_is_broken():
    snap = snapshot(
        entity_registry=[{"entity_id": "light.a"}],
        automations=[automation(actions=[{"device_id": "d1"}, {"device_id": "d2"}])],
    )

    result = audit(snap, devices=["d1"])

    assert [(f.ref_kind, f.value, f.status) for f in result.findings] == [
        ("device_id", "d2", MISSING)
    ]


def test_a_finding_says_where_it_is_and_whether_it_is_in_a_template():
    snap = snapshot(
        entity_registry=[{"entity_id": "light.known"}],
        scripts=[
            {"id": "night", "alias": "Night", "sequence": [{"if": "{{ states('light.gone') }}"}]}
        ],
    )

    (finding,) = audit(snap).findings

    assert (finding.item_kind, finding.item_name, finding.item_id) == ("script", "Night", "night")
    assert finding.path == "sequence[0].if"
    assert finding.in_template is True


def test_service_names_are_not_reported():
    snap = snapshot(
        entity_registry=[{"entity_id": "light.known"}],
        automations=[automation(actions=[{"action": "light.turn_on"}, {"x": "light.turn_off"}])],
    )

    assert audit(snap, services={"light.turn_off"}).findings == []


def test_every_kind_of_item_is_scanned():
    snap = snapshot(
        entity_registry=[{"entity_id": "light.known"}],
        automations=[automation(entity_id="light.m1")],
        scripts=[{"id": "s", "entity_id": "light.m2"}],
        scenes=[{"id": "c", "name": "Cosy", "entities": {"light.m3": {}}}],
        url_paths=[None, "mobile"],
        titles={"mobile": "Mobile"},
        lovelace_configs=[{"views": [{"cards": [{"entity": "light.m4"}]}]}, YAML_MODE],
        config_entries=[
            {"entry_id": "e1", "title": "Group", "options": {"entities": ["light.m5"]}},
            {"entry_id": "e2", "title": "No options", "options": {}},
        ],
    )

    result = audit(snap)

    assert {(f.item_kind, f.item_name) for f in result.findings} == {
        ("automation", "Night"),
        ("script", "s"),
        ("scene", "Cosy"),
        ("dashboard", "Overview"),
        ("helper", "Group"),
    }
    assert result.coverage.yaml_dashboards == ["Mobile"]


def test_coverage_names_what_could_not_be_read():
    snap = snapshot(
        entity_registry=[{"entity_id": "light.known"}],
        automations=[automation(entity_id="light.known")],
        scenes=[],
        url_paths=[None, "mobile"],
        titles={"mobile": "Mobile"},
        lovelace_configs=[{"views": []}, YAML_MODE],
        not_scanned={"automation": ["automation.yaml_one", "automation.yaml_two"], "script": []},
    )

    lines = audit(snap).coverage.lines()

    assert lines == [
        "3 automation(s) (1 read, 2 defined in YAML, not audited)",
        "2 dashboard(s) (1 read, 1 defined in YAML, not audited)",
    ]


def test_a_numeric_suffix_successor_is_suggested():
    snap = snapshot(
        entity_registry=[{"entity_id": "light.a_2"}], automations=[automation(entity_id="light.a")]
    )

    (finding,) = audit(snap).findings

    assert finding.suggestion == "light.a_2"
    assert audit(snap).suggestions == {"light.a": "light.a_2"}


def test_an_area_prefix_successor_is_suggested():
    snap = snapshot(
        entity_registry=[{"entity_id": "sensor.attic_temperature"}],
        automations=[automation(entity_id="sensor.temperature")],
    )

    assert audit(snap).findings[0].suggestion == "sensor.attic_temperature"


def test_two_candidates_give_no_suggestion():
    snap = snapshot(
        entity_registry=[
            {"entity_id": "sensor.attic_temperature"},
            {"entity_id": "sensor.cellar_temperature"},
        ],
        automations=[automation(entity_id="sensor.temperature")],
    )

    assert audit(snap).findings[0].suggestion is None


def test_a_disabled_or_orphaned_successor_is_not_suggested():
    snap = snapshot(
        entity_registry=[
            {"entity_id": "light.a_2", "disabled_by": "user"},
            {"entity_id": "light.b_2"},
        ],
        automations=[automation(entity_id=["light.a", "light.b"])],
    )

    result = audit(snap, states=[state("light.b_2", restored=True)])

    assert result.suggestions == {}


def test_a_suggestion_is_only_made_for_missing_references():
    snap = snapshot(
        entity_registry=[{"entity_id": "light.a_2"}, {"entity_id": "light.a", "disabled_by": "x"}],
        automations=[automation(entity_id="light.a")],
    )

    (finding,) = audit(snap).findings

    assert (finding.status, finding.suggestion) == (DISABLED, None)


def test_a_reference_with_a_suffix_gets_the_base_entity_suggested():
    snap = snapshot(
        entity_registry=[{"entity_id": "device_tracker.phone"}],
        automations=[automation(entity_id="device_tracker.phone_2")],
    )

    assert audit(snap).suggestions == {"device_tracker.phone_2": "device_tracker.phone"}


def test_two_suffixed_references_to_one_base_are_not_guessed():
    snap = snapshot(
        entity_registry=[{"entity_id": "device_tracker.phone"}],
        automations=[automation(entity_id=["device_tracker.phone_2", "device_tracker.phone_3"])],
    )

    assert audit(snap).suggestions == {}


def test_an_entity_whose_name_contains_the_missing_one_is_listed_as_similar():
    snap = snapshot(
        entity_registry=[
            {"entity_id": "switch.lego_car_lights"},
            {"entity_id": "light.lego_car_lights"},
            {"entity_id": "switch.kitchen"},
        ],
        automations=[automation(entity_id="switch.lego")],
    )

    (finding,) = audit(snap).findings

    assert finding.similar == ("switch.lego_car_lights",)
    assert finding.suggestion is None


def test_similar_works_the_other_way_round_and_ignores_numbers():
    snap = snapshot(
        entity_registry=[{"entity_id": "sensor.a"}],
        automations=[automation(entity_id="sensor.a_b_3")],
    )

    assert audit(snap).findings[0].similar == ("sensor.a",)


def test_the_suggestion_is_not_repeated_as_similar():
    snap = snapshot(
        entity_registry=[
            {"entity_id": "device_tracker.phone"},
            {"entity_id": "device_tracker.phone_work"},
        ],
        automations=[automation(entity_id="device_tracker.phone_2")],
    )

    (finding,) = audit(snap).findings

    assert finding.suggestion == "device_tracker.phone"
    assert finding.similar == ("device_tracker.phone_work",)


def test_at_most_three_similar_names_best_match_first():
    snap = snapshot(
        entity_registry=[{"entity_id": f"light.lamp_{w}"} for w in ("a", "b", "c", "d", "e")]
        + [{"entity_id": "light.lamp_a_b"}],
        automations=[automation(entity_id="light.lamp_a_b_c")],
    )

    similar = audit(snap).findings[0].similar

    assert len(similar) == 3
    assert similar[0] == "light.lamp_a_b"


def test_unrelated_names_and_other_domains_are_not_similar():
    snap = snapshot(
        entity_registry=[{"entity_id": "sensor.garage_door"}, {"entity_id": "light.kitchen"}],
        automations=[automation(entity_id="sensor.kitchen")],
    )

    assert audit(snap).findings[0].similar == ()


def test_only_missing_references_get_similar_names():
    snap = snapshot(
        entity_registry=[
            {"entity_id": "light.a", "disabled_by": "user"},
            {"entity_id": "light.a_b"},
        ],
        automations=[automation(entity_id="light.a")],
    )

    (finding,) = audit(snap).findings

    assert (finding.status, finding.similar) == (DISABLED, ())
