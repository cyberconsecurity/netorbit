"""Verified Garland topology separates forwarding from traffic copies."""

from __future__ import annotations

from copy import deepcopy

import pytest

from homeassistant.core import HomeAssistant

from custom_components.netorbit.diagnostics import async_get_config_entry_diagnostics
from custom_components.netorbit.snmp import InterfaceInfo, InterfaceInventory
from custom_components.netorbit.tap import parse_taps, tap_evidence

from .test_auto_and_tools import _network
from .test_integration import _entry, _node_states, _setup

STAMP = "2026-01-01T12:00:00+00:00"
TAP = {
    "id": "tap-test", "model": "Synthetic model", "reference": "Synthetic verification", "verified_at": STAMP,
    "network_ports": ["A", "B"], "monitor_ports": ["M1", "M2"], "aggregate_ports": ["M1"],
    "management_device": "hub:core_switch",
    "forwarding": [{"from": "A", "to": "B"}, {"from": "B", "to": "A"}],
    "copies": [{"from": "A", "to": "B", "output": "M1"}],
    "cables": [
        {"local_interface": "A", "remote_device": "hub:gateway", "remote_interface": "wan0", "observed_at": STAMP},
        {"local_interface": "M1", "remote_device": "example-corelight", "remote_interface": "capture0",
         "observed_at": STAMP, "tool": "corelight"},
    ],
}


def test_rejects_forwarding_through_a_monitor_port() -> None:
    invalid = {**TAP, "forwarding": [{"from": "A", "to": "M1"}]}
    with pytest.raises(ValueError):
        parse_taps([invalid])


def test_conflicting_capture_records_preserve_the_visibility_gap() -> None:
    raw = deepcopy(TAP)
    raw["cables"].append({
        "local_interface": "M1", "remote_device": "example-netmon", "remote_interface": "capture0",
        "tool": "netmon", "observed_at": STAMP,
    })
    rows = tap_evidence(parse_taps([raw])[0], set(), {})
    captures = [row for row in rows if row.relationship_type == "monitor_cabling"]
    assert len(captures) == 2 and all(row.classification == "conflicting" for row in captures)
    assert {row.local_interface for row in rows if row.relationship_type == "visibility_gap"} == {"A", "B"}


async def test_tap_config_reaches_sensor_with_separate_forwarding_and_monitor_paths(hass: HomeAssistant, fake_net) -> None:
    _network(fake_net)
    fake_net.interfaces["192.0.2.2"] = InterfaceInventory({200: InterfaceInfo(name="A", oper_status=1)})
    entry = _entry("auto", garland_taps=[TAP])
    await _setup(hass, entry)
    router = _node_states(hass)["Router"].attributes
    rows = router["relationship_evidence"]
    forward = [r for r in rows if r["relationship_type"] == "tap_forwarding"]
    assert [(r["local_interface"], r["remote_interface"]) for r in forward] == [("A", "B"), ("B", "A")]
    assert all(r["context"]["layer"] == "physical" and r["observed_at"] == STAMP for r in forward)
    copy = next(r for r in rows if r["relationship_type"] == "monitor_copy")
    assert copy["remote_interface"] == "M1" and copy["context"]["layer"] == "monitoring"
    gap = next(r for r in rows if r["relationship_type"] == "visibility_gap")
    assert gap["classification"] == "unknown" and gap["context"]["observed_direction"] == {"from": "B", "to": "A"}
    port = next(r for r in rows if r["relationship_type"] == "tap_port" and r["local_interface"] == "A")
    assert port["context"]["reported_interfaces"][0]["if_index"] == 200
    assert "example-corelight" not in str(await async_get_config_entry_diagnostics(hass, entry))
