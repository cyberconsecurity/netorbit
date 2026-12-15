"""Synthetic Proxmox topology and read-only connection tests."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from homeassistant.core import HomeAssistant

from custom_components.netorbit.diagnostics import async_get_config_entry_diagnostics
from custom_components.netorbit.proxmox import parse_guest_network, proxmox_connection, proxmox_get

from .test_auto_and_tools import NAS_MAC, _network
from .test_integration import _entry, _node_states, _setup

TOKEN_ID = "atlas@pve!monitor"
TOKEN_SECRET = "synthetic-token"


@pytest.mark.parametrize("url", [
    "http://192.0.2.200:8006", "https://operator@192.0.2.200", "https://192.0.2.200/internal",
    "https://192.0.2.200:invalid", "https://192.0.2.200?target=external",
])
def test_connection_requires_an_https_origin(url: str) -> None:
    with pytest.raises(ValueError):
        proxmox_connection(url, TOKEN_ID, TOKEN_SECRET)


async def test_proxmox_get_requires_verified_tls_and_rejects_redirects() -> None:
    class Redirect:
        async def __aenter__(self):
            return SimpleNamespace(status=302)

        async def __aexit__(self, *_args):
            return None

    def get(url, **kwargs):
        assert url == "https://192.0.2.200:8006/api2/json/nodes"
        assert kwargs["ssl"] is True and kwargs["allow_redirects"] is False
        assert kwargs["headers"]["Authorization"] == f"PVEAPIToken={TOKEN_ID}={TOKEN_SECRET}"
        return Redirect()

    config = proxmox_connection("https://192.0.2.200:8006", TOKEN_ID, TOKEN_SECRET)
    assert await proxmox_get(SimpleNamespace(get=get), config, "/nodes") is None


def test_lxc_network_preserves_configured_interface_and_addresses() -> None:
    config = {"net0": f"name=eth0,bridge=vmbr2,hwaddr={NAS_MAC},ip=198.51.100.9/24,ip6=auto,type=veth,tag=23"}
    state = parse_guest_network(config, "node-a")
    nic = state.interfaces[0]
    assert state.host == "node-a" and nic["guest_name"] == "eth0"
    assert nic["addresses"] == ["198.51.100.9/24"] and nic["vlan_id"] == 23 and nic["mac"] == NAS_MAC


async def test_proxmox_migration_retains_scoped_network_evidence(hass: HomeAssistant, fake_net) -> None:
    _network(fake_net)
    cluster_a = {"url": "https://192.0.2.200:8006", "token_id": TOKEN_ID, "token_secret": TOKEN_SECRET}
    cluster_b = {**cluster_a, "url": "https://192.0.2.201:8006"}
    entry = _entry("auto", proxmox_clusters={"alpha": cluster_a, "beta": cluster_b})
    payloads = {
        "/nodes": [{"node": "pve1", "status": "online"}, {"node": "pve2", "status": "online"}],
        "/cluster/resources?type=vm": [{"vmid": 100, "type": "qemu", "node": "pve1", "status": "running"}],
        "/nodes/pve1/network": [
            {"iface": "vmbr0", "type": "bridge", "bridge_ports": "bond0", "bridge_vlan_aware": 1},
            {"iface": "bond0", "type": "bond", "slaves": "eno1 eno2", "bond_mode": "802.3ad"},
        ],
        "/nodes/pve2/network": [],
        "/nodes/pve1/qemu/100/config?current=1": {
            "net0": f"bridge=vmbr0,virtio={NAS_MAC},tag=42,trunks=12;24",
            "private-password": "omit-me",
        },
    }

    async def get(_session, connection, path):
        if connection.url == cluster_b["url"]:
            return [] if path in ("/nodes", "/cluster/resources?type=vm") else None
        return payloads.get(path)

    def relationship(kind):
        return next(row for row in _node_states(hass)["Router"].attributes["relationship_evidence"]
                    if row["relationship_type"] == kind)

    async def sweep():
        entry.runtime_data.request_sweep()
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()

    with patch("custom_components.netorbit.coordinator.proxmox_get", side_effect=get):
        await _setup(hass, entry)
        initial = relationship("guest_placement")
        assert initial["remote_device"] == "proxmox:alpha:node:pve1" and initial["context"]["status"] == "running"
        nic = relationship("virtual_interface")
        assert nic["remote_interface"] == "vmbr0" and nic["context"]["vlan_id"] == 42 and nic["context"]["trunk_vlans"] == [12, 24]
        assert nic["context"]["physical_reachability"][0]["classification"] == "inferred"
        assert "omit-me" not in str(nic)
        assert TOKEN_SECRET not in str(await async_get_config_entry_diagnostics(hass, entry))

        payloads["/cluster/resources?type=vm"][0]["node"] = "pve2"
        await sweep()
        moved = relationship("guest_placement")
        assert moved["local_device"] == initial["local_device"] and moved["remote_device"] == "proxmox:alpha:node:pve2"
        assert moved["context"]["previous_host"] == "pve1" and moved["context"]["placement_changed_at"]
        stale = relationship("virtual_interface")
        assert stale["remote_device"] == "proxmox:alpha:node:pve1" and stale["freshness"] == "stale"
        statuses = _node_states(hass)["Router"].attributes["topology_collections"]
        assert statuses["proxmox:beta:guests"]["status"] == "success"
        assert statuses[nic["source"]]["status"] == "failed"

        payloads["/nodes/pve2/qemu/100/config?current=1"] = {"net0": f"virtio={NAS_MAC},bridge=vmbr1"}
        await sweep()
        assert relationship("virtual_interface")["remote_interface"] == "vmbr1"
        assert relationship("virtual_interface")["freshness"] == "current"
