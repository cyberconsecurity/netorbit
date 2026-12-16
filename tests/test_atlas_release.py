"""Exercise every Atlas evidence layer through one Home Assistant config entry."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import patch
from urllib.parse import urlsplit

from homeassistant.core import HomeAssistant

from custom_components.netorbit.fortinet import ARP_PATH, DEVICES_PATH, INTERFACES_PATH, LLDP_PATH, STATUS_PATH
from custom_components.netorbit.snmp import InterfaceInfo, InterfaceInventory

from .test_auto_and_tools import AP_MAC, NAS_MAC, TV_MAC
from .test_fortinet import ARP, DEVICES, INTERFACES, LLDP, STATUS, _lab
from .test_integration import _entry, _setup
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
