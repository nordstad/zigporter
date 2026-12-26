from zigporter.references import DEVICE_ID, ENTITY_ID, Reference, extract_references

DOMAINS = {"light", "sensor", "switch", "camera", "image"}


def refs(config, services=()):
    return extract_references(config, DOMAINS, services)


def test_an_entity_id_is_found_with_its_path():
    config = {"triggers": [{"x": 1}, {"trigger": "state", "entity_id": "sensor.a"}]}

    assert refs(config) == [Reference(ENTITY_ID, "sensor.a", "triggers[1].entity_id")]


def test_a_list_of_entity_ids_gives_one_reference_each():
    result = refs({"entity_id": ["light.a", "light.b"]})

    assert [(r.value, r.path) for r in result] == [
        ("light.a", "entity_id[0]"),
        ("light.b", "entity_id[1]"),
    ]


def test_a_comma_separated_entity_id_value_is_split():
    result = refs({"entity_id": "light.a, light.b"})

    assert [r.value for r in result] == ["light.a", "light.b"]


def test_an_entity_id_used_as_a_dict_key_is_found():
    result = refs({"data": {"light.a": {"brightness": 5}}})

    assert result == [Reference(ENTITY_ID, "light.a", "data.light.a")]


def test_service_names_are_not_entities():
    config = {"action": "light.turn_on", "service": "light.turn_off", "target": {"x": "light.a"}}

    assert [r.value for r in refs(config)] == ["light.a"]


def test_trigger_and_condition_types_are_not_entities():
    config = {"triggers": [{"trigger": "sun.sunset", "entity_id": "sensor.a"}], "condition": "x.y"}
    config["conditions"] = [{"condition": "light.is_on", "entity_id": "light.a"}]

    assert [r.value for r in refs(config)] == ["sensor.a", "light.a"]


def test_a_service_name_in_the_service_list_is_not_an_entity_elsewhere():
    assert refs({"y": "light.turn_on"}, services={"light.turn_on"}) == []


def test_an_unknown_domain_is_not_a_reference():
    assert refs({"a": "foo.bar", "b": "mdi:lamp", "c": "/config/devices"}) == []


def test_file_names_are_not_entities():
    assert refs({"image": "camera.png", "other": "image.jpg"}) == []


def test_plain_text_that_contains_an_id_is_not_a_reference():
    assert refs({"message": "The light.a is on", "description": "see sensor.b"}) == []


def test_ids_quoted_in_template_functions_are_marked_in_template():
    config = {
        "value_template": "{{ states('sensor.a') | float > 3 and is_state(\"light.b\", 'on') }}"
    }

    assert refs(config) == [
        Reference(ENTITY_ID, "sensor.a", "value_template", in_template=True),
        Reference(ENTITY_ID, "light.b", "value_template", in_template=True),
    ]


def test_all_template_functions_are_recognised():
    template = (
        "{% set a = state_attr('sensor.a', 'x') %}{{ is_state_attr('sensor.b', 'x', 1) }}"
        "{{ has_value('sensor.c') }}{{ state_translated('sensor.d') }}"
    )

    assert [r.value for r in refs({"t": template})] == [
        "sensor.a",
        "sensor.b",
        "sensor.c",
        "sensor.d",
    ]


def test_template_function_text_outside_a_template_is_not_a_reference():
    assert refs({"description": "use states('sensor.a') here"}) == []


def test_a_template_with_an_unknown_domain_is_ignored():
    assert refs({"t": "{{ states('foo.a') }}"}) == []


def test_a_device_id_is_a_device_reference():
    config = {"actions": [{"device_id": "abc123", "domain": "light", "type": "turn_on"}]}

    assert refs(config) == [Reference(DEVICE_ID, "abc123", "actions[0].device_id")]


def test_a_templated_device_id_is_not_a_reference():
    assert refs({"device_id": "{{ some_var }}"}) == []


def test_the_same_id_at_two_places_is_reported_twice():
    result = refs({"a": {"entity_id": "light.a"}, "b": {"entity_id": "light.a"}})

    assert [r.path for r in result] == ["a.entity_id", "b.entity_id"]


def test_non_string_values_are_ignored():
    assert refs({"n": 3, "b": True, "x": None, "l": [1, 2.5]}) == []
