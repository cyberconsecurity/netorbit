"""Config and options flows for NetOrbit."""

from __future__ import annotations

import ipaddress
from pathlib import Path
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import selector as sel

from .const import (
    CONF_ATLAS_RETENTION,
    CONF_AUTO_HUBS,
    CONF_CHECK_INTERNET,
    CONF_DEVICES,
    CONF_DISCOVERY_INTERVAL,
    CONF_GATEWAY,
    CONF_GROUP_BY_TYPE,
    CONF_HUBS,
    CONF_IGNORE_RANDOM_MAC,
    CONF_IGNORED,
    CONF_MODE,
    CONF_PING_INTERVAL,
    CONF_PREFER_DNS,
    CONF_CONTROLLER_PRESENCE,
    CONF_EXTRA_SUBNETS,
    CONF_FGT_HOST,
    CONF_FGT_TOKEN,
    CONF_FGT_VDOMS,
    CONF_FGT_VERIFY,
    CONF_PROXMOX_CLUSTERS,
    CONF_SNMP_COMMUNITY,
    CONF_SNMP_ENABLED,
    CONF_STALE_HOURS,
    CONF_SUBNET,
    CONF_TAPS,
    CONF_UTMSTACK,
    CONF_ZABBIX,
    DEFAULT_DISCOVERY_INTERVAL,
    DEFAULT_IGNORE_RANDOM_MAC,
    DEFAULT_MODE,
    DEFAULT_PING_INTERVAL,
    DEFAULT_STALE_HOURS,
    DOMAIN,
    HUB_ROUTER,
    HUB_TYPES,
    MAX_EXTRA_SUBNETS,
    MAX_HOSTS,
    MIN_PING_INTERVAL,
    MODES,
    ROOT_HUB_ID,
)
from .fortinet import parse_vdoms
from .history import DEFAULT_RETENTION_DAYS, MAX_RETENTION_DAYS
from .collector_tls import CollectorCertificateError, load_certificate
from .proxmox import MAX_CLUSTERS, proxmox_connection, valid_cluster_key
from .tap import parse_taps
from .utmstack import DEFAULT_POLL_SECONDS as UTMSTACK_POLL, MAX_POLL_SECONDS as UTMSTACK_MAX_POLL, MIN_POLL_SECONDS as UTMSTACK_MIN_POLL, utmstack_connection
from .utmstack import VERSIONS as UTMSTACK_VERSIONS
from .zabbix import DEFAULT_POLL_SECONDS, MAX_POLL_SECONDS, MIN_POLL_SECONDS, zabbix_connection
from . import manage
from .coordinator import options_with_defaults
from .logic import extract_addresses, normalize_mac, parse_subnets, validate_subnet

# Shown in the "setup finished" dialog (translations can't contain URLs, so it's a placeholder).
GUIDE_URL = "https://github.com/the-scott-davis/netorbit#add-the-map-to-a-dashboard"

NONE_VALUE = "__none__"
AUTO_VALUE = "__auto__"


async def _default_subnet(hass) -> tuple[str, str]:
    """Suggest an observed default route on an enabled LAN adapter."""
    try:
        from homeassistant.components import network  # noqa: PLC0415

        routes = await hass.async_add_executor_job(_default_routes)
        fallback = None
        for adapter in await network.async_get_adapters(hass):
            if not adapter["enabled"]:
                continue
            for ip in adapter["ipv4"]:
                net = ipaddress.ip_network(f"{ip['address']}/{ip['network_prefix']}", strict=False)
                if net.is_private and not net.is_loopback:
                    fallback = fallback or (str(net), "")
                    for name, gateway in routes:
                        if name == adapter["name"] and gateway in net and str(gateway) != ip["address"]:
                            return str(net), str(gateway)
        if fallback:
            return fallback
    except Exception:  # noqa: BLE001
        pass
    return "192.168.0.0/24", ""  # example-ok: fallback when the network can't be detected


def _default_routes() -> list[tuple[str, ipaddress.IPv4Address]]:
    """Read Linux's local routing table when available."""
    try:
        rows = Path("/proc/net/route").read_text().splitlines()[1:]
    except OSError:
        return []
    routes = []
    for row in rows:
        fields = row.split()
        if len(fields) < 8 or fields[1] != "00000000" or fields[7] != "00000000":
            continue
        try:
            if int(fields[3], 16) & 3 != 3:
                continue
            address = ipaddress.IPv4Address(int(fields[2], 16).to_bytes(4, "little"))
            if not address.is_unspecified:
                routes.append((int(fields[6]), fields[0], address))
        except (ValueError, OverflowError):
            continue
    return [(interface, address) for _metric, interface, address in sorted(routes)]


def _int_box(minimum: int, maximum: int, unit: str) -> sel.NumberSelector:
    return sel.NumberSelector(
        sel.NumberSelectorConfig(min=minimum, max=maximum, step=1, mode=sel.NumberSelectorMode.BOX, unit_of_measurement=unit)
    )


def _select(options: list[str] | list[dict[str, str]], key: str | None = None, multiple: bool = False) -> sel.SelectSelector:
    config = sel.SelectSelectorConfig(options=options, multiple=multiple, mode=sel.SelectSelectorMode.DROPDOWN)
    if key:
        config["translation_key"] = key
    return sel.SelectSelector(config)


class NetOrbitConfigFlow(ConfigFlow, domain=DOMAIN):
    """Initial setup: which network to watch."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        default_subnet, default_gw = await _default_subnet(self.hass)
        if user_input is not None:
            try:
                subnet = validate_subnet(user_input[CONF_SUBNET], MAX_HOSTS)
            except ValueError as err:
                errors[CONF_SUBNET] = "subnet_too_large" if str(err) == "too_large" else "invalid_subnet"
            else:
                gateway = user_input[CONF_GATEWAY].strip()
                try:
                    if ipaddress.ip_address(gateway) not in ipaddress.ip_network(subnet):
                        errors[CONF_GATEWAY] = "gateway_outside"
                except ValueError:
                    errors[CONF_GATEWAY] = "invalid_ip"
                if not errors:
                    await self.async_set_unique_id(subnet)
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(
                        title="NetOrbit",
                        data={CONF_SUBNET: subnet, CONF_GATEWAY: gateway},
                        options={
                            CONF_MODE: user_input[CONF_MODE],
                            CONF_PING_INTERVAL: int(user_input[CONF_PING_INTERVAL]),
                            CONF_DISCOVERY_INTERVAL: DEFAULT_DISCOVERY_INTERVAL,
                            CONF_STALE_HOURS: DEFAULT_STALE_HOURS,
                            CONF_IGNORE_RANDOM_MAC: DEFAULT_IGNORE_RANDOM_MAC,
                            CONF_HUBS: [
                                {"id": ROOT_HUB_ID, "name": "Router", "host": gateway, "type": HUB_ROUTER, "parent": None}
                            ],
                            CONF_DEVICES: {},
                            CONF_IGNORED: [],
                        },
                        description_placeholders={"guide_url": GUIDE_URL},
                    )
        schema = vol.Schema(
            {
                vol.Required(CONF_SUBNET, default=default_subnet): str,
                vol.Required(CONF_GATEWAY, default=default_gw): str,
                vol.Required(CONF_MODE, default=DEFAULT_MODE): _select(MODES, "mode"),
                vol.Required(CONF_PING_INTERVAL, default=DEFAULT_PING_INTERVAL): _int_box(MIN_PING_INTERVAL, 3600, "s"),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> NetOrbitOptionsFlow:
        return NetOrbitOptionsFlow()


class NetOrbitOptionsFlow(OptionsFlow):
    """Settings, hubs and devices."""

    def __init__(self) -> None:
        self._opts: dict[str, Any] | None = None
        self._hub_id: str | None = None
        self._device_key: str | None = None

    @property
    def opts(self) -> dict[str, Any]:
        if self._opts is None:
            self._opts = manage.copy_options(options_with_defaults(self.config_entry))
        return self._opts

    def _coordinator(self):
        return getattr(self.config_entry, "runtime_data", None)

    def _save(self) -> ConfigFlowResult:
        return self.async_create_entry(data=self.opts)

    def _hub_choices(self, exclude: str | None = None) -> list[dict[str, str]]:
        return [
            {"value": h["id"], "label": h.get("name") or h["id"]}
            for h in self.opts[CONF_HUBS]
            if h["id"] != exclude
        ]

    def _tracked_choices(self) -> list[dict[str, str]]:
        coord = self._coordinator()
        if not coord or not coord.data:
            return []
        out = []
        for key, node in sorted(coord.data.nodes.items(), key=lambda kv: kv[1].name.lower()):
            if node.kind == "device":
                out.append({"value": key, "label": f"{node.name} ({node.ip or 'no IP'})"})
        return out

    def _untracked_choices(self) -> list[dict[str, str]]:
        coord = self._coordinator()
        if not coord or not coord.data:
            return []
        tracked = set(coord.data.nodes)
        out = []
        for key, rec in sorted(coord._seen.items(), key=lambda kv: kv[1].get("ip") or ""):  # noqa: SLF001
            if key.startswith("hub:") or key in tracked or not rec.get("discovered"):
                continue
            label = coord._discovered_name(key, rec)  # noqa: SLF001
            out.append({"value": key, "label": f"{label} ({rec.get('ip') or 'no IP'})"})
        return out

    # ----- menu ------------------------------------------------------------------

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        menu = []
        coord = self._coordinator()
        if coord and coord.data and coord.data.suggested_hubs:
            menu.append("review_hubs")
        menu += ["paste_list", "add_hub", "edit_hub", "add_device", "edit_device"]
        if self._untracked_choices():
            menu.append("review_new")
        menu += ["settings", "proxmox", "taps", "zabbix", "utmstack"]
        return self.async_show_menu(step_id="init", menu_options=menu)

    async def async_step_proxmox(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        connections = self.opts[CONF_PROXMOX_CLUSTERS]
        errors = {}
        if user_input is not None:
            name = user_input["cluster"].strip()
            old = connections.get(name, {})
            if not isinstance(old, dict):
                old = {}
            if not valid_cluster_key(name):
                errors["cluster"] = "invalid_proxmox_cluster"
            elif user_input.get("remove"):
                connections.pop(name, None)
                return self._save()
            elif name not in connections and len(connections) >= MAX_CLUSTERS:
                errors["cluster"] = "too_many_proxmox_clusters"
            else:
                url = (user_input.get("url") or old.get("url", "")).strip().rstrip("/")
                token_id = (user_input.get("token_id") or old.get("token_id", "")).strip()
                token_secret = user_input.get("token_secret") or ""
                if not token_secret and (url, token_id) == (old.get("url"), old.get("token_id")):
                    token_secret = old.get("token_secret", "")
                ca_file = None if user_input.get("use_system_ca") else (
                    (user_input.get("ca_file") or "").strip() or old.get("ca_file")
                )
                try:
                    connection = proxmox_connection(url, token_id, token_secret, ca_file)
                    if connection.ca_file:
                        await self.hass.async_add_executor_job(load_certificate, connection.ca_file, self.hass.config.config_dir)
                except CollectorCertificateError as err:
                    errors["ca_file"] = err.code
                except ValueError as err:
                    errors["base"] = "invalid_proxmox_token" if str(err) == "invalid_proxmox_token" else "invalid_proxmox_url"
                else:
                    connections[name] = {"url": url, "token_id": token_id, "token_secret": token_secret}
                    if connection.ca_file:
                        connections[name]["ca_file"] = connection.ca_file
                    return self._save()
        schema = vol.Schema({
            vol.Required("cluster", description={"suggested_value": (user_input or {}).get("cluster")}): str,
            vol.Optional("url"): str,
            vol.Optional("token_id"): str,
            vol.Optional("token_secret"): sel.TextSelector(sel.TextSelectorConfig(type=sel.TextSelectorType.PASSWORD)),
            vol.Optional("ca_file", description={"suggested_value": (user_input or {}).get("ca_file")}): str,
            vol.Optional("use_system_ca", default=False): bool,
            vol.Optional("remove", default=False): bool,
        })
        return self.async_show_form(
            step_id="proxmox", data_schema=schema, errors=errors,
            description_placeholders={"clusters": ", ".join(sorted(connections)) or "—"},
        )

    async def async_step_taps(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors = {}
        if user_input is not None:
            try:
                parse_taps(user_input[CONF_TAPS])
            except ValueError:
                errors[CONF_TAPS] = "invalid_tap"
            else:
                self.opts[CONF_TAPS] = user_input[CONF_TAPS]
                return self._save()
        schema = vol.Schema({
            vol.Required(
                CONF_TAPS, default=(user_input or {}).get(CONF_TAPS, self.opts[CONF_TAPS]),
            ): sel.ObjectSelector(),
        })
        return self.async_show_form(step_id="taps", data_schema=schema, errors=errors)

    async def async_step_zabbix(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        old = self.opts[CONF_ZABBIX]
        errors = {}
        if user_input is not None:
            url = (user_input.get("url") or "").strip().rstrip("/")
            if not url:
                self.opts[CONF_ZABBIX] = {}
                return self._save()
            token = (user_input.get("token") or "").strip()
            if not token and url == old.get("url"):
                token = old.get("token", "")
            ca_file = None if user_input.get("use_system_ca") else (
                (user_input.get("ca_file") or "").strip() or old.get("ca_file")
            )
            interval = int(user_input["interval"])
            try:
                connection = zabbix_connection(url, token, interval, ca_file)
                if connection.ca_file:
                    await self.hass.async_add_executor_job(load_certificate, connection.ca_file, self.hass.config.config_dir)
            except CollectorCertificateError as err:
                errors["ca_file"] = err.code
            except ValueError as err:
                errors["base"] = str(err) if str(err) in {"invalid_zabbix_token", "invalid_zabbix_interval"} else "invalid_zabbix_url"
            else:
                self.opts[CONF_ZABBIX] = {"url": connection.url, "token": connection.token, "interval": connection.interval}
                if connection.ca_file:
                    self.opts[CONF_ZABBIX]["ca_file"] = connection.ca_file
                return self._save()
        schema = vol.Schema({
            vol.Optional("url", description={"suggested_value": (user_input or {}).get("url") or old.get("url")}): str,
            vol.Optional("token"): sel.TextSelector(sel.TextSelectorConfig(type=sel.TextSelectorType.PASSWORD)),
            vol.Optional("ca_file", description={"suggested_value": (user_input or {}).get("ca_file")}): str,
            vol.Optional("use_system_ca", default=False): bool,
            vol.Required("interval", default=old.get("interval", DEFAULT_POLL_SECONDS)): _int_box(MIN_POLL_SECONDS, MAX_POLL_SECONDS, "s"),
        })
        return self.async_show_form(step_id="zabbix", data_schema=schema, errors=errors)

    async def async_step_utmstack(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        old = self.opts[CONF_UTMSTACK]
        errors = {}
        if user_input is not None:
            url = (user_input.get("url") or "").strip().rstrip("/")
            if not url:
                self.opts[CONF_UTMSTACK] = {}
                return self._save()
            api_key = (user_input.get("api_key") or "").strip()
            if not api_key and url == old.get("url"):
                api_key = old.get("api_key", "")
            ca_file = None if user_input.get("use_system_ca") else (
                (user_input.get("ca_file") or "").strip() or old.get("ca_file")
            )
            try:
                connection = utmstack_connection(url, api_key, int(user_input["interval"]), ca_file, user_input.get("version", "12"))
                if connection.ca_file:
                    await self.hass.async_add_executor_job(load_certificate, connection.ca_file, self.hass.config.config_dir)
            except CollectorCertificateError as err:
                errors["ca_file"] = err.code
            except ValueError as err:
                errors["base"] = str(err) if str(err) in {"invalid_utmstack_key", "invalid_utmstack_interval", "unsupported_utmstack_version"} else "invalid_utmstack_url"
            else:
                self.opts[CONF_UTMSTACK] = {"url": connection.url, "api_key": connection.api_key, "interval": connection.interval}
                self.opts[CONF_UTMSTACK]["version"] = connection.version
                if connection.ca_file:
                    self.opts[CONF_UTMSTACK]["ca_file"] = connection.ca_file
                return self._save()
        schema = vol.Schema({
            vol.Optional("url", description={"suggested_value": (user_input or {}).get("url") or old.get("url")}): str,
            vol.Optional("api_key"): sel.TextSelector(sel.TextSelectorConfig(type=sel.TextSelectorType.PASSWORD)),
            vol.Optional("ca_file", description={"suggested_value": (user_input or {}).get("ca_file")}): str,
            vol.Optional("use_system_ca", default=False): bool,
            vol.Required("version", default=old.get("version") if old.get("version") in UTMSTACK_VERSIONS else "12"): vol.In(UTMSTACK_VERSIONS),
            vol.Required("interval", default=old.get("interval", UTMSTACK_POLL)): _int_box(UTMSTACK_MIN_POLL, UTMSTACK_MAX_POLL, "s"),
        })
        return self.async_show_form(step_id="utmstack", data_schema=schema, errors=errors)

    async def async_step_settings(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        extra: list[str] = []
        vdoms: list[str] = []
        if user_input is not None:
            try:
                extra = parse_subnets(user_input.get(CONF_EXTRA_SUBNETS) or "", MAX_HOSTS, MAX_EXTRA_SUBNETS)
            except ValueError as err:
                errors[CONF_EXTRA_SUBNETS] = {"too_large": "subnet_too_large", "too_many": "too_many_subnets"}.get(str(err), "invalid_subnet")
            try:
                vdoms = parse_vdoms(user_input.get(CONF_FGT_VDOMS) or "")
            except ValueError:
                errors[CONF_FGT_VDOMS] = "invalid_vdoms"
        if user_input is not None and not errors:
            self.opts.update(
                {
                    CONF_MODE: user_input[CONF_MODE],
                    CONF_PING_INTERVAL: int(user_input[CONF_PING_INTERVAL]),
                    CONF_DISCOVERY_INTERVAL: int(user_input[CONF_DISCOVERY_INTERVAL]),
                    CONF_STALE_HOURS: int(user_input[CONF_STALE_HOURS]),
                    CONF_IGNORE_RANDOM_MAC: user_input[CONF_IGNORE_RANDOM_MAC],
                    CONF_AUTO_HUBS: user_input[CONF_AUTO_HUBS],
                    CONF_GROUP_BY_TYPE: user_input[CONF_GROUP_BY_TYPE],
                    CONF_CHECK_INTERNET: user_input[CONF_CHECK_INTERNET],
                    CONF_SNMP_ENABLED: user_input[CONF_SNMP_ENABLED],
                    CONF_SNMP_COMMUNITY: (user_input.get(CONF_SNMP_COMMUNITY) or "").strip(),
                    CONF_PREFER_DNS: user_input[CONF_PREFER_DNS],
                    CONF_EXTRA_SUBNETS: extra,
                    CONF_CONTROLLER_PRESENCE: user_input.get(CONF_CONTROLLER_PRESENCE, True),
                    CONF_FGT_HOST: (user_input.get(CONF_FGT_HOST) or "").strip(),
                    # An empty token box keeps the saved token, like a password field elsewhere in Home Assistant;
                    # clearing the address turns the FortiGate off.
                    CONF_FGT_TOKEN: (user_input.get(CONF_FGT_TOKEN) or "").strip() or (self.opts.get(CONF_FGT_TOKEN) if (user_input.get(CONF_FGT_HOST) or "").strip() else ""),
                    CONF_FGT_VERIFY: bool(user_input.get(CONF_FGT_VERIFY, False)),
                    CONF_FGT_VDOMS: vdoms,
                    CONF_ATLAS_RETENTION: int(user_input.get(CONF_ATLAS_RETENTION, self.opts[CONF_ATLAS_RETENTION])),
                }
            )
            return self._save()
        o = self.opts
        schema = vol.Schema(
            {
                vol.Required(CONF_MODE, default=o[CONF_MODE]): _select(MODES, "mode"),
                vol.Required(CONF_PING_INTERVAL, default=o[CONF_PING_INTERVAL]): _int_box(MIN_PING_INTERVAL, 3600, "s"),
                vol.Required(CONF_DISCOVERY_INTERVAL, default=o[CONF_DISCOVERY_INTERVAL]): _int_box(60, 86400, "s"),
                vol.Required(CONF_STALE_HOURS, default=o[CONF_STALE_HOURS]): _int_box(1, 720, "h"),
                vol.Required(
                    CONF_ATLAS_RETENTION, default=o.get(CONF_ATLAS_RETENTION, DEFAULT_RETENTION_DAYS),
                ): _int_box(1, MAX_RETENTION_DAYS, "d"),
                vol.Required(CONF_IGNORE_RANDOM_MAC, default=o[CONF_IGNORE_RANDOM_MAC]): bool,
                vol.Required(CONF_AUTO_HUBS, default=o[CONF_AUTO_HUBS]): bool,
                vol.Required(CONF_GROUP_BY_TYPE, default=o[CONF_GROUP_BY_TYPE]): bool,
                vol.Required(CONF_CHECK_INTERNET, default=o[CONF_CHECK_INTERNET]): bool,
                vol.Required(CONF_PREFER_DNS, default=o[CONF_PREFER_DNS]): bool,
                vol.Required(CONF_SNMP_ENABLED, default=o[CONF_SNMP_ENABLED]): bool,
                vol.Optional(CONF_SNMP_COMMUNITY, description={"suggested_value": o.get(CONF_SNMP_COMMUNITY) or None}): sel.TextSelector(
                    sel.TextSelectorConfig(type=sel.TextSelectorType.PASSWORD)
                ),
                vol.Required(CONF_CONTROLLER_PRESENCE, default=o.get(CONF_CONTROLLER_PRESENCE, True)): bool,
                vol.Optional(CONF_FGT_HOST, description={"suggested_value": o.get(CONF_FGT_HOST) or None}): str,
                vol.Optional(CONF_FGT_TOKEN): sel.TextSelector(sel.TextSelectorConfig(type=sel.TextSelectorType.PASSWORD)),
                vol.Required(CONF_FGT_VERIFY, default=o.get(CONF_FGT_VERIFY, False)): bool,
                vol.Optional(
                    CONF_FGT_VDOMS,
                    description={"suggested_value": (user_input or {}).get(CONF_FGT_VDOMS) or ", ".join(o[CONF_FGT_VDOMS]) or None},
                ): str,
                vol.Optional(
                    CONF_EXTRA_SUBNETS,
                    description={"suggested_value": (user_input or {}).get(CONF_EXTRA_SUBNETS) or ", ".join(o.get(CONF_EXTRA_SUBNETS) or []) or None},
                ): str,
            }
        )
        return self.async_show_form(step_id="settings", data_schema=schema, errors=errors)

    # ----- hubs ------------------------------------------------------------------

    def _hub_schema(self, hub: dict[str, Any], exclude: str | None, root: bool) -> vol.Schema:
        fields: dict[Any, Any] = {
            vol.Required("name", default=hub.get("name", "")): str,
            vol.Optional("host", description={"suggested_value": hub.get("host")}): str,
            vol.Required("type", default=hub.get("type", "access_point")): _select(HUB_TYPES, "hub_type"),
        }
        if not root:
            fields[vol.Required("parent", default=hub.get("parent") or ROOT_HUB_ID)] = _select(self._hub_choices(exclude))
        fields.update(_text_fields(hub))
        return vol.Schema(fields)

    async def async_step_add_hub(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            host = (user_input.get("host") or "").strip() or None
            if host and not _valid_ip(host):
                errors["host"] = "invalid_ip"
            else:
                try:
                    result = manage.add_hub(self.opts, user_input["name"], user_input["type"], user_input["parent"], host, None, source="manual")
                except manage.ManageError:
                    errors["host"] = "hub_exists"
                else:
                    try:
                        manage.set_fields(manage.hub_by_id(self.opts, result["hub"]), *_text_values(user_input))
                    except manage.ManageError:
                        self.opts[CONF_HUBS] = [h for h in self.opts[CONF_HUBS] if h["id"] != result["hub"]]
                        errors["fields_text"] = "bad_fields"
                    else:
                        return self._save()
        return self.async_show_form(step_id="add_hub", data_schema=self._hub_schema({}, None, False), errors=errors)

    async def async_step_edit_hub(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._hub_id = user_input["hub"]
            return await self.async_step_edit_hub_details()
        return self.async_show_form(
            step_id="edit_hub", data_schema=vol.Schema({vol.Required("hub"): _select(self._hub_choices())})
        )

    async def async_step_edit_hub_details(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        hub = next(h for h in self.opts[CONF_HUBS] if h["id"] == self._hub_id)
        root = hub["id"] == ROOT_HUB_ID
        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input.get("remove") and not root:
                manage.remove_hub(self.opts, hub["id"])
                return self._save()
            host = (user_input.get("host") or "").strip() or None
            if host and not _valid_ip(host):
                errors["host"] = "invalid_ip"
            elif not root and manage.creates_cycle(self.opts[CONF_HUBS], hub["id"], user_input["parent"]):
                errors["parent"] = "hub_cycle"
            else:
                fields = {"name": user_input["name"], "host": host, "type": user_input["type"]}
                if not root and user_input["parent"] != hub.get("parent"):
                    fields["parent"] = user_input["parent"]
                try:
                    managed_by, new_fields = _text_values(user_input)
                    # The form shows every field, so what comes back is the whole list: drop the rest.
                    fields["fields"] = {**{k: None for k in hub.get("fields") or {}}, **new_fields}
                    manage.update_hub(self.opts, hub["id"], managed_by=managed_by, **fields)
                except manage.ManageError:
                    errors["fields_text"] = "bad_fields"
                else:
                    return self._save()
        schema = self._hub_schema(hub, hub["id"], root)
        if not root:
            schema = schema.extend({vol.Optional("remove", default=False): bool})
        return self.async_show_form(
            step_id="edit_hub_details", data_schema=schema, errors=errors,
            description_placeholders={"hub": hub.get("name") or hub["id"]},
        )

    # ----- devices ---------------------------------------------------------------

    def _device_fields(self, cfg: dict[str, Any]) -> dict[Any, Any]:
        return {
            vol.Optional("name", description={"suggested_value": cfg.get("name")}): str,
            vol.Optional("icon", description={"suggested_value": cfg.get("icon")}): sel.IconSelector(),
            vol.Required("hub", default=cfg.get("hub") or AUTO_VALUE): _select(
                [{"value": AUTO_VALUE, "label": "Automatic"}, *self._hub_choices()]
            ),
            vol.Required("sleepy", default=bool(cfg.get("sleepy", False))): bool,
            **_text_fields(cfg),
        }

    async def async_step_add_device(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            picked = user_input.get("device")
            host = (user_input.get("host") or "").strip() or None
            if picked and picked != NONE_VALUE:
                key = picked
            elif host and _valid_ip(host):
                coord = self._coordinator()
                key = (coord.find_key(ip=host) if coord else None) or f"ip:{host}"
            else:
                errors["base"] = "pick_or_ip"
                key = None
            if key:
                try:
                    cleaned = _clean_device(user_input)
                except manage.ManageError:
                    errors["fields_text"] = "bad_fields"
                else:
                    cfg = self.opts[CONF_DEVICES].setdefault(key, {})
                    cfg.update(cleaned)
                    cfg["tracked"] = True
                    if host:
                        cfg["host"] = host
                    if key in self.opts[CONF_IGNORED]:
                        self.opts[CONF_IGNORED].remove(key)
                    return self._save()
        choices = [{"value": NONE_VALUE, "label": "Enter an IP address instead"}, *self._untracked_choices()]
        schema = vol.Schema(
            {
                vol.Optional("device", default=NONE_VALUE): _select(choices),
                vol.Optional("host"): str,
                **self._device_fields({}),
            }
        )
        return self.async_show_form(step_id="add_device", data_schema=schema, errors=errors)

    async def async_step_edit_device(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        choices = self._tracked_choices()
        if not choices:
            return self.async_abort(reason="no_devices")
        if user_input is not None:
            self._device_key = user_input["device"]
            return await self.async_step_edit_device_details()
        return self.async_show_form(
            step_id="edit_device", data_schema=vol.Schema({vol.Required("device"): _select(choices)})
        )

    async def async_step_edit_device_details(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        key = self._device_key
        cfg = dict(self.opts[CONF_DEVICES].get(key, {}))
        coord = self._coordinator()
        node = coord.data.nodes.get(key) if coord and coord.data else None
        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input.get("stop_tracking"):
                self.opts[CONF_DEVICES].pop(key, None)
                if key not in self.opts[CONF_IGNORED]:
                    self.opts[CONF_IGNORED].append(key)
                return self._save()
            try:
                cleaned = _clean_device(user_input)
            except manage.ManageError:
                errors["fields_text"] = "bad_fields"
            else:
                new_cfg = self.opts[CONF_DEVICES].setdefault(key, {})
                new_cfg.update(cleaned)
                # The form shows everything, so an emptied box means "remove".
                for field in ("name", "icon", "managed_by", "fields"):
                    if not cleaned.get(field):
                        new_cfg.pop(field, None)
                if user_input.get("hub") in (None, AUTO_VALUE):
                    manage.reset_placement(self.opts, [key])
                new_cfg["tracked"] = True
                return self._save()
        schema = vol.Schema({**self._device_fields(cfg), vol.Optional("stop_tracking", default=False): bool})
        return self.async_show_form(
            step_id="edit_device_details", data_schema=schema, errors=errors,
            description_placeholders={"device": node.name if node else key, "ip": (node.ip if node else None) or "unknown"},
        )

    async def async_step_review_new(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        choices = self._untracked_choices()
        if not choices:
            return self.async_abort(reason="no_new_devices")
        if user_input is not None:
            for key in user_input.get("track", []):
                self.opts[CONF_DEVICES].setdefault(key, {})["tracked"] = True
            for key in user_input.get("ignore", []):
                if key not in user_input.get("track", []) and key not in self.opts[CONF_IGNORED]:
                    self.opts[CONF_IGNORED].append(key)
            return self._save()
        schema = vol.Schema(
            {
                vol.Optional("track", default=[]): _select(choices, multiple=True),
                vol.Optional("ignore", default=[]): _select(choices, multiple=True),
            }
        )
        return self.async_show_form(step_id="review_new", data_schema=schema)

    async def async_step_review_hubs(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        coord = self._coordinator()
        suggestions = coord.data.suggested_hubs if coord and coord.data else []
        if not suggestions:
            return self.async_abort(reason="no_suggestions")
        choices = [
            {"value": s["key"], "label": f"{s['name']} ({s.get('ip') or 'no IP'}): {', '.join(s.get('reasons') or [])}"}
            for s in suggestions
        ]
        if user_input is not None:
            confirm = user_input.get("confirm", [])
            for s in suggestions:
                if s["key"] in confirm:
                    try:
                        manage.add_hub(self.opts, s["name"], s.get("type") or "access_point", None, s.get("ip"), s["key"], source="manual")
                    except manage.ManageError:
                        continue
                    self.opts[CONF_DEVICES].pop(s["key"], None)
                elif s["key"] in user_input.get("dismiss", []):
                    manage.dismiss_hub(self.opts, s["key"])
            return self._save()
        schema = vol.Schema(
            {
                vol.Optional("confirm", default=[]): _select(choices, multiple=True),
                vol.Optional("dismiss", default=[]): _select(choices, multiple=True),
            }
        )
        return self.async_show_form(step_id="review_hubs", data_schema=schema)

    async def async_step_paste_list(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        placeholders = {"result": ""}
        if user_input is not None:
            macs, ips = extract_addresses(user_input.get("text", ""))
            coord = self._coordinator()
            if not macs and not ips:
                errors["text"] = "no_addresses"
            elif coord is None:
                errors["base"] = "not_loaded"
            else:
                keys, unmatched = coord.match_addresses(macs, ips)
                for addr in list(unmatched):
                    if normalize_mac(addr):
                        keys.append(coord.seed_device(addr, None))
                if not keys:
                    errors["text"] = "no_matches"
                else:
                    manage.assign(self.opts, keys, user_input["hub"])
                    return self._save()
        schema = vol.Schema(
            {
                vol.Required("hub"): _select(self._hub_choices()),
                vol.Required("text"): sel.TextSelector(sel.TextSelectorConfig(multiline=True)),
            }
        )
        return self.async_show_form(step_id="paste_list", data_schema=schema, errors=errors, description_placeholders=placeholders)


def _clean_device(user_input: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {"sleepy": bool(user_input.get("sleepy"))}
    if user_input.get("hub") and user_input["hub"] != AUTO_VALUE:
        out["hub"] = user_input["hub"]
    if user_input.get("name"):
        out["name"] = user_input["name"].strip()
    if user_input.get("icon"):
        out["icon"] = user_input["icon"]
    managed_by, fields = _text_values(user_input)
    manage.set_fields(out, managed_by, fields)
    return out


def _text_fields(cfg: dict[str, Any]) -> dict[Any, Any]:
    """Form boxes for Managed by and the extra fields, filled with what is set now."""
    return {
        vol.Optional("managed_by", description={"suggested_value": cfg.get("managed_by")}): str,
        vol.Optional("fields_text", description={"suggested_value": manage.fields_to_text(cfg.get("fields")) or None}): sel.TextSelector(
            sel.TextSelectorConfig(multiline=True)
        ),
    }


def _text_values(user_input: dict[str, Any]) -> tuple[str, dict[str, str]]:
    """(managed_by, fields) from the form. Raises ManageError on a line that is not 'Label: value'."""
    return (user_input.get("managed_by") or "").strip(), manage.parse_fields_text(user_input.get("fields_text"))


def _valid_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return True

