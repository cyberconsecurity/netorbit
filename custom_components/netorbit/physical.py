"""Resolve operator-supplied physical endpoint references without guessing."""

from collections import defaultdict
from ipaddress import ip_address
import re
from typing import Any

from .snmp import parse_mac

_NUMBERED_PORT = re.compile(r"port\s*(\d+)", re.IGNORECASE)
_LOCAL_SLOT = re.compile(r"0/(\d+)")


def interface_alias(value: str | int) -> str:
    """Normalize explicit port syntax without equating a bare number with an ifIndex."""
    ref = str(value).strip().casefold()
    if match := _NUMBERED_PORT.fullmatch(ref):
        return f"port {int(match[1])}"
    return parse_mac(ref) or ref


def identity(value: str) -> str:
    value = value.strip().casefold().rstrip(".")
    try:
        return str(ip_address(value))
    except ValueError:
        return parse_mac(value) or value


def controller_interface(inventory: list[dict], report: dict) -> dict | None:
    """Match one current, device-scoped port observation to the interface inventory."""
    candidates = []
    supplied_index = report.get("if_index")
    for row in inventory:
        if row.get("freshness") == "stale" or row.get("physical") is False:
            continue
        index = row.get("if_index")
        if supplied_index is not None and index is not None and supplied_index != index:
            continue
        controller_port = row.get("controller_port")
        if controller_port is not None and controller_port != report["port"]:
            continue
        known = {interface_alias(value) for value in (row.get("name"), row.get("alias"), row.get("description"),
                 *(row.get("altnames") or ())) if value}
        reported = {interface_alias(value) for value in (report.get("name"), report.get("alias")) if value}
        if supplied_index is not None and supplied_index == index:
            candidates.append((0, row))
        elif controller_port is not None:
            candidates.append((1, row))
        elif (known & reported or any(
            (match := _LOCAL_SLOT.fullmatch(name)) and int(match[1]) == report["port"]
            for name in known
        ) and f"port {report['port']}" in reported) and row.get("if_type") in (None, 6, 26, 62, 69, 117):
            candidates.append((2, row))
    if not candidates:
        return None
    best = min(rank for rank, _row in candidates)
    matches = [row for rank, row in candidates if rank == best]
    return matches[0] if len(matches) == 1 else None


class PhysicalEndpoints:
    """Canonical device keys and interface names, including reported index namespaces."""

    def __init__(self, entries: dict[str, dict[str, Any]], redirects: dict[str, str] | None = None) -> None:
        self.entries = entries
        self.redirects = redirects or {}
        self.aliases: dict[str, set[str]] = defaultdict(set)
        for key, entry in entries.items():
            for name in entry.get("aliases", ()):
                if name:
                    self.aliases[identity(name)].add(self.redirects.get(key, key))
        self.members: dict[str, list[str]] = defaultdict(list)
        for alias, canonical in self.redirects.items():
            self.members[canonical].append(alias)

    def device(self, reference: str) -> tuple[str, str]:
        if reference in self.entries or reference in self.redirects:
            return self.redirects.get(reference, reference), "resolved"
        candidates = self.aliases.get(identity(reference), ())
        if not candidates and "." not in reference and ":" not in reference:
            candidates = {key for alias, keys in self.aliases.items()
                          if alias.partition(".")[0] == identity(reference) for key in keys}
        if len(candidates) == 1:
            return next(iter(candidates)), "resolved"
        return reference, "ambiguous" if candidates else "unresolved"

    def inventory(self, key: str) -> list[dict]:
        canonical = self.redirects.get(key, key)
        return [row for candidate in (canonical, *self.members[canonical])
                for row in self.entries.get(candidate, {}).get("interfaces", ())]

    def interface(self, key: str, reference: str | int | None) -> tuple[str | int | None, str]:
        if reference is None:
            return None, "unspecified"
        inventory = self.inventory(key)
        ref = interface_alias(reference)
        network_names = [row for row in inventory if row.get("name") is not None]
        exact = [row for row in network_names if str(row["name"]).casefold() == str(reference).strip().casefold()]
        if exact:
            return self._select(inventory, exact, reference)
        matches = []
        for row in inventory:
            candidates = [row.get("id"), row.get("interface_id"), row.get("name"), row.get("alias"),
                          row.get("description"), *(row.get("altnames") or ()), row.get("mac")]
            if row.get("if_index") is not None:
                candidates.append(f"if-index:{row['if_index']}")
            for port in row.get("bridge_ports") or ():
                candidates.extend((str(port), f"bridge-port:{port}"))
            if row.get("port") is not None:
                candidates.append(str(row["port"]))
            if row.get("controller_port") is not None:
                candidates.extend((f"unifi-port:{row['controller_port']}", f"Port {row['controller_port']}"))
                if row.get("freshness") != "stale":
                    candidates.append(f"0/{row['controller_port']}")
            # This spelling describes a local fixed-slot port in the current switch
            # inventory. Keep it separate from bare indices and numbered chassis slots.
            if row.get("freshness") != "stale" and row.get("physical") is True:
                name = interface_alias(row["name"]) if row.get("name") is not None else ""
                if slot := _LOCAL_SLOT.fullmatch(name):
                    candidates.append(f"Port {slot[1]}")
                elif number := _NUMBERED_PORT.fullmatch(name):
                    candidates.append(f"0/{number[1]}")
            if row.get("name"):
                candidates.append(f"if-name:{row['name']}")
            if ref in {interface_alias(item) for item in candidates if item is not None}:
                matches.append(row)
        if normalize := self.entries.get(key, {}).get("normalize_interface"):
            normalized = normalize(str(reference))
            matches.extend(row for row in network_names if row not in matches and normalize(row["name"]) == normalized)
        return self._select(inventory, matches, reference)

    def interface_details(self, key: str, port: str | int | None) -> dict:
        if port is None:
            return {}
        inventory = self.inventory(key)
        matches = [row for row in inventory if row.get("name") == port or
                   (row.get("if_index") is not None and f"if-index:{row['if_index']}" == port)]
        current = [row for row in matches if row.get("freshness") != "stale"]
        matches = current or matches
        if not matches or len({row.get("if_index") for row in matches if row.get("if_index") is not None}) > 1:
            return {}
        # Configuration and operational observations can describe the same interface.
        return {field: value for row in matches for field, value in row.items() if value is not None}

    def link_status(self, key: str, port: str | int | None) -> str:
        row = self.interface_details(key, port)
        if row.get("freshness") == "stale":
            return "stale"
        if row.get("oper_status") in (1, 2, 7):
            return "up" if row["oper_status"] == 1 else "down"
        if type(row.get("up")) is bool:
            return "up" if row["up"] else "down"
        return "unknown"

    @staticmethod
    def _select(inventory, matches, reference):
        if len(matches) > 1:
            names = {str(row.get("name")).casefold() for row in matches}
            indexes = {row["if_index"] for row in matches if row.get("if_index") is not None}
            types = {row["interface_type"] for row in matches if row.get("interface_type")}
            if len(names) != 1 or len(indexes) > 1 or len(types) > 1 or matches[0].get("name") is None:
                return reference, "ambiguous"
            return matches[0]["name"], "resolved"
        if not matches:
            return reference, "unresolved"
        row = matches[0]
        name = row.get("name")
        if name is not None and sum(
            other.get("name") is not None and str(other["name"]).casefold() == str(name).casefold()
            for other in inventory
        ) == 1:
            return name, "resolved"
        if row.get("if_index") is not None:
            return f"if-index:{row['if_index']}", "resolved"
        return reference, "unresolved"
