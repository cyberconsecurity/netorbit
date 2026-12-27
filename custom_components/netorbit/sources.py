"""Read hub and placement hints that other Home Assistant integrations already have."""

from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass
from itertools import islice
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .detect import NETWORK_DOMAINS
from .logic import normalize_mac, ping_label, useful_name

_LOGGER = logging.getLogger(__name__)


@dataclass
class RegistryInfo:
    """What another integration says about a MAC."""

    name: str | None
    model: str | None
    manufacturer: str | None
    domain: str | None


def _entry_ids(dev: dr.DeviceEntry) -> list[str]:
    """The config entries a device belongs to, on old and new Home Assistant.

    Newer versions give each device one `config_entry_id` and deprecate the
    `config_entries` set; older ones only have the set.
    """
    if hasattr(dev, "config_entry_id"):
        entry_id = dev.config_entry_id
        return [entry_id] if entry_id else []
    return list(getattr(dev, "config_entries", ()) or ())


def _all_devices(reg: dr.DeviceRegistry) -> list[dr.DeviceEntry]:
    """Every device entry, on old and new Home Assistant.

    Newer versions want `registry.devices` iterated (it yields entries); older ones
    hand back a mapping whose iteration yields ids.
    """
    entries = list(reg.devices)
    if entries and isinstance(entries[0], str):
        return list(reg.devices.values())
    return entries


def registry_by_mac(hass: HomeAssistant) -> dict[str, RegistryInfo]:
    """Every device in Home Assistant that has a MAC connection, keyed by MAC."""
    reg = dr.async_get(hass)
    out: dict[str, RegistryInfo] = {}
    for dev in _all_devices(reg):
        macs = [normalize_mac(v) for k, v in dev.connections if k == dr.CONNECTION_NETWORK_MAC]
        macs = [m for m in macs if m]
        if not macs:
            continue
        domain = None
        for entry_id in _entry_ids(dev):
            entry = hass.config_entries.async_get_entry(entry_id)
            if entry and entry.domain in NETWORK_DOMAINS:
                domain = entry.domain
                break
            if entry and domain is None and entry.domain != "netorbit":
                domain = entry.domain
        info = RegistryInfo(
            name=useful_name(dev.name_by_user) or useful_name(dev.name),
            model=dev.model, manufacturer=dev.manufacturer, domain=domain,
        )
        for mac in macs:
            old = out.get(mac)
            if old is None:
                out[mac] = info
                continue
            # The same MAC often shows up under several integrations (a speaker and its
            # media renderer, say). Prefer network integrations, then a real name.
            if domain in NETWORK_DOMAINS and old.domain not in NETWORK_DOMAINS:
                out[mac] = RegistryInfo(info.name or old.name, info.model or old.model,
                                        info.manufacturer or old.manufacturer, domain)
            elif old.name is None and info.name:
                out[mac] = RegistryInfo(info.name, old.model or info.model,
                                        old.manufacturer or info.manufacturer, old.domain)
    return out


def tracker_names_by_mac(hass: HomeAssistant) -> dict[str, str]:
    """{mac: name} from device trackers (nmap, router integrations) that report a MAC."""
    out: dict[str, str] = {}
    for state in hass.states.async_all("device_tracker"):
        mac = normalize_mac(state.attributes.get("mac"))
        if not mac:
            continue
        name = useful_name(state.attributes.get("friendly_name")) or useful_name(state.attributes.get("host_name"))
        if name:
            out.setdefault(mac, name)
    return out


def ping_names_by_ip(hass: HomeAssistant) -> dict[str, str]:
    """{ip: name} from Home Assistant's Ping integration, which many people already set up by hand."""
    out: dict[str, str] = {}
    ent_reg = er.async_get(hass)
    for entry in hass.config_entries.async_entries("ping"):
        host = (entry.data or {}).get("host") or (entry.options or {}).get("host")
        if not host:
            continue
        name = None
        for ent in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
            state = hass.states.get(ent.entity_id)
            name = ping_label(state.attributes.get("friendly_name") if state else None) or ping_label(ent.name)
            if name:
                break
        name = name or ping_label(entry.title)
        if name:
            out.setdefault(str(host), name)
    return out


def client_access_points(hass: HomeAssistant) -> dict[str, str]:
    """{client mac: AP mac} from integrations that know which AP each client uses.

    * Any device_tracker exposing ``mac`` and ``ap_mac`` attributes (UniFi does).
    * Netgear's per-device ``conn_ap_mac`` sensors (Orbi and other mesh routers).
    * The UniFi Network integration's own client list, for clients whose tracker entity is disabled. Home
      Assistant creates those disabled unless the client is already a known device, so on most networks the
      entities above cover only a few clients.
    """
    out: dict[str, str] = {}
    unifi_aps, _ = unifi_network(hass)
    for state in hass.states.async_all("device_tracker"):
        ap = normalize_mac(state.attributes.get("ap_mac"))
        mac = normalize_mac(state.attributes.get("mac"))
        if ap and mac and state.state == "home":
            out[mac] = ap

    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    for entry in ent_reg.entities.values():
        if entry.domain != "sensor" or not (entry.unique_id or "").endswith("conn_ap_mac"):
            continue
        state = hass.states.get(entry.entity_id)
        ap = normalize_mac(state.state) if state else None
        if not ap or not entry.device_id:
            continue
        dev = dev_reg.async_get(entry.device_id)
        if not dev:
            continue
        for kind, value in dev.connections:
            mac = normalize_mac(value) if kind == dr.CONNECTION_NETWORK_MAC else None
            if mac:
                out[mac] = ap
    for mac, ap in unifi_aps.items():
        out.setdefault(mac, ap)
    return out


# A client the controller hasn't heard from in this long is treated as gone, as UniFi's own trackers do by default.
UNIFI_CLIENT_FRESH = 300
MAX_UNIFI_ASSOCIATIONS = 4096


@dataclass(frozen=True)
class UnifiAssociation:
    client_mac: str
    ap_mac: str
    bssid: str | None
    ssid: str | None
    vlan_id: int | None
    signal_dbm: int | None
    tx_rate_kbps: int | None
    rx_rate_kbps: int | None
    seen_at: float | None
    previous_ap_mac: str | None = None
    previous_seen_at: float | None = None
    ap_change_observed_at: float | None = None
    band: str | None = None
    channel: int | None = None
    protocol: str | None = None
    retry_pct: float | None = None
    satisfaction_pct: int | None = None
    client_name: str | None = None
    network: str | None = None


_BANDS = {"ng": "2.4 GHz", "na": "5 GHz", "6e": "6 GHz", "ad": "60 GHz"}


@dataclass(frozen=True)
class UnifiEntry:
    """One UniFi config entry. Its health never depends on another entry."""

    entry_id: str
    title: str | None
    api: Any
    connected: bool | None
    reason: str | None


def unifi_entries(hass: HomeAssistant) -> list[UnifiEntry]:
    """Enabled UniFi entries, connected ones first so their observations take precedence."""
    out = []
    for entry in hass.config_entries.async_entries("unifi"):
        if getattr(entry, "disabled_by", None):
            continue
        hub = getattr(entry, "runtime_data", None)
        api = getattr(hub, "api", None)
        available = getattr(hub, "available", None)
        connected = available if type(available) is bool else None
        reason = "controller_entry_not_loaded" if api is None else "controller_disconnected" if connected is False else None
        out.append(UnifiEntry(entry.entry_id, _unifi_label(getattr(entry, "title", None)), api, connected, reason))
    return sorted(out, key=lambda entry: (entry.reason is not None, entry.entry_id))


def _integer(value: Any, low: int, high: int) -> int | None:
    return value if type(value) is int and low <= value <= high else None


def _measure(value: Any, low: float, high: float) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if not isinstance(value, bool) and math.isfinite(number) and low <= number <= high else None


def _retry_pct(retries: Any, attempts: Any) -> float | None:
    part, whole = _measure(retries, 0, 2**63), _measure(attempts, 1, 2**63)
    return round(100 * part / whole, 1) if part is not None and whole is not None and part <= whole else None


def unifi_wireless(hass: HomeAssistant, now: float) -> dict[str, list[UnifiAssociation] | None]:
    """Read association evidence from the locally loaded UniFi entries."""
    out = {}
    for entry in unifi_entries(hass):
        handler = getattr(entry.api, "clients", None)
        out[entry.entry_id] = None
        # A disconnected controller keeps its old cache. Report the failed read and retain the last snapshot.
        if handler is None or entry.reason:
            continue
        try:
            raw_clients = _unifi_raw(handler)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("NetOrbit couldn't read UniFi associations: %s", type(err).__name__)
            continue
        if len(raw_clients) > MAX_UNIFI_ASSOCIATIONS:
            continue
        rows = []
        for raw in raw_clients:
            client, ap = normalize_mac(raw.get("mac")), normalize_mac(raw.get("ap_mac"))
            if not client or not ap or raw.get("is_wired"):
                continue
            seen = raw.get("last_seen")
            if type(seen) not in (int, float) or (isinstance(seen, float) and not math.isfinite(seen)):
                seen = None
            elif seen < now - UNIFI_CLIENT_FRESH or seen > now + 30:
                continue
            vlan, signal = raw.get("vlan"), raw.get("signal")
            ssid = raw.get("essid")
            tx, rx = raw.get("tx_rate"), raw.get("rx_rate")
            rows.append(UnifiAssociation(
                client, ap, normalize_mac(raw.get("bssid")), ssid[:255] if isinstance(ssid, str) and ssid else None,
                vlan if type(vlan) is int and 1 <= vlan <= 4094 else None,
                signal if type(signal) is int and -127 <= signal <= 0 else None,
                tx if type(tx) is int and tx > 0 else None, rx if type(rx) is int and rx > 0 else None,
                seen,
                band=_BANDS.get(raw.get("radio")), channel=_integer(raw.get("channel"), 1, 233),
                protocol=_unifi_label(raw.get("radio_proto")),
                retry_pct=_retry_pct(raw.get("tx_retries"), raw.get("wifi_tx_attempts")),
                satisfaction_pct=_integer(raw.get("satisfaction"), 0, 100),
                client_name=_unifi_label(raw.get("name")) or _unifi_label(raw.get("hostname")),
                network=_unifi_label(raw.get("network")),
            ))
        out[entry.entry_id] = sorted(rows, key=lambda row: row.client_mac)
    return out


def unifi_ports(hass: HomeAssistant, now: float) -> dict[str, tuple[list[dict], set[str]]]:
    """Read device and port evidence from UniFi's existing Home Assistant cache."""
    areas = {}
    registry = dr.async_get(hass)
    for device in _all_devices(registry):
        area = getattr(device, "area_id", None)
        if area:
            for kind, value in device.connections:
                if kind == dr.CONNECTION_NETWORK_MAC and (mac := normalize_mac(value)):
                    areas.setdefault(mac, set()).add(area)
    result = {}
    for entry in unifi_entries(hass):
        rows, reasons = [], set()
        result[entry.entry_id] = rows, reasons
        if entry.reason:
            reasons.add(entry.reason)
        handler = getattr(entry.api, "devices", None)
        if handler is None:
            if not entry.reason:
                reasons.add("controller_cache_unavailable")
            continue
        try:
            devices = _unifi_raw(handler, 257)
        except Exception:  # noqa: BLE001
            reasons.add("controller_cache_unavailable")
            continue
        if len(devices) > 256:
            reasons.add("controller_device_limit")
        port_budget = 1024
        for raw in devices[:256]:
            if not (mac := normalize_mac(raw.get("mac"))):
                reasons.add("controller_device_identity_missing")
                continue
            when = raw.get("last_seen")
            observed = when if type(when) in (int, float) and 0 < when <= now + 30 else None
            if observed is None:
                freshness = "unknown"
                reasons.add("controller_timestamp_missing")
            elif now - observed > UNIFI_CLIENT_FRESH:
                freshness = "stale"
                reasons.add("controller_observations_stale")
            else:
                freshness = "current"
            if entry.reason and freshness == "current":
                freshness = "stale"
            uplink = raw.get("uplink")
            upstream = normalize_mac(uplink.get("uplink_mac")) if isinstance(uplink, dict) else None
            ports = raw.get("port_table")
            device_type = _unifi_label(raw.get("type"))
            if not isinstance(ports, list):
                ports = []
                # Access points without a switch have no port table to report.
                if device_type != "uap":
                    reasons.add("controller_port_table_missing")
            if len(ports) > 128:
                reasons.add("controller_port_limit")
            area = areas.get(mac, ())
            fields = {
                "mac": mac, "observed": observed, "freshness": freshness, "uplink_mac": upstream,
                "area_id": next(iter(area)) if len(area) == 1 else None, "controller_name": _unifi_label(raw.get("name")),
            }
            rows.append({**fields, **_unifi_device(raw, device_type)})
            rows.extend({**fields, "neighbor": neighbor} for neighbor in _unifi_neighbors(raw, ports))
            if len(ports) > port_budget:
                reasons.add("controller_port_budget")
            seen = set()
            for port in ports[:min(128, port_budget)]:
                port_budget -= 1
                if not isinstance(port, dict):
                    continue
                index = port.get("port_idx")
                if type(index) is not int or not 0 <= index <= 4096 or index in seen:
                    reasons.add("controller_port_identity_missing")
                    continue
                seen.add(index)
                speed, watts, if_index = port.get("speed"), port.get("poe_power"), port.get("ifindex")
                try:
                    power = float(watts)
                    if not math.isfinite(power) or not 0 <= power <= 1000:
                        power = None
                except (TypeError, ValueError, OverflowError):
                    power = None
                rows.append({
                    **fields, "port": index, "name": _unifi_label(port.get("ifname")) or _unifi_label(port.get("name")),
                    "alias": _unifi_label(port.get("name")), "if_index": if_index if type(if_index) is int and if_index > 0 else None,
                    "port_mac": normalize_mac(port.get("mac")),
                    "up": port.get("up") if type(port.get("up")) is bool else None,
                    "speed_mbps": speed if type(speed) is int and 0 < speed <= 800_000 else None,
                    "poe_enabled": port.get("poe_enable") if type(port.get("poe_enable")) is bool else None,
                    "poe_watts": power, "poe_class": _unifi_label(port.get("poe_class")),
                    "media": _unifi_label(port.get("media")), "enabled": port.get("enable") if type(port.get("enable")) is bool else None,
                    "full_duplex": port.get("full_duplex") if type(port.get("full_duplex")) is bool else None,
                    "is_uplink": port.get("is_uplink") is True,
                    **{name: _integer(port.get(name), 0, 2**63) for name in (
                        "rx_bytes", "tx_bytes", "rx_errors", "tx_errors", "rx_dropped", "tx_dropped")},
                    # UniFi publishes the current rates in bytes per second.
                    "rx_bps": _bits(port.get("rx_bytes-r")), "tx_bps": _bits(port.get("tx_bytes-r")),
                })
    return result


def _bits(value: Any) -> int | None:
    rate = _measure(value, 0, 10**11)
    return None if rate is None else round(rate * 8)


def _unifi_device(raw: dict[str, Any], device_type: str | None) -> dict[str, Any]:
    """Identity, role and radio measurements the controller reports for one device."""
    uplink = raw.get("uplink") if isinstance(raw.get("uplink"), dict) else {}
    last = raw.get("last_uplink") if isinstance(raw.get("last_uplink"), dict) else {}
    uplinks = [row.get("port_idx") for row in _dicts(raw.get("port_table"), 128) if row.get("is_uplink") is True]
    uplink_port = _integer(uplink.get("port_idx"), 0, 4096)
    if uplink_port is None and last.get("uplink_mac") == uplink.get("uplink_mac"):
        uplink_port = _integer(last.get("port_idx"), 0, 4096)
    if uplink_port is None and len(uplinks) == 1:
        uplink_port = _integer(uplinks[0], 0, 4096)
    stats = raw.get("system-stats") if isinstance(raw.get("system-stats"), dict) else {}
    settings = {}
    for row in _dicts(raw.get("radio_table"), 8):
        settings[row.get("radio")] = row
    radios = []
    for row in _dicts(raw.get("radio_table_stats"), 8) or list(settings.values()):
        kind = row.get("radio")
        if kind not in _BANDS:
            continue
        radios.append({
            "radio": kind, "band": _BANDS[kind], "channel": _integer(row.get("channel"), 1, 233),
            "width_mhz": _measure(settings.get(kind, {}).get("ht"), 20, 320),
            "clients": _integer(row.get("num_sta"), 0, 10_000),
            "channel_utilization_pct": _measure(row.get("cu_total"), 0, 100),
            "tx_power_dbm": _measure(row.get("tx_power"), 0, 60),
            "retry_pct": _retry_pct(row.get("tx_retries"), row.get("tx_packets")),
            "satisfaction_pct": _integer(row.get("satisfaction"), 0, 100),
        })
    networks = []
    for row in _dicts(raw.get("vap_table"), 64):
        if ssid := _unifi_label(row.get("essid")):
            networks.append({
                "ssid": ssid, "bssid": normalize_mac(row.get("bssid")), "band": _BANDS.get(row.get("radio")),
                "channel": _integer(row.get("channel"), 1, 233), "clients": _integer(row.get("num_sta"), 0, 10_000),
                "up": row.get("up") if type(row.get("up")) is bool else None,
            })
    return {
        "model": _unifi_label(raw.get("model")), "ip": _unifi_label(raw.get("ip")), "device_type": device_type,
        "device_role": {"usw": "switch", "uap": "access_point", "ugw": "router", "uxg": "router", "udm": "router"}.get(device_type),
        "connected": raw.get("state") == 1 if type(raw.get("state")) is int else None,
        "uplink_remote_port": _integer(uplink.get("uplink_remote_port"), 0, 4096),
        "uplink_port": uplink_port,
        "uplink_type": _unifi_label(uplink.get("type")), "uplink_speed_mbps": _integer(uplink.get("speed"), 1, 800_000),
        "clients": _integer(raw.get("num_sta"), 0, 100_000), "uptime": _integer(raw.get("uptime"), 0, 2**40),
        "cpu_pct": _measure(stats.get("cpu"), 0, 100), "memory_pct": _measure(stats.get("mem"), 0, 100),
        "radios": radios, "networks": networks,
    }


def _dicts(value: Any, limit: int) -> list[dict[str, Any]]:
    return [row for row in value[:limit] if isinstance(row, dict)] if isinstance(value, list) else []


def _unifi_neighbors(raw: dict[str, Any], ports: list[Any]) -> list[dict[str, Any]]:
    """LLDP neighbours from the device table and from the per-port tables newer releases use."""
    found = {}
    for row in _dicts(raw.get("lldp_table"), 128):
        port, chassis = row.get("local_port_idx"), _unifi_label(row.get("chassis_id"))
        if type(port) is int and port > 0 and chassis:
            found[port, normalize_mac(chassis) or chassis] = {
                "port": port, "chassis_id": normalize_mac(chassis) or chassis, "remote_port": _unifi_label(row.get("port_id")),
                "system_name": _unifi_label(row.get("chassis_descr")) or _unifi_label(row.get("system_name")),
            }
    for item in _dicts(ports, 128):
        port = item.get("port_idx")
        for row in _dicts(item.get("lldp_table"), 8):
            chassis = _unifi_label(row.get("lldp_chassis_id"))
            if type(port) is int and port > 0 and chassis:
                old = found.get((port, normalize_mac(chassis) or chassis), {})
                found[port, normalize_mac(chassis) or chassis] = {
                    "port": port, "chassis_id": normalize_mac(chassis) or chassis,
                    "remote_port": _unifi_label(row.get("lldp_port_id")) or old.get("remote_port"),
                    "system_name": _unifi_label(row.get("lldp_system_name")) or old.get("system_name"),
                }
    return list(found.values())[:128]


def unifi_wired_clients(hass: HomeAssistant, now: float) -> dict[str, list[dict[str, Any]]]:
    """Switch ports on which connected controllers currently report a wired client."""
    out = {}
    for entry in unifi_entries(hass):
        if entry.reason:
            continue
        rows = []
        try:
            raw_clients = _unifi_raw(getattr(entry.api, "clients", None), MAX_UNIFI_ASSOCIATIONS)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("NetOrbit couldn't read UniFi wired clients: %s", type(err).__name__)
            continue
        for raw in raw_clients:
            client, switch = normalize_mac(raw.get("mac")), normalize_mac(raw.get("sw_mac"))
            port, seen = _integer(raw.get("sw_port"), 1, 4096), raw.get("last_seen")
            if not raw.get("is_wired") or not client or not switch or port is None:
                continue
            if type(seen) not in (int, float) or not now - UNIFI_CLIENT_FRESH <= seen <= now + 30:
                continue
            rows.append({
                "client_mac": client, "switch_mac": switch, "port": port, "seen_at": seen,
                "vlan_id": _integer(raw.get("vlan"), 1, 4094), "network": _unifi_label(raw.get("network")),
                "link_mbps": _integer(raw.get("wired_rate_mbps"), 1, 800_000),
                "client_name": _unifi_label(raw.get("name")) or _unifi_label(raw.get("hostname")),
            })
        out[entry.entry_id] = rows
    return out


def unifi_connected_clients(hass: HomeAssistant, now: float) -> list[dict[str, Any]]:
    """Clients that connected controllers have heard from lately, each with the UniFi device it is connected to."""
    out: dict[str, dict[str, Any]] = {}
    for entry in unifi_entries(hass):
        if entry.reason:
            continue
        try:
            raw_clients = _unifi_raw(getattr(entry.api, "clients", None), MAX_UNIFI_ASSOCIATIONS)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("NetOrbit couldn't read UniFi clients: %s", type(err).__name__)
            continue
        for raw in raw_clients:
            mac, seen = normalize_mac(raw.get("mac")), raw.get("last_seen")
            through = normalize_mac(raw.get("sw_mac" if raw.get("is_wired") else "ap_mac"))
            if not mac or not through or type(seen) not in (int, float) or not now - UNIFI_CLIENT_FRESH <= seen <= now + 30:
                continue
            out.setdefault(mac, {
                "mac": mac, "ip": _unifi_label(raw.get("ip")), "through": through,
                "name": _unifi_label(raw.get("name")) or _unifi_label(raw.get("hostname")),
            })
    return list(out.values())


def _unifi_label(value: Any) -> str | None:
    return value.strip()[:128] if isinstance(value, str) and value.isprintable() and value.strip() else None


def unifi_network(
    hass: HomeAssistant, now: float | None = None, *,
    address_observations: list[tuple[str, str, str, float]] | None = None,
) -> tuple[dict[str, str], dict[str, str]]:
    """({wireless client mac: AP mac}, {network device mac: IP}) read straight from the UniFi Network integration.

    Read only, from what the integration already holds in memory; nothing is sent to the controller. Any change in
    the integration's internals just leaves both maps empty, so NetOrbit falls back to the switch tables.
    """
    aps, ips, _, _ = _unifi_read(hass, now, address_observations)
    return aps, ips


def unifi_online_macs(hass: HomeAssistant, now: float | None = None) -> set[str]:
    """MACs the UniFi controller says are connected right now: clients it heard from lately and network devices
    (APs, switches) it reports as connected. For devices that ignore pings, such as Echos in power save."""
    return _unifi_read(hass, now)[3]


def unifi_client_ips(hass: HomeAssistant, now: float | None = None) -> dict[str, str]:
    """{IP: MAC} of every client the UniFi controller has seen lately, wired or wireless. Fills in MACs that ARP can't
    give, for subnets Home Assistant reaches only through the router."""
    return _unifi_read(hass, now)[2]


def _unifi_read(
    hass: HomeAssistant, now: float | None, address_observations: list[tuple[str, str, str, float]] | None = None,
) -> tuple[dict[str, str], dict[str, str], dict[str, str], set[str]]:
    aps: dict[str, str] = {}
    ips: dict[str, str] = {}
    client_ips: dict[str, str] = {}
    online: set[str] = set()
    now = time.time() if now is None else now
    try:
        entries = unifi_entries(hass)
    except Exception:  # noqa: BLE001
        return aps, ips, client_ips, online
    for entry in entries:
        api = entry.api
        # A controller Home Assistant can't reach says nothing about the present.
        if api is None or entry.reason:
            continue
        try:
            for raw in _unifi_raw(getattr(api, "clients", None)):
                seen = raw.get("last_seen")
                if isinstance(seen, (int, float)) and now - seen > UNIFI_CLIENT_FRESH:
                    continue
                mac = normalize_mac(raw.get("mac"))
                if not mac:
                    continue
                # Only a client with a recent last-seen time counts as connected; without one, we can't tell.
                if isinstance(seen, (int, float)):
                    online.add(mac)
                ip = raw.get("ip")
                if isinstance(ip, str) and ip:
                    client_ips.setdefault(ip, mac)
                    if (address_observations is not None and type(seen) in (int, float)
                            and now - UNIFI_CLIENT_FRESH <= seen <= now):
                        address_observations.append((mac, ip, f"unifi:{entry.entry_id}", seen))
                if raw.get("is_wired"):
                    continue
                ap = normalize_mac(raw.get("ap_mac"))
                if ap:
                    aps.setdefault(mac, ap)
            for raw in _unifi_raw(getattr(api, "devices", None)):
                mac, ip = normalize_mac(raw.get("mac")), raw.get("ip")
                if mac and isinstance(ip, str) and ip:
                    ips.setdefault(mac, ip)
                seen = raw.get("last_seen")
                stale = type(seen) in (int, float) and (not math.isfinite(seen) or not now - UNIFI_CLIENT_FRESH <= seen <= now + 30)
                if mac and raw.get("state") == 1 and not stale:  # UniFi's connected state
                    online.add(mac)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("NetOrbit couldn't read the UniFi client list: %s", err)
    return aps, ips, client_ips, online


def _unifi_raw(handler: Any, limit: int | None = None) -> list[dict[str, Any]]:
    """The raw dicts of a UniFi API handler (clients or devices)."""
    if handler is None:
        return []
    out = []
    for key in islice(handler, limit):
        raw = getattr(handler[key], "raw", None)
        if isinstance(raw, dict):
            out.append(raw)
    return out


async def ssdp_types_by_ip(hass: HomeAssistant) -> dict[str, list[str]]:
    """{ip: [device types]} for devices that announced themselves over UPnP."""
    if "ssdp" not in hass.config.components:
        return {}
    try:
        from homeassistant.components import ssdp  # noqa: PLC0415
        from urllib.parse import urlparse  # noqa: PLC0415
    except ImportError:
        return {}
    out: dict[str, list[str]] = {}
    for st in (
        "urn:schemas-upnp-org:device:WLANAccessPointDevice:1",
        "urn:schemas-upnp-org:device:InternetGatewayDevice:1",
        "urn:schemas-upnp-org:device:InternetGatewayDevice:2",
    ):
        try:
            infos = await ssdp.async_get_discovery_info_by_st(hass, st)
        except Exception:  # noqa: BLE001
            continue
        for info in infos:
            host = urlparse(info.ssdp_location or "").hostname
            if host:
                out.setdefault(host, []).append(info.upnp.get("deviceType") or st)
    return out
