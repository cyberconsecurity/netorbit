#!/usr/bin/env python3
"""Synthetic Proxmox, Zabbix and UTMStack on one HTTPS port, for scripts/ci/ha_e2e.py --atlas-rc6.

It writes a fresh self-signed certificate to the path given, which Home Assistant trusts as a private CA:

    python3 atlas_fixture_server.py /config/netorbit/certs/synthetic-proxmox.pem

Run it at 192.0.2.200:8443 on an isolated Docker network. Every record is made up.
"""

from datetime import UTC, datetime, timedelta
import ipaddress
import json
import pathlib
import ssl
import sys
import tempfile
import time

from aiohttp import web
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

ADDRESS = "192.0.2.200"
FIXTURE = json.loads((pathlib.Path(__file__).resolve().parents[2] / "tests/fixtures/atlas_rc4_proxmox.json").read_text())


def certificate(path: pathlib.Path) -> ssl.SSLContext:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "synthetic-atlas-fixture")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(hours=1)).not_valid_after(now + timedelta(days=2))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(ADDRESS))]), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True).sign(key, hashes.SHA256())
    )
    pem = cert.public_bytes(serialization.Encoding.PEM)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(pem)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    with tempfile.NamedTemporaryFile() as both:
        both.write(pem + key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        both.flush()
        context.load_cert_chain(both.name)
    return context


async def proxmox(request: web.Request) -> web.Response:
    if request.headers.get("Authorization") != "PVEAPIToken=atlas@pve!test=synthetic-token":
        return web.Response(status=401)
    data = FIXTURE.get(request.path_qs.removeprefix("/api2/json"))
    return web.json_response({"data": data}) if data is not None else web.Response(status=404)


def zabbix_rows(method: str, params: dict) -> list | None:
    now = int(time.time())
    item = lambda ident, key, name, value, units, kind="0": {  # noqa: E731
        "itemid": ident, "hostid": "1", "key_": key, "name": name, "lastvalue": str(value), "lastclock": str(now - 20),
        "units": units, "value_type": kind, "state": "0"}
    rows = {
        "host.get": [
            {"hostid": "1", "host": "pve-lab", "name": "Example host", "status": "0", "inventory": {},
             "interfaces": [{"interfaceid": "1", "ip": ADDRESS, "dns": "", "useip": "1", "type": "1", "available": "1"}]},
            {"hostid": "2", "host": "unplaced", "name": "Unplaced host", "status": "0", "inventory": {},
             "interfaces": [{"interfaceid": "2", "ip": "203.0.113.9", "dns": "", "useip": "1", "type": "1", "available": "1"}]},
        ],
        "problem.get": [
            {"eventid": "10", "objectid": "100", "name": "Example host CPU is high", "severity": "3", "clock": str(now - 600),
             "acknowledged": "0", "suppressed": "0", "tags": [{"tag": "scope", "value": "performance"}]},
            {"eventid": "11", "objectid": "100", "name": "Example signatures are old", "severity": "2", "clock": str(now - 600),
             "acknowledged": "0", "suppressed": "0", "tags": [{"tag": "scope", "value": "security"}]},
        ],
        "trigger.get": [{"triggerid": "100", "hosts": [{"hostid": "1"}], "items": []}],
        "item.get": [item("50", "system.cpu.util", "Example host CPU", 93, "%"),
                     item("51", 'net.if.in["eno1"]', "Interface eno1: Bits received", 4.2e8, "bps"),
                     item("52", "net.if.speed[eno1]", "Interface eno1: Speed", 1e9, "bps")],
    }
    if method in ("event.get", "map.get"):
        return None
    if method == "history.get":
        return [{"clock": str(now - 60 * i), "ns": "0", "value": str(60 + i % 7)} for i in range(min(40, params.get("limit", 40)))] if params.get("itemids") == ["50"] else []
    found = rows.get(method, [])
    field = {"host.get": "hostid", "item.get": "itemid", "problem.get": "eventid", "trigger.get": "triggerid"}[method]
    wanted = params.get(f"{field}s")
    found = [row for row in found if not wanted or row[field] in wanted]
    if method == "item.get":
        found = [row for row in found if int(row["value_type"]) in params["filter"]["value_type"]]
    return [row for row in found if int(row[field]) >= int(params.get("eventid_from") or 0)]


async def zabbix(request: web.Request) -> web.Response:
    call = await request.json()
    reply = {"jsonrpc": "2.0", "id": call["id"]}
    rows = zabbix_rows(call["method"], call["params"]) if request.headers.get("Authorization") == "Bearer synthetic-token" else None
    if rows is None:
        # The wording a Zabbix 8.0 server uses when a role does not allow a method.
        return web.json_response({**reply, "error": {"code": -32500, "message": "Application error.", "data": f'No permissions to call "{call["method"]}".'}})
    return web.json_response({**reply, "result": rows})


async def alerts(request: web.Request) -> web.Response:
    if request.headers.get("Utm-Api-Key") != "synthetic-key":
        return web.Response(status=401)
    stamp = (datetime.now(UTC) - timedelta(minutes=20)).isoformat()
    origin = {"ip": "203.0.113.50", "port": 51000}
    # The test server also answers the FortiGate fixture. A shared service IP
    # cannot identify the affected endpoint without the reported interface MAC.
    target = {"ip": ADDRESS, "port": 8006, "mac": "00:00:5e:00:53:e1"}
    record = {
        "id": "example-alert", "parentId": "", "name": "Example exploit attempt", "category": "Initial access", "severity": "high", "status": "Open", "tags": [],
        "description": "Synthetic detection", "@timestamp": stamp, "lastUpdate": stamp, "dataType": "sensor", "dataSource": "synthetic",
        "adversary": origin, "target": target,
        "lastEvent": {"@timestamp": stamp, "protocol": "tcp", "origin": origin, "target": target},
    }
    if request.path == "/api/elasticsearch/search":
        if request.query.get("page") != "1" or request.query.get("indexPattern") != "v11-alert-*":
            return web.Response(status=400)
        return web.json_response([{**record, "severity": 3, "status": 2}], headers={"X-Total-Count": "1"})
    return web.json_response({"total": 1, "data": [record]})


async def fortigate(request: web.Request) -> web.Response:
    if request.headers.get("Authorization") != "Bearer synthetic-fortigate":
        return web.Response(status=401)
    vdom = request.query.get("vdom", "lab")
    results = {
        "/api/v2/cmdb/system/interface": [
            {"name": "lab-lan", "vdom": vdom, "type": "hard-switch", "ip": "198.51.100.1 255.255.255.0", "role": "lan", "vrf": 3},  # example-ok: 255.255.255.0 is the FortiGate API netmask
            {"name": "lab-member", "vdom": vdom, "type": "physical", "vrf": 3},
            {"name": "lab-wan", "vdom": vdom, "type": "physical", "ip": "203.0.113.1 255.255.255.0", "role": "wan"},  # example-ok: 255.255.255.0 is the FortiGate API netmask
            {"name": "lab-link", "vdom": vdom, "type": "aggregate", "fortilink": "enable"},
        ],
        "/api/v2/cmdb/system/virtual-switch": [
            {"name": "lab-lan", "physical-switch": "lab-fabric", "port": [{"name": "lab-member"}]},
        ],
        "/api/v2/cmdb/vpn.ipsec/phase1-interface": [
            {"name": "lab-site-vpn", "interface": "lab-wan", "type": "static", "remote-gw": "203.0.113.250"},
        ],
        "/api/v2/monitor/switch-controller/managed-switch/status": [
            {"serial": "FIXTURECORE01", "switch-id": "Lab core FortiSwitch", "status": "Connected", "vdom": vdom,
             "ports": [{"interface": "port1", "status": "up", "admin_status": "up", "speed": 1000, "fgt_peer_port_name": "lab-link",
                        "rx_bytes": "9007199254740993", "tx_bytes": "9007199254740995"},
                       {"interface": "port2", "status": "up", "speed": 1000,
                        "isl_peer_device_name": "FIXTUREEDGE02", "isl_peer_port_name": "port1"}]},
            {"serial": "FIXTUREEDGE02", "switch-id": "Lab edge FortiSwitch", "status": "Connected", "vdom": vdom,
             "ports": [{"interface": "port1", "status": "up", "admin_status": "up", "speed": 1000,
                        "isl_peer_device_name": "FIXTURECORE01", "isl_peer_port_name": "port2"},
                       {"interface": "port2", "status": "down", "admin_status": "up"}]},
        ],
        "/api/v2/monitor/router/ipv4": [{"interface": "lab-wan", "ip_mask": "0.0.0.0/0", "gateway": "203.0.113.254"}],
        "/api/v2/cmdb/firewall/policy": [
            {"policyid": 1, "name": "Example policy", "srcintf": [{"name": "lab-lan"}], "dstintf": [{"name": "lab-wan"}],
             "action": "accept", "status": "enable"},
        ],
        "/api/v2/monitor/system/interface": {},
    }
    return web.json_response({"status": "success", "vdom": vdom, "results": results.get(request.path, [])})


def main() -> None:
    app = web.Application()
    app.router.add_get("/api2/json/{path:.*}", proxmox)
    app.router.add_post("/api_jsonrpc.php", zabbix)
    app.router.add_post("/api/v1/log-analyzer/search", alerts)
    app.router.add_post("/api/elasticsearch/search", alerts)
    app.router.add_get("/api/v2/{path:.*}", fortigate)
    web.run_app(app, host="0.0.0.0", port=8443, ssl_context=certificate(pathlib.Path(sys.argv[1])), print=None)


if __name__ == "__main__":
    main()
