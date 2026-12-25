from zigporter.entity_matching import match_stale_entities


def test_suffix_pair_legacy_naming():
    pairs = match_stale_entities(
        ["switch.plug_2", "sensor.energy_2"], ["switch.plug", "sensor.energy"]
    )
    assert set(pairs) == {("switch.plug_2", "switch.plug"), ("sensor.energy_2", "sensor.energy")}


def test_suffix_ignored_when_base_not_stale():
    assert match_stale_entities(["sensor.unrelated_2"], ["switch.plug"]) == []


def test_suffix_uses_occupied_ids_when_not_in_stale_set():
    pairs = match_stale_entities(["sensor.x_2"], [], occupied_ids=["sensor.x"])
    assert pairs == [("sensor.x_2", "sensor.x")]


def test_area_prefixed_new_id_pairs_with_stale():
    pairs = match_stale_entities(
        ["sensor.vind_attic_climate_temperature"], ["sensor.attic_climate_temperature"]
    )
    assert pairs == [("sensor.vind_attic_climate_temperature", "sensor.attic_climate_temperature")]


def test_stale_with_area_prefix_pairs_with_plain_new_id():
    pairs = match_stale_entities(
        ["sensor.attic_climate_temperature"], ["sensor.vind_attic_climate_temperature"]
    )
    assert pairs == [("sensor.attic_climate_temperature", "sensor.vind_attic_climate_temperature")]


def test_area_prefix_requires_same_domain():
    assert match_stale_entities(["number.vind_plug"], ["sensor.plug"]) == []


def test_area_prefix_requires_word_boundary():
    assert match_stale_entities(["sensor.vindtemp"], ["sensor.temp"]) == []


def test_identical_ids_are_not_paired():
    assert match_stale_entities(["sensor.temp"], ["sensor.temp"]) == []


def test_ambiguous_new_ids_are_skipped():
    pairs = match_stale_entities(
        ["sensor.vind_temperature", "sensor.kitchen_temperature"], ["sensor.temperature"]
    )
    assert pairs == []


def test_ambiguous_stale_ids_are_skipped():
    pairs = match_stale_entities(
        ["sensor.vind_attic_temperature"], ["sensor.temperature", "sensor.attic_temperature"]
    )
    assert pairs == []


def test_suffix_match_takes_priority_over_area_match():
    pairs = match_stale_entities(
        ["sensor.temp_2", "sensor.vind_humidity"], ["sensor.temp", "sensor.humidity"]
    )
    assert set(pairs) == {
        ("sensor.temp_2", "sensor.temp"),
        ("sensor.vind_humidity", "sensor.humidity"),
    }


def test_empty_inputs():
    assert match_stale_entities([], []) == []
