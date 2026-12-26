import json

import httpx
import pytest
import respx

from zigporter.utils import normalize_ieee, parse_z2m_ieee_identifier
from zigporter.z2m_client import Z2MClient

HA_URL = "https://ha.test"
Z2M_URL = "https://ha.test/45df7312_zigbee2mqtt"
TOKEN = "test-token"
SESSION = "test-session-abc"

INGRESS_SESSION_URL = f"{HA_URL}/api/hassio/ingress/session"
WS_URL = "wss://ha.test/api/websocket"


@pytest.fixture
def client() -> Z2MClient:
    return Z2MClient(ha_url=HA_URL, ha_token=TOKEN, z2m_url=Z2M_URL, verify_ssl=False)


# ---------------------------------------------------------------------------
# Unit helpers
# ---------------------------------------------------------------------------


def test_normalize_ieee_colon_format():
    assert normalize_ieee("00:12:34:56:78:90:ab:cd") == "001234567890abcd"


def test_normalize_ieee_0x_format():
    assert normalize_ieee("0x001234567890abcd") == "001234567890abcd"


def test_ieee_from_z2m_identifier_standard():
    assert parse_z2m_ieee_identifier("zigbee2mqtt_0x001234567890abcd") == "001234567890abcd"


def test_ieee_from_z2m_identifier_non_z2m():
    assert parse_z2m_ieee_identifier("some_other_integration_abc") is None


def test_ieee_from_z2m_identifier_rejects_short_hex():
    assert parse_z2m_ieee_identifier("zigbee2mqtt_0xabc") is None


def test_ieee_from_z2m_identifier_rejects_non_hex_chars():
    assert parse_z2m_ieee_identifier("zigbee2mqtt_0x00112233445566zz") is None


# ---------------------------------------------------------------------------
# Ingress path: Bearer token accepted
# ---------------------------------------------------------------------------


@respx.mock
async def test_get_devices_bearer_auth(client):
    """Bearer token accepted directly — no session exchange needed."""
    devices_payload = [
        {"ieee_address": "00:11:22:33:44:55:66:77", "friendly_name": "Living Room Thermostat"},
        {"ieee_address": "aa:bb:cc:dd:ee:ff:00:11", "friendly_name": "Kitchen Plug"},
    ]
    respx.get(f"{Z2M_URL}/api/devices").mock(return_value=httpx.Response(200, json=devices_payload))

    result = await client.get_devices()

    assert len(result) == 2
    assert result[0]["friendly_name"] == "Living Room Thermostat"


@respx.mock
async def test_get_devices_falls_back_to_session_on_html_response(client):
    """If the Bearer request returns non-JSON (e.g. HA login redirect), fall back to session."""
    respx.post(INGRESS_SESSION_URL).mock(
        return_value=httpx.Response(200, json={"data": {"session": SESSION}})
    )
    devices_payload = [{"ieee_address": "aa:bb", "friendly_name": "Plug"}]
    respx.get(f"{Z2M_URL}/api/devices").mock(
        side_effect=[
            httpx.Response(
                200, content=b"<html>Login</html>", headers={"content-type": "text/html"}
            ),
            httpx.Response(200, json=devices_payload),
        ]
    )

    result = await client.get_devices()

    assert result[0]["friendly_name"] == "Plug"


@respx.mock
async def test_get_devices_falls_back_to_session_on_401(client):
    """If Bearer token gets 401, fall back to ingress session cookie."""
    respx.post(INGRESS_SESSION_URL).mock(
        return_value=httpx.Response(200, json={"data": {"session": SESSION}})
    )
    devices_payload = [{"ieee_address": "aa:bb", "friendly_name": "Plug"}]
    respx.get(f"{Z2M_URL}/api/devices").mock(
        side_effect=[
            httpx.Response(401),
            httpx.Response(200, json=devices_payload),
        ]
    )

    result = await client.get_devices()

    assert result[0]["friendly_name"] == "Plug"


@respx.mock
async def test_session_refreshed_on_401(client):
    """After Bearer fails, session cookie is used. If that also 401s, session is refreshed."""
    session_route = respx.post(INGRESS_SESSION_URL).mock(
        side_effect=[
            httpx.Response(200, json={"data": {"session": "first-session"}}),
            httpx.Response(200, json={"data": {"session": "refreshed-session"}}),
        ]
    )
    respx.get(f"{Z2M_URL}/api/devices").mock(
        side_effect=[
            httpx.Response(401),  # Bearer rejected → triggers session fallback
            httpx.Response(401),  # First session expired → triggers session refresh
            httpx.Response(200, json=[{"ieee_address": "aa:bb", "friendly_name": "Plug"}]),
        ]
    )

    result = await client.get_devices()

    assert session_route.call_count == 2
    assert result[0]["friendly_name"] == "Plug"


# ---------------------------------------------------------------------------
# HA-registry fallback path
# ---------------------------------------------------------------------------


@respx.mock
async def test_get_devices_falls_back_to_ha_registry_when_session_fails(client, respx_mock):
    """When ingress session returns 401, fall back to HA device registry."""
    # Bearer → HTML, session → 401
    respx.get(f"{Z2M_URL}/api/devices").mock(
        return_value=httpx.Response(200, content=b"<html/>", headers={"content-type": "text/html"})
    )
    respx.post(INGRESS_SESSION_URL).mock(return_value=httpx.Response(401))

    # HA WebSocket returns device registry with one Z2M device
    registry_entry = {
        "id": "dev1",
        "name": "Kitchen Plug",
        "name_by_user": None,
        "manufacturer": "IKEA",
        "model": "E1743",
        "identifiers": [["mqtt", "zigbee2mqtt_0xaabbccddeeff0011"]],
        "area_id": None,
    }

    from unittest.mock import AsyncMock, patch

    ws_messages = iter(
        [
            json.dumps({"type": "auth_required"}),
            json.dumps({"type": "auth_ok"}),
            json.dumps({"id": 1, "type": "result", "success": True, "result": [registry_entry]}),
        ]
    )

    mock_ws = AsyncMock()
    mock_ws.recv = AsyncMock(side_effect=ws_messages)
    mock_ws.__aenter__ = AsyncMock(return_value=mock_ws)
    mock_ws.__aexit__ = AsyncMock(return_value=False)

    with patch("websockets.connect", return_value=mock_ws):
        result = await client.get_devices()

    assert len(result) == 1
    assert result[0]["friendly_name"] == "Kitchen Plug"
    assert result[0]["ieee_address"] == "0xaabbccddeeff0011"
    assert result[0]["definition"]["vendor"] == "IKEA"


@respx.mock
async def test_get_devices_falls_back_to_ha_registry_on_http_error(client, respx_mock):
    """Non-RuntimeError HTTP errors (e.g. 503) also trigger the HA registry fallback."""
    # Bearer returns a 503 — httpx.HTTPStatusError should be caught and trigger fallback
    respx.get(f"{Z2M_URL}/api/devices").mock(
        side_effect=[
            httpx.Response(200, content=b"<html/>", headers={"content-type": "text/html"}),
            httpx.Response(503),
        ]
    )
    respx.post(INGRESS_SESSION_URL).mock(
        return_value=httpx.Response(200, json={"data": {"session": SESSION}})
    )

    registry_entry = {
        "id": "dev1",
        "name": "Porch Sensor",
        "name_by_user": None,
        "manufacturer": "Sonoff",
        "model": "SNZB-03",
        "identifiers": [["mqtt", "zigbee2mqtt_0x1122334455667788"]],
        "area_id": None,
    }

    from unittest.mock import AsyncMock, patch

    ws_messages = iter(
        [
            json.dumps({"type": "auth_required"}),
            json.dumps({"type": "auth_ok"}),
            json.dumps({"id": 1, "type": "result", "success": True, "result": [registry_entry]}),
        ]
    )
    mock_ws = AsyncMock()
    mock_ws.recv = AsyncMock(side_effect=ws_messages)
    mock_ws.__aenter__ = AsyncMock(return_value=mock_ws)
    mock_ws.__aexit__ = AsyncMock(return_value=False)

    with patch("websockets.connect", return_value=mock_ws):
        result = await client.get_devices()

    assert len(result) == 1
    assert result[0]["ieee_address"] == "0x1122334455667788"


# ---------------------------------------------------------------------------
# permit_join and rename
# ---------------------------------------------------------------------------


@respx.mock
async def test_enable_permit_join(client):
    permit_route = respx.post(f"{Z2M_URL}/api/permit_join").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )

    await client.enable_permit_join(seconds=120)

    assert permit_route.called
    body = json.loads(permit_route.calls[0].request.content)
    assert body == {"time": 120, "device": None}


@respx.mock
async def test_disable_permit_join(client):
    permit_route = respx.post(f"{Z2M_URL}/api/permit_join").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )

    await client.disable_permit_join()

    assert permit_route.called
    body = json.loads(permit_route.calls[0].request.content)
    assert body == {"time": 0, "device": None}


@respx.mock
async def test_rename_device(client):
    rename_route = respx.post(f"{Z2M_URL}/api/device").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )

    await client.rename_device("0xaabbccddeeff0011", "Kitchen Plug")

    assert rename_route.called


# ---------------------------------------------------------------------------
# get_device_by_ieee normalisation
# ---------------------------------------------------------------------------


@respx.mock
async def test_get_device_by_ieee_found(client):
    respx.get(f"{Z2M_URL}/api/devices").mock(
        return_value=httpx.Response(
            200,
            json=[
                {"ieee_address": "0x001234567890abcd", "friendly_name": "Thermostat"},
            ],
        )
    )

    # Should match regardless of input format
    result = await client.get_device_by_ieee("00:12:34:56:78:90:ab:cd")

    assert result is not None
    assert result["friendly_name"] == "Thermostat"


@respx.mock
async def test_get_device_by_ieee_not_found(client):
    respx.get(f"{Z2M_URL}/api/devices").mock(return_value=httpx.Response(200, json=[]))

    result = await client.get_device_by_ieee("ff:ff:ff:ff:ff:ff:ff:ff")

    assert result is None


# ---------------------------------------------------------------------------
# get_network_map HTTP → MQTT fallback
# ---------------------------------------------------------------------------


async def test_get_network_map_falls_back_to_mqtt_on_http_error(client):
    """When the Z2M REST endpoint returns an HTTP error (Z2M 2.x removed it),
    get_network_map must fall back to the MQTT path."""
    from unittest.mock import AsyncMock, patch

    mock_response = {"data": {"nodes": [], "links": []}}
    http_error = httpx.HTTPStatusError(
        "404 Not Found",
        request=httpx.Request("GET", f"{Z2M_URL}/api/networkmap"),
        response=httpx.Response(404),
    )

    with (
        patch.object(client, "_get", new=AsyncMock(side_effect=http_error)),
        patch.object(
            client, "_get_network_map_via_mqtt", new=AsyncMock(return_value=mock_response)
        ) as mock_mqtt,
    ):
        result = await client.get_network_map()

    assert result == mock_response
    mock_mqtt.assert_awaited_once()


async def test_get_network_map_http_success_does_not_call_mqtt(client):
    """When HTTP succeeds, the MQTT fallback must not be invoked."""
    from unittest.mock import AsyncMock, patch

    http_response = {"data": {"nodes": [], "links": []}}

    with (
        patch.object(client, "_get", new=AsyncMock(return_value=http_response)),
        patch.object(client, "_get_network_map_via_mqtt", new=AsyncMock()) as mock_mqtt,
    ):
        result = await client.get_network_map()

    assert result == http_response
    mock_mqtt.assert_not_awaited()


# ---------------------------------------------------------------------------
# remove_device
# ---------------------------------------------------------------------------


@respx.mock
async def test_remove_device_http_success(client):
    """remove_device calls the HTTP endpoint when it succeeds."""
    remove_route = respx.post(f"{Z2M_URL}/api/device/remove").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )

    await client.remove_device("Kitchen Plug", force=True)

    assert remove_route.called
    body = json.loads(remove_route.calls[0].request.content)
    assert body == {"id": "Kitchen Plug", "force": True}


async def test_remove_device_falls_back_to_mqtt(client):
    """remove_device falls back to MQTT when HTTP fails."""
    from unittest.mock import AsyncMock, patch

    with (
        patch.object(
            client,
            "_post",
            new=AsyncMock(side_effect=RuntimeError("HTTP unavailable")),
        ),
        patch.object(client, "_mqtt_publish", new=AsyncMock()) as mock_mqtt,
    ):
        await client.remove_device("Kitchen Plug", force=True)

    mock_mqtt.assert_awaited_once()
    call_args = mock_mqtt.call_args
    assert "device/remove" in call_args[0][0]
    payload = json.loads(call_args[0][1])
    assert payload == {"id": "Kitchen Plug", "force": True}


async def test_remove_device_force_false(client):
    """remove_device passes force=False when specified."""
    from unittest.mock import AsyncMock, patch

    with (
        patch.object(
            client,
            "_post",
            new=AsyncMock(side_effect=RuntimeError("HTTP unavailable")),
        ),
        patch.object(client, "_mqtt_publish", new=AsyncMock()) as mock_mqtt,
    ):
        await client.remove_device("My Device", force=False)

    payload = json.loads(mock_mqtt.call_args[0][1])
    assert payload["force"] is False


# ---------------------------------------------------------------------------
# Device type / power source from the retained bridge/devices message (#229)
# ---------------------------------------------------------------------------


def _registry_entry(ieee_hex: str, name: str) -> dict:
    return {
        "id": f"dev-{ieee_hex}",
        "name": name,
        "name_by_user": None,
        "manufacturer": "IKEA",
        "model": "E1743",
        "identifiers": [["mqtt", f"zigbee2mqtt_0x{ieee_hex}"]],
    }


def _client_with_registry(client: Z2MClient, entries: list[dict]) -> Z2MClient:
    from unittest.mock import AsyncMock, MagicMock

    client._ha_client_instance = MagicMock(get_device_registry=AsyncMock(return_value=entries))
    return client


async def test_registry_devices_get_type_and_power_source_from_bridge_devices(client):
    from unittest.mock import AsyncMock, patch

    _client_with_registry(
        client,
        [
            _registry_entry("aabbccddeeff0011", "Plug"),
            _registry_entry("1122334455667788", "Sensor"),
        ],
    )
    info = {
        "aabbccddeeff0011": {"type": "Router", "power_source": "Mains (single phase)"},
        "1122334455667788": {"type": "EndDevice", "power_source": "Battery"},
    }
    with patch.object(client, "_fetch_bridge_info", new=AsyncMock(return_value=info)):
        devices = await client._get_devices_via_ha()

    by_name = {d["friendly_name"]: d for d in devices}
    assert by_name["Plug"]["type"] == "Router"
    assert by_name["Plug"]["power_source"] == "Mains (single phase)"
    assert by_name["Sensor"]["type"] == "EndDevice"
    assert by_name["Sensor"]["power_source"] == "Battery"


async def test_registry_devices_default_when_bridge_devices_unavailable(client):
    from unittest.mock import AsyncMock, patch

    _client_with_registry(client, [_registry_entry("aabbccddeeff0011", "Plug")])
    fetch = AsyncMock(side_effect=RuntimeError("no retained message"))
    with patch.object(client, "_fetch_bridge_info", new=fetch):
        first = await client._get_devices_via_ha()
        second = await client._get_devices_via_ha()

    assert first[0]["type"] == "EndDevice"
    assert first[0]["power_source"] == ""
    assert second == first
    fetch.assert_awaited_once()  # a failed lookup is not retried on every call


async def test_bridge_info_cached_and_refetched_only_for_unknown_devices(client):
    from unittest.mock import AsyncMock, patch

    entries = [_registry_entry("aabbccddeeff0011", "Plug")]
    _client_with_registry(client, entries)
    info = {"aabbccddeeff0011": {"type": "Router", "power_source": "Mains (single phase)"}}
    fetch = AsyncMock(return_value=info)
    with patch.object(client, "_fetch_bridge_info", new=fetch):
        await client._get_devices_via_ha()
        await client._get_devices_via_ha()
        assert fetch.await_count == 1

        entries.append(_registry_entry("1122334455667788", "New device"))
        fetch.return_value = {
            **info,
            "1122334455667788": {"type": "EndDevice", "power_source": "Battery"},
        }
        devices = await client._get_devices_via_ha()

    assert fetch.await_count == 2
    assert {d["friendly_name"]: d["type"] for d in devices}["New device"] == "EndDevice"


def _bridge_ws(events: list[dict], result_ok: bool = True):
    """A mock HA websocket that acks mqtt/subscribe then delivers ``events``."""
    from unittest.mock import AsyncMock

    messages = [
        json.dumps({"type": "auth_required"}),
        json.dumps({"type": "auth_ok"}),
        json.dumps({"id": 1, "type": "result", "success": result_ok, "result": None}),
        *[json.dumps(e) for e in events],
    ]
    ws = AsyncMock()
    ws.recv = AsyncMock(side_effect=messages)
    ws.__aenter__ = AsyncMock(return_value=ws)
    ws.__aexit__ = AsyncMock(return_value=False)
    return ws


async def test_fetch_bridge_info_parses_retained_message(client):
    from unittest.mock import patch

    payload = json.dumps(
        [
            {"ieee_address": "0x00124b0000000001", "type": "Coordinator", "power_source": None},
            {"ieee_address": "0xAABBCCDDEEFF0011", "type": "Router", "power_source": "Mains"},
            {"ieee_address": "0x1122334455667788", "type": "EndDevice", "power_source": "Battery"},
        ]
    )
    ws = _bridge_ws([{"id": 1, "type": "event", "event": {"topic": "t", "payload": payload}}])

    with patch("websockets.connect", return_value=ws):
        info = await client._fetch_bridge_info()

    assert info["aabbccddeeff0011"] == {"type": "Router", "power_source": "Mains"}
    assert info["1122334455667788"]["power_source"] == "Battery"
    assert info["00124b0000000001"] == {"type": "Coordinator", "power_source": ""}
    subscribe = json.loads(ws.send.await_args_list[1].args[0])
    assert subscribe == {"id": 1, "type": "mqtt/subscribe", "topic": "zigbee2mqtt/bridge/devices"}


async def test_fetch_bridge_info_raises_when_subscribe_fails(client):
    from unittest.mock import patch

    ws = _bridge_ws([], result_ok=False)
    with (
        patch("websockets.connect", return_value=ws),
        pytest.raises(RuntimeError, match="mqtt/subscribe failed"),
    ):
        await client._fetch_bridge_info()


async def test_fetch_bridge_info_times_out_without_retained_message(client):
    from unittest.mock import AsyncMock, patch

    ws = _bridge_ws([])
    ws.recv = AsyncMock(
        side_effect=[
            json.dumps({"type": "auth_required"}),
            json.dumps({"type": "auth_ok"}),
            json.dumps({"id": 1, "type": "result", "success": True, "result": None}),
            TimeoutError(),
        ]
    )
    with (
        patch("websockets.connect", return_value=ws),
        pytest.raises(RuntimeError, match="No retained message"),
    ):
        await client._fetch_bridge_info(timeout=0.1)
