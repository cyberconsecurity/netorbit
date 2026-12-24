"""Resolve operator-supplied physical endpoint references without guessing."""

from collections import defaultdict
from ipaddress import ip_address
import re
from typing import Any

from .snmp import parse_mac

# UniFi switches advertise their own Port 9 as "local Port 9".
_NUMBERED_PORT = re.compile(r"(?:local\s+)?port\s*(\d+)", re.IGNORECASE)
_LOCAL_SLOT = re.compile(r"0/(\d+)")


def fixed_port_number(value: str | None) -> int | None:
    """Number of an explicitly named local fixed-slot port."""
    name = str(value or "").strip().casefold()
    match = _NUMBERED_PORT.fullmatch(name) or _LOCAL_SLOT.fullmatch(name)
    return int(match[1]) if match else None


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


def _names(row: dict) -> set[str]:
    return {interface_alias(value) for value in (
        row.get("name"), row.get("alias"), row.get("description"), *(row.get("altnames") or ()),
    ) if value}


def _mac(row: dict) -> str | None:
    value = parse_mac(row.get("mac"))
    return value if value and value != "00:00:00:00:00:00" and not int(value[:2], 16) & 1 else None


def _interface_conflict(rows: list[dict]) -> bool:
    return len({_mac(row) for row in rows} - {None}) > 1 or any(
        len({row[field] for row in rows if row.get(field) is not None}) > 1
        for field in ("if_index", "physical", "vdom")
    )


def _same_interface(left: dict, right: dict) -> bool:
    if _interface_conflict([left, right]):
        return False
    names = _names(left) & _names(right)
    index = left.get("if_index") is not None and left.get("if_index") == right.get("if_index")
    mac = _mac(left) is not None and _mac(left) == _mac(right)
    return (bool(names) and (index or mac)) or (index and mac)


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
        if _interface_conflict([row, report]):
            continue
        known, reported = _names(row), _names(report)
        slot = any(fixed_port_number(name) == report["port"] for name in known)
        port_name = f"port {report['port']}" in reported or f"0/{report['port']}" in reported
        compatible_name = bool(known & reported) or slot and port_name
        same_mac = _mac(report) is not None and _mac(report) == _mac(row)
        if supplied_index is not None and supplied_index == index and (
                compatible_name or same_mac or controller_port is not None or not known or not reported):
            candidates.append((0, row))
        elif controller_port is not None or same_mac:
            candidates.append((1, row))
        elif compatible_name and row.get("if_type") in (None, 6, 26, 62, 69, 117):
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
        matches = []
        for row in inventory:
            candidates = [row.get("id"), row.get("interface_id"), row.get("name"), row.get("alias"),
                          row.get("description"), *(row.get("altnames") or ()), row.get("mac")]
            if row.get("if_index") is not None:
                candidates.append(f"if-index:{row['if_index']}")
                if source := row.get("if_index_source") or row.get("source"):
                    candidates.append(f"{source}:if-index:{row['if_index']}")
            for port in row.get("bridge_ports") or ():
                candidates.extend((str(port), f"bridge-port:{port}"))
            for port in row.get("legacy_ports") or ():
                candidates.extend((str(port), f"switch-port:{port}"))
            if row.get("port") is not None:
                candidates.append(str(row["port"]))
            if row.get("controller_port") is not None:
                candidates.extend((f"unifi-port:{row['controller_port']}", f"Port {row['controller_port']}"))
                if row.get("freshness") != "stale":
                    candidates.append(f"0/{row['controller_port']}")
            # This spelling describes a local fixed-slot port in the current switch
            # inventory. Keep it separate from bare indices and numbered chassis slots.
            if row.get("freshness") != "stale" and (row.get("physical") is True
                    or row.get("physical") is None and row.get("if_type") in (6, 62, 69, 117)):
                name = interface_alias(row["name"]) if row.get("name") is not None else ""
                if slot := _LOCAL_SLOT.fullmatch(name):
                    candidates.append(f"Port {slot[1]}")
                elif number := _NUMBERED_PORT.fullmatch(name):
                    candidates.append(f"0/{number[1]}")
            if row.get("name"):
                candidates.append(f"if-name:{row['name']}")
                if row.get("vdom"):
                    candidates.append(f"{row['vdom']}/if-name:{row['name']}")
            if ref in {interface_alias(item) for item in candidates if item is not None}:
                matches.append(row)
        if normalize := self.entries.get(key, {}).get("normalize_interface"):
            normalized = normalize(str(reference))
            matches.extend(row for row in network_names if row not in matches and normalize(row["name"]) == normalized)
        return self._select(inventory, exact or matches, reference)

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
        if not matches:
            return reference, "unresolved"
        matches = [row for row in matches if row.get("freshness") != "stale"] or matches
        candidates = [row for row in inventory if row.get("freshness") != "stale"
                      and row not in matches and any(_same_interface(row, match) for match in matches)]
        group = [*matches, *candidates]
        names = {str(row["name"]).casefold() for row in group if row.get("name") is not None}
        if _interface_conflict(group) or (len(names) > 1 and any(
            str(left.get("name")).casefold() != str(right.get("name")).casefold()
            and not _same_interface(left, right) for left in matches for right in group
            if left.get("name") is not None and right.get("name") is not None
        )):
            return reference, "ambiguous"
        named = [row for row in group if row.get("name") is not None]
        if named:
            best = min(named, key=lambda row: (
                row.get("source") != "snmp_interfaces", row.get("if_index") is None, str(row["name"]).casefold(),
            ))
            same_name = [row for row in inventory if row.get("name") is not None
                         and str(row["name"]).casefold() == str(best["name"]).casefold()
                         and row.get("freshness") != "stale"]
            if not _interface_conflict(same_name):
                return best["name"], "resolved"
        indexes = {row["if_index"] for row in matches if row.get("if_index") is not None}
        if len(indexes) == 1:
            return f"if-index:{next(iter(indexes))}", "resolved"
        return reference, "unresolved"
