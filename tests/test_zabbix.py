"""Zabbix read-only polling, evidence matching and partial failure."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from homeassistant.core import HomeAssistant

from custom_components.netorbit.diagnostics import async_get_config_entry_diagnostics
from custom_components.netorbit.snmp import InterfaceInfo, InterfaceInventory
from custom_components.netorbit.zabbix import (
    MAX_HOSTS, ZabbixSnapshot, _metric, collect_zabbix, item_history, reported_interfaces, zabbix_connection,
    zabbix_evidence, zabbix_get,
)
from custom_components.netorbit.topology import CollectionStatus, ObservationSnapshot

from .test_auto_and_tools import SW_MAC, _network
from .test_integration import _entry, _node_states, _setup

URL = "https://192.0.2.201/zabbix"
TOKEN = "example-api-token"


async def test_zabbix_request_limits_methods_and_redirects() -> None:
    class Redirect:
        async def __aenter__(self):
            return SimpleNamespace(status=302)

        async def __aexit__(self, *_args):
            return None

    def post(url, **kwargs):
        assert url == URL + "/api_jsonrpc.php"
        assert kwargs["json"]["method"] == "host.get"
        assert kwargs["headers"]["Authorization"] == f"Bearer {TOKEN}"
        assert kwargs["allow_redirects"] is False and kwargs["ssl"] is True
        return Redirect()

    client = SimpleNamespace(post=post)
    conn = zabbix_connection(URL, TOKEN, 60)
    assert await zabbix_get(client, conn, "host.get", {}) is None
    with pytest.raises(ValueError):
        await zabbix_get(client, conn, "host.update", {})
    with pytest.raises(ValueError):
        zabbix_connection("http://192.0.2.201/zabbix", TOKEN, 60)


async def test_zabbix_host_batches_finish_without_losing_later_hosts() -> None:
    async def get(method, params):
        if method != "host.get":
            return []
        ids = params.get("hostids", list(map(str, range(1, MAX_HOSTS + 2))))
        return [{"hostid": ident} for ident in ids[:params["limit"]]]

    now = "2026-01-01T00:00:00+00:00"
    snapshot = await collect_zabbix(get, ZabbixSnapshot(), now)
    assert len(snapshot.hosts.data) == MAX_HOSTS
    assert snapshot.hosts.status.reasons == ("inventory_sweep_in_progress",)
    assert snapshot.items.status.reasons == ("host_inventory_partial",)
    assert snapshot.problems.data == [] and snapshot.problems.status.status == "success"
    snapshot = await collect_zabbix(get, snapshot, now)
    assert snapshot.hosts.status.status == "success"
    assert len(snapshot.hosts.data) == MAX_HOSTS + 1
    assert snapshot.hosts.data[-1]["host_id"] == str(MAX_HOSTS + 1)


async def test_item_overflow_prioritizes_interfaces_and_corelight(monkeypatch) -> None:
    monkeypatch.setattr("custom_components.netorbit.zabbix.MAX_ITEMS", 3)
    rows = [{"itemid": str(i), "key_": key, "hostid": "1", "value_type": "3", "state": "0"}
            for i, key in enumerate(("system.cpu.util", "vm.memory.size", "vfs.fs.size[/]",
                                     "icmpping", "net.if.in[uplink]", "corelight.source.zeek.state"), 1)]

    async def get(method, params):
        if method == "host.get":
            return [{"hostid": "1"}]
        if method != "item.get" or params["filter"]["value_type"] == [1]:
            return []
        if ids := params.get("itemids"):
            return [row for row in rows if row["itemid"] in ids]
        if params["output"] == ["itemid", "key_"]:
            assert params["sortfield"] == ["key_", "itemid"]
            return [{key: row[key] for key in params["output"]} for row in rows]
        return rows[:params["limit"]]

    first = await collect_zabbix(get, ZabbixSnapshot(), "2026-01-01T00:00:00+00:00")
    assert [row["item_id"] for row in first.items.data] == ["6", "5", "4"]
    assert first.items.status.status == "partial" and first.items.status.last_success_at is None
    assert first.items.status.reasons == ("inventory_sweep_in_progress",)
    final = await collect_zabbix(get, first, "2026-01-01T00:01:00+00:00")
    assert final.items.status.status == "success"
    assert [row["item_id"] for row in final.items.data] == ["6", "5", "4", "1", "2", "3"]


async def test_remote_sites_services_and_multiple_manual_objects_share_existing_items() -> None:
    def interface(ident, ip):
        return {"interfaceid": ident, "ip": ip, "useip": "1"}

    async def get(method, params):
        if method == "host.get":
            return [
                {"hostid": "1", "name": "Remote switch", "interfaces": [interface("11", "192.0.2.2")],
                 "tags": [{"tag": "netorbit.site", "value": "Example branch"}]},
                {"hostid": "2", "name": "Another monitoring object for the same switch"},
                {"hostid": "3", "name": "Synthetic web check", "interfaces": [interface("31", "127.0.0.1")],
                 "tags": [{"tag": "netorbit.depends_on", "value": "1"}]},
                {"hostid": "4", "name": "Unscoped switch", "interfaces": [interface("41", "192.0.2.2")]},
                {"hostid": "5", "name": "Excluded", "tags": [{"tag": "netorbit.scope", "value": "out_of_scope"}]},
                {"hostid": "6", "name": "Remote HTTPS availability", "interfaces": [interface("61", "192.0.2.22")],
                 "tags": [{"tag": "netorbit.depends_on", "value": "1"}]},
            ]
        if method == "item.get" and params["filter"]["value_type"] == [0, 3]:
            return [{"itemid": "50", "hostid": "2", "key_": "net.if.in[uplink]", "units": "bps",
                     "value_type": "3", "lastvalue": "0", "lastclock": "1767225600", "state": "0"}]
        return []

    stamp = datetime(2026, 1, 1, tzinfo=UTC)
    snapshot = await collect_zabbix(get, ZabbixSnapshot(), stamp.isoformat())
    devices = {
        "unifi:branch": {"ips": ("192.0.2.2", "192.0.2.22"), "sites": {"example branch"},
                         "zabbix_host_id": "2", "interfaces": [{"name": "uplink"}], "object_kind": "infrastructure"},
        "hub:local": {"ips": ("192.0.2.2",), "sites": {"headquarters"}},
    }
    rows, _ = zabbix_evidence(zabbix_connection(URL, TOKEN, 60), snapshot, devices, stamp)
    matched = [row.context for row in rows["unifi:branch"] if row.relationship_type == "monitoring_host"]
    assert [(row["host_id"], row["mapping_basis"]) for row in matched] == [("1", "identity"), ("2", "manual")]
    [item] = [row for row in rows["unifi:branch"] if row.relationship_type == "monitoring_metric"]
    assert item.local_interface == "uplink" and item.context["item_id"] == "50" and item.context["value"] == 0
    unmapped = {row.context["host_id"]: row.context for row in rows[None] if row.relationship_type == "monitoring_host"}
    assert unmapped["3"]["monitored_object_kind"] == "synthetic_check" and unmapped["3"]["reconciliation"] == "service_object"
    assert unmapped["4"]["reconciliation"] == "ambiguous"
    assert unmapped["5"]["reconciliation"] == "out_of_scope"
    assert unmapped["6"]["reconciliation"] == "service_object"
    dependencies = [row for row in rows[None] if row.relationship_type == "monitoring_dependency"]
    assert {row.context["host_id"] for row in dependencies} == {"3", "6"}
    assert {row.context["dependency_host_id"] for row in dependencies} == {"1"}


async def test_switch_serial_and_counter_history_preserve_unsigned_directions():
    when = datetime(2026, 1, 1, tzinfo=UTC)
    epoch = int(when.timestamp())
    maximum = (1 << 64) - 1
    items = [
        {"itemid": "70", "hostid": "8", "key_": "net.if.in[ifHCInOctets.11]",
         "name": "Interface port1(Uplink): Bits received", "value_type": "3",
         "lastclock": str(epoch), "lastvalue": str(maximum), "state": "0"},
        {"itemid": "71", "hostid": "8", "key_": "net.if.out[ifHCOutOctets.11]",
         "name": "Interface port2: Bits sent", "value_type": "3",
         "lastclock": str(epoch), "lastvalue": "37", "state": "0"},
    ]

    async def get(method, params):
        if method == "host.get":
            return [{"hostid": "8", "inventory": {"serialno_a": "fixture-123"}}]
        if method == "item.get" and params["filter"]["value_type"] == [0, 3]:
            return items
        if method == "history.get":
            value = maximum if params["itemids"] == ["70"] else 37
            return [{"clock": str(epoch), "value": str(value)}, {"clock": str(epoch - 60), "value": str(value - 1)}]
        return []

    snapshot = await collect_zabbix(get, ZabbixSnapshot(), when.isoformat())
    devices = {"hub:managed": {"serial": "FIXTURE-123", "interfaces": [
        {"name": "port1", "alias": "Uplink", "if_index": 11}, {"name": "port2", "if_index": 12},
    ]}}
    rows, _ = zabbix_evidence(zabbix_connection(URL, TOKEN, 60), snapshot, devices, when)
    rx, tx = [row for row in rows["hub:managed"] if row.relationship_type == "monitoring_metric"]
    assert rx.local_interface == "port1" and rx.context["exact_value"] == str(maximum)
    assert rx.context["history"] == [[epoch - 60, maximum - 1], [epoch, maximum]]
    assert tx.local_interface is None and tx.context["interface_resolution"] == "ambiguous"
    history = await item_history(get, snapshot.items.data[0], 1, when)
    assert history["points_exact"] == [[epoch - 60, str(maximum - 1)], [epoch, str(maximum)]]


async def test_corelight_maps_numeric_sensor_metrics_without_reading_master_log() -> None:
    async def get(method, params):
        if method == "host.get":
            return [{"hostid": "101", "host": "synthetic-sensor"}]
        if method == "item.get" and params["filter"]["value_type"] == [0, 3]:
            assert "corelight." in params["search"]["key_"]
            assert params["filter"]["value_type"] == [0, 3]
            item = {"hostid": "101", "value_type": "0", "lastclock": "1767225600", "state": "0", "units": "%"}
            return [
                {**item, "itemid": "51", "key_": "corelight.loss_percent", "lastvalue": "0"},
                {**item, "itemid": "52", "key_": "corelight.suricata_drop_percent", "lastclock": "0", "lastvalue": "0"},
                {**item, "itemid": "53", "key_": "corelight.stats", "value_type": "4", "lastvalue": "{}"},
                {**item, "itemid": "54", "key_": "corelight.source.loss.state", "lastclock": "1767225601", "lastvalue": "2"},
                {**item, "itemid": "55", "key_": "corelight.loss_sample_age_s", "lastclock": "1767225601", "lastvalue": "1800"},
            ]
        return []

    snapshot = await collect_zabbix(get, ZabbixSnapshot(), "2026-01-01T00:00:00+00:00")
    loss, drop, _, _ = snapshot.items.data
    assert loss["metric"] == "corelight.loss_percent" and loss["value"] == 0
    assert loss["sample_at"] == "2026-01-01T00:00:00+00:00" and loss["interface"] is None
    assert drop["value"] is None and drop["sample_at"] is None
    rows, _ = zabbix_evidence(
        zabbix_connection(URL, TOKEN, 60), snapshot, {}, datetime(2026, 1, 1, 0, 0, 2, tzinfo=UTC)
    )
    metrics = {record.context["key"]: record for record in rows[None] if record.relationship_type == "monitoring_metric"}
    assert metrics["corelight.loss_percent"].freshness == "stale"
    assert metrics["corelight.loss_sample_age_s"].freshness == "current"


async def test_corelight_metadata_and_receipt_belong_to_the_reporting_sensor() -> None:
    now = datetime(2026, 1, 1, 0, 0, 5, tzinfo=UTC)
    sample = "1767225600"
    common = {"lastclock": sample, "state": "0", "value_type": "3"}
    rows = [
        ("1", "corelight.loss_percent", "0", {"value_type": "0"}),
        ("1", "corelight.source.loss.state", "1", {}),
        ("1", "corelight.source.loss.event_at", "1767225590", {}),
        ("1", "corelight.source.loss.inspection", "incomplete", {"value_type": "1"}),
        ("1", "corelight.publication.loss.state", "on_schedule", {"value_type": "1"}),
        ("1", "corelight.export.last_received[utmstack]", sample, {}),
        ("1", "corelight.export.probe_state[utmstack]", "fresh", {"value_type": "1"}),
        ("2", "corelight.loss_percent", "0", {"value_type": "0", "lastclock": "0"}),
        ("2", "corelight.export.last_received[utmstack]", "0", {"lastclock": "0"}),
    ]

    async def get(method, params):
        if method == "host.get":
            return [{"hostid": "1"}, {"hostid": "2"}]
        if method == "item.get":
            return [row for i, (host, key, value, extra) in enumerate(rows, 1)
                    if int((row := {**common, **extra, "itemid": str(i), "hostid": host, "key_": key,
                                    "lastvalue": value})["value_type"]) in params["filter"]["value_type"]]
        return []

    snapshot = await collect_zabbix(get, ZabbixSnapshot(), now.isoformat())
    output, _ = zabbix_evidence(zabbix_connection(URL, TOKEN, 60), snapshot, {
        "sensor-a": {"zabbix_host_id": "1"}, "sensor-b": {"zabbix_host_id": "2"},
    }, now)
    a, b = ({row.context["key"]: row for row in output[host] if row.relationship_type == "monitoring_metric"}
            for host in ("sensor-a", "sensor-b"))
    loss = a["corelight.loss_percent"]
    assert loss.freshness == "current" and loss.context["value"] == 0
    assert loss.context["measurement_at"] == "2025-12-31T23:59:50+00:00"
    assert loss.context["publication_state"] == "on_schedule" and loss.context["inspection_state"] == "incomplete"
    assert a["corelight.export.last_received[utmstack]"].context["receiver_probe_state"] == "fresh"
    assert b["corelight.loss_percent"].context["value"] is None
    assert b["corelight.loss_percent"].observed_at is None and b["corelight.loss_percent"].freshness == "unknown"
    assert b["corelight.loss_percent"].context["sample_state"] == "not_yet_collected"
    assert b["corelight.loss_percent"].context["inspection_state"] is None
    assert b["corelight.export.last_received[utmstack]"].context["value"] is None
    assert output["sensor-a"][0].context["corelight_reported_capabilities"] == [
        "archive_publication", "receiver_probe", "receiver_timestamps", "source_inspection",
    ]
    assert output["sensor-b"][0].context["corelight_reported_capabilities"] == ["receiver_timestamps"]


async def test_monitoring_matches_without_changing_presence_and_keeps_failed_problems(hass: HomeAssistant, fake_net) -> None:
    _network(fake_net)
    fake_net.interfaces["192.0.2.2"] = InterfaceInventory({12: InterfaceInfo(name="eth12", oper_status=1)}, {1: 12})
    config = {"url": URL, "token": TOKEN, "interval": 60}
    entry = _entry("auto", zabbix=config)
    clock = str(int(datetime.now(UTC).timestamp()))
    host = {"hostid": "101", "host": "synthetic", "status": "0", "inventory": {"macaddress_a": SW_MAC}, "interfaces": [
        {"interfaceid": "61", "ip": "192.0.2.2", "useip": "1", "available": "2", "type": "2"},
    ]}
    item = {"hostid": "101", "lastclock": clock, "value_type": "3", "state": "0", "units": "bps"}
    payloads = {
        "host.get": [host],
        "problem.get": [{"eventid": "91", "objectid": "98", "clock": clock, "name": "Example down", "severity": "4"}],
        "trigger.get": [{"triggerid": "98", "hosts": [{"hostid": "101"}]}],
        "item.get": [
            {**item, "itemid": "51", "key_": "net.if.in[ifHCInOctets.12]", "lastvalue": "225000000"},
            {**item, "itemid": "52", "key_": "net.if.speed[ifHighSpeed.12]", "lastvalue": "1000000000"},
        ],
    }

    async def get(_session, _config, method, _params):
        if method == "item.get" and _params["filter"]["value_type"] == [1]:
            return []
        return payloads.get(method, [])

    def row(kind):
        return next(r for r in _node_states(hass)["core-switch"].attributes["relationship_evidence"]
                    if r["relationship_type"] == kind)

    with patch("custom_components.netorbit.coordinator.zabbix_get", side_effect=get) as called:
        await _setup(hass, entry)
        monitored = row("monitoring_host")
        assert monitored["context"]["interfaces"][0]["availability"] == "unavailable"
        assert _node_states(hass)["core-switch"].state == "online"
        before = row("monitoring_problem")
        assert before["context"]["severity"] == 4 and before["context"]["url"].endswith("triggerid=98&eventid=91")
        metric = row("monitoring_metric")
        assert metric["local_interface"] == "eth12" and metric["context"]["utilization_pct"] == 22.5
        assert TOKEN not in str(await async_get_config_entry_diagnostics(hass, entry))

        count = called.call_count
        await entry.runtime_data.async_refresh()
        assert called.call_count == count
        payloads["problem.get"] = None
        entry.runtime_data._last_zabbix_poll = None
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
        assert row("monitoring_problem") == {**before, "freshness": "stale"}
        status = _node_states(hass)["Router"].attributes["topology_collections"]
        assert status["zabbix_hosts"]["status"] == "success" and status["zabbix_problems"]["status"] == "failed"


async def test_zabbix_incremental_event_and_history_and_partial_causes():
    calls = []
    async def get(method, params):
        calls.append((method, params))
        if method == "host.get":
            return [{"hostid": "101", "name": "Example sensor"}]
        if method == "item.get":
            if params["filter"]["value_type"] == [1]:
                return [{"hostid": "101", "itemid": "42", "key_": "corelight.yara.broker_state", "value_type": "1",
                         "lastvalue": "expected_disabled", "lastclock": "1767225580", "state": "0"}]
            return [{"hostid": "101", "itemid": "41", "key_": "system.cpu.util", "value_type": "0",
                     "lastvalue": "34", "lastclock": "1767225580", "state": "0"}]
        if method == "event.get" and "eventid_from" not in params:
            return [{"eventid": "237", "objectid": "33", "clock": "1767225580", "value": "1",
                     "tags": [{"tag": "scope", "value": "security"}], "hosts": [{"hostid": "101"}]}]
        if method == "history.get":
            return [{"clock": "1767225580", "value": "34"}]
        if method == "map.get":
            raise TimeoutError
        return []

    now = "2026-01-01T00:00:00+00:00"
    first = await collect_zabbix(get, ZabbixSnapshot(), now)
    assert first.maps.status.reasons == ("request_timeout",)
    assert first.history.data == {"41": [[1767225580, 34.0]]}
    second = await collect_zabbix(get, first, now)
    assert second.events.data[0]["category"] == "security_control"
    assert second.items.data[-1]["status_value"] == "expected_disabled"
    assert [p.get("eventid_from") for method, p in calls if method == "event.get"] == [None, "238"]
    assert [p["time_from"] for method, p in calls if method == "history.get"] == [1767222000, 1767225580]


async def test_hourly_item_remains_fresh_and_absent_values_keep_their_state():
    now = datetime(2026, 1, 1, 1, tzinfo=UTC)

    async def get(method, params):
        if method == "host.get":
            return [{"hostid": "61", "host": "fixture"}]
        if method == "item.get" and params["filter"]["value_type"] == [0, 3]:
            base = {"hostid": "61", "state": "0", "units": "B", "value_type": "3", "lastvalue": "123"}
            return [
                {**base, "itemid": "71", "key_": "vfs.fs.size[/fixture,used]", "lastclock": str(int(now.timestamp()) - 3500), "delay": "1h"},
                {**base, "itemid": "72", "key_": "vfs.fs.size[/fixture,free]", "lastclock": "0", "delay": "1h"},
                {**base, "itemid": "73", "key_": "vfs.fs.size[/old,used]", "lastclock": str(int(now.timestamp()) - 7500), "delay": "1h"},
                {**base, "itemid": "74", "key_": "vfs.fs.size[/unsupported,used]", "state": "1", "lastclock": "0", "delay": "1h"},
            ]
        return []

    snapshot = await collect_zabbix(get, ZabbixSnapshot(), now.isoformat())
    rows, _ = zabbix_evidence(zabbix_connection(URL, TOKEN, 60), snapshot, {}, now)
    metrics = {row.context["item_id"]: row for row in rows[None] if row.relationship_type == "monitoring_metric"}
    assert metrics["71"].freshness == "current" and metrics["71"].context["sampling_interval_s"] == 3600
    assert metrics["72"].context["sample_state"] == "not_yet_collected" and metrics["72"].context["value"] is None
    assert metrics["73"].freshness == "stale"
    assert metrics["74"].context["sample_state"] == "unsupported" and metrics["74"].context["value"] is None


def test_maintenance_problem_classification_preserves_open_state():
    from custom_components.netorbit.zabbix import _problem

    tag = lambda key, value: {"tag": key, "value": value}
    problem = {"eventid": "123", "objectid": "456", "severity": "4", "suppressed": "0",
               "tags": [tag("scope", "ips"), tag("disposition", "planned_replacement")]}
    for title in ("FortiGuard security subscription expired", "IPS signature database is stale",
                  "FortiGate: Service [Antivirus]: License status is Expired (10)", "FortiGate: New available firmware found"):
        row = _problem({**problem, "name": title})
        assert row["category"] == "security_control" and "detection" not in row
        assert row["administrative_disposition"] == "planned_replacement"
        assert not row["suppressed"] and not row["acknowledged"]
    performance = _problem({**problem, "name": "Ingress discards",
                            "tags": [tag("scope", "performance")]})
    assert performance["category"] == "performance" and "detection" not in performance


def _interface_items(host, clock, rows):
    return [{"hostid": host, "itemid": str(900 + number), "key_": key, "name": name, "lastclock": str(clock),
             "lastvalue": value, "value_type": "3", "state": "0", "units": "", "delay": "1m"}
            for number, (key, name, value) in enumerate(rows)]


def test_reported_interfaces_pair_index_and_name_and_drop_conflicts():
    now = datetime(2030, 1, 1, 12, tzinfo=UTC)
    fresh, old = int(now.timestamp()) - 60, int(now.timestamp()) - 7200
    raw = _interface_items("2300", fresh, [
        ("net.if.status[ifOperStatus.4]", "Interface site-lan(): Operational status", "1"),
        ("net.if.in[ifHCInOctets.4]", "Interface site-lan(): Bits received", "10"),
        ("net.if.in[ifHCInOctets.5]", "Interface monitor1(Mirror port): Bits received", "10"),
        # The same index named two ways, and one name on two indexes, are both left out.
        ("net.if.in[ifHCInOctets.6]", "Interface uplink-a(): Bits received", "10"),
        ("net.if.out[ifHCOutOctets.6]", "Interface uplink-b(): Bits sent", "10"),
        ("net.if.in[ifHCInOctets.7]", "Interface spare(): Bits received", "10"),
        ("net.if.in[ifHCInOctets.8]", "Interface spare(): Bits received", "10"),
        # A label without an index in the key, and a non-interface item, add nothing.
        ("net.if.in[eth9]", "Interface eth9(): Bits received", "10"),
        ("system.uptime", "Interface wan9(): Uptime", "10"),
    ]) + _interface_items("2301", old, [("net.if.in[ifHCInOctets.3]", "Interface wan1(): Bits received", "10")])
    items = [metric for row in raw if (metric := _metric(row))]
    snapshot = ObservationSnapshot(items, CollectionStatus("success", now.isoformat(), now.isoformat(), ()))
    assert reported_interfaces(snapshot, now) == {
        "2300": [
            {"name": "site-lan", "alias": None, "if_index": 4, "if_index_source": "zabbix",
             "source": "zabbix_interfaces", "freshness": "current", "oper_status": 1},
            {"name": "monitor1", "alias": "Mirror port", "if_index": 5, "if_index_source": "zabbix",
             "source": "zabbix_interfaces", "freshness": "current"},
        ],
        "2301": [{"name": "wan1", "alias": None, "if_index": 3, "if_index_source": "zabbix",
                  "source": "zabbix_interfaces", "freshness": "stale"}],
    }
    failed = ObservationSnapshot(items, CollectionStatus("failed", now.isoformat(), now.isoformat(), ()))
    assert {row["freshness"] for rows in reported_interfaces(failed, now).values() for row in rows} == {"stale"}


async def test_manual_span_resolves_ports_from_the_bound_zabbix_host(hass: HomeAssistant, fake_net) -> None:
    _network(fake_net)
    stamp = datetime.now(UTC).replace(microsecond=0).isoformat()
    remote = {"id": "branch", "name": "Fixture branch", "type": "router", "host": "198.51.100.1",
              "fields": {"Topology role": "remote gateway", "Zabbix host ID": "2300",
                         "SPAN source": "site-lan", "SPAN destination": "monitor1", "SPAN direction": "both",
                         "SPAN verified at": stamp}}
    entry = _entry("auto", hubs=[remote], zabbix={"url": URL, "token": TOKEN, "interval": 60})
    clock = int(datetime.now(UTC).timestamp())
    payloads = {
        "host.get": [{"hostid": "2300", "host": "fixture-branch", "status": "0", "interfaces": [
            {"interfaceid": "71", "ip": "198.51.100.1", "useip": "1", "available": "1", "type": "2"}]}],
        "item.get": _interface_items("2300", clock, [
            ("net.if.in[ifHCInOctets.4]", "Interface site-lan(): Bits received", "10"),
            ("net.if.in[ifHCInOctets.5]", "Interface monitor1(): Bits received", "10"),
        ]),
    }

    async def get(_session, _config, method, params):
        if method == "item.get" and params["filter"]["value_type"] == [1]:
            return []
        return payloads.get(method, [])

    with patch("custom_components.netorbit.coordinator.zabbix_get", side_effect=get):
        await _setup(hass, entry)
    nodes = {state.attributes["node_key"]: {**state.attributes, "name": state.attributes["label"]}
             for state in _node_states(hass).values()}
    rows = [row for node in nodes.values() for row in node.get("relationship_evidence") or ()]
    [span] = [row for row in rows if row["relationship_type"] == "span_observation"]
    assert (span["local_interface"], span["remote_interface"]) == ("site-lan", "monitor1")
    assert (span["context"]["local_interface_resolution"], span["context"]["remote_interface_resolution"]) == (
        "resolved", "resolved")
    metrics = {row["context"]["key"]: row for row in rows if row["relationship_type"] == "monitoring_metric"}
    assert metrics["net.if.in[ifHCInOctets.5]"]["local_interface"] == "monitor1"
    assert metrics["net.if.in[ifHCInOctets.5]"]["context"]["interface_resolution"] == "resolved"


@pytest.mark.parametrize(("ping", "available", "counted", "expected"), [
    ("1", "0", True, "online"), ("0", "1", True, "online"), ("0", "2", True, "stale"), ("1", "1", False, "stale"),
])
async def test_device_the_monitoring_server_reaches_is_online(
    hass: HomeAssistant, fake_net, ping, available, counted, expected,
) -> None:
    """Home Assistant's own ping gets no reply from the remote gateway in any of these cases."""
    _network(fake_net)
    remote = {"id": "branch", "name": "Fixture branch", "type": "router", "host": "198.51.100.1",
              "fields": {"Topology role": "remote gateway", "Zabbix host ID": "2300"}}
    provider = {"id": "provider", "name": "Fixture provider", "type": "other", "fields": {"Topology role": "ISP"}}
    entry = _entry("auto", hubs=[remote, provider], zabbix={"url": URL, "token": TOKEN, "interval": 60},
                   controller_presence=counted, stale_hours=0)
    clock = str(int(datetime.now(UTC).timestamp()))
    payloads = {
        "host.get": [{"hostid": "2300", "host": "fixture-branch", "status": "0", "interfaces": [
            {"interfaceid": "71", "ip": "198.51.100.1", "useip": "1", "available": available, "type": "2"}]}],
        "item.get": [{"itemid": "9", "hostid": "2300", "key_": "icmpping", "name": "ICMP ping", "value_type": "3",
                      "lastvalue": ping, "lastclock": clock, "units": "", "status": "0", "state": "0"}],
    }

    async def get(_session, _config, method, params):
        return payloads.get(method, [])

    with patch("custom_components.netorbit.coordinator.zabbix_get", side_effect=get):
        await _setup(hass, entry)
    states = {state.attributes["node_key"]: state.state for state in _node_states(hass).values()}
    assert states["hub:branch"] == expected
    assert states["hub:provider"] not in ("stale", "online")


@pytest.mark.parametrize("watched", [True, False])
async def test_a_device_the_monitoring_server_watches_stays_on_the_map_while_it_is_down(hass: HomeAssistant, fake_net, freezer, watched) -> None:
    from .test_integration import GATEWAY, MAC_A, MAC_B, _advance

    fake_net.alive = {GATEWAY, "192.0.2.10", "192.0.2.11"}
    fake_net.arp = {GATEWAY: "00:00:5e:00:53:01", "192.0.2.10": MAC_A, "192.0.2.11": MAC_B}
    entry = _entry("auto", zabbix={"url": URL, "token": TOKEN, "interval": 60})
    host = {"hostid": "2300", "host": "fixture-server", "status": "0" if watched else "1", "interfaces": [
        {"interfaceid": "71", "ip": "192.0.2.11", "useip": "1", "available": "2", "type": "1"}]}

    async def get(_session, _config, method, params):
        return [host] if method == "host.get" else []

    with patch("custom_components.netorbit.coordinator.zabbix_get", side_effect=get):
        await _setup(hass, entry)
        coordinator = entry.runtime_data
        assert MAC_B in coordinator.data.nodes
        fake_net.alive.discard("192.0.2.11")
        coordinator._seen[MAC_B]["last_seen"] = (datetime.now(UTC) - timedelta(days=40)).isoformat()
        for _ in range(3):
            await _advance(hass, freezer, 61)
        assert (MAC_B in coordinator.data.nodes) is watched


async def test_use_is_compared_with_the_same_hour_yesterday_and_a_week_ago():
    now = datetime(2026, 1, 10, tzinfo=UTC)
    stamp, calls = int(now.timestamp()), []
    keys = {"41": "system.cpu.util", "42": "vfs.fs.dependent.size[/,pused]", "43": "vm.memory.size[pavailable]", "44": "fgate.memory.util"}

    async def get(method, params):
        if method == "host.get":
            return [{"hostid": "101", "name": "Example"}]
        if method == "item.get" and params["filter"]["value_type"] == [0, 3]:
            return [{"hostid": "101", "itemid": ident, "key_": key, "units": "%", "value_type": "0", "lastvalue": "50",
                     "lastclock": str(stamp - 20), "state": "0"} for ident, key in keys.items()]
        if method == "history.get" and len(params["output"]) == 3 and "itemid" in params["output"]:
            calls.append(params)
            days = (stamp - params["time_till"]) // 86400
            if days == 7:
                raise TimeoutError
            return [{"itemid": ident, "clock": str(params["time_till"] - 60 * i), "value": str(50 - 10 * days + i)}
                    for ident in params["itemids"] if ident != "44" for i in range(3)] + [{"itemid": "999", "value": "1"}, {"value": "x"}]
        return []

    snapshot = await collect_zabbix(get, ZabbixSnapshot(), now.isoformat())
    assert [call["itemids"] for call in calls] == [["41", "42", "44"]] * 3, "free memory is not use"
    assert all(call["time_till"] - call["time_from"] == 4200 for call in calls)
    rows, _ = zabbix_evidence(zabbix_connection(URL, TOKEN, 60), snapshot, {}, now)
    context = {row.context["item_id"]: row.context for row in rows[None] if row.relationship_type == "monitoring_metric"}
    assert (context["41"]["usage"], context["41"]["average_1h"], context["41"]["average_1d_ago"]) == ("cpu", 51, 41)
    assert "average_7d_ago" not in context["41"] and "average_1h" not in context["44"] and "usage" not in context["43"]
    again = await collect_zabbix(get, snapshot, (now + timedelta(minutes=5)).isoformat())
    assert len(calls) == 3 and again.baselines == snapshot.baselines, "each item is asked hourly"
    await collect_zabbix(get, again, (now + timedelta(minutes=61)).isoformat())
    assert len(calls) == 6
