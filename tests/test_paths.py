"""Evidence-only path tracing and uncertainty."""

from __future__ import annotations

from homeassistant.core import HomeAssistant

from custom_components.netorbit.paths import trace_path

from .test_auto_and_tools import _network
from .test_integration import _entry, _setup


def _row(kind, local, remote, a, b, **context):
    return {
        "relationship_type": kind, "source": "synthetic", "local_device": local, "remote_device": remote,
        "local_interface": a, "remote_interface": b, "freshness": "current",
        "classification": "inferred" if kind == "mac_reachability" else "confirmed", "context": context,
    }


def test_forwarding_path_respects_tap_port_direction_and_excludes_monitor_copies():
    router, switch, tap = "hub:router", "hub:switch", "tap:edge"
    devices = {
        router: {"kind": "hub", "name": "Router", "interfaces": [{"name": "wan", "if_index": 51}]},
        switch: {"kind": "hub", "name": "Core"},
    }
    rows = [
        _row("physical_cabling", tap, router, "A", "wan"),
        _row("physical_cabling", tap, switch, "B", "ge/1"),
        _row("tap_port", tap, None, "A", None),
        _row("tap_forwarding", tap, tap, "A", "B"),
        _row("monitor_copy", tap, "capture", "A", "capture0", layer="monitoring"),
    ]
    result = trace_path(devices, rows, "Router/51", "Core/ge/1", layer="physical")
    assert result["status"] == "candidate"
    assert [hop["relationship"] for hop in result["paths"][0]["hops"]] == ["physical_cabling", "tap_forwarding", "physical_cabling"]
    assert result["policy_reachability"] == "unverified"
    assert trace_path(devices, rows, "Core", "Router")["status"] == "unknown_path"
    assert trace_path(devices, rows, "Router", "capture")["status"] == "unknown_endpoint"


def test_paths_distinguish_vlan_reachability_parallel_links_and_route_scope():
    switch, router, pc = "hub:switch", "hub:router", "pc"
    devices = {
        switch: {"kind": "hub", "name": "Core", "link": router},
        router: {"kind": "hub", "name": "Router"},
        pc: {"kind": "device", "name": "Test PC", "link": switch},
    }
    rows = [
        _row("mac_reachability", switch, pc, "access", None, vlan_id=17),
        _row("protocol_adjacency", switch, router, "eth1", "lan1"),
        _row("protocol_adjacency", switch, router, "eth2", "lan2"),
        _row("route", router, None, "wan1", None, subnet="0.0.0.0/0", gateway="192.0.2.254", vdom="root"),
        _row("route", router, None, "wan2", None, subnet="198.51.100.0/24", gateway="192.0.2.253", vdom="root"),
    ]
    paths = trace_path(devices, rows, "Test PC", "Router", vlan=17)
    assert len(paths["paths"]) == 2 and paths["potential_dependents"] == [switch, pc]
    assert all("protocol_adjacency_without_cable_verification" in path["unknowns"] for path in paths["paths"])
    assert trace_path(devices, rows, "Test PC", "Router", vlan=18)["status"] == "unknown_path"
    assert trace_path(devices, rows, "Test PC", "Router", layer="physical")["status"] == "unknown_path"
    routed = trace_path(devices, rows, "Core", "198.51.100.20", vdom="root")
    assert all(p["hops"][-1]["detail"]["gateway"] == "192.0.2.253" for p in routed["paths"])
    assert routed["paths"] and "remaining_route_hops_unknown" in routed["paths"][0]["unknowns"]


async def test_trace_path_service_uses_collected_evidence(hass: HomeAssistant, fake_net):
    _network(fake_net)
    entry = _entry("auto")
    await _setup(hass, entry)
    result = await hass.services.async_call(
        "netorbit", "trace_path", {"source": "NAS", "destination": "Core Switch"},
        blocking=True, return_response=True,
    )
    assert result["status"] == "candidate"
    assert result["paths"][0]["hops"][0]["relationship"] == "mac_reachability"
    assert result["paths"][0]["hops"][0]["classification"] == "inferred"
