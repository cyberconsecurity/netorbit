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


def unifi_wireless(hass: HomeAssistant, now: float) -> dict[str, list[UnifiAssociation] | None]:
    """Read association evidence from the locally loaded UniFi entries."""
    out = {}
    for entry in hass.config_entries.async_entries("unifi"):
        api = getattr(getattr(entry, "runtime_data", None), "api", None)
        handler = getattr(api, "clients", None)
        out[entry.entry_id] = None
        if handler is None:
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
    for entry in hass.config_entries.async_entries("unifi"):
        rows, reasons = [], set()
        result[entry.entry_id] = rows, reasons
        api = getattr(getattr(entry, "runtime_data", None), "api", None)
        handler = getattr(api, "devices", None)
        if handler is None:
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
            uplink = raw.get("uplink")
            upstream = normalize_mac(uplink.get("uplink_mac")) if isinstance(uplink, dict) else None
            ports = raw.get("port_table")
            if not isinstance(ports, list):
                ports = []
                reasons.add("controller_port_table_missing")
            if len(ports) > 128:
                reasons.add("controller_port_limit")
            area = areas.get(mac, ())
            fields = {
                "mac": mac, "observed": observed, "freshness": freshness, "uplink_mac": upstream,
                "area_id": next(iter(area)) if len(area) == 1 else None, "controller_name": _unifi_label(raw.get("name")),
            }
            rows.append(fields)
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
                    "up": port.get("up") if type(port.get("up")) is bool else None,
                    "speed_mbps": speed if type(speed) is int and 0 < speed <= 800_000 else None,
                    "poe_enabled": port.get("poe_enable") if type(port.get("poe_enable")) is bool else None,
                    "poe_watts": power,
                })
    return result


def _unifi_label(value: Any) -> str | None:
    return value.strip()[:128] if isinstance(value, str) and value.isprintable() and value.strip() else None


def unifi_network(hass: HomeAssistant, now: float | None = None) -> tuple[dict[str, str], dict[str, str]]:
    """({wireless client mac: AP mac}, {network device mac: IP}) read straight from the UniFi Network integration.

    Read only, from what the integration already holds in memory; nothing is sent to the controller. Any change in
    the integration's internals just leaves both maps empty, so NetOrbit falls back to the switch tables.
    """
    aps, ips, _, _ = _unifi_read(hass, now)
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
    hass: HomeAssistant, now: float | None
) -> tuple[dict[str, str], dict[str, str], dict[str, str], set[str]]:
    aps: dict[str, str] = {}
    ips: dict[str, str] = {}
    client_ips: dict[str, str] = {}
    online: set[str] = set()
    now = time.time() if now is None else now
    try:
        entries = hass.config_entries.async_entries("unifi")
    except Exception:  # noqa: BLE001
        return aps, ips, client_ips, online
    for entry in entries:
        api = getattr(getattr(entry, "runtime_data", None), "api", None)
        if api is None:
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
                    client_ips[ip] = mac
                if raw.get("is_wired"):
                    continue
                ap = normalize_mac(raw.get("ap_mac"))
                if ap:
                    aps[mac] = ap
            for raw in _unifi_raw(getattr(api, "devices", None)):
                mac, ip = normalize_mac(raw.get("mac")), raw.get("ip")
                if mac and isinstance(ip, str) and ip:
                    ips[mac] = ip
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
