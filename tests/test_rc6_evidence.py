"""RC6: shared identities, isolated UniFi entries, security detections and method-level Zabbix failures."""

from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime
import time
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from homeassistant.core import HomeAssistant

from custom_components.netorbit import actions
from custom_components.netorbit.diagnostics import async_get_config_entry_diagnostics
from custom_components.netorbit.identity import parse_interface_map, reconcile_identities
from custom_components.netorbit.paths import trace_path
from custom_components.netorbit.security import corroborate, detection_evidence, utmstack_detections, virtual_endpoints, zabbix_detections
from custom_components.netorbit.tap import parse_taps, tap_evidence
from custom_components.netorbit.topology import ObservationSnapshot
from custom_components.netorbit.utmstack import (
    UtmstackReadError, alert_query, collect_utmstack, parse_alert, utmstack_connection, utmstack_search,
)
from custom_components.netorbit.zabbix import (
    ZabbixReadError, ZabbixSnapshot, collect_zabbix, item_history, zabbix_connection, zabbix_evidence, zabbix_get,
)

from .test_auto_and_tools import AP_MAC, NAS_MAC, SW_MAC, TV_MAC, _network
from .test_integration import _entry, _node_states, _setup
from .test_tap import TAP
from .test_unifi_direct import _unifi

NOW = datetime(2026, 1, 1, 12, tzinfo=UTC)
LOST_SWITCH = "00:00:5e:00:53:d1"


def _switch(now: float, **extra) -> dict:
    return {
        "mac": SW_MAC, "name": "Core switch", "type": "usw", "model": "Example 24", "state": 1, "last_seen": now - 10,
        "port_table": [
            {"port_idx": 1, "name": "Uplink to firewall", "up": True, "speed": 1000, "full_duplex": True, "is_uplink": True,
             "rx_bytes-r": 12_500_000, "tx_bytes-r": 1000, "rx_errors": 3, "tx_dropped": 0, "poe_enable": False},
            {"port_idx": 6, "name": "Hall AP", "up": True, "speed": 1000, "poe_enable": True, "poe_power": "6.5",
             "lldp_table": [{"lldp_chassis_id": AP_MAC, "lldp_port_id": "eth0", "lldp_system_name": "hall-ap"}]},
            {"port_idx": 8, "name": "Port 8", "up": False, "speed": 0},
        ],
        "lldp_table": [{"local_port_idx": 8, "chassis_id": LOST_SWITCH, "port_id": "Port 1", "is_wired": True}], **extra,
    }


def _access_point(now: float) -> dict:
    return {
        "mac": AP_MAC, "name": "Hall AP", "type": "uap", "state": 1, "last_seen": now - 10, "num_sta": 4,
        "uplink": {"uplink_mac": SW_MAC, "uplink_remote_port": 6, "type": "wire", "speed": 1000, "port_idx": 1},
        "radio_table": [{"radio": "na", "channel": 44, "ht": "80"}],
        "radio_table_stats": [{"radio": "na", "channel": 44, "num_sta": 4, "cu_total": 31, "tx_retries": "20", "tx_packets": "400"}],
        "vap_table": [{"essid": "Example WLAN", "bssid": "00:00:5e:00:53:7a", "radio": "na", "num_sta": 4, "up": True}],
    }


def _evidence(hass: HomeAssistant) -> list[dict]:
    return [row for state in _node_states(hass).values() for row in state.attributes.get("relationship_evidence") or ()]


async def test_offline_controller_never_degrades_the_healthy_one(hass: HomeAssistant, fake_net) -> None:
    _network(fake_net)
    now = time.time()
    client = {"mac": TV_MAC, "ap_mac": AP_MAC, "last_seen": now - 5, "essid": "Example WLAN", "radio": "na", "channel": 44,
              "signal": -58, "tx_retries": 5, "wifi_tx_attempts": 100}
    wired = {"mac": NAS_MAC, "is_wired": True, "sw_mac": SW_MAC, "sw_port": 8, "last_seen": now - 5, "vlan": 20}
    good = _unifi(hass, [client, wired], [_switch(now), _access_point(now)])
    good.runtime_data.available = True
    hass.config_entries.async_update_entry(good, title="Site controller")
    down = _unifi(hass, [{**client, "ap_mac": "00:00:5e:00:53:e0", "signal": -90}], [_switch(now, name="Old copy")])
    down.runtime_data.available = False
    hass.config_entries.async_update_entry(down, title="Default")
    await _setup(hass, _entry("auto"))
    nodes = _node_states(hass)
    status = nodes["Router"].attributes["topology_collections"]
    assert status[f"unifi_ports:{good.entry_id}"]["status"] == "success"
    assert status[f"unifi_ports:{good.entry_id}"]["label"] == "Site controller"
    assert status[f"unifi_wireless:{good.entry_id}"]["status"] == "success"
    for kind in ("ports", "wireless"):
        broken = status[f"unifi_{kind}:{down.entry_id}"]
        assert broken["status"] == "failed" and "controller_disconnected" in broken["reasons"] and broken["label"] == "Default"
    rows = _evidence(hass)
    assert not any(row["source"].endswith(down.entry_id) for row in rows if row["source"])
    association = [row for row in rows if row["relationship_type"] == "wireless_association"]
    assert len(association) == 1 and association[0]["context"]["signal_dbm"] == -58
    assert association[0]["context"]["band"] == "5 GHz" and association[0]["context"]["retry_pct"] == 5.0
    assert association[0]["context"]["vlan_id"] is None  # not reported, so not filled in

    uplink = next(row for row in rows if row["relationship_type"] == "controller_uplink")
    assert (uplink["local_device"], uplink["remote_device"], uplink["remote_interface"]) == ("hub:u6_lite_hall", "hub:core_switch", "Hall AP")
    assert uplink["classification"] == "inferred"
    wired_row = next(row for row in rows if row["relationship_type"] == "controller_client_port")
    assert wired_row["local_interface"] == "Port 8" and wired_row["classification"] == "inferred" and wired_row["context"]["vlan_id"] == 20
    lldp = [row for row in rows if row["relationship_type"] == "protocol_adjacency"]
    assert {(row["local_interface"], row["remote_device"]) for row in lldp} == {("Hall AP", "hub:u6_lite_hall"), ("Port 8", LOST_SWITCH)}
    unresolved = next(row for row in rows if row["relationship_type"] == "identity_match" and row["local_device"] == LOST_SWITCH)
    assert unresolved["classification"] == "unknown" and unresolved["remote_device"] is None
    port = next(i for i in nodes["core-switch"].attributes["interfaces"] if i["name"] == "Uplink to firewall")
    assert port["traffic"]["rx_bps"] == 100_000_000 and port["traffic"]["rx_utilization_pct"] == 10.0
    radio = next(row for row in rows if row["relationship_type"] == "unifi_device" and row["local_device"] == "hub:u6_lite_hall")["context"]
    assert radio["radios"][0]["channel_utilization_pct"] == 31 and radio["networks"][0]["ssid"] == "Example WLAN"


def test_identity_merges_need_unique_addresses_and_keep_uncertainty() -> None:
    def device(mac, ip, name, freshness="current"):
        return {"relationship_type": "unifi_device", "local_device": f"unifi:{mac}", "remote_device": None, "observed_at": None,
                "freshness": freshness, "context": {"mac": mac, "ip": ip, "controller_name": name, "networks": []}}

    nodes = {
        "hub:a": {"ip": "192.0.2.5", "names": ("iot-switch",), "label": "IoT switch"},
        "hub:b": {"ip": "192.0.2.6", "names": ("twin",), "label": "Twin"},
        "c": {"ip": "192.0.2.6", "names": ("twin",), "label": "Twin"},
    }
    lldp = {"relationship_type": "protocol_adjacency", "local_device": "hub:b", "remote_device": LOST_SWITCH, "observed_at": None,
            "freshness": "current", "context": {"system_name": "iot-switch"}}
    rows = {row.local_device: row for row in reconcile_identities(nodes, [
        device("00:00:5e:00:53:01", "192.0.2.5", "Cabinet"), device("00:00:5e:00:53:02", "192.0.2.6", "Twin"), lldp,
    ], {})}
    assert rows["unifi:00:00:5e:00:53:01"].remote_device == "hub:a" and rows["unifi:00:00:5e:00:53:01"].classification == "inferred"
    assert rows["00:00:5e:00:53:01"].remote_device == "hub:a"
    twin = rows["unifi:00:00:5e:00:53:02"]
    assert twin.remote_device is None and twin.context["reason"] == "several_devices_use_this_address"
    assert rows[LOST_SWITCH].remote_device is None and rows[LOST_SWITCH].context["candidates"] == ["hub:a"]
    assert parse_interface_map("ens1 = port1; ens2=port2, bad") == {"ens1": "port1", "ens2": "port2"}


def test_paths_use_one_identity_and_flag_controller_links() -> None:
    def row(local, port, remote, peer, kind, **context):
        return {"local_device": local, "local_interface": port, "remote_device": remote, "remote_interface": peer, "relationship_type": kind,
                "classification": "inferred", "freshness": "current", "source": "synthetic", "observed_at": None, "context": context}

    devices = {"hub:sw": {"name": "Switch", "kind": "hub", "role": "switch"}, "host": {"name": "Host", "kind": "device"}}
    rows = [row("unifi:x", "Port 4", "host", None, "controller_client_port"), row("unifi:x", None, "hub:sw", None, "identity_match", layer="identity")]
    result = trace_path(devices, rows, "Switch", "Host")
    assert result["status"] == "candidate"
    assert "intermediate_hops_unverified" in result["paths"][0]["unknowns"]
    rows[1] = {**rows[1], "classification": "unknown"}
    assert trace_path(devices, rows, "Switch", "Host")["status"] == "unknown_path"


def test_tap_accepts_an_unknown_network_socket_but_not_an_unknown_capture_socket() -> None:
    raw = deepcopy(TAP)
    raw["cables"][0]["remote_interface"] = None
    raw["copies"].append({"from": "A", "to": "B", "output": "M2"})
    rows = tap_evidence(parse_taps([raw])[0], set(), {})
    cable = next(row for row in rows if row.relationship_type == "physical_cabling")
    assert cable.remote_device == "hub:gateway" and cable.remote_interface is None
    ports = {row.local_interface: row.context for row in rows if row.relationship_type == "tap_port"}
    assert ports["M2"]["output_usage"] == "replication_configured" and ports["M2"]["cabled"] is False
    assert ports["M1"]["cabled"] is True
    raw["cables"][1]["remote_interface"] = None
    with pytest.raises(ValueError):
        parse_taps([raw])


def _alert(**extra) -> dict:
    return {
        "id": "alert-1", "parentId": "", "name": "Example intrusion", "severity": "high", "status": "Open", "@timestamp": "2026-01-01T11:50:00.123456789Z",
        "category": "Intrusion", "technique": "Example technique", "description": "Example reason", "dataType": "corelight", "dataSource": "example-sensor",
        "adversary": {"ip": "203.0.113.9", "port": 51000, "user": "not-kept"}, "target": {"ip": "192.0.2.10", "port": 443},
        "echoes": "7", "tags": [], "lastEvent": {"protocol": "tcp", "actionResult": "blocked", "raw": "secret payload"}, **extra,
    }


async def test_utmstack_uses_only_the_documented_search_and_explains_failures() -> None:
    config = utmstack_connection("https://192.0.2.60", "example-key", 300)
    assert "example-key" not in repr(config)
    for url, key in (("http://192.0.2.60", "k"), ("https://192.0.2.60/api", "k"), ("https://u@192.0.2.60", "k"), ("https://192.0.2.60", "a b")):
        with pytest.raises(ValueError):
            utmstack_connection(url, key, 300)
    body = alert_query(NOW)
    assert body["dataset"] == "alerts" and body["size"] == 100 and body["from"] == "2025-12-31T12:00:00Z"

    class Reply:
        def __init__(self, status):
            self.status = status

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

    for status, reason in ((401, "api_key_rejected"), (403, "missing_loganalyzer_read"), (404, "alert_search_not_available"), (302, "server_error")):
        def post(url, status=status, **kwargs):
            assert url == "https://192.0.2.60/api/v1/log-analyzer/search"
            assert kwargs["headers"]["Utm-Api-Key"] == "example-key" and kwargs["allow_redirects"] is False and kwargs["ssl"] is True
            return Reply(status)

        async def search(request, post=post):
            return await utmstack_search(SimpleNamespace(post=post), config, request)

        kept = ObservationSnapshot([{"id": "kept"}])
        snapshot = await collect_utmstack(search, kept, NOW)
        assert snapshot.status.status == "failed" and snapshot.status.reasons == (reason,) and snapshot.data == [{"id": "kept"}]

    async def reply(value):
        async def search(_body):
            return value
        return await collect_utmstack(search, ObservationSnapshot(), NOW)

    assert (await reply({"data": None, "total": 0})).data == []
    for broken in ({"data": None, "total": 4}, {"data": [{"unexpected": 1}], "total": 1}, None, []):
        assert (await reply(broken)).status.status == "failed"  # never mistaken for "no alerts"
    limited = await reply({"data": [_alert()], "total": 900})
    assert limited.status.status == "partial" and limited.status.reasons == ("alert_limit", "pagination_short_page")
    assert (limited.status.pages, limited.status.unique_alerts, limited.status.reported_total) == (1, 1, 900)


async def test_utmstack_paginates_one_window_and_marks_second_page_fallback():
    requests = []

    async def search(body):
        requests.append(body)
        if body["page"] == 1:
            return {"total": 101, "data": [_alert(id="example-last")]}
        return {"total": 101, "data": [_alert(id=f"example-{i}") for i in range(100)]}

    captured = await collect_utmstack(search, ObservationSnapshot(), NOW)
    assert captured.status.status == "success" and len(captured.data) == 101
    first, last = requests
    assert {**first, "page": 1} == last

    async def failed_tail(body):
        if body["page"] == 1:
            raise TimeoutError
        return await search(body)

    partial = await collect_utmstack(failed_tail, captured, NOW)
    assert partial.status.status == "partial" and partial.status.reasons == ("request_timeout",)
    assert next(a for a in partial.data if a["id"] == "example-last")["freshness"] == "stale"


async def test_utmstack_coverage_deduplicates_repeated_pages():
    seen = []

    async def search(body):
        seen.append(body["page"])
        start = min(body["page"], 1) * 98
        return {"data": [_alert(id=f"example-{i}") for i in range(start, start + 100)], "total": 800}

    collected = await collect_utmstack(search, ObservationSnapshot(), NOW)
    assert seen == [0, 1, 2]
    assert (collected.status.pages, collected.status.rows_read, collected.status.unique_alerts, collected.status.reported_total) == (3, 300, 198, 800)
    assert collected.status.reasons == ("pagination_duplicate_alerts", "pagination_no_progress")
    assert len(collected.data) == 198


def test_alert_event_severity_direction_and_administrative_context_are_independent():
    parsed = parse_alert(_alert(name="Example cleartext SNMP", severity=3, status=2, lastEvent={
        "severity": "informational", "action": "login", "actionResult": "succeeded",
        "origin": {"ip": "192.0.2.9"}, "target": {"ip": "192.0.2.11", "port": "161"},
        "protocol": "udp", "event": {"signature": "Example cleartext protocol", "community": "synthetic-sensitive"},
    }), "11.4.11")
    records = utmstack_detections([parsed])
    rows, _ = detection_evidence(records, {}, {"192.0.2.9": {"scanner"}, "192.0.2.11": {"target"}},
                                 {"scanner": {"Device role": "Authorized scanner", "Expected protocols": "SNMP"}})
    flow = rows[0].context
    assert (flow["severity_label"], flow["event_severity"], flow["workflow_status"]) == ("high", "informational", "Open")
    assert flow["action"] == "login" and flow["action_result"] == "succeeded" and flow["disposition"] is None
    assert flow["source_node"] == "scanner" and flow["destination_port"] == 161 and flow["active"]
    assert flow["signature"] == "Example cleartext protocol" and "synthetic-sensitive" not in str(rows)
    assert flow["source_admin_context"]["Expected protocols"] == "SNMP"


@pytest.mark.parametrize("version", ("11.4.8", "11.4.11"))
async def test_utmstack_legacy_search_contract_and_unsupported_version(version):
    """The tagged ElasticsearchResource returns a list and a total header, with one-based search offsets."""
    import json

    pages = []
    legacy = _alert(severity=3, status=6, protocol="tcp")
    legacy.pop("parentId", None)

    class Reply:
        status = 200
        headers = {"X-Total-Count": "101"}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        @property
        def content(self):
            async def chunks(_limit):
                ids = range(100) if pages[-1] == 1 else [100]
                yield json.dumps([{**legacy, "id": f"synthetic-{i}"} for i in ids]).encode()

            return SimpleNamespace(iter_chunked=chunks)

    def post(url, **request):
        assert url == "https://192.0.2.60/api/elasticsearch/search"
        assert request["headers"]["Utm-Api-Key"] == "example-key" and request["ssl"] is True
        assert request["allow_redirects"] is False and request["timeout"].total == 10
        params = request["params"]
        assert {**params, "page": 1} == {"page": 1, "size": 100, "top": 501, "indexPattern": "v11-alert-*", "sort": "@timestamp,desc"}
        assert request["json"] == [{"field": "parentId", "operator": "DOES_NOT_EXIST"},
                                    {"field": "@timestamp", "operator": "IS_BETWEEN", "value": ["2025-12-31T12:00:00Z", "2026-01-01T12:00:00Z"]}]
        pages.append(params["page"])
        return Reply()

    config = utmstack_connection("https://192.0.2.60", "example-key", 300, version=version)

    async def search(body):
        return await utmstack_search(SimpleNamespace(post=post), config, body)

    result = await collect_utmstack(search, ObservationSnapshot(), NOW, config.version)
    assert pages == [1, 2] and len(result.data) == 101 and result.status.status == "success"
    alert = result.data[0]
    assert (alert["severity"], alert["status"], alert["protocol"]) == ("high", "False positive", "tcp")
    assert not utmstack_detections([alert])[0]["active"]
    unsupported = await collect_utmstack(search, ObservationSnapshot(), NOW, "11.5")
    assert unsupported.status.reasons == ("unsupported_utmstack_version",) and pages == [1, 2]


def test_zabbix_detection_history_retains_suppression_and_resolution():
    def observation(kind, number, **status):
        return {"relationship_type": kind, "local_device": "gateway", "freshness": "current",
                "context": {"category": "security", "event_id": number, "event_value": "problem",
                            "name": f"Synthetic detection {number}", "severity": 2, **status}}

    detections = zabbix_detections([
        observation("monitoring_event", "1", recovery_event_id="2"),
        observation("monitoring_event", "3"),
        observation("monitoring_problem", "3", suppressed=True),
        observation("monitoring_problem", "4", acknowledged=True),
    ])
    assert {row["record_id"]: (row["workflow_status"], row["active"]) for row in detections} == {
        "1": ("Resolved", False), "3": ("Suppressed", False), "4": ("Acknowledged", True),
    }


async def test_history_preserves_subsecond_samples_and_marks_unknown_intervals():
    start = int(NOW.timestamp()) - 600
    points = [(0, .0004), (30, .001), (60, .002), (90, .004), (420, .0012)]

    async def get(method, args):
        assert method == "history.get" and args["sortorder"] == "DESC"
        return [{"clock": str(start + offset), "value": str(value)} for offset, value in reversed(points)]

    result = await item_history(get, {"item_id": "1", "key": "icmppingsec", "name": "Latency", "units": "s",
                                      "value_type": 0}, 1, NOW)
    assert result["units"] == "s" and result["points"][0] == [start, .0004]
    assert result["gaps"] == [[start + 90, start + 420]]
    assert result["summary"] == pytest.approx({"latest": .0012, "minimum": .0004, "maximum": .004, "average": .00172})


def test_alert_fields_are_allowlisted_and_detections_are_grouped() -> None:
    parsed = parse_alert(_alert())
    assert "secret payload" not in str(parsed) and "not-kept" not in str(parsed)
    assert parsed["started_at"] == "2026-01-01T11:50:00.123456+00:00" and parsed["repeats"] == 7
    assert parse_alert(_alert(parentId="x")) is None
    closed, noisy = parse_alert(_alert(id="2", status="Completed")), parse_alert(_alert(id="3", name="Adguard blocked ad domain"))
    records = utmstack_detections([parsed, closed, noisy])
    assert [r["active"] for r in records] == [True, False]
    assert records[0]["direction"] in ("inbound", "internal") and records[0]["action_result"] == "blocked"
    assert records[0]["disposition"] is None

    def problem(event, category, **extra):
        return {"relationship_type": "monitoring_problem", "local_device": "hub:x", "freshness": "current", "context": {
            "event_id": event, "category": category, "name": "Example sensor match", "severity": 4, "started_at": "2026-01-01T11:55:00+00:00", **extra}}

    flow = {"source_ip": "203.0.113.9", "destination_ip": "192.0.2.10", "destination_port": 443, "signature": records[0]["name"]}
    zabbix = zabbix_detections([problem("1", "operational"), problem("2", "security_control"), problem("3", "security", detection=flow)])
    assert [row["record_id"] for row in zabbix] == ["3"]
    groups = corroborate([records[0], *zabbix])
    assert len(groups) == 1 and {row["provider"] for row in groups[0]} == {"utmstack", "zabbix"}
    assert len(corroborate([records[0], {**zabbix[0], "destination_port": 22}])) == 2


def test_open_then_severe_then_newest_detections_survive_the_limit() -> None:
    kinds = {"old": ("low", "Completed", 1), "new": ("low", "Completed", 5), "open": ("low", "Open", 2), "severe": ("high", "Completed", 1)}
    records = utmstack_detections([parse_alert(_alert(id=ident, status=status, severity=severity, **{"@timestamp": f"2026-01-01T0{hour}:00:00Z"}))
                                   for ident, (severity, status, hour) in kinds.items()])
    with patch("custom_components.netorbit.security.MAX_DETECTIONS", 3):
        rows, limited = detection_evidence(records, {}, {})
    assert limited and [row.context["record_id"] for row in rows] == ["open", "severe", "new"]


async def test_detections_flag_only_endpoints_they_name(hass: HomeAssistant, fake_net) -> None:
    _network(fake_net)
    config = {"url": "https://192.0.2.60", "api_key": "example-key", "interval": 60}
    stamp = datetime.now(UTC).isoformat()

    async def search(_session, _config, _body):
        return {"data": [_alert(**{"@timestamp": stamp})], "total": 1}

    with patch("custom_components.netorbit.coordinator.utmstack_search", side_effect=search):
        entry = _entry("auto", utmstack=config)
        await _setup(hass, entry)
    rows = [row for row in _evidence(hass) if row["relationship_type"] == "security_detection"]
    assert len(rows) == 1
    context = rows[0]["context"]
    assert context["destination_node"] and context["destination_match"] == "current IP address" and context["source_node"] is None
    assert "example-key" not in str(await async_get_config_entry_diagnostics(hass, entry))
    assert "192.0.2.60" not in str(await async_get_config_entry_diagnostics(hass, entry))
    page = actions.query_atlas(entry.runtime_data, dataset="evidence", layer="security")
    assert page["total"] == 1 and "203.0.113.9" not in str(page) and "Example intrusion" not in str(page)


def test_detections_locate_current_virtual_endpoints() -> None:
    def row(kind, key, freshness="current", **context):
        return {"relationship_type": kind, "local_device": key, "freshness": freshness, "context": context}

    found = virtual_endpoints([
        row("virtual_host", "proxmox:lab:node:one", ip="192.0.2.10"),
        row("virtual_interface", "proxmox:lab:guest:vm:7", mac="00:00:5E:00:53:07", addresses=["192.0.2.11/24"]),
        row("virtual_interface", "proxmox:lab:guest:vm:8", freshness="stale", addresses=["192.0.2.12/24"]),
        row("guest_placement", "proxmox:lab:guest:vm:9", ip="192.0.2.13"),
    ])
    assert found == {"192.0.2.10": {"proxmox:lab:node:one"}, "00:00:5e:00:53:07": {"proxmox:lab:guest:vm:7"},
                     "192.0.2.11": {"proxmox:lab:guest:vm:7"}}
    record = utmstack_detections([parse_alert(_alert())])
    rows, _limited = detection_evidence(record, {}, found)
    assert rows[0].context["destination_node"] == "proxmox:lab:node:one"
    rows, _limited = detection_evidence(record, {}, {"192.0.2.10": {"proxmox:lab:node:one", "hub:other"}})
    assert rows[0].context["destination_node"] is None  # two claims on one address stay unresolved


async def test_detection_on_a_proxmox_host_is_not_a_second_machine(hass: HomeAssistant, fake_net) -> None:
    _network(fake_net)
    stamp = datetime.now(UTC).isoformat()
    cluster = {"url": "https://192.0.2.50:8006", "token_id": "atlas@pve!test", "token_secret": "synthetic"}
    address = "192.0.2.77"

    async def get(_session, _config, path):
        if path == "/nodes":
            return [{"node": "node-a", "status": "online"}]
        if path == "/nodes/node-a/network":
            return [{"iface": "vmbr0", "type": "bridge", "cidr": f"{address}/24", "active": 1}]
        return []

    async def search(_session, _config, _body):
        return {"data": [_alert(**{"@timestamp": stamp, "target": {"ip": address, "port": 443}})], "total": 1}

    with (patch("custom_components.netorbit.coordinator.proxmox_get", side_effect=get),
          patch("custom_components.netorbit.coordinator.utmstack_search", side_effect=search)):
        await _setup(hass, _entry("auto", proxmox_clusters={"alpha": cluster},
                                  utmstack={"url": "https://192.0.2.60", "api_key": "example-key", "interval": 60}))
    context = next(row for row in _evidence(hass) if row["relationship_type"] == "security_detection")["context"]
    assert context["destination_ip"] == address and context["destination_node"] == "proxmox:alpha:node:node-a"


async def test_zabbix_names_the_denied_method_and_the_rejected_token() -> None:
    class Reply:
        status = 200

        def __init__(self, text):
            self.text = text

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

    async def body(response):
        return {"jsonrpc": "2.0", "id": 1, "error": {"code": -32500, "message": "Application error.", "data": response.text}}

    config = zabbix_connection("https://192.0.2.201", "example-token", 60)
    for text, reason in (('No permissions to call "history.get".', "method_not_allowed_by_role"), ("Not authorized.", "token_rejected"),
                         ("API token expired.", "token_rejected"), ("Invalid parameter.", "api_method_or_parameters_rejected")):
        with patch("custom_components.netorbit.zabbix.bounded_json", side_effect=body), pytest.raises(ZabbixReadError, match=reason):
            await zabbix_get(SimpleNamespace(post=lambda *_a, text=text, **_k: Reply(text)), config, "history.get", {})


async def test_history_failure_is_not_partial_and_rotation_is_not_a_failure() -> None:
    allowed = True

    async def get(method, params):
        if method == "host.get":
            return [{"hostid": "101", "name": "Example"}]
        if method == "item.get" and params["filter"]["value_type"] == [0, 3]:
            return [{"hostid": "101", "itemid": str(n), "key_": "system.cpu.util", "name": "CPU", "value_type": "0", "lastvalue": "3",
                     "lastclock": "1767268700", "state": "0", "units": "%"} for n in range(1, 12)]
        if method == "history.get":
            if not allowed:
                raise ZabbixReadError("method_not_allowed_by_role")
            return [{"clock": str(1767268700 + n), "value": str(n)} for n in range(40)]
        return []

    first = await collect_zabbix(get, ZabbixSnapshot(), NOW.isoformat())
    assert first.history.status.status == "success" and "rotating_selected_history" in first.history.status.reasons
    assert first.maps.status.status == "success" and first.maps.status.reasons == ("no_maps_shared",)
    item = first.items.data[0]
    result = await item_history(get, item, 6, NOW)
    assert result["status"] == "success" and result["samples"] == 40 and result["points"][0] == [1767268700, 0]
    allowed = False
    second = await collect_zabbix(get, first, NOW.isoformat())
    assert second.history.status.status == "failed" and second.history.status.reasons == ("method_not_allowed_by_role",)
    assert second.history.data == first.history.data
    assert (await item_history(get, item, 6, NOW))["reason"] == "method_not_allowed_by_role"


async def test_monitoring_mapping_by_item_title_and_operator_map() -> None:
    async def get(method, params):
        if method == "host.get":
            return [{"hostid": "101", "host": "a", "name": "Example switch", "interfaces": [
                        {"interfaceid": "1", "ip": "192.0.2.2", "useip": "1", "type": "2"}]},
                    {"hostid": "102", "host": "b", "name": "Lost host", "interfaces": [
                        {"interfaceid": "2", "ip": "192.0.2.99", "useip": "1", "type": "1"}]}]
        if method == "item.get" and params["filter"]["value_type"] == [0, 3]:
            base = {"hostid": "101", "value_type": "3", "lastvalue": "5", "lastclock": "1767268700", "state": "0", "units": "bps"}
            return [{**base, "itemid": "1", "key_": "net.if.in[ifHCInOctets.77]", "name": "Interface Port 4(Printer): Bits received"},
                    {**base, "itemid": "2", "key_": "net.if.in[ens9]", "name": "Bits received"}]
        return []

    snapshot = await collect_zabbix(get, ZabbixSnapshot(), NOW.isoformat())
    devices = {"hub:sw": {"ip": "192.0.2.2", "interface_map": {"ens9": "Port 5"}, "interfaces": [{"name": "Port 4"}, {"name": "Port 5"}]}}
    rows, _ = zabbix_evidence(zabbix_connection("https://192.0.2.201", "example-token", 60), snapshot, devices, NOW)
    metrics = {row.context["item_id"]: row for row in rows["hub:sw"] if row.relationship_type == "monitoring_metric"}
    assert metrics["1"].local_interface == "Port 4" and metrics["1"].context["interface_basis"] == "name"
    assert metrics["2"].local_interface == "Port 5" and metrics["2"].context["interface_basis"] == "manual"
    lost = next(row for row in rows[None] if row.relationship_type == "monitoring_host")
    assert lost.context["mapping_reason"] == "no_device_with_this_address"


async def test_metric_history_service_refuses_items_the_atlas_does_not_show(hass: HomeAssistant, fake_net) -> None:
    _network(fake_net)

    async def get(*_args):
        return []

    with patch("custom_components.netorbit.coordinator.zabbix_get", side_effect=get):
        await _setup(hass, _entry("auto", zabbix={"url": "https://192.0.2.201", "token": "example-token", "interval": 60}))
        result = await hass.services.async_call("netorbit", "metric_history", {"item_id": "5"}, blocking=True, return_response=True)
    assert result["status"] == "failed" and result["reason"] == "item_not_collected"


def test_unreadable_search_error_is_a_value_error() -> None:
    assert issubclass(UtmstackReadError, ValueError)


def test_lldp_firewall_short_name_and_fqdn_follow_corroboration_not_port_numbers():
    from custom_components.netorbit.physical import PhysicalEndpoints

    nodes = {"hub:gateway": {"ip": "192.0.2.1", "names": ("edge", "edge.lab.example"), "mac": "00:00:5e:00:53:11"},
             "hub:ap": {"ip": "192.0.2.6", "names": ("hall-ap",), "mac": "00:00:5e:00:53:12"}}

    def adjacency(peer, address, name):
        return {"relationship_type": "protocol_adjacency", "local_device": "hub:core", "remote_device": peer,
                "freshness": "current", "context": {"system_name": name, "management_ip": address}}

    rows = reconcile_identities(nodes, [adjacency("EDGE.", "192.0.2.1", "edge.lab.example"),
                                       adjacency("edge.lab.example", "192.0.2.1", "edge"),
                                       adjacency("ambiguous", "192.0.2.1", "edge"),
                                       adjacency("ambiguous", "192.0.2.6", "hall-ap")], {})
    by_alias = {row.local_device: row for row in rows}
    assert by_alias["EDGE."].remote_device == by_alias["edge.lab.example"].remote_device == "hub:gateway"
    assert by_alias["ambiguous"].classification == "conflicting" and by_alias["ambiguous"].remote_device is None
    inventory = PhysicalEndpoints({"hub:core": {"interfaces": [
        {"name": "eth1", "if_index": 4, "bridge_ports": [7]},
        {"name": "eth4", "if_index": 7, "controller_port": 4},
    ]}})
    assert inventory.interface("hub:core", "7") == ("eth1", "resolved")
    assert inventory.interface("hub:core", "if-index:7") == ("eth4", "resolved")
    assert inventory.interface("hub:core", "unifi-port:4") == ("eth4", "resolved")


def test_host_local_execution_discards_alert_target_and_keeps_unknown_network_fields():
    parsed = parse_alert(_alert(id="host-event", name="Synthetic local launch", protocol=None,
                                description="A detailed description " * 70, lastEvent={
        "event": {"category": "process", "type": "start"}, "origin": {"ip": "192.0.2.8"},
        "severity": "notice",
    }))
    records = utmstack_detections([parsed, parsed])
    rows, _ = detection_evidence(records, {}, {"192.0.2.8": {"guest"}})
    [row] = rows
    assert row.local_device == "guest" and row.remote_device is None
    assert row.context["direction"] == "host_local" and row.context["destination_ip"] is None
    assert row.context["protocol"] is None and row.context["service"] is None
    assert len(row.context["reason"]) > 1000
    assert parse_alert(_alert(description="access_token: local-sensitive"))["reason"] is None


def test_fortilink_authentication_preserves_destination_only_match_and_unknown_protocol():
    parsed = parse_alert(_alert(name="Synthetic management login", severity=3, status=2, protocol=None, lastEvent={
        "origin": {"ip": "198.51.100.1"}, "target": {"ip": "198.51.100.2", "port": 22},
        "category": "authentication", "service": "ssh", "actionResult": "success", "severity": "notice",
    }), "11.4.11")
    rows, _ = detection_evidence(utmstack_detections([parsed]), {}, {"198.51.100.2": {"hub:managed"}})
    detail = rows[0].context
    assert detail["source_node"] is None and detail["source_ip"] == "198.51.100.1"
    assert detail["destination_node"] == "hub:managed" and detail["direction"] == "internal"
    assert (detail["service"], detail["protocol"], detail["authentication_result"], detail["disposition"]) == ("ssh", None, "success", None)
    assert detail["severity_label"] == "high"


def test_public_address_owner_requires_complete_translation_evidence_for_attribution():
    public, private, remote = "203.0.113.5", "192.0.2.18", "198.51.100.12"
    owners = {public: {"hub:firewall"}, private: {"scanner"}}
    wan = {public: {"hub:firewall"}}
    event = {
        "@timestamp": NOW.isoformat(), "protocol": "tcp", "sessionId": "synthetic-session",
        "origin": {"ip": public, "port": 51000, "original": {"ip": private, "port": 50000}},
        "target": {"ip": remote, "port": 443}, "subject": "Synthetic subject", "signature": "Example signature",
        "message": "Authorization: bearer synthetic-value", "sensor": "Synthetic sensor",
    }
    record = parse_alert(_alert(name="Synthetic flow", lastEvent=event))
    assert record["event_message"] is None and record["subject"] == "Synthetic subject"
    scanner = {"scanner": {"Device role": "Authorized scanner"}}
    rows, _ = detection_evidence(utmstack_detections([record]), {}, owners, scanner, wan_addresses=wan)
    detail = rows[0].context
    assert detail["source_node"] == "scanner"
    assert detail["source_address_owner"] == detail["source_nat_boundary"] == "hub:firewall"
    assert detail["source_original_ip"] == private and detail["destination_ip"] == remote
    assert detail["reported_by"] == "Synthetic sensor" and detail["session_id"] == "synthetic-session"
    assert detail["active"] and detail["source_admin_context"] == scanner["scanner"]
    for incomplete in ({**event, "origin": {"ip": public}}, {**event, "@timestamp": None}):
        record = parse_alert(_alert(lastEvent=incomplete))
        rows, _ = detection_evidence(utmstack_detections([record]), {}, owners, wan_addresses=wan)
        assert rows[0].context["source_node"] is None
        assert rows[0].context["source_address_owner"] == "hub:firewall"
    administrative = parse_alert(_alert(lastEvent={**event, "category": "configuration_change"}))
    assert utmstack_detections([administrative])[0]["event_role"] == "administrative_change"


@pytest.mark.parametrize("version", ["11.4.8", "11.4.11", "12"])
def test_suricata_event_structure_does_not_turn_signature_into_a_verdict(version):
    log = {
        "alert": {"signature": "ET DROP Example outbound wording", "action": "allowed"},
        "message": "Synthetic packet observation", "subject": "Synthetic subject",
        "flowId": 18446744073709551615, "sessionId": "synthetic-session",
    }
    event = {"@timestamp": NOW.isoformat(), "protocol": "TCP", "dataSource": "Synthetic passive sensor",
             "origin": {"ip": "198.51.100.40", "port": "40000"}, "target": {"ip": "192.0.2.8", "port": 443},
             "log" if version == "11.4.8" else "event": log}
    fields = {"status": 2, "severity": 3} if version.startswith("11") else {}
    if version == "11.4.8":
        fields["lastEvent"] = None
        fields["events"] = [{**event, "@timestamp": "2025-01-01T00:00:00Z"}, event]
    else:
        fields["lastEvent"] = event
    parsed = parse_alert(_alert(**fields), version)
    rows, _ = detection_evidence(utmstack_detections([parsed]), {}, {"192.0.2.8": {"fixture-destination"}})
    record = rows[0].context
    assert record["signature"] == log["alert"]["signature"]
    assert record["event_message"] == log["message"] and record["subject"] == log["subject"]
    assert record["flow_id"] == str(log["flowId"]) and record["session_id"] == log["sessionId"]
    assert record["reported_by"].endswith("Synthetic passive sensor")
    assert record["event_at"] == NOW.isoformat() and record["protocol"] == "TCP"
    assert record["disposition"] is None and record["normalized_disposition"] is None
