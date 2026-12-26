"""Tests for the stale command detection logic and helpers."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
import questionary

from zigporter.commands.stale import (
    _DONE,
    _device_is_offline,
    _do_remove_device,
    _fetch_dependents,
    _handle_clear,
    _handle_ignore,
    _handle_mark_stale,
    _handle_remove,
    _handle_suppress,
    _integration,
    _is_ha_core_device,
    _migrate_to_labels,
    _set_label_status,
    _show_dependents,
    _show_device_detail,
    _sync_label,
    _zha_ieee_from_identifiers,
    apply_label_status,
    compute_offline_since,
    detect_offline_devices,
    filter_offline_for,
    format_offline_duration,
    label_name,
    label_status,
    parse_offline_for,
    resolve_offline_since,
    stale_command,
)
from zigporter.stale_state import StaleDeviceStatus, StaleState, mark_stale, mark_suppressed

_real_show_dependents = _show_dependents
_real_set_label_status = _set_label_status
_real_sync_label = _sync_label


@pytest.fixture(autouse=True)
def _no_dependents_lookup(mocker):
    """The removal tests mock asyncio.run; keep them off the live dependents lookup."""
    return mocker.patch("zigporter.commands.stale._show_dependents", return_value=0)


@pytest.fixture(autouse=True)
def _no_label_writes(mocker):
    """Decisions are written to HA labels; keep the handler tests off the network."""
    mocker.patch("zigporter.commands.stale._sync_label")
    return mocker.patch("zigporter.commands.stale._set_label_status", new=AsyncMock())


# ---------------------------------------------------------------------------
# _is_ha_core_device
# ---------------------------------------------------------------------------


def test_is_ha_core_device_true():
    device = {"identifiers": [["homeassistant", "Home Assistant"]]}
    assert _is_ha_core_device(device) is True


def test_is_ha_core_device_false_for_zha():
    device = {"identifiers": [["zha", "00:11:22:33:44:55:66:77"]]}
    assert _is_ha_core_device(device) is False


def test_is_ha_core_device_false_for_empty():
    assert _is_ha_core_device({}) is False


# ---------------------------------------------------------------------------
# _integration
# ---------------------------------------------------------------------------


def test_integration_returns_first_platform():
    device = {"identifiers": [["zha", "00:11:22:33:44:55:66:77"]]}
    assert _integration(device) == "zha"


def test_integration_returns_mqtt():
    device = {"identifiers": [["mqtt", "zigbee2mqtt_abc"]]}
    assert _integration(device) == "mqtt"


def test_integration_returns_unknown_for_empty():
    assert _integration({}) == "unknown"


# ---------------------------------------------------------------------------
# _zha_ieee_from_identifiers
# ---------------------------------------------------------------------------


def test_zha_ieee_from_identifiers_returns_ieee():
    identifiers = [["zha", "00:11:22:33:44:55:66:77"]]
    assert _zha_ieee_from_identifiers(identifiers) == "00:11:22:33:44:55:66:77"


def test_zha_ieee_from_identifiers_returns_none_for_non_zha():
    identifiers = [["mqtt", "zigbee2mqtt_0x0011223344556677"]]
    assert _zha_ieee_from_identifiers(identifiers) is None


def test_zha_ieee_from_identifiers_returns_none_for_empty():
    assert _zha_ieee_from_identifiers([]) is None


# ---------------------------------------------------------------------------
# _device_is_offline
# ---------------------------------------------------------------------------


def test_device_is_offline_ghost_device():
    """Device with no entities is offline (ghost)."""
    device = {"id": "dev-1", "identifiers": [["zha", "abc"]]}
    assert _device_is_offline(device, [], {}) is True


def test_device_is_offline_all_unavailable():
    device = {"id": "dev-1"}
    entity_registry = [
        {"entity_id": "light.kitchen", "device_id": "dev-1", "disabled_by": None},
        {"entity_id": "sensor.kitchen", "device_id": "dev-1", "disabled_by": None},
    ]
    state_map = {"light.kitchen": "unavailable", "sensor.kitchen": "unknown"}
    assert _device_is_offline(device, entity_registry, state_map) is True


def test_device_is_offline_some_entities_online():
    device = {"id": "dev-1"}
    entity_registry = [
        {"entity_id": "light.kitchen", "device_id": "dev-1", "disabled_by": None},
        {"entity_id": "sensor.kitchen", "device_id": "dev-1", "disabled_by": None},
    ]
    state_map = {"light.kitchen": "on", "sensor.kitchen": "unavailable"}
    assert _device_is_offline(device, entity_registry, state_map) is False


def test_device_is_offline_ignores_live_diagnostic_entity():
    """A diagnostic entity that keeps reporting must not hide an offline device."""
    device = {"id": "dev-1"}
    entity_registry = [
        {"entity_id": "light.kitchen", "device_id": "dev-1", "disabled_by": None},
        {
            "entity_id": "sensor.kitchen_rssi",
            "device_id": "dev-1",
            "disabled_by": None,
            "entity_category": "diagnostic",
        },
    ]
    state_map = {"light.kitchen": "unavailable", "sensor.kitchen_rssi": "-70"}
    assert _device_is_offline(device, entity_registry, state_map) is True


def test_device_is_offline_live_primary_entity_still_online():
    device = {"id": "dev-1"}
    entity_registry = [
        {"entity_id": "light.kitchen", "device_id": "dev-1", "disabled_by": None},
        {
            "entity_id": "sensor.kitchen_rssi",
            "device_id": "dev-1",
            "disabled_by": None,
            "entity_category": "diagnostic",
        },
    ]
    state_map = {"light.kitchen": "on", "sensor.kitchen_rssi": "unavailable"}
    assert _device_is_offline(device, entity_registry, state_map) is False


def test_device_is_offline_only_diagnostic_entities_uses_them():
    """With no primary entities, fall back to the diagnostic ones."""
    device = {"id": "dev-1"}
    entity_registry = [
        {
            "entity_id": "sensor.a",
            "device_id": "dev-1",
            "disabled_by": None,
            "entity_category": "diagnostic",
        },
    ]
    assert _device_is_offline(device, entity_registry, {"sensor.a": "5"}) is False
    assert _device_is_offline(device, entity_registry, {"sensor.a": "unavailable"}) is True


def test_device_is_offline_all_entities_disabled():
    """Device with only disabled entities is not flagged offline."""
    device = {"id": "dev-1"}
    entity_registry = [
        {"entity_id": "light.kitchen", "device_id": "dev-1", "disabled_by": "user"},
    ]
    state_map = {"light.kitchen": "unavailable"}
    assert _device_is_offline(device, entity_registry, state_map) is False


def test_device_is_offline_missing_state_treated_as_unknown():
    """An entity with no state entry is treated as 'unknown' → offline."""
    device = {"id": "dev-1"}
    entity_registry = [
        {"entity_id": "light.kitchen", "device_id": "dev-1", "disabled_by": None},
    ]
    state_map: dict = {}
    assert _device_is_offline(device, entity_registry, state_map) is True


# ---------------------------------------------------------------------------
# detect_offline_devices
# ---------------------------------------------------------------------------


def _make_device(
    device_id: str,
    identifiers=None,
    area_id=None,
    name="Device",
    entry_type=None,
    via_device_id=None,
):
    d = {
        "id": device_id,
        "name": name,
        "name_by_user": None,
        "area_id": area_id,
        "identifiers": identifiers or [["zha", device_id]],
    }
    if entry_type is not None:
        d["entry_type"] = entry_type
    if via_device_id is not None:
        d["via_device_id"] = via_device_id
    return d


def test_detect_offline_devices_returns_offline_device():
    devices = [_make_device("dev-1", name="Kitchen Light")]
    entity_registry = [
        {"entity_id": "light.kitchen", "device_id": "dev-1", "disabled_by": None},
    ]
    area_registry = [{"area_id": "kitchen", "name": "Kitchen"}]
    states = [{"entity_id": "light.kitchen", "state": "unavailable"}]

    result = detect_offline_devices(devices, entity_registry, area_registry, states)
    assert len(result) == 1
    assert result[0]["device_id"] == "dev-1"
    assert result[0]["name"] == "Kitchen Light"


def test_detect_offline_devices_excludes_service_entry_type():
    """Integration hub devices (entry_type='service') must not be reported as offline."""
    devices = [
        _make_device(
            "dev-hub",
            identifiers=[["ikea", "dirigera_hub"]],
            name="IKEA Dirigera Hub",
            entry_type="service",
        ),
        _make_device("dev-1", name="Ceiling Bulb"),
    ]
    entity_registry = [
        # Hub has an unavailable firmware sensor — should not trigger a stale hit
        {"entity_id": "update.hub_firmware", "device_id": "dev-hub", "disabled_by": None},
        {"entity_id": "light.bulb", "device_id": "dev-1", "disabled_by": None},
    ]
    states = [
        {"entity_id": "update.hub_firmware", "state": "unavailable"},
        {"entity_id": "light.bulb", "state": "unavailable"},
    ]

    result = detect_offline_devices(devices, entity_registry, [], states)
    assert all(r["device_id"] != "dev-hub" for r in result), (
        "service entry_type device must be excluded"
    )
    assert any(r["device_id"] == "dev-1" for r in result)


def test_detect_offline_devices_excludes_ha_core():
    devices = [
        _make_device("dev-ha", identifiers=[["homeassistant", "core"]], name="Home Assistant"),
        _make_device("dev-1", name="Sensor"),
    ]
    entity_registry = [
        {"entity_id": "sensor.temp", "device_id": "dev-1", "disabled_by": None},
    ]
    states = [{"entity_id": "sensor.temp", "state": "unavailable"}]

    result = detect_offline_devices(devices, entity_registry, [], states)
    assert all(r["device_id"] != "dev-ha" for r in result)
    assert any(r["device_id"] == "dev-1" for r in result)


def test_detect_offline_devices_excludes_hub_with_active_children():
    """A gateway whose own entities are unavailable must not be flagged when its children are online."""
    devices = [
        _make_device("gw", identifiers=[["plejd", "gwy01"]], name="Plejd Gateway"),
        # Child device — online, connected via the gateway
        _make_device("light-1", name="Kitchen Light", via_device_id="gw"),
    ]
    entity_registry = [
        {"entity_id": "button.gw_identify", "device_id": "gw", "disabled_by": None},
        {"entity_id": "light.kitchen", "device_id": "light-1", "disabled_by": None},
    ]
    states = [
        {"entity_id": "button.gw_identify", "state": "unavailable"},
        {"entity_id": "light.kitchen", "state": "on"},
    ]

    result = detect_offline_devices(devices, entity_registry, [], states)
    assert all(r["device_id"] != "gw" for r in result), "hub with active children must be excluded"
    assert result == []


def test_detect_offline_devices_includes_hub_when_all_children_offline():
    """A gateway should still be flagged when ALL its children are also offline."""
    devices = [
        _make_device("gw", identifiers=[["plejd", "gwy01"]], name="Plejd Gateway"),
        _make_device("light-1", name="Kitchen Light", via_device_id="gw"),
    ]
    entity_registry = [
        {"entity_id": "button.gw_identify", "device_id": "gw", "disabled_by": None},
        {"entity_id": "light.kitchen", "device_id": "light-1", "disabled_by": None},
    ]
    states = [
        {"entity_id": "button.gw_identify", "state": "unavailable"},
        {"entity_id": "light.kitchen", "state": "unavailable"},
    ]

    result = detect_offline_devices(devices, entity_registry, [], states)
    device_ids = {r["device_id"] for r in result}
    assert "gw" in device_ids, "hub with all-offline children should be flagged"
    assert "light-1" in device_ids


def test_detect_offline_devices_excludes_online_device():
    devices = [_make_device("dev-1")]
    entity_registry = [
        {"entity_id": "light.lamp", "device_id": "dev-1", "disabled_by": None},
    ]
    states = [{"entity_id": "light.lamp", "state": "on"}]

    result = detect_offline_devices(devices, entity_registry, [], states)
    assert result == []


def test_detect_offline_devices_includes_ghost_device():
    """Devices with no entities at all should be flagged."""
    devices = [_make_device("dev-ghost", name="Ghost")]
    result = detect_offline_devices(devices, [], [], [])
    assert len(result) == 1
    assert result[0]["device_id"] == "dev-ghost"


def test_detect_offline_devices_area_name_resolved():
    devices = [_make_device("dev-1", area_id="living_room", name="Sensor")]
    entity_registry = [
        {"entity_id": "sensor.temp", "device_id": "dev-1", "disabled_by": None},
    ]
    area_registry = [{"area_id": "living_room", "name": "Living Room"}]
    states = [{"entity_id": "sensor.temp", "state": "unavailable"}]

    result = detect_offline_devices(devices, entity_registry, area_registry, states)
    assert result[0]["area_name"] == "Living Room"


def test_detect_offline_devices_state_map_populated():
    devices = [_make_device("dev-1", name="Sensor")]
    entity_registry = [
        {"entity_id": "sensor.temp", "device_id": "dev-1", "disabled_by": None},
        {"entity_id": "sensor.hum", "device_id": "dev-1", "disabled_by": None},
    ]
    states = [
        {"entity_id": "sensor.temp", "state": "unavailable"},
        {"entity_id": "sensor.hum", "state": "unknown"},
    ]

    result = detect_offline_devices(devices, entity_registry, [], states)
    assert result[0]["state_map"] == {"sensor.temp": "unavailable", "sensor.hum": "unknown"}


def test_detect_offline_devices_includes_identifiers():
    """The identifiers field must be forwarded so removal fallback can extract the ZHA IEEE."""
    devices = [_make_device("dev-1", identifiers=[["zha", "00:11:22:33:44:55:66:77"]])]
    result = detect_offline_devices(devices, [], [], [])
    assert result[0]["identifiers"] == [["zha", "00:11:22:33:44:55:66:77"]]


# ---------------------------------------------------------------------------
# _build_picker_choices grouping
# ---------------------------------------------------------------------------


def test_build_picker_choices_groups():
    from zigporter.commands.stale import _build_picker_choices
    from zigporter.stale_state import mark_ignored

    offline = [
        {
            "device_id": "new-1",
            "name": "New Device",
            "area_name": "",
            "integration": "zha",
            "entity_ids": [],
            "state_map": {},
        },
        {
            "device_id": "stale-1",
            "name": "Stale Device",
            "area_name": "",
            "integration": "zha",
            "entity_ids": [],
            "state_map": {},
        },
        {
            "device_id": "ignored-1",
            "name": "Ignored Device",
            "area_name": "",
            "integration": "zha",
            "entity_ids": [],
            "state_map": {},
        },
    ]
    state = StaleState()
    mark_stale(state, "stale-1", "Stale Device")
    mark_ignored(state, "ignored-1", "Ignored Device")

    choices = _build_picker_choices(offline, state)

    # Extract only Choice entries (not Separators) whose value is a device dict
    device_labels = [
        c.title for c in choices if isinstance(c, questionary.Choice) and isinstance(c.value, dict)
    ]
    # New device first, then stale, then ignored
    assert "New Device" in device_labels[0]
    assert "Stale Device" in device_labels[1]
    assert "Ignored Device" in device_labels[2]


# ---------------------------------------------------------------------------
# _do_remove_device
# ---------------------------------------------------------------------------


_DEVICE = {"device_id": "dev-1", "identifiers": [["zha", "00:11:22:33:44:55:66:77"]]}
_DEVICE_NON_ZHA = {"device_id": "dev-1", "identifiers": [["mqtt", "some_id"]]}


async def test_do_remove_device_success(mocker):
    mock_ha = mocker.AsyncMock()
    mock_ha.get_stale_check_data.return_value = {"device_registry": []}
    mocker.patch("zigporter.commands.stale.HAClient", return_value=mock_ha)
    mocker.patch("asyncio.sleep")

    result = await _do_remove_device("http://ha.test", "token", False, _DEVICE)

    mock_ha.remove_device.assert_called_once_with("dev-1")
    assert result is True


async def test_do_remove_device_still_in_registry(mocker):
    mock_ha = mocker.AsyncMock()
    mock_ha.get_stale_check_data.return_value = {"device_registry": [{"id": "dev-1"}]}
    mocker.patch("zigporter.commands.stale.HAClient", return_value=mock_ha)
    mocker.patch("asyncio.sleep")

    result = await _do_remove_device("http://ha.test", "token", False, _DEVICE)

    assert result is False


async def test_do_remove_device_unknown_command_zha_fallback(mocker):
    mock_ha = mocker.AsyncMock()
    mock_ha.remove_device.side_effect = RuntimeError("unknown_command")
    mock_ha.get_stale_check_data.return_value = {"device_registry": []}
    mocker.patch("zigporter.commands.stale.HAClient", return_value=mock_ha)
    mocker.patch("asyncio.sleep")

    result = await _do_remove_device("http://ha.test", "token", False, _DEVICE)

    mock_ha.remove_zha_device.assert_called_once_with("00:11:22:33:44:55:66:77")
    assert result is True


async def test_do_remove_device_unknown_command_no_zha_ieee(mocker):
    mock_ha = mocker.AsyncMock()
    mock_ha.remove_device.side_effect = RuntimeError("unknown_command")
    mocker.patch("zigporter.commands.stale.HAClient", return_value=mock_ha)

    result = await _do_remove_device("http://ha.test", "token", False, _DEVICE_NON_ZHA)

    mock_ha.remove_zha_device.assert_not_called()
    assert result is False


async def test_do_remove_device_other_error_reraises(mocker):
    mock_ha = mocker.AsyncMock()
    mock_ha.remove_device.side_effect = RuntimeError("server_error: boom")
    mocker.patch("zigporter.commands.stale.HAClient", return_value=mock_ha)

    with pytest.raises(RuntimeError, match="server_error"):
        await _do_remove_device("http://ha.test", "token", False, _DEVICE)


# ---------------------------------------------------------------------------
# _handle_remove
# ---------------------------------------------------------------------------


def _device_fixture():
    return {"device_id": "dev-1", "name": "Test Bulb", "identifiers": []}


def test_handle_remove_user_declines(mocker, tmp_path):
    mocker.patch("questionary.confirm", return_value=MagicMock(ask=MagicMock(return_value=False)))
    mock_run = mocker.patch("zigporter.commands.stale.asyncio.run")
    state = StaleState()
    removed_ids: set = set()

    _handle_remove(_device_fixture(), state, tmp_path / "s.json", removed_ids, "url", "tok", False)

    mock_run.assert_not_called()
    assert "dev-1" not in removed_ids


def test_handle_remove_success(mocker, tmp_path):
    mocker.patch("questionary.confirm", return_value=MagicMock(ask=MagicMock(return_value=True)))
    mocker.patch(
        "zigporter.commands.stale.asyncio.run", side_effect=lambda coro: coro.close() or True
    )
    state = StaleState()
    removed_ids: set = set()

    _handle_remove(_device_fixture(), state, tmp_path / "s.json", removed_ids, "url", "tok", False)

    assert "dev-1" in removed_ids


def test_handle_remove_still_present(mocker, tmp_path, capsys):
    mocker.patch("questionary.confirm", return_value=MagicMock(ask=MagicMock(return_value=True)))
    mocker.patch(
        "zigporter.commands.stale.asyncio.run", side_effect=lambda coro: coro.close() or False
    )
    mocker.patch("zigporter.commands.stale._do_remove_device")
    state = StaleState()
    removed_ids: set = set()

    _handle_remove(_device_fixture(), state, tmp_path / "s.json", removed_ids, "url", "tok", False)

    assert "dev-1" not in removed_ids


def test_handle_remove_exception(mocker, tmp_path, capsys):
    mocker.patch("questionary.confirm", return_value=MagicMock(ask=MagicMock(return_value=True)))

    def _raise(coro):
        if hasattr(coro, "close"):
            coro.close()
        raise RuntimeError("boom")

    mocker.patch("zigporter.commands.stale.asyncio.run", side_effect=_raise)
    mocker.patch("zigporter.commands.stale._do_remove_device")
    state = StaleState()
    removed_ids: set = set()

    _handle_remove(_device_fixture(), state, tmp_path / "s.json", removed_ids, "url", "tok", False)

    assert "dev-1" not in removed_ids


# ---------------------------------------------------------------------------
# _handle_mark_stale / _handle_ignore / _handle_clear
# ---------------------------------------------------------------------------


def test_handle_mark_stale_with_note(mocker, tmp_path):
    mocker.patch(
        "questionary.text", return_value=MagicMock(ask=MagicMock(return_value="check later"))
    )
    state = StaleState()
    device = {"device_id": "dev-1", "name": "Bulb"}

    _handle_mark_stale(device, state, tmp_path / "s.json")

    assert state.devices["dev-1"].status == StaleDeviceStatus.STALE
    assert state.devices["dev-1"].note == "check later"


def test_handle_mark_stale_empty_note_stored_as_none(mocker, tmp_path):
    mocker.patch("questionary.text", return_value=MagicMock(ask=MagicMock(return_value="")))
    state = StaleState()
    device = {"device_id": "dev-1", "name": "Bulb"}

    _handle_mark_stale(device, state, tmp_path / "s.json")

    assert state.devices["dev-1"].note is None


def test_handle_ignore(tmp_path):
    state = StaleState()
    device = {"device_id": "dev-1", "name": "Bulb"}

    _handle_ignore(device, state, tmp_path / "s.json")

    assert state.devices["dev-1"].status == StaleDeviceStatus.IGNORED


def test_handle_clear(tmp_path):
    state = StaleState()
    mark_stale(state, "dev-1", "Bulb", note="old note")
    device = {"device_id": "dev-1", "name": "Bulb"}

    _handle_clear(device, state, tmp_path / "s.json")

    assert "dev-1" not in state.devices


# ---------------------------------------------------------------------------
# _handle_suppress
# ---------------------------------------------------------------------------


def test_handle_suppress_sets_suppressed_status(tmp_path):
    state = StaleState()
    device = {"device_id": "dev-1", "name": "Ghost Device"}
    removed_ids: set = set()

    _handle_suppress(device, state, tmp_path / "s.json", removed_ids)

    assert state.devices["dev-1"].status == StaleDeviceStatus.SUPPRESSED
    assert "dev-1" in removed_ids


def test_handle_suppress_adds_to_removed_ids(tmp_path):
    """Suppress must add the device to removed_ids so it vanishes from the current session."""
    state = StaleState()
    device = {"device_id": "dev-42", "name": "Phantom"}
    removed_ids: set = set()

    _handle_suppress(device, state, tmp_path / "s.json", removed_ids)

    assert "dev-42" in removed_ids


def test_handle_suppress_persists_to_disk(tmp_path):
    state = StaleState()
    device = {"device_id": "dev-1", "name": "Ghost"}
    removed_ids: set = set()
    state_path = tmp_path / "s.json"

    _handle_suppress(device, state, state_path, removed_ids)

    from zigporter.stale_state import load_stale_state

    loaded = load_stale_state(state_path)
    assert loaded.devices["dev-1"].status == StaleDeviceStatus.SUPPRESSED


def test_handle_suppress_clears_existing_note(tmp_path):
    state = StaleState()
    mark_stale(state, "dev-1", "Ghost", note="investigate")
    device = {"device_id": "dev-1", "name": "Ghost"}
    removed_ids: set = set()

    _handle_suppress(device, state, tmp_path / "s.json", removed_ids)

    assert state.devices["dev-1"].note is None


# ---------------------------------------------------------------------------
# _show_device_detail
# ---------------------------------------------------------------------------


def _detail_device(entity_ids=None, area_name="Kitchen"):
    ids = entity_ids or ["light.bulb"]
    return {
        "device_id": "dev-1",
        "name": "Test Bulb",
        "area_name": area_name,
        "integration": "zha",
        "entity_ids": ids,
        "state_map": {eid: "unavailable" for eid in ids},
        "identifiers": [],
    }


def test_show_device_detail_action_stale(mocker, tmp_path):
    mocker.patch("questionary.select", return_value=MagicMock(ask=MagicMock(return_value="stale")))
    mock_stale = mocker.patch("zigporter.commands.stale._handle_mark_stale")
    state = StaleState()

    _show_device_detail(_detail_device(), state, tmp_path / "s.json", set(), "url", "tok", False)

    mock_stale.assert_called_once()


def test_show_device_detail_action_ignore(mocker, tmp_path):
    mocker.patch("questionary.select", return_value=MagicMock(ask=MagicMock(return_value="ignore")))
    mock_ignore = mocker.patch("zigporter.commands.stale._handle_ignore")
    state = StaleState()

    _show_device_detail(_detail_device(), state, tmp_path / "s.json", set(), "url", "tok", False)

    mock_ignore.assert_called_once()


def test_show_device_detail_action_remove(mocker, tmp_path):
    mocker.patch("questionary.select", return_value=MagicMock(ask=MagicMock(return_value="remove")))
    mock_remove = mocker.patch("zigporter.commands.stale._handle_remove")
    state = StaleState()

    _show_device_detail(_detail_device(), state, tmp_path / "s.json", set(), "url", "tok", False)

    mock_remove.assert_called_once()


def test_show_device_detail_action_suppress(mocker, tmp_path):
    mocker.patch(
        "questionary.select", return_value=MagicMock(ask=MagicMock(return_value="suppress"))
    )
    mock_suppress = mocker.patch("zigporter.commands.stale._handle_suppress")
    state = StaleState()

    _show_device_detail(_detail_device(), state, tmp_path / "s.json", set(), "url", "tok", False)

    mock_suppress.assert_called_once()


def test_show_device_detail_suppress_choice_always_present(mocker, tmp_path):
    """'Suppress' must appear regardless of whether the device has an existing entry."""
    choices_seen = []

    def capture_select(question, choices, **kwargs):
        choices_seen.extend(c.value for c in choices if isinstance(c, questionary.Choice))
        return MagicMock(ask=MagicMock(return_value="back"))

    mocker.patch("questionary.select", side_effect=capture_select)
    state = StaleState()

    _show_device_detail(_detail_device(), state, tmp_path / "s.json", set(), "url", "tok", False)
    assert "suppress" in choices_seen


def test_show_device_detail_action_clear_only_when_entry_exists(mocker, tmp_path):
    """Clear option appears only when device already has a state entry."""
    choices_seen = []

    def capture_select(question, choices, **kwargs):
        choices_seen.extend(c.value for c in choices if isinstance(c, questionary.Choice))
        return MagicMock(ask=MagicMock(return_value="back"))

    mocker.patch("questionary.select", side_effect=capture_select)
    state = StaleState()

    # No entry → no "clear" choice
    _show_device_detail(_detail_device(), state, tmp_path / "s.json", set(), "url", "tok", False)
    assert "clear" not in choices_seen

    choices_seen.clear()
    mark_stale(state, "dev-1", "Test Bulb")

    # Entry present → "clear" choice added
    _show_device_detail(_detail_device(), state, tmp_path / "s.json", set(), "url", "tok", False)
    assert "clear" in choices_seen


def test_show_device_detail_action_back_is_noop(mocker, tmp_path):
    mocker.patch("questionary.select", return_value=MagicMock(ask=MagicMock(return_value="back")))
    mock_remove = mocker.patch("zigporter.commands.stale._handle_remove")
    mock_stale = mocker.patch("zigporter.commands.stale._handle_mark_stale")
    state = StaleState()

    _show_device_detail(_detail_device(), state, tmp_path / "s.json", set(), "url", "tok", False)

    mock_remove.assert_not_called()
    mock_stale.assert_not_called()


def test_show_device_detail_no_entities(mocker, tmp_path, capsys):
    mocker.patch("questionary.select", return_value=MagicMock(ask=MagicMock(return_value="back")))
    state = StaleState()
    device = _detail_device(entity_ids=[])
    device["area_name"] = ""

    _show_device_detail(device, state, tmp_path / "s.json", set(), "url", "tok", False)
    # No crash — "(no entities)" path exercised


def test_show_device_detail_truncates_entities(mocker, tmp_path):
    mocker.patch("questionary.select", return_value=MagicMock(ask=MagicMock(return_value="back")))
    state = StaleState()
    ids = [f"light.bulb_{i}" for i in range(8)]
    device = _detail_device(entity_ids=ids)

    _show_device_detail(device, state, tmp_path / "s.json", set(), "url", "tok", False)
    # No crash — truncation (> 5 entities) path exercised


def test_show_device_detail_shows_note(mocker, tmp_path):
    mocker.patch("questionary.select", return_value=MagicMock(ask=MagicMock(return_value="back")))
    state = StaleState()
    mark_stale(state, "dev-1", "Test Bulb", note="replace soon")

    _show_device_detail(_detail_device(), state, tmp_path / "s.json", set(), "url", "tok", False)
    # No crash — note display path exercised


# ---------------------------------------------------------------------------
# stale_command
# ---------------------------------------------------------------------------


def _offline_device():
    return {
        "device_id": "dev-1",
        "name": "Old Bulb",
        "area_name": "Bedroom",
        "integration": "zha",
        "entity_ids": ["light.old_bulb"],
        "state_map": {"light.old_bulb": "unavailable"},
        "identifiers": [],
    }


async def _fake_fetch_one(*_args):
    return [_offline_device()]


async def _fake_fetch_empty(*_args):
    return []


def test_stale_command_connection_error(mocker, tmp_path):
    mocker.patch(
        "zigporter.commands.stale._fetch_offline_devices",
        side_effect=RuntimeError("cannot connect"),
    )

    stale_command("url", "tok", False, state_path=tmp_path / "s.json")
    # No crash; error message printed via Rich (not captured in capsys easily)


def test_stale_command_no_offline_devices(mocker, tmp_path):
    mocker.patch(
        "zigporter.commands.stale._fetch_offline_devices",
        side_effect=_fake_fetch_empty,
    )

    stale_command("url", "tok", False, state_path=tmp_path / "s.json")
    # Exits early — no questionary interaction


def test_stale_command_user_selects_done(mocker, tmp_path):
    mocker.patch(
        "zigporter.commands.stale._fetch_offline_devices",
        side_effect=_fake_fetch_one,
    )
    mocker.patch("questionary.select", return_value=MagicMock(ask=MagicMock(return_value=_DONE)))

    stale_command("url", "tok", False, state_path=tmp_path / "s.json")
    # Exits loop cleanly on Done sentinel


def test_stale_command_all_devices_removed(mocker, tmp_path):
    mocker.patch(
        "zigporter.commands.stale._fetch_offline_devices",
        side_effect=_fake_fetch_one,
    )

    def fake_show_detail(device, state, state_path, removed_ids, *_args):
        removed_ids.add(device["device_id"])

    mocker.patch("zigporter.commands.stale._show_device_detail", side_effect=fake_show_detail)
    mocker.patch(
        "questionary.select", return_value=MagicMock(ask=MagicMock(return_value=_offline_device()))
    )

    stale_command("url", "tok", False, state_path=tmp_path / "s.json")
    # Loop exits via "All offline devices have been handled." branch


def test_stale_command_records_first_seen(mocker, tmp_path):
    mocker.patch(
        "zigporter.commands.stale._fetch_offline_devices",
        side_effect=_fake_fetch_one,
    )
    mocker.patch("questionary.select", return_value=MagicMock(ask=MagicMock(return_value=_DONE)))
    state_path = tmp_path / "s.json"

    stale_command("url", "tok", False, state_path=state_path)

    from zigporter.stale_state import load_stale_state

    state = load_stale_state(state_path)
    assert "dev-1" in state.devices


def test_stale_command_prunes_resolved_entries(mocker, tmp_path):
    """Entries in stale.json whose device is no longer offline should be pruned."""
    mocker.patch(
        "zigporter.commands.stale._fetch_offline_devices",
        side_effect=_fake_fetch_one,
    )
    mocker.patch("questionary.select", return_value=MagicMock(ask=MagicMock(return_value=_DONE)))
    state_path = tmp_path / "s.json"

    # Pre-populate state with a device that is NOT in the offline list
    from zigporter.stale_state import load_stale_state, save_stale_state

    pre_state = StaleState()
    mark_stale(pre_state, "ghost-id", "Ghost Device")
    save_stale_state(pre_state, state_path)

    stale_command("url", "tok", False, state_path=state_path)

    state = load_stale_state(state_path)
    assert "ghost-id" not in state.devices


def test_stale_command_suppressed_devices_hidden_from_picker(mocker, tmp_path):
    """Suppressed devices must not appear in the picker and must not cause 'all handled' early."""
    mocker.patch(
        "zigporter.commands.stale._fetch_offline_devices",
        side_effect=_fake_fetch_one,
    )
    mocker.patch("questionary.select", return_value=MagicMock(ask=MagicMock(return_value=_DONE)))
    state_path = tmp_path / "s.json"

    # Pre-suppress dev-1
    from zigporter.stale_state import save_stale_state

    pre_state = StaleState()
    mark_suppressed(pre_state, "dev-1", "Old Bulb")
    save_stale_state(pre_state, state_path)

    stale_command("url", "tok", False, state_path=state_path)
    # questionary.select should NOT have been called (visible list is empty → handled message)
    # The command completes without error


def test_stale_command_suppressed_count_does_not_call_picker(mocker, tmp_path):
    """When all offline devices are suppressed, the picker is never shown."""
    mocker.patch(
        "zigporter.commands.stale._fetch_offline_devices",
        side_effect=_fake_fetch_one,
    )
    mock_select = mocker.patch(
        "questionary.select", return_value=MagicMock(ask=MagicMock(return_value=_DONE))
    )
    state_path = tmp_path / "s.json"

    pre_state = StaleState()
    mark_suppressed(pre_state, "dev-1", "Old Bulb")
    from zigporter.stale_state import save_stale_state

    save_stale_state(pre_state, state_path)

    stale_command("url", "tok", False, state_path=state_path)

    mock_select.assert_not_called()


# ---------------------------------------------------------------------------
# _match_offline
# ---------------------------------------------------------------------------


def test_match_offline_by_name_partial():
    from zigporter.commands.stale import _match_offline

    offline = [_offline_device(), {**_offline_device(), "device_id": "dev-2", "name": "New Lamp"}]
    assert _match_offline("Old", offline) == [offline[0]]


def test_match_offline_by_name_case_insensitive():
    from zigporter.commands.stale import _match_offline

    offline = [_offline_device()]
    assert _match_offline("old bulb", offline) == [offline[0]]


def test_match_offline_by_device_id_exact():
    from zigporter.commands.stale import _match_offline

    offline = [_offline_device()]
    assert _match_offline("dev-1", offline) == [offline[0]]


def test_match_offline_no_match():
    from zigporter.commands.stale import _match_offline

    offline = [_offline_device()]
    assert _match_offline("Nonexistent", offline) == []


# ---------------------------------------------------------------------------
# stale_command — headless action path
# ---------------------------------------------------------------------------


def test_stale_command_action_without_device_prints_error(mocker, tmp_path):
    """--action without a device argument should print an error and not fetch HA."""
    mock_fetch = mocker.patch(
        "zigporter.commands.stale._fetch_offline_devices",
        side_effect=_fake_fetch_one,
    )
    stale_command("url", "tok", False, state_path=tmp_path / "s.json", action="ignore")
    mock_fetch.assert_not_called()


def test_stale_command_invalid_action_prints_error(mocker, tmp_path):
    """Unknown --action value should print an error and not fetch HA."""
    mock_fetch = mocker.patch(
        "zigporter.commands.stale._fetch_offline_devices",
        side_effect=_fake_fetch_one,
    )
    stale_command(
        "url", "tok", False, state_path=tmp_path / "s.json", device="Old Bulb", action="nuke"
    )
    mock_fetch.assert_not_called()


def test_stale_command_device_not_found_prints_error(mocker, tmp_path):
    """Device arg that matches nothing should print an error without showing picker."""
    mocker.patch(
        "zigporter.commands.stale._fetch_offline_devices",
        side_effect=_fake_fetch_one,
    )
    mock_select = mocker.patch("questionary.select")

    stale_command("url", "tok", False, state_path=tmp_path / "s.json", device="Phantom Lamp")

    mock_select.assert_not_called()


def test_stale_command_headless_action_ignore(mocker, tmp_path):
    """device + action=ignore marks the device as ignored without picker."""
    mocker.patch(
        "zigporter.commands.stale._fetch_offline_devices",
        side_effect=_fake_fetch_one,
    )
    mock_select = mocker.patch("questionary.select")
    state_path = tmp_path / "s.json"

    stale_command("url", "tok", False, state_path=state_path, device="Old Bulb", action="ignore")

    mock_select.assert_not_called()
    from zigporter.stale_state import load_stale_state

    state = load_stale_state(state_path)
    assert state.devices["dev-1"].status == StaleDeviceStatus.IGNORED


def test_stale_command_headless_action_suppress(mocker, tmp_path):
    """device + action=suppress marks the device as suppressed without picker."""
    mocker.patch(
        "zigporter.commands.stale._fetch_offline_devices",
        side_effect=_fake_fetch_one,
    )
    mocker.patch("questionary.select")
    state_path = tmp_path / "s.json"

    stale_command("url", "tok", False, state_path=state_path, device="dev-1", action="suppress")

    from zigporter.stale_state import load_stale_state

    state = load_stale_state(state_path)
    assert state.devices["dev-1"].status == StaleDeviceStatus.SUPPRESSED


def test_stale_command_headless_action_mark_stale_with_note(mocker, tmp_path):
    """device + action=mark-stale saves the note without prompting."""
    mocker.patch(
        "zigporter.commands.stale._fetch_offline_devices",
        side_effect=_fake_fetch_one,
    )
    mock_text = mocker.patch("questionary.text")
    state_path = tmp_path / "s.json"

    stale_command(
        "url",
        "tok",
        False,
        state_path=state_path,
        device="Old Bulb",
        action="mark-stale",
        note="replace next week",
    )

    mock_text.assert_not_called()
    from zigporter.stale_state import load_stale_state

    state = load_stale_state(state_path)
    assert state.devices["dev-1"].status == StaleDeviceStatus.STALE
    assert state.devices["dev-1"].note == "replace next week"


def test_stale_command_headless_action_clear(mocker, tmp_path):
    """device + action=clear removes the device's stale status."""
    mocker.patch(
        "zigporter.commands.stale._fetch_offline_devices",
        side_effect=_fake_fetch_one,
    )
    state_path = tmp_path / "s.json"
    pre_state = StaleState()
    mark_stale(pre_state, "dev-1", "Old Bulb", note="old note")
    from zigporter.stale_state import save_stale_state

    save_stale_state(pre_state, state_path)

    stale_command("url", "tok", False, state_path=state_path, device="Old Bulb", action="clear")

    from zigporter.stale_state import load_stale_state

    state = load_stale_state(state_path)
    assert "dev-1" not in state.devices


def test_stale_command_device_arg_skips_picker(mocker, tmp_path):
    """Device arg without action calls _show_device_detail directly, skipping the outer picker."""
    mocker.patch(
        "zigporter.commands.stale._fetch_offline_devices",
        side_effect=_fake_fetch_one,
    )
    mock_select = mocker.patch("questionary.select")
    mock_detail = mocker.patch("zigporter.commands.stale._show_device_detail")
    state_path = tmp_path / "s.json"

    stale_command("url", "tok", False, state_path=state_path, device="Old Bulb")

    mock_select.assert_not_called()
    mock_detail.assert_called_once()


def test_stale_command_headless_action_remove_success(mocker, tmp_path):
    """device + action=remove removes the device and clears its state entry."""
    mocker.patch(
        "zigporter.commands.stale._fetch_offline_devices",
        side_effect=_fake_fetch_one,
    )
    from unittest.mock import AsyncMock

    mocker.patch(
        "zigporter.commands.stale._do_remove_device",
        new=AsyncMock(return_value=True),
    )
    state_path = tmp_path / "s.json"

    stale_command("url", "tok", False, state_path=state_path, device="Old Bulb", action="remove")

    from zigporter.stale_state import load_stale_state

    state = load_stale_state(state_path)
    assert "dev-1" not in state.devices


def test_stale_command_headless_action_remove_still_present(mocker, tmp_path):
    """device + action=remove when device remains in registry prints a warning."""
    mocker.patch(
        "zigporter.commands.stale._fetch_offline_devices",
        side_effect=_fake_fetch_one,
    )
    from unittest.mock import AsyncMock

    mocker.patch(
        "zigporter.commands.stale._do_remove_device",
        new=AsyncMock(return_value=False),
    )
    state_path = tmp_path / "s.json"

    stale_command("url", "tok", False, state_path=state_path, device="Old Bulb", action="remove")
    # No crash — still-present warning path exercised


def test_stale_command_headless_action_remove_exception(mocker, tmp_path):
    """device + action=remove with a connection error prints the error and returns."""
    mocker.patch(
        "zigporter.commands.stale._fetch_offline_devices",
        side_effect=_fake_fetch_one,
    )
    from unittest.mock import AsyncMock

    mocker.patch(
        "zigporter.commands.stale._do_remove_device",
        new=AsyncMock(side_effect=RuntimeError("conn failed")),
    )
    state_path = tmp_path / "s.json"

    stale_command("url", "tok", False, state_path=state_path, device="Old Bulb", action="remove")
    # No crash — exception path exercised


def test_stale_command_headless_ambiguous_device(mocker, tmp_path):
    """device arg that matches multiple offline devices prints an error without executing."""

    async def _fake_fetch_two(*_args):
        return [
            _offline_device(),
            {**_offline_device(), "device_id": "dev-2", "name": "Old Sensor"},
        ]

    mocker.patch(
        "zigporter.commands.stale._fetch_offline_devices",
        side_effect=_fake_fetch_two,
    )
    mock_select = mocker.patch("questionary.select")
    state_path = tmp_path / "s.json"

    stale_command("url", "tok", False, state_path=state_path, device="Old")

    mock_select.assert_not_called()


def test_stale_command_prune_plural_message(mocker, tmp_path, capsys):
    """Pruning multiple resolved entries uses plural wording."""

    async def _fake_fetch_one_dev(*_args):
        return [_offline_device()]

    mocker.patch(
        "zigporter.commands.stale._fetch_offline_devices",
        side_effect=_fake_fetch_one_dev,
    )
    mocker.patch("questionary.select", return_value=MagicMock(ask=MagicMock(return_value=_DONE)))
    state_path = tmp_path / "s.json"

    from zigporter.stale_state import save_stale_state

    pre_state = StaleState()
    mark_stale(pre_state, "ghost-1", "Ghost One")
    mark_stale(pre_state, "ghost-2", "Ghost Two")
    save_stale_state(pre_state, state_path)

    stale_command("url", "tok", False, state_path=state_path)

    from zigporter.stale_state import load_stale_state

    state = load_stale_state(state_path)
    assert "ghost-1" not in state.devices
    assert "ghost-2" not in state.devices


# ---------------------------------------------------------------------------
# dependents shown before removal
# ---------------------------------------------------------------------------


def test_show_dependents_lists_references(mocker):
    mocker.patch(
        "zigporter.commands.stale._fetch_dependents",
        new=AsyncMock(return_value=["Automation: Morning", "Scene: Evening"]),
    )
    con = mocker.patch("zigporter.commands.stale.console")

    n = _real_show_dependents(_device_fixture(), "url", "tok", False)

    assert n == 2
    printed = " ".join(str(c.args[0]) for c in con.print.call_args_list)
    assert "2 reference(s) will break" in printed
    assert "Automation: Morning" in printed
    assert "Scene: Evening" in printed
    assert "YAML" in printed


def test_show_dependents_none_found(mocker):
    mocker.patch("zigporter.commands.stale._fetch_dependents", new=AsyncMock(return_value=[]))
    con = mocker.patch("zigporter.commands.stale.console")

    n = _real_show_dependents(_device_fixture(), "url", "tok", False)

    assert n == 0
    printed = " ".join(str(c.args[0]) for c in con.print.call_args_list)
    assert "No automations, scripts, scenes or dashboards reference" in printed


def test_show_dependents_lookup_failure_does_not_block(mocker):
    mocker.patch(
        "zigporter.commands.stale._fetch_dependents",
        new=AsyncMock(side_effect=RuntimeError("ws down")),
    )
    con = mocker.patch("zigporter.commands.stale.console")

    n = _real_show_dependents(_device_fixture(), "url", "tok", False)

    assert n == 0
    printed = " ".join(str(c.args[0]) for c in con.print.call_args_list)
    assert "Could not check references" in printed


async def test_fetch_dependents_uses_inspect_data(mocker):
    all_data = {"marker": True}
    mocker.patch("zigporter.commands.stale.fetch_all_data", new=AsyncMock(return_value=all_data))
    build = mocker.patch("zigporter.commands.stale.build_deps", return_value="deps")
    describe = mocker.patch(
        "zigporter.commands.stale.describe_dependents", return_value=["Script: Goodnight"]
    )

    lines = await _fetch_dependents("url", "tok", False, "dev-1")

    build.assert_called_once_with("dev-1", all_data)
    describe.assert_called_once_with("deps")
    assert lines == ["Script: Goodnight"]


async def test_fetch_dependents_unknown_device_returns_empty(mocker):
    mocker.patch("zigporter.commands.stale.fetch_all_data", new=AsyncMock(return_value={}))
    mocker.patch("zigporter.commands.stale.build_deps", return_value=None)

    assert await _fetch_dependents("url", "tok", False, "gone") == []


def test_handle_remove_confirm_mentions_references(mocker, tmp_path, _no_dependents_lookup):
    _no_dependents_lookup.return_value = 3
    confirm = mocker.patch(
        "questionary.confirm", return_value=MagicMock(ask=MagicMock(return_value=False))
    )
    mock_run = mocker.patch("zigporter.commands.stale.asyncio.run")

    _handle_remove(_device_fixture(), StaleState(), tmp_path / "s.json", set(), "url", "tok", False)

    assert "3 reference(s) will break" in confirm.call_args.args[0]
    mock_run.assert_not_called()


def test_handle_remove_confirm_has_no_reference_text_when_none(
    mocker, tmp_path, _no_dependents_lookup
):
    confirm = mocker.patch(
        "questionary.confirm", return_value=MagicMock(ask=MagicMock(return_value=False))
    )

    _handle_remove(_device_fixture(), StaleState(), tmp_path / "s.json", set(), "url", "tok", False)

    assert "reference" not in confirm.call_args.args[0]


def test_headless_remove_shows_dependents_first(mocker, tmp_path, _no_dependents_lookup):
    mocker.patch("zigporter.commands.stale._fetch_offline_devices", side_effect=_fake_fetch_one)
    mocker.patch("zigporter.commands.stale._do_remove_device", new=AsyncMock(return_value=True))

    stale_command(
        "url", "tok", False, state_path=tmp_path / "s.json", device="Old Bulb", action="remove"
    )

    _no_dependents_lookup.assert_called_once()


# ---------------------------------------------------------------------------
# offline duration
# ---------------------------------------------------------------------------

_NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)


def _t(days_ago: float) -> datetime:
    return _NOW - timedelta(days=days_ago)


def test_parse_offline_for_units():
    assert parse_offline_for("12h") == timedelta(hours=12)
    assert parse_offline_for("14d") == timedelta(days=14)
    assert parse_offline_for("2w") == timedelta(weeks=2)
    assert parse_offline_for(" 3D ") == timedelta(days=3)


@pytest.mark.parametrize("bad", ["", "14", "d", "1.5d", "-2d", "2 weeks", "14m"])
def test_parse_offline_for_rejects_bad_input(bad):
    with pytest.raises(ValueError, match="Invalid duration"):
        parse_offline_for(bad)


def test_compute_since_exact_when_history_shows_going_offline():
    history = {"sensor.a": [(_t(9), "21"), (_t(5), "unavailable")]}

    assert compute_offline_since(history, ["sensor.a"]) == (_t(5), True)


def test_compute_since_is_lower_bound_when_offline_from_start_of_history():
    history = {"sensor.a": [(_t(9), "unavailable")]}

    assert compute_offline_since(history, ["sensor.a"]) == (_t(9), False)


def test_compute_since_uses_start_of_trailing_offline_run():
    history = {
        "sensor.a": [
            (_t(9), "unavailable"),
            (_t(7), "20"),
            (_t(6), "unavailable"),
            (_t(4), "unknown"),
        ]
    }

    assert compute_offline_since(history, ["sensor.a"]) == (_t(6), True)


def test_compute_since_device_is_offline_when_the_last_entity_dropped():
    history = {
        "sensor.a": [(_t(9), "1"), (_t(8), "unavailable")],
        "sensor.b": [(_t(9), "1"), (_t(3), "unavailable")],
    }

    assert compute_offline_since(history, ["sensor.a", "sensor.b"]) == (_t(3), True)


def test_compute_since_exact_beats_lower_bound_from_other_entity():
    history = {
        "sensor.a": [(_t(9), "unavailable")],
        "sensor.b": [(_t(9), "1"), (_t(2), "unavailable")],
    }

    assert compute_offline_since(history, ["sensor.a", "sensor.b"]) == (_t(2), True)


def test_compute_since_unknown_without_history():
    assert compute_offline_since({}, ["sensor.a"]) == (None, False)
    assert compute_offline_since({"sensor.a": []}, ["sensor.a"]) == (None, False)
    assert compute_offline_since({}, []) == (None, False)


def test_compute_since_ignores_entity_that_history_says_is_online():
    history = {"sensor.a": [(_t(5), "unavailable"), (_t(1), "20")]}

    assert compute_offline_since(history, ["sensor.a"]) == (None, False)


def test_resolve_since_exact_is_kept():
    assert resolve_offline_since(_t(3), True, _t(30)) == (_t(3), True)


def test_resolve_since_earlier_first_seen_extends_lower_bound():
    assert resolve_offline_since(_t(9), False, _t(30)) == (_t(30), False)


def test_resolve_since_later_first_seen_is_ignored():
    assert resolve_offline_since(_t(9), False, _t(1)) == (_t(9), False)


def test_resolve_since_only_first_seen_available():
    assert resolve_offline_since(None, False, _t(2)) == (_t(2), False)


def test_resolve_since_nothing_known():
    assert resolve_offline_since(None, False, None) == (None, False)


@pytest.mark.parametrize(
    ("since", "exact", "expected"),
    [
        (None, False, ""),
        (_NOW - timedelta(days=3, hours=5), True, "3d"),
        (_NOW - timedelta(days=9), False, "9d+"),
        (_NOW - timedelta(hours=5), True, "5h"),
        (_NOW - timedelta(hours=5), False, "5h+"),
        (_NOW - timedelta(minutes=20), True, "<1h"),
        (_NOW - timedelta(minutes=20), False, "?"),
    ],
)
def test_format_offline_duration(since, exact, expected):
    assert format_offline_duration(since, exact, _NOW) == expected


def test_filter_offline_for_keeps_known_long_offline_devices():
    offline = [
        {"name": "exact-long", "offline_since": _t(20), "offline_exact": True},
        {"name": "bound-long", "offline_since": _t(15), "offline_exact": False},
        {"name": "short", "offline_since": _t(3), "offline_exact": True},
        {"name": "bound-short", "offline_since": _t(9), "offline_exact": False},
        {"name": "unknown", "offline_since": None, "offline_exact": False},
        {"name": "missing-key"},
    ]

    kept, skipped = filter_offline_for(offline, timedelta(days=14), _NOW)

    assert [d["name"] for d in kept] == ["exact-long", "bound-long"]
    assert skipped == 4


async def test_fetch_offline_devices_attaches_history_durations(mocker):
    from zigporter.commands.stale import _fetch_offline_devices

    mock_ha = mocker.AsyncMock()
    mock_ha.get_stale_check_data.return_value = {
        "device_registry": [{"id": "d1", "name": "Bulb", "identifiers": [["zha", "x"]]}],
        "entity_registry": [{"entity_id": "light.bulb", "device_id": "d1", "disabled_by": None}],
        "area_registry": [],
    }
    mock_ha.get_states.return_value = [{"entity_id": "light.bulb", "state": "unavailable"}]
    mock_ha.get_entity_history.return_value = {
        "light.bulb": [(_t(8), "on"), (_t(4), "unavailable")]
    }
    mocker.patch("zigporter.commands.stale.HAClient", return_value=mock_ha)

    offline = await _fetch_offline_devices("url", "tok", False)

    assert offline[0]["offline_since"] == _t(4)
    assert offline[0]["offline_exact"] is True
    assert mock_ha.get_entity_history.call_args.args[0] == ["light.bulb"]


async def test_fetch_offline_devices_survives_missing_recorder(mocker):
    from zigporter.commands.stale import _fetch_offline_devices

    mock_ha = mocker.AsyncMock()
    mock_ha.get_stale_check_data.return_value = {
        "device_registry": [{"id": "d1", "name": "Bulb", "identifiers": [["zha", "x"]]}],
        "entity_registry": [{"entity_id": "light.bulb", "device_id": "d1", "disabled_by": None}],
        "area_registry": [],
    }
    mock_ha.get_states.return_value = [{"entity_id": "light.bulb", "state": "unavailable"}]
    mock_ha.get_entity_history.side_effect = RuntimeError("unknown_command")
    mocker.patch("zigporter.commands.stale.HAClient", return_value=mock_ha)

    offline = await _fetch_offline_devices("url", "tok", False)

    assert offline[0]["offline_since"] is None
    assert offline[0]["offline_exact"] is False


async def test_fetch_offline_devices_ghost_device_skips_history_call(mocker):
    from zigporter.commands.stale import _fetch_offline_devices

    mock_ha = mocker.AsyncMock()
    mock_ha.get_stale_check_data.return_value = {
        "device_registry": [{"id": "d1", "name": "Ghost", "identifiers": [["zha", "x"]]}],
        "entity_registry": [],
        "area_registry": [],
    }
    mock_ha.get_states.return_value = []
    mocker.patch("zigporter.commands.stale.HAClient", return_value=mock_ha)

    offline = await _fetch_offline_devices("url", "tok", False)

    mock_ha.get_entity_history.assert_not_called()
    assert offline[0]["offline_since"] is None


def _dev(device_id, name, since, exact):
    return {
        "device_id": device_id,
        "name": name,
        "area_name": "",
        "integration": "zha",
        "identifiers": [],
        "entity_ids": [],
        "state_map": {},
        "offline_since": since,
        "offline_exact": exact,
    }


def test_stale_command_offline_for_filters_and_reports_skipped(mocker, tmp_path):
    long_ago = datetime.now(UTC) - timedelta(days=30)
    recent = datetime.now(UTC) - timedelta(days=2)
    mocker.patch(
        "zigporter.commands.stale._fetch_offline_devices",
        new=AsyncMock(
            return_value=[
                _dev("d-old", "Old Bulb", long_ago, True),
                _dev("d-new", "New Bulb", recent, True),
                _dev("d-unknown", "Mystery", None, False),
            ]
        ),
    )
    con = mocker.patch("zigporter.commands.stale.console")
    shown = mocker.patch("zigporter.commands.stale._show_device_detail")

    stale_command(
        "url", "tok", False, state_path=tmp_path / "s.json", device="Bulb", offline_for="14d"
    )

    printed = " ".join(str(c.args[0]) for c in con.print.call_args_list)
    assert "2 device(s) skipped" in printed
    assert shown.call_args.args[0]["name"] == "Old Bulb"


def test_stale_command_offline_for_nothing_matches(mocker, tmp_path):
    mocker.patch(
        "zigporter.commands.stale._fetch_offline_devices",
        new=AsyncMock(return_value=[_dev("d1", "Bulb", datetime.now(UTC), True)]),
    )
    con = mocker.patch("zigporter.commands.stale.console")
    picker = mocker.patch("questionary.select")

    stale_command("url", "tok", False, state_path=tmp_path / "s.json", offline_for="14d")

    printed = " ".join(str(c.args[0]) for c in con.print.call_args_list)
    assert "No devices known to be offline for 14d" in printed
    picker.assert_not_called()


def test_stale_command_offline_for_invalid_value(mocker, tmp_path):
    fetch = mocker.patch("zigporter.commands.stale._fetch_offline_devices", new=AsyncMock())
    con = mocker.patch("zigporter.commands.stale.console")

    stale_command("url", "tok", False, state_path=tmp_path / "s.json", offline_for="soon")

    assert "Invalid duration" in str(con.print.call_args.args[0])
    fetch.assert_not_called()


def test_stale_command_offline_for_does_not_prune_filtered_devices(mocker, tmp_path):
    """Devices hidden by the filter must keep their saved status."""
    state_path = tmp_path / "s.json"
    state = StaleState()
    mark_stale(state, "d-new", "New Bulb", note="keep me")
    from zigporter.stale_state import load_stale_state, save_stale_state

    save_stale_state(state, state_path)
    mocker.patch(
        "zigporter.commands.stale._fetch_offline_devices",
        new=AsyncMock(
            return_value=[
                _dev("d-old", "Old Bulb", datetime.now(UTC) - timedelta(days=30), True),
                _dev("d-new", "New Bulb", datetime.now(UTC) - timedelta(days=1), True),
            ]
        ),
    )
    mocker.patch("zigporter.commands.stale.console")
    mocker.patch("zigporter.commands.stale._show_device_detail")

    stale_command("url", "tok", False, state_path=state_path, device="Old", offline_for="14d")

    assert load_stale_state(state_path).devices["d-new"].note == "keep me"


def test_picker_row_and_detail_show_duration(mocker):
    from zigporter.commands.stale import _build_picker_choices

    dev = _dev("d1", "Old Bulb", datetime.now(UTC) - timedelta(days=9), False)

    choices = _build_picker_choices([dev], StaleState())
    row = next(c for c in choices if getattr(c, "value", None) is dev).title
    assert "9d+" in row

    con = mocker.patch("zigporter.commands.stale.console")
    mocker.patch("questionary.select", return_value=MagicMock(ask=MagicMock(return_value="back")))
    _show_device_detail(dev, StaleState(), Path("unused"), set(), "url", "tok", False)
    printed = " ".join(str(c.args[0]) for c in con.print.call_args_list)
    assert "Offline for 9d+" in printed
    assert "at least since" in printed


# ---------------------------------------------------------------------------
# --json
# ---------------------------------------------------------------------------


def test_stale_command_json_outputs_devices_with_dependents(mocker, tmp_path, capsys):
    import json

    since = datetime.now(UTC) - timedelta(days=30)
    mocker.patch(
        "zigporter.commands.stale._fetch_offline_devices",
        new=AsyncMock(return_value=[_dev("d1", "Old Bulb", since, True)]),
    )
    mocker.patch(
        "zigporter.commands.stale._fetch_all_dependents",
        new=AsyncMock(return_value={"d1": ["automation: Evening lights"]}),
    )
    picker = mocker.patch("questionary.select")

    stale_command("url", "tok", False, state_path=tmp_path / "s.json", json_output=True)

    rows = json.loads(capsys.readouterr().out)
    assert len(rows) == 1
    assert rows[0]["device_id"] == "d1"
    assert rows[0]["status"] == "new"
    assert rows[0]["offline_since"] == since.isoformat()
    assert rows[0]["offline_exact"] is True
    assert rows[0]["dependents"] == ["automation: Evening lights"]
    picker.assert_not_called()


def test_stale_command_json_respects_offline_for_and_empty_is_array(mocker, tmp_path, capsys):
    import json

    mocker.patch(
        "zigporter.commands.stale._fetch_offline_devices",
        new=AsyncMock(return_value=[_dev("d1", "Bulb", datetime.now(UTC), True)]),
    )
    deps = mocker.patch("zigporter.commands.stale._fetch_all_dependents", new=AsyncMock())

    stale_command(
        "url", "tok", False, state_path=tmp_path / "s.json", json_output=True, offline_for="14d"
    )

    assert json.loads(capsys.readouterr().out) == []
    deps.assert_not_called()


def test_stale_command_json_dependents_null_when_lookup_fails(mocker, tmp_path, capsys):
    import json

    mocker.patch(
        "zigporter.commands.stale._fetch_offline_devices",
        new=AsyncMock(return_value=[_dev("d1", "Bulb", datetime.now(UTC), True)]),
    )
    mocker.patch(
        "zigporter.commands.stale._fetch_all_dependents",
        new=AsyncMock(side_effect=RuntimeError("boom")),
    )

    stale_command("url", "tok", False, state_path=tmp_path / "s.json", json_output=True)

    assert json.loads(capsys.readouterr().out)[0]["dependents"] is None


def test_stale_command_json_rejects_action(mocker, tmp_path):
    import typer

    fetch = mocker.patch("zigporter.commands.stale._fetch_offline_devices", new=AsyncMock())

    with pytest.raises(typer.Exit):
        stale_command(
            "url", "tok", False, state_path=tmp_path / "s.json", json_output=True, device="x"
        )
    fetch.assert_not_called()


def test_stale_command_json_connection_error_exits_nonzero(mocker, tmp_path, capsys):
    import typer

    mocker.patch(
        "zigporter.commands.stale._fetch_offline_devices",
        new=AsyncMock(side_effect=OSError("down")),
    )

    with pytest.raises(typer.Exit):
        stale_command("url", "tok", False, state_path=tmp_path / "s.json", json_output=True)

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "down" in captured.err


# ---------------------------------------------------------------------------
# Decisions stored as HA labels
# ---------------------------------------------------------------------------

LABELS = [
    {"label_id": "l-stale", "name": "zigporter:stale"},
    {"label_id": "l-ign", "name": "zigporter:ignored"},
    {"label_id": "l-other", "name": "Ikea"},
]


def test_label_name():
    assert label_name(StaleDeviceStatus.SUPPRESSED) == "zigporter:suppressed"


def test_label_status_reads_zigporter_label_and_ignores_others():
    assert label_status(["l-other", "l-ign"], LABELS) == StaleDeviceStatus.IGNORED
    assert label_status(["l-other"], LABELS) is None
    assert label_status([], LABELS) is None


def test_detect_offline_devices_carries_labels():
    devices = [{"id": "d1", "name": "Bulb", "identifiers": [["zha", "x"]], "labels": ["l-ign"]}]
    result = detect_offline_devices(devices, [], [], [])
    assert result[0]["labels"] == ["l-ign"]


def _state_with(status, migrated):
    state = StaleState(labels_migrated=migrated)
    mark_stale(state, "d1", "Bulb", note="n")
    state.devices["d1"].status = status
    return state


def test_apply_label_status_label_wins():
    state = _state_with(StaleDeviceStatus.NEW, migrated=True)
    apply_label_status([{"device_id": "d1", "label_status": StaleDeviceStatus.IGNORED}], state)
    assert state.devices["d1"].status == StaleDeviceStatus.IGNORED


def test_apply_label_status_removed_label_resets_once_migrated():
    state = _state_with(StaleDeviceStatus.IGNORED, migrated=True)
    apply_label_status([{"device_id": "d1", "label_status": None}], state)
    assert state.devices["d1"].status == StaleDeviceStatus.NEW
    assert state.devices["d1"].note is None


def test_apply_label_status_keeps_saved_status_before_migration():
    state = _state_with(StaleDeviceStatus.IGNORED, migrated=False)
    apply_label_status([{"device_id": "d1", "label_status": None}], state)
    assert state.devices["d1"].status == StaleDeviceStatus.IGNORED


def _label_client(mocker, labels, registry):
    client = MagicMock()
    client.get_labels = AsyncMock(return_value=labels)
    client.get_device_registry = AsyncMock(return_value=registry)
    client.create_label = AsyncMock(return_value={"label_id": "l-new"})
    client.set_device_labels = AsyncMock()
    mocker.patch("zigporter.commands.stale.HAClient", return_value=client)
    return client


async def test_set_label_status_creates_missing_label_and_keeps_other_labels(mocker):
    real = _real_set_label_status
    client = _label_client(mocker, [LABELS[2]], [{"id": "d1", "labels": ["l-other"]}])

    await real("url", "tok", False, {"d1": StaleDeviceStatus.STALE})

    client.create_label.assert_awaited_once_with(
        "zigporter:stale", color="orange", icon="mdi:alert-circle-outline"
    )
    client.set_device_labels.assert_awaited_once_with("d1", ["l-other", "l-new"])


async def test_set_label_status_replaces_previous_decision(mocker):
    real = _real_set_label_status
    client = _label_client(mocker, LABELS, [{"id": "d1", "labels": ["l-stale", "l-other"]}])

    await real("url", "tok", False, {"d1": StaleDeviceStatus.IGNORED})

    client.create_label.assert_not_awaited()
    client.set_device_labels.assert_awaited_once_with("d1", ["l-other", "l-ign"])


async def test_set_label_status_none_removes_label_and_noops_when_unchanged(mocker):
    real = _real_set_label_status
    client = _label_client(
        mocker,
        LABELS,
        [{"id": "d1", "labels": ["l-ign", "l-other"]}, {"id": "d2", "labels": ["l-other"]}],
    )

    await real("url", "tok", False, {"d1": None, "d2": None, "missing": StaleDeviceStatus.STALE})

    client.set_device_labels.assert_awaited_once_with("d1", ["l-other"])


def test_migrate_to_labels_writes_saved_decisions_once(mocker, _no_label_writes):
    state = StaleState()
    mark_stale(state, "d1", "Bulb")
    mark_stale(state, "d2", "Plug")
    state.devices["d2"].status = StaleDeviceStatus.NEW
    offline = [_dev("d1", "Bulb", None, False), _dev("d2", "Plug", None, False)]

    assert _migrate_to_labels(offline, state, "url", "tok", False) is True

    _no_label_writes.assert_awaited_once_with("url", "tok", False, {"d1": StaleDeviceStatus.STALE})
    assert state.labels_migrated is True
    assert offline[0]["label_status"] == StaleDeviceStatus.STALE

    assert _migrate_to_labels(offline, state, "url", "tok", False) is False
    assert _no_label_writes.await_count == 1


def test_migrate_to_labels_failure_leaves_flag_unset(mocker, _no_label_writes):
    _no_label_writes.side_effect = RuntimeError("boom")
    state = StaleState()
    mark_stale(state, "d1", "Bulb")

    assert _migrate_to_labels([_dev("d1", "Bulb", None, False)], state, "u", "t", False) is False
    assert state.labels_migrated is False


def test_sync_label_writes_current_decision(mocker, _no_label_writes):
    state = StaleState()
    mark_stale(state, "d1", "Bulb")

    _real_sync_label({"device_id": "d1"}, state, "url", "tok", False)

    _no_label_writes.assert_awaited_once_with("url", "tok", False, {"d1": StaleDeviceStatus.STALE})


def test_sync_label_clears_label_when_status_cleared(mocker, _no_label_writes):
    _real_sync_label({"device_id": "d1"}, StaleState(), "url", "tok", False)

    _no_label_writes.assert_awaited_once_with("url", "tok", False, {"d1": None})


def test_sync_label_failure_warns_and_does_not_raise(mocker, _no_label_writes):
    _no_label_writes.side_effect = OSError("down")
    con = mocker.patch("zigporter.commands.stale.console")

    _real_sync_label({"device_id": "d1"}, StaleState(), "url", "tok", False)

    assert "Could not update the HA label" in str(con.print.call_args.args[0])


def test_stale_command_headless_ignore_syncs_label(mocker, tmp_path):
    mocker.patch(
        "zigporter.commands.stale._fetch_offline_devices",
        new=AsyncMock(return_value=[_dev("d1", "Bulb", None, False)]),
    )
    sync = mocker.patch("zigporter.commands.stale._sync_label")

    stale_command(
        "url", "tok", False, state_path=tmp_path / "s.json", device="Bulb", action="ignore"
    )

    sync.assert_called_once()
    assert sync.call_args.args[0]["device_id"] == "d1"
    assert sync.call_args.args[1].devices["d1"].status == StaleDeviceStatus.IGNORED


def test_stale_command_uses_label_over_saved_json(mocker, tmp_path):
    """A decision made on another machine (a label in HA) shows up here."""
    dev = _dev("d1", "Bulb", None, False)
    dev["label_status"] = StaleDeviceStatus.SUPPRESSED
    mocker.patch(
        "zigporter.commands.stale._fetch_offline_devices", new=AsyncMock(return_value=[dev])
    )
    picker = mocker.patch("questionary.select")

    stale_command("url", "tok", False, state_path=tmp_path / "s.json")

    picker.assert_not_called()  # suppressed devices are hidden from the picker


def test_stale_command_json_status_comes_from_label(mocker, tmp_path, capsys):
    import json

    dev = _dev("d1", "Bulb", datetime.now(UTC), True)
    dev["label_status"] = StaleDeviceStatus.IGNORED
    mocker.patch(
        "zigporter.commands.stale._fetch_offline_devices", new=AsyncMock(return_value=[dev])
    )
    mocker.patch("zigporter.commands.stale._fetch_all_dependents", new=AsyncMock(return_value={}))

    stale_command("url", "tok", False, state_path=tmp_path / "s.json", json_output=True)

    assert json.loads(capsys.readouterr().out)[0]["status"] == "ignored"
