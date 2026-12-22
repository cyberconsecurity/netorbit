"""Filtered Atlas reads with opaque references and allowlisted response fields."""

from __future__ import annotations

import hmac
from typing import Any

from .identity import TopologyEndpoints
from .paths import connectivity, downstream, trace_path
from .topology_diagnostics import diagnose_topology

DATASETS = ("devices", "interfaces", "relationships", "evidence", "freshness", "changes", "dependencies", "paths", "diagnostics", "performance")
LAYERS = ("physical", "logical", "virtual", "wireless", "monitoring", "performance", "security")
CLASSIFICATIONS = ("confirmed", "inferred", "conflicting", "unknown")
_INTERFACE_KINDS = {"interface_configuration", "virtual_host_interface", "virtual_interface", "tap_port"}


class AtlasRead:
    """Read one in-memory topology without forwarding collector payloads."""

    def __init__(self, devices: dict[str, dict], evidence: list[dict], changes: list[dict], salt: str) -> None:
        self.devices = devices
        self._reported_evidence = evidence
        endpoints = TopologyEndpoints(devices, evidence)
        self.evidence = [endpoints.project(row) for row in evidence]
        self.connectivity = connectivity(devices, self.evidence)
        self.changes = changes
        self._salt = bytes.fromhex(salt)
        self._interface_records: dict[str, dict] = {}
        self._references: dict[str, tuple[str, str | None]] = {}
        for device, data in devices.items():
            self._refs(device, None)
            for record in data.get("interfaces") or ():
                interface = record.get("name") or record.get("if_index")
                if interface is not None:
                    ident = self._refs(device, interface)[1]
                    self._interface_records[ident] = {
                        "id": ident, "device": self._id("device", device), "layer": "physical",
                        "admin_status": record.get("admin_status"), "oper_status": record.get("oper_status"),
                        "speed_mbps": record.get("speed_mbps"), "duplex": record.get("duplex"),
                        "freshness": record.get("freshness"), "observed_at": record.get("observed_at"),
                    }
        for row in self.evidence:
            device, interface = row.get("local_device"), row.get("local_interface")
            local, port = self._refs(device, interface)
            self._refs(row.get("remote_device"), row.get("remote_interface"))
            if port and row.get("relationship_type") in _INTERFACE_KINDS:
                context = row.get("context") or {}
                self._interface_records.setdefault(port, {
                    "id": port, "device": local, "layer": context.get("layer", "physical"),
                    "kind": row["relationship_type"], "freshness": row.get("freshness"), "observed_at": row.get("observed_at"),
                })

    def _id(self, kind: str, *values: str) -> str:
        message = "\0".join((kind, *values)).encode()
        return f"{kind}:{hmac.digest(self._salt, message, 'sha256').hex()[:24]}"

    def _refs(self, device: str | None, interface: str | int | None) -> tuple[str | None, str | None]:
        if not device:
            return None, None
        key = self._id("device", device)
        self._references[key] = (device, None)
        port = None
        if interface is not None:
            port = self._id("interface", device, str(interface))
            self._references[port] = (device, str(interface))
        return key, port

    def _relation(self, row: dict) -> dict:
        local, interface = self._refs(row.get("local_device"), row.get("local_interface"))
        remote, remote_interface = self._refs(row.get("remote_device"), row.get("remote_interface"))
        context = row.get("context") or {}
        record = {
            "device": local, "interface": interface, "remote_device": remote, "remote_interface": remote_interface,
            "relationship": row.get("relationship_type"), "layer": context.get("layer", "physical"),
            "classification": row.get("classification"), "source": _source(row.get("source")),
            "observed_at": row.get("observed_at"), "freshness": row.get("freshness"),
            "vlan_count": len({v for v in [context.get("vlan_id"), *(context.get("vlan_indices") or ())] if type(v) is int}),
        }
        for field in ("severity", "signal_dbm", "rx_rate_kbps", "tx_rate_kbps", "utilization_pct", "value",
                      "acknowledged", "suppressed", "default_route", "monitoring_enabled", "configured", "switch_connected"):
            if type(context.get(field)) in (int, float, bool):
                record[field] = context[field]
        for field in ("measurement_state", "counter_scope", "operational_state", "stage", "observation",
                      "sample_state", "source_state", "publication_state", "inspection_state", "verification_status",
                      "measurement_at", "measurement_kind", "direction"):
            if context.get(field) is not None:
                record[field] = context[field]
        if row.get("relationship_type") == "application_ingestion" and context.get("receipt_scope") == "sensor":
            record["receipt_scope"] = "sensor"
        if row.get("relationship_type") == "monitoring_metric" and context.get("units") in {
            "", "bps", "b/s", "pps", "packets/s", "packets", "octets", "octets/s", "bytes", "bytes/s", "B", "%", "unixtime",
        }:
            record["units"] = context["units"]
        if row.get("relationship_type") == "interface_counters":
            record["counters"] = {key: value for key, value in (context.get("counters") or {}).items()
                                  if key.startswith(("rx_", "tx_")) and isinstance(value, str) and value.isdecimal()}
            record["counter_observed_at"] = {key: stamp for key, stamp in (context.get("counter_observed_at") or {}).items()
                                             if key in record["counters"]}
            record["counter_rates"] = {key: value for key, value in (context.get("counter_rates") or {}).items()
                                       if key in record["counters"] and type(value) in (int, float)}
        if row.get("relationship_type") == "monitoring_host" and "corelight_reported_capabilities" in context:
            record["corelight_reported_capabilities"] = [name for name in context["corelight_reported_capabilities"] if name in {
                "archive_publication", "source_inspection", "receiver_probe", "receiver_timestamps",
            }]
        if context.get("exact_value") is not None:
            record["exact_value"] = context["exact_value"]
        return record

    def _path_input(self, reference: str) -> str:
        key, interface = self._references[reference]
        return f"{key}/{interface}" if interface else key

    def _paths(self, source: str, destination: str, layer: str | None) -> list[dict]:
        result = trace_path(self.devices, self._reported_evidence, self._path_input(source), self._path_input(destination),
                            layer=layer or "combined")
        paths = []
        for path in result["paths"]:
            hops = []
            for hop in path["hops"]:
                src, a = self._refs(hop["source_device"], hop["source_interface"])
                dst, b = self._refs(hop["destination_device"], hop["destination_interface"])
                hops.append({
                    "device": src, "interface": a, "remote_device": dst, "remote_interface": b,
                    "relationship": hop["relationship"], "layer": hop["layer"],
                    "source": _source(hop["evidence_source"]), "observed_at": hop["observed_at"],
                    "classification": hop["classification"], "freshness": hop["freshness"],
                })
            paths.append({"hops": hops, "unknowns": path["unknowns"]})
        return [{
            "status": result["status"], "paths": paths,
            "potential_dependents": [self._id("device", key) for key in result.get("potential_dependents", ())],
            "policy_reachability": result.get("policy_reachability", "unknown"),
            "source_connectivity": result.get("source_connectivity", "unknown"),
            "destination_connectivity": result.get("destination_connectivity", "unknown"),
        }]

    def query(
        self, now, *, dataset: str = "devices", device: str | None = None, destination: str | None = None,
        layer: str | None = None, classification: str | None = None, limit: int = 30, offset: int = 0,
    ) -> dict:
        limit = min(100, max(1, limit))
        offset = max(0, offset)
        if device is not None and device not in self._references or destination is not None and destination not in self._references:
            return {"error": "unknown_atlas_reference"}
        selected = self._references[device][0] if device else None
        selected_id = self._id("device", selected) if selected else None
        if dataset == "paths":
            if device is None or destination is None:
                return {"error": "path_endpoints_required"}
            items = self._paths(device, destination, layer)
        elif dataset == "devices":
            items = []
            for reference, (key, port) in sorted(self._references.items()):
                if port is not None or (selected and selected != key):
                    continue
                data = self.devices.get(key, {})
                parent = data.get("link")
                items.append({
                    "id": reference, "kind": data.get("kind", "observed_endpoint"), "role": data.get("role"),
                    "status": data.get("status"), "upstream": self._id("device", parent) if parent else None,
                    "endpoint_type": data.get("endpoint_type"), "connectivity": self.connectivity.get(key, "unknown"),
                })
        elif dataset == "interfaces":
            items = [record for key, record in sorted(self._interface_records.items())
                     if (not device or device in (key, record["device"])) and (not layer or record["layer"] == layer)]
        elif dataset in ("relationships", "evidence", "performance"):
            items = []
            for row in self.evidence:
                record = self._relation(row)
                if dataset == "performance":
                    context = row.get("context") or {}
                    if record["layer"] != "performance" and not (row.get("relationship_type") == "monitoring_metric"
                            and str(context.get("metric", "")).startswith("net.if.")):
                        continue
                    record["layer"] = "performance"
                if record["layer"] == "identity":
                    continue
                endpoints = (record["device"], record["remote_device"], record["interface"], record["remote_interface"])
                if device and device not in endpoints or layer and record["layer"] != layer:
                    continue
                if classification and record["classification"] != classification:
                    continue
                items.append(record)
        elif dataset == "freshness":
            items = [
                {"device": self._id("device", key), "source": _source(source), "status": info.get("status"),
                 "last_attempt_at": info.get("last_attempt_at"), "last_success_at": info.get("last_success_at")}
                for key, data in sorted(self.devices.items()) if not selected or key == selected
                for source, info in sorted((data.get("collections") or {}).items())
            ]
        elif dataset == "changes":
            items = [
                {"device": self._id("device", record["owner"]), "category": record["category"],
                 "action": record["action"], "observed_at": record["observed_at"]}
                for record in reversed(self.changes) if not selected or record.get("owner") == selected
            ]
        elif dataset == "dependencies":
            items = [
                {"device": self._id("device", key), "basis": "layout",
                 "potential_dependents": [self._id("device", item) for item in downstream(self.devices, key, 50, evidence=self.evidence)]}
                for key, data in sorted(self.devices.items()) if (key == selected) or (not selected and data.get("kind") == "hub")
            ]
        elif dataset == "diagnostics":
            result = diagnose_topology(self.devices, self.evidence, self.changes, now, limit=100)
            items = [
                {"device": self._id("device", record["device"]), "code": record["code"], "severity": record["severity"],
                 "type": record["type"], "observed_at": record["observed_at"],
                 "potential_dependents": [self._id("device", key) for key in record["potential_dependents"]]}
                for record in result["findings"] if not selected_id or self._id("device", record["device"]) == selected_id
            ]
        else:
            return {"error": "unknown_atlas_dataset"}
        total = len(items)
        return {"dataset": dataset, "redacted": True, "total": total, "items": items[offset:offset + limit],
                "next_offset": offset + limit if offset + limit < total else None}


def _source(source: Any) -> str | None:
    return source.split(":", 1)[0] if isinstance(source, str) else None
