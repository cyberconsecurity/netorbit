"""The authorized Atlas action and MCP tool return only the redacted schema."""

from datetime import UTC, datetime
import json

import voluptuous as vol
from voluptuous_serialize import convert

from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import llm

from custom_components.netorbit import ATLAS_QUERY_FIELDS
from custom_components.netorbit.atlas_api import AtlasRead
from custom_components.netorbit.history import AtlasHistory

from .test_auto_and_tools import NAS_MAC, _data, _network
from .test_integration import _entry, _setup


def test_query_schema_serializes_for_mcp():
    fields = convert(vol.Schema(ATLAS_QUERY_FIELDS))
    assert {field["name"] for field in fields} >= {"dataset", "device", "destination", "limit", "offset"}


def test_queries_redact_private_fields_and_keep_references_stable():
    when = "2026-01-02T00:00:00+00:00"
    devices = {
        "hub:private-switch": {
            "name": "Private switch", "ip": "192.0.2.9", "kind": "hub", "interfaces": [{"name": "secret-port", "if_index": 3}],
            "collections": {"fortigate_interface_config:private-vdom": {"status": "success", "last_attempt_at": when}},
        },
        NAS_MAC: {"name": "NAS", "kind": "device", "link": "hub:private-switch"},
    }
    evidence = [{
        "relationship_type": "mac_reachability", "local_device": "hub:private-switch", "local_interface": "secret-port",
        "remote_device": NAS_MAC, "classification": "inferred", "context": {
            "vdom": "private-vdom", "mac": NAS_MAC, "url": "https://private.example.test", "token": "synthetic-secret",
        },
        "source": "fortigate_interface_config:private-vdom", "freshness": "current", "observed_at": when,
    }]
    history = AtlasHistory()
    read = AtlasRead(devices, evidence, [], history.redaction_salt)
    now = datetime.now(UTC)
    relations = read.query(now, dataset="relationships", classification="inferred")
    assert relations["redacted"] and relations["total"] == 1
    relation = relations["items"][0]
    device, remote = relation["device"], relation["remote_device"]
    assert read.query(now, dataset="interfaces", device=device)["items"][0]["id"] == relation["interface"]
    assert read.query(now, dataset="paths", device=device, destination=remote)["items"][0]["status"] == "candidate"
    first_page = read.query(now, dataset="devices", limit=1)
    assert first_page["next_offset"] == 1
    restored = AtlasHistory.load(history.payload())
    assert AtlasRead(devices, evidence, [], restored.redaction_salt).query(now, dataset="devices", limit=1) == first_page
    combined = json.dumps([read.query(now, dataset=dataset) for dataset in (
        "devices", "interfaces", "evidence", "freshness", "changes", "dependencies", "diagnostics",
    )])
    for private in (NAS_MAC, "private-switch", "private-vdom", "secret-port", "192.0.2.9", "private.example.test", "synthetic-secret"):
        assert private not in combined


async def test_query_action_and_mcp_tool_share_the_admin_redacted_read(
    hass: HomeAssistant, fake_net, hass_admin_user, hass_read_only_user,
):
    _network(fake_net)
    await _setup(hass, _entry("auto"))
    result = await hass.services.async_call(
        "netorbit", "query_atlas", {"limit": 1}, blocking=True, return_response=True, context=Context(user_id=hass_admin_user.id),
    )
    assert result["redacted"] and result["items"][0]["id"].startswith("device:")
    for user in (hass_admin_user, hass_read_only_user):
        api = await llm.async_get_api(
            hass, "netorbit", llm.LLMContext(platform="test", context=Context(user_id=user.id),
                                            language="en", assistant=None, device_id=None),
        )
        response = _data(await api.async_call_tool(llm.ToolInput("netorbit_query_atlas", {"limit": 1})))
        if user.is_admin:
            assert response == result
        else:
            assert "admin" in response["error"]
