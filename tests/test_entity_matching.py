from zigporter.entity_matching import (
    EntityInfo,
    match_replacement_entities,
    match_stale_entities,
)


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


def _e(entity_id, **kw):
    return EntityInfo(entity_id, **kw)


def test_zha_to_z2m_pairs_by_device_class_then_by_what_is_left():
    old = [
        _e("switch.plug", unique_id="00:15:8d:00:01:23:45:67-1-6"),
        _e("sensor.plug_power", unique_id="00:15:8d:00:01:23:45:67-1-2820", device_class="power"),
        _e("sensor.plug_lqi", unique_id="00:15:8d:00:01:23:45:67-lqi"),
    ]
    new = [
        _e("switch.plug_2", unique_id="0x00158d0001234567_switch_zigbee2mqtt"),
        _e(
            "sensor.plug_2_power",
            unique_id="0x00158d0001234567_power_zigbee2mqtt",
            device_class="power",
        ),
    ]

    result = match_replacement_entities(old, new)

    assert set(result.pairs) == {
        ("switch.plug", "switch.plug_2"),
        ("sensor.plug_power", "sensor.plug_2_power"),
    }
    assert result.unmatched_old == ["sensor.plug_lqi"]
    assert result.unmatched_new == []


def test_same_integration_pairs_by_unique_id_tail():
    old = [
        _e("sensor.a_temp", unique_id="0xaaa_temperature_zigbee2mqtt"),
        _e("sensor.a_battery", unique_id="0xaaa_battery_zigbee2mqtt"),
    ]
    new = [
        _e("sensor.b_battery", unique_id="0xbbb_battery_zigbee2mqtt"),
        _e("sensor.b_temp", unique_id="0xbbb_temperature_zigbee2mqtt"),
    ]

    result = match_replacement_entities(old, new)

    assert set(result.pairs) == {
        ("sensor.a_temp", "sensor.b_temp"),
        ("sensor.a_battery", "sensor.b_battery"),
    }


def test_tuya_plug_replaced_by_shelly_is_not_zigbee_specific():
    old = [
        _e("switch.heater", original_name="Socket 1"),
        _e("sensor.heater_power", device_class="power"),
        _e("sensor.heater_energy", device_class="energy"),
    ]
    new = [
        _e("sensor.shelly_energy", device_class="energy"),
        _e("switch.shelly_relay", original_name="Relay"),
        _e("sensor.shelly_power", device_class="power"),
    ]

    result = match_replacement_entities(old, new)

    assert set(result.pairs) == {
        ("switch.heater", "switch.shelly_relay"),
        ("sensor.heater_power", "sensor.shelly_power"),
        ("sensor.heater_energy", "sensor.shelly_energy"),
    }
    assert result.unmatched_old == result.unmatched_new == []


def test_a_rule_with_two_candidates_pairs_neither():
    old = [_e("sensor.x"), _e("sensor.y")]
    new = [_e("sensor.p"), _e("sensor.q")]

    result = match_replacement_entities(old, new)

    assert result.pairs == []
    assert set(result.unmatched_old) == {"sensor.x", "sensor.y"}
    assert set(result.unmatched_new) == {"sensor.p", "sensor.q"}


def test_two_old_entities_sharing_a_key_do_not_both_claim_one_new_entity():
    old = [
        _e("sensor.a", translation_key="temperature"),
        _e("sensor.b", translation_key="temperature"),
    ]
    new = [_e("sensor.c", translation_key="temperature")]

    assert match_replacement_entities(old, new).pairs == []


def test_entity_id_similarity_resolves_what_the_other_rules_cannot():
    old = [_e("sensor.attic_temperature"), _e("sensor.attic_humidity")]
    new = [_e("sensor.vind_attic_temperature"), _e("sensor.vind_attic_humidity")]

    result = match_replacement_entities(old, new)

    assert set(result.pairs) == {
        ("sensor.attic_temperature", "sensor.vind_attic_temperature"),
        ("sensor.attic_humidity", "sensor.vind_attic_humidity"),
    }


def test_domains_never_mix():
    result = match_replacement_entities([_e("switch.a")], [_e("light.a")])

    assert result.pairs == []
    assert (result.unmatched_old, result.unmatched_new) == (["switch.a"], ["light.a"])
