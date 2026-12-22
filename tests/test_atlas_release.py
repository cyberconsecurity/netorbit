"""Exercise every Atlas evidence layer through one Home Assistant config entry."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import patch
from urllib.parse import urlsplit

from homeassistant.core import HomeAssistant

from custom_components.netorbit.fortinet import ARP_PATH, DEVICES_PATH, INTERFACES_PATH, LLDP_PATH, STATUS_PATH
from custom_components.netorbit.snmp import InterfaceInfo, InterfaceInventory

from .test_auto_and_tools import AP_MAC, NAS_MAC, TV_MAC
from .test_fortinet import ARP, CORE, DEVICES, EDGE, INTERFACES, LLDP, STATUS, _lab, _port
from .test_integration import _entry, _node_states, _setup
from .test_tap import TAP
from .test_unifi_direct import _unifi


async def test_release_candidate_collects_and_queries_all_layers(hass: HomeAssistant, fake_net):
    _lab(fake_net)
    timestamp = int(datetime.now(UTC).timestamp())
    _unifi(hass, [{"mac": TV_MAC, "ap_mac": AP_MAC, "last_seen": timestamp - 30, "essid": "Demo WLAN"}], [])
    fake_net.interfaces["192.0.2.2"] = InterfaceInventory({
        101: InterfaceInfo(name="eth1", admin_status=1, oper_status=1, speed_mbps=1000),
    }, {1: 101})
    config = {
        "fortigate_host": "192.0.2.1", "fortigate_token": "example-forti-token",
        "proxmox_clusters": {"demo": {
            "url": "https://192.0.2.200:8006", "token_id": "atlas@pve!demo", "token_secret": "example-pve-token",
        }},
        "garland_taps": [TAP],
        "zabbix": {"url": "https://192.0.2.201/zabbix", "token": "example-zabbix-token", "interval": 60},
    }
    entry = _entry("auto", **config)

    async def fortinet(_coord, path):
        return {
            ARP_PATH: ARP, DEVICES_PATH: DEVICES, INTERFACES_PATH: INTERFACES, LLDP_PATH: LLDP, STATUS_PATH: STATUS,
            "/api/v2/cmdb/system/interface": {"results": [{"name": "demo-vlan", "type": "vlan", "vlanid": 7}]},
        }.get(urlsplit(path).path, {"results": []})

    async def proxmox(_session, _connection, path):
        return {
            "/nodes": [{"node": "demo-node", "status": "online"}],
            "/cluster/resources?type=vm": [{"vmid": 100, "type": "lxc", "node": "demo-node", "status": "running"}],
            "/nodes/demo-node/network": [{"iface": "bridge0", "type": "bridge"}],
            "/nodes/demo-node/lxc/100/config?current=1": {"net0": f"name=eth0,bridge=bridge0,hwaddr={NAS_MAC},tag=7"},
        }[path]

    async def zabbix(_session, _connection, method, _params):
        if method == "item.get" and _params["filter"]["value_type"] == [1]:
            return []
        return {
            "host.get": [{"hostid": "11", "interfaces": [{"interfaceid": "12", "ip": "192.0.2.2", "useip": "1"}]}],
            "problem.get": [{"eventid": "13", "objectid": "14", "clock": str(timestamp), "severity": "4"}],
            "trigger.get": [{"triggerid": "14", "hosts": [{"hostid": "11"}]}],
            "item.get": [{"itemid": "15", "hostid": "11", "key_": "net.if.in[ifHCInOctets.101]",
                          "lastclock": str(timestamp), "lastvalue": "100", "value_type": "3", "state": "0", "units": "bps"}],
        }.get(method, [])

    with (
        patch("custom_components.netorbit.coordinator.NetOrbitCoordinator._fortigate_get", autospec=True, side_effect=fortinet),
        patch("custom_components.netorbit.coordinator.proxmox_get", side_effect=proxmox),
        patch("custom_components.netorbit.coordinator.zabbix_get", side_effect=zabbix),
    ):
        await _setup(hass, entry)
        data = entry.runtime_data.data
        rows = [r for node in data.nodes.values() for r in node.relationship_evidence or ()]
        assert {
            "mac_reachability", "protocol_adjacency", "interface_configuration", "wireless_association",
            "virtual_interface", "tap_forwarding", "monitor_copy", "monitoring_problem", "monitoring_metric",
        } <= {r["relationship_type"] for r in rows}
        response = await hass.services.async_call(
            "netorbit", "query_atlas", {"dataset": "diagnostics"}, blocking=True, return_response=True,
        )
        assert response["redacted"] and any(r["code"] == "monitoring_problem" for r in response["items"])


async def test_fortiswitch_zabbix_publishes_full_port_inventory(hass: HomeAssistant, fake_net):
    _lab(fake_net)
    stamp = int(datetime.now(UTC).timestamp())
    sizes = {CORE: 28, EDGE: 10}
    switches, hosts, items, hubs = [], [], [], []
    metrics = (
        ("in", "ifHCInOctets", "bps", 120_000_000), ("out", "ifHCOutOctets", "bps", 30_000_000),
        ("speed", "ifHighSpeed", "bps", 1_000_000_000), ("status", "ifOperStatus", "", 1),
        ("in.errors", "ifInErrors", "pps", 2), ("out.errors", "ifOutErrors", "pps", 3),
        ("in.discards", "ifInDiscards", "pps", 5), ("out.discards", "ifOutDiscards", "pps", 7),
        ("adminstatus", "ifAdminStatus", "", 1),
        ("in.errors.total", "ifInErrors", "packets", 9_007_199_254_740_995),
        ("out.errors.total", "ifOutErrors", "packets", 21),
        ("in.discards.total", "ifInDiscards", "packets", 137),
        ("out.discards.total", "ifOutDiscards", "packets", 17),
    )
    for hostid, base in enumerate(STATUS["results"], 11):
        original = {row["interface"]: row for row in base["ports"]}
        ports = [dict(original.get(f"port{n}") or _port(n, True, 1000)) for n in range(1, sizes[base["serial"]] + 1)]
        switches.append({**base, "ports": ports})
        if base["serial"] == CORE:
            ports[0].update(speed=10, rx_bytes="18446744073709551600", rx_discards=125_000)
            ports[1].update(status="up", speed=100)
            ports[2].update(status="down", speed=1000, tx_packets="9007199254740995")
            ports[3].update(status="up", speed=1000)
            switches[-1]["ports"] = [*ports, {"interface": "internal", "rx_jabbers": 9001, "tx_oversize": 30}]
        hosts.append({"hostid": str(hostid), "interfaces": [{"interfaceid": str(hostid * 10),
                      "ip": base["connecting_from"], "useip": "1"}]})
        address = base["connecting_from"]
        hubs.append({"id": f"fixture-forti-{hostid}", "name": f"Fixture switch {hostid}", "host": address,
                     "type": "switch", "source": "fortigate", "forti_serial": base["serial"]})
        fake_net.snmp[address] = fake_net.snmp["192.0.2.2"]
        fake_net.interfaces[address] = InterfaceInventory({
            1000 + port: InterfaceInfo(name=f"0/{port}", if_type=6, oper_status=1)
            for port in range(1, len(ports) + 1)
        })
        for n, port in enumerate(ports, 101):
            for metric, oid, units, value in metrics:
                items.append({"itemid": str(1000 + len(items)), "hostid": str(hostid), "key_": f"net.if.{metric}[{oid}.{n}]",
                              "name": f"Interface 0/{n - 100}(Synthetic alias): {metric}", "units": units, "lastclock": str(stamp),
                              "lastvalue": str(value), "value_type": "3", "state": "0", "delay": "60s"})

    async def fortinet(_coord, path):
        return {ARP_PATH: ARP, DEVICES_PATH: DEVICES, INTERFACES_PATH: INTERFACES, LLDP_PATH: LLDP,
                STATUS_PATH: {**STATUS, "results": switches},
                "/api/v2/cmdb/system/interface": {"results": [
                    {"name": "FortiLink", "vdom": "fixture", "type": "aggregate", "fortilink": "enable"},
                ]},
                "/api/v2/cmdb/switch-controller/managed-switch": {"results": [
                    {"switch-id": CORE, "vdom": "fixture", "ports": [
                        {"port-name": "port3", "status": "up", "speed": "1000full"},
                    ]},
                ]}}.get(urlsplit(path).path, {"results": []})

    async def zabbix(_session, _connection, method, params):
        if method == "item.get":
            return items if params["filter"]["value_type"] == [0, 3] else []
        if method == "history.get":
            return [{"clock": str(stamp - delta), "value": "1000000"} for delta in (0, 60, 120)]
        return hosts if method == "host.get" else []

    entry = _entry("auto", hubs=hubs, fortigate_host="192.0.2.1", fortigate_token="example-forti-token",
                   zabbix={"url": "https://192.0.2.201/zabbix", "token": "example-zabbix-token", "interval": 60})

    def published():
        by_key = {state.attributes["node_key"]: state.attributes for state in _node_states(hass).values()}
        return {hub["forti_serial"]: by_key[f"hub:{hub['id']}"] for hub in entry.options["hubs"] if hub.get("forti_serial")}

    def port_metrics(attributes):
        return [row for row in attributes["relationship_evidence"] if row["relationship_type"] == "monitoring_metric"]

    with (
        patch("custom_components.netorbit.coordinator.NetOrbitCoordinator._fortigate_get", autospec=True, side_effect=fortinet),
        patch("custom_components.netorbit.coordinator.zabbix_get", side_effect=zabbix),
    ):
        await _setup(hass, entry)
        states = published()
        assert set(states) == set(sizes)
        assert sum(port["physical"] is True for a in states.values() for port in a["interfaces"]) == 38
        assert sum(len(port_metrics(a)) for a in states.values()) == 494
        for source in switches:
            serial = source["serial"]
            a = states[serial]
            names = {port["name"] for port in a["interfaces"] if port["physical"] and port["source"] == "fortiswitch_status"}
            assert len(names) == sizes[serial]
            assert not any(port["name"].startswith("0/") for port in a["interfaces"])
            assert len(port_metrics(a)) == sizes[serial] * 13
            assert {metric["local_interface"] for metric in port_metrics(a)} == names
            assert {(row["context"]["interface_basis"], row["freshness"], row["context"]["sampling_interval_s"])
                    for row in port_metrics(a)} == {("name", "current", 60)}
            management = next(row for row in a["relationship_evidence"] if row["relationship_type"] == "management_address")
            assert (management["context"]["ip"], management["source"], management["freshness"]) == (
                source["connecting_from"], "fortiswitch_status", "current")
        core = states[CORE]
        interfaces = {iface["name"]: iface for iface in core["interfaces"]}
        assert [interfaces[f"port{n}"]["negotiated_speed_mbps"] for n in (1, 2, 3, 4)] == [10, 100, None, 1000]
        assert interfaces["port3"]["admin_status"] == "up"
        assert interfaces["port3"]["operational_up"] is False
        assert interfaces["port3"]["configured_speed"] == "1000full"
        assert interfaces["port3"]["interface_id"] == f"fortiswitch:{CORE.lower()}:port3"
        assert interfaces["internal"]["physical"] is False
        assert interfaces["internal"]["legacy_ports"] == []
        assert interfaces["internal"]["vdom"] == "fixture"
        assert all(port["vdom"] == "fixture" and port["fortilink_parent"] == core["node_key"]
                   for port in states[EDGE]["interfaces"])
        counters = {row["local_interface"]: row for row in core["relationship_evidence"]
                    if row["relationship_type"] == "interface_counters"}
        assert counters["internal"]["local_port"] is None
        assert counters["internal"]["context"]["counter_scope"] == "logical_interface"
        assert counters["internal"]["context"]["counters"] == {"rx_jabbers": "9001", "tx_oversize": "30"}
        assert counters["port1"]["context"]["counters"]["rx_bytes"] == "18446744073709551600"
        assert counters["port3"]["context"]["counters"]["tx_packets"] == "9007199254740995"
        assert counters["port3"]["context"]["counter_rates"] == {}
        sample = next(row for row in port_metrics(core) if row["context"]["metric"] == "net.if.in")
        assert sample["context"]["utilization_pct"] == 12
        assert len(sample["context"]["history"]) == 3
        edge8 = {row["context"]["metric"]: row["context"] for row in port_metrics(states[EDGE])
                 if row["local_interface"] == "port8"}
        assert edge8["net.if.in.discards"]["value"] == 5 and edge8["net.if.in.discards"]["direction"] == "rx"
        assert edge8["net.if.out.discards"]["value"] == 7 and edge8["net.if.out.discards"]["direction"] == "tx"
        assert edge8["net.if.in.discards"]["measurement_kind"] == "rate"
        assert edge8["net.if.in.discards.total"]["measurement_kind"] == "cumulative_counter"
        assert edge8["net.if.in.errors.total"]["exact_value"] == "9007199254740995"
        assert edge8["net.if.adminstatus"]["measurement_kind"] == "administrative_state"
        assert edge8["net.if.status"]["measurement_kind"] == "operational_state"

        from custom_components.netorbit.actions import query_atlas

        queried = query_atlas(entry.runtime_data, dataset="performance", limit=100)["items"]
        assert any(row.get("measurement_kind") == "rate" and row.get("direction") == "rx" for row in queried)
        assert all("packet_loss" not in row for row in queried)
        isl = [row for a in states.values() for row in a["relationship_evidence"] if row["context"].get("protocol") == "isl"]
        assert {(row["local_interface"], row["remote_interface"]) for row in isl} == {("port23", "port8"), ("port8", "port23")}

        items[0]["lastclock"] = str(stamp - 600)
        items[1]["name"] = "Interface missing-port: out"
        items[15]["lastclock"] = str(stamp + 120)
        entry.runtime_data._last_zabbix_poll = None
        await entry.runtime_data.async_refresh()
        refreshed = {row["context"]["item_id"]: row for row in port_metrics(published()[CORE])}
        assert refreshed["1000"]["freshness"] == "stale"
        assert "utilization_pct" not in refreshed["1000"]["context"]
        assert refreshed["1001"]["local_interface"] is None
        assert refreshed["1001"]["context"]["interface_resolution"] == "unresolved"
        assert refreshed["1013"]["freshness"] == "current"
        assert "utilization_pct" not in refreshed["1013"]["context"]
