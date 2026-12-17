"""Resolve operator-supplied physical endpoint references without guessing."""

from collections import defaultdict
from ipaddress import ip_address
from typing import Any

from .snmp import parse_mac


def identity(value: str) -> str:
    value = value.strip().casefold().rstrip(".")
    try:
        return str(ip_address(value))
    except ValueError:
        return parse_mac(value) or value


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

    def device(self, reference: str) -> tuple[str, str]:
        if reference in self.entries:
            return self.redirects.get(reference, reference), "resolved"
        candidates = self.aliases.get(identity(reference), ())
        if len(candidates) == 1:
            return next(iter(candidates)), "resolved"
        return reference, "ambiguous" if candidates else "unresolved"

    def inventory(self, key: str) -> list[dict]:
        canonical = self.redirects.get(key, key)
        return [row for candidate in (canonical, *(alias for alias, target in self.redirects.items() if target == canonical))
                for row in self.entries.get(candidate, {}).get("interfaces", ())]

    def interface(self, key: str, reference: str | int | None) -> tuple[str | int | None, str]:
        if reference is None:
            return None, "unspecified"
        inventory = self.inventory(key)
        ref = str(reference).strip().casefold()
        network_names = [row for row in inventory if row.get("name") is not None]
        exact = [row for row in network_names if str(row["name"]).casefold() == ref]
        if exact:
            return self._select(inventory, exact, reference)
        matches = []
        for row in inventory:
            candidates = [row.get("id"), *(row.get("altnames") or ()), row.get("mac")]
            if row.get("if_index") is not None:
                candidates.append(f"if-index:{row['if_index']}")
            for port in row.get("bridge_ports") or ():
                candidates.extend((str(port), f"bridge-port:{port}"))
            if row.get("port") is not None:
                candidates.append(str(row["port"]))
            if row.get("controller_port") is not None:
                candidates.append(f"unifi-port:{row['controller_port']}")
            if row.get("name"):
                candidates.append(f"if-name:{row['name']}")
            if ref in {str(item).casefold() for item in candidates if item is not None}:
                matches.append(row)
        if not matches:
            normalize = self.entries.get(key, {}).get("normalize_interface")
            normalized = normalize(str(reference)) if normalize else None
            matches = [
                row for row in inventory if
                (row.get("alias") and row["alias"].casefold() == ref)
                or (normalize and row.get("name") and normalize(row["name"]) == normalized)
            ]
        return self._select(inventory, matches, reference)

    def interface_details(self, key: str, port: str | int | None) -> dict:
        if port is None:
            return {}
        inventory = self.inventory(key)
        matches = [row for row in inventory if row.get("name") == port or
                   (row.get("if_index") is not None and f"if-index:{row['if_index']}" == port)]
        return matches[0] if len(matches) == 1 else {}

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
