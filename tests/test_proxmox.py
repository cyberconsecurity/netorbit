"""Synthetic Proxmox topology and read-only connection tests."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from ipaddress import IPv4Address
from pathlib import Path
import ssl
from types import SimpleNamespace
from unittest.mock import patch

import aiohttp
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.name import _ASN1Type
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
import pytest

from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.netorbit.collector_tls import CollectorCertificateError, CollectorTLS, load_certificate
from custom_components.netorbit.diagnostics import async_get_config_entry_diagnostics
from custom_components.netorbit.proxmox import (
    parse_guest_network,
    proxmox_connection,
    proxmox_get,
)

from .test_auto_and_tools import NAS_MAC, _network
from .test_integration import _entry, _node_states, _setup

TOKEN_ID = "atlas@pve!monitor"
TOKEN_SECRET = "synthetic-token"


@pytest.fixture
def private_ca(tmp_path):
    directory = tmp_path / "netorbit" / "certs"
    directory.mkdir(parents=True)
    now = datetime.now(UTC)

    def issue(name, *, issuer=None, ca=False, expired=False):
        key = ec.generate_private_key(ec.SECP256R1())
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
        builder = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(issuer[0].subject if issuer else subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=2))
            .not_valid_after(now - timedelta(days=1) if expired else now + timedelta(days=1))
            .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
        )
        if not ca:
            builder = builder.add_extension(
                x509.SubjectAlternativeName([x509.IPAddress(IPv4Address("127.0.0.1"))]), critical=False,
            ).add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        return builder.sign(issuer[1] if issuer else key, hashes.SHA256()), key

    ca = issue("NetOrbit synthetic root", ca=True)
    other, _key = issue("NetOrbit unrelated synthetic root", ca=True)
    leaf, leaf_key = issue("NetOrbit synthetic server", issuer=ca)
    trusted = directory / "cluster-ca.pem"
    wrong = directory / "other-ca.pem"
    server_cert = tmp_path / "server.pem"
    server_key = tmp_path / "server.key"
    pinned = directory / "self-signed.pem"
    pinned_key = tmp_path / "self-signed.key"
    expired = directory / "expired.pem"
    expired_key = tmp_path / "expired.key"
    for name, cert_path, key_path, is_expired in [
        ("Synthetic pinned server", pinned, pinned_key, False),
        ("Synthetic expired server", expired, expired_key, True),
    ]:
        certificate, key = issue(name, expired=is_expired)
        cert_path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
        key_path.write_bytes(key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
        ))
    for path, cert in ((trusted, ca[0]), (wrong, other), (server_cert, leaf)):
        path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    server_key.write_bytes(leaf_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
    ))
    return SimpleNamespace(directory=directory, trusted=trusted, wrong=wrong, server_cert=server_cert,
                           server_key=server_key, pinned=pinned, pinned_key=pinned_key,
                           expired=expired, expired_key=expired_key)


@pytest.mark.parametrize("url", [
    "http://192.0.2.200:8006", "https://operator@192.0.2.200", "https://192.0.2.200/internal",
    "https://192.0.2.200:invalid", "https://192.0.2.200?target=external",
])
def test_connection_requires_an_https_origin(url: str) -> None:
    with pytest.raises(ValueError):
        proxmox_connection(url, TOKEN_ID, TOKEN_SECRET)


async def test_proxmox_get_requires_verified_tls_and_rejects_redirects() -> None:
    class Redirect:
        async def __aenter__(self):
            return SimpleNamespace(status=302)

        async def __aexit__(self, *_args):
            return None

    def get(url, **kwargs):
        assert url == "https://192.0.2.200:8006/api2/json/nodes"
        assert kwargs["ssl"] is True and kwargs["allow_redirects"] is False
        assert kwargs["headers"]["Authorization"] == f"PVEAPIToken={TOKEN_ID}={TOKEN_SECRET}"
        return Redirect()

    config = proxmox_connection("https://192.0.2.200:8006", TOKEN_ID, TOKEN_SECRET)
    assert await proxmox_get(SimpleNamespace(get=get), config, "/nodes") is None


def _handshake(context, hostname, server_ssl):
    # Run both ends of the OpenSSL handshake without opening a network socket.
    client_in, client_out, server_in, server_out = (ssl.MemoryBIO() for _ in range(4))
    client = context.wrap_bio(client_in, client_out, server_hostname=hostname)
    server = server_ssl.wrap_bio(server_in, server_out, server_side=True)
    pairs = [(client, client_out, server_in), (server, server_out, client_in)]
    pending = {client, server}
    for _ in range(10):
        for peer, outgoing, remote in pairs:
            if peer in pending:
                try:
                    peer.do_handshake()
                except ssl.SSLWantReadError:
                    pass
                else:
                    pending.remove(peer)
            if payload := outgoing.read():
                remote.write(payload)
        if not pending:
            return
    pytest.fail("Synthetic TLS handshake did not finish")


async def test_private_ca_validates_chain_and_ip_san(private_ca, tmp_path) -> None:
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.load_cert_chain(private_ca.server_cert, private_ca.server_key)
    config = proxmox_connection("https://127.0.0.1:8006", TOKEN_ID, TOKEN_SECRET, str(private_ca.trusted))
    trusted = load_certificate(config.ca_file, str(tmp_path))
    wrong = load_certificate(str(private_ca.wrong), str(tmp_path))

    assert trusted.check_hostname and trusted.verify_mode == ssl.CERT_REQUIRED
    _handshake(trusted, "127.0.0.1", server_context)
    with pytest.raises(ssl.SSLCertVerificationError):
        _handshake(wrong, "127.0.0.1", server_context)
    with pytest.raises(ssl.SSLCertVerificationError, match="Hostname mismatch"):
        _handshake(trusted, "localhost", server_context)
    with pytest.raises(ssl.SSLCertVerificationError):
        _handshake(ssl.create_default_context(), "127.0.0.1", server_context)
    with pytest.raises(ssl.SSLCertVerificationError, match="IP address mismatch"):
        _handshake(trusted, "192.0.2.201", server_context)
    assert not trusted.verify_flags & ssl.VERIFY_X509_PARTIAL_CHAIN
    ca_issued_leaf = private_ca.directory / "explicit-leaf.pem"
    ca_issued_leaf.write_bytes(private_ca.server_cert.read_bytes())
    _handshake(load_certificate(str(ca_issued_leaf), str(tmp_path)), "127.0.0.1", server_context)
    pinned = load_certificate(str(private_ca.pinned), str(tmp_path))
    server_context.load_cert_chain(private_ca.pinned, private_ca.pinned_key)
    _handshake(pinned, "127.0.0.1", server_context)
    with pytest.raises(ssl.SSLCertVerificationError):
        _handshake(trusted, "127.0.0.1", server_context)
    expired = load_certificate(str(private_ca.expired), str(tmp_path))
    server_context.load_cert_chain(private_ca.expired, private_ca.expired_key)
    with pytest.raises(ssl.SSLCertVerificationError, match="certificate has expired"):
        _handshake(expired, "127.0.0.1", server_context)

    with patch("custom_components.netorbit.proxmox.bounded_json", return_value={"data": []}):
        response = SimpleNamespace(status=200)

        class Request:
            async def __aenter__(self):
                return response

            async def __aexit__(self, *_args):
                return None

        def get(_url, **kwargs):
            assert kwargs["ssl"] is trusted
            return Request()

        session = SimpleNamespace(get=get)
        with pytest.raises(CollectorCertificateError, match="Load the configured"):
            await proxmox_get(session, config, "/nodes")
        assert await proxmox_get(session, replace(config, ssl_context=trusted), "/nodes") == []


def test_def026_leaf_trust_is_exact_and_preserves_tls_checks(tmp_path) -> None:
    directory = tmp_path / "netorbit" / "certs"
    directory.mkdir(parents=True)
    name = "Synthetic DEF-026 server"
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    encoded_issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name, _type=_ASN1Type.PrintableString)])
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    address = "192.0.2.88"
    now = datetime.now(UTC)

    def issue(
        public_key, signing_key, *, leaf_name=subject, issuer=encoded_issuer, authority_id=b"\x01" * 20,
        purpose=ExtendedKeyUsageOID.SERVER_AUTH, legacy_ca=False,
    ):
        builder = (
            x509.CertificateBuilder()
            .subject_name(leaf_name)
            .issuer_name(issuer)
            .public_key(public_key)
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(hours=1))
            .not_valid_after(now + timedelta(hours=1))
            .add_extension(x509.KeyUsage(True, False, True, False, False, legacy_ca, False, False, False), critical=True)
            .add_extension(x509.ExtendedKeyUsage([purpose]), critical=False)
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(IPv4Address(address))]), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(public_key), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier(authority_id, None, None), critical=False)
        )
        if not legacy_ca:
            builder = builder.add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        return builder.sign(signing_key, hashes.SHA256())

    def serve(label, cert, private_key, chain=b""):
        path = directory / f"{label}.pem"
        path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        key_file = tmp_path / f"{label}.key"
        key_file.write_bytes(private_key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
        ))
        served_chain = tmp_path / f"{label}-served.pem"
        served_chain.write_bytes(path.read_bytes() + chain)
        server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server.load_cert_chain(served_chain, key_file)
        return path, server

    cert = issue(key.public_key(), key)
    assert cert.subject.rfc4514_string() == cert.issuer.rfc4514_string()
    with pytest.raises(ValueError, match="Issuer certificate subject does not match"):
        cert.verify_directly_issued_by(cert)
    leaf, server = serve("observed-leaf", cert, key)
    ordinary = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ordinary.load_verify_locations(cafile=leaf)
    with pytest.raises(ssl.SSLCertVerificationError) as missing_issuer:
        _handshake(ordinary, address, server)
    assert missing_issuer.value.verify_code == 20

    normalized = directory / "normalized.pem"
    leaf.write_bytes(leaf.read_bytes().replace(b"\n", b"\r\n"))
    original = x509.load_pem_x509_certificate(leaf.read_bytes())
    normalized.write_bytes(original.public_bytes(serialization.Encoding.PEM))
    assert original.fingerprint(hashes.SHA256()) == cert.fingerprint(hashes.SHA256())
    trusted = load_certificate(str(leaf), str(tmp_path))
    assert trusted.check_hostname and trusted.verify_mode == ssl.CERT_REQUIRED
    assert trusted.verify_flags & ssl.VERIFY_X509_PARTIAL_CHAIN
    assert trusted.cert_store_stats()["x509_ca"] == 0
    _handshake(trusted, address, server)
    _handshake(load_certificate(str(normalized), str(tmp_path)), address, server)

    with pytest.raises(ssl.SSLCertVerificationError, match="IP address mismatch"):
        _handshake(trusted, "192.0.2.89", server)
    with pytest.raises(ssl.SSLCertVerificationError, match="Hostname mismatch"):
        _handshake(trusted, "other.example", server)
    _, reissued = serve("reissued", issue(key.public_key(), key), key)
    with pytest.raises(ssl.SSLCertVerificationError):
        _handshake(trusted, address, reissued)
    other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    delegate_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Synthetic delegate")])
    signer_id = x509.SubjectKeyIdentifier.from_public_key(key.public_key()).digest
    issued_by_pin = issue(
        other_key.public_key(), key, leaf_name=delegate_name, issuer=subject, authority_id=signer_id,
    )
    _, delegated = serve(
        "delegated", issued_by_pin, other_key, chain=normalized.read_bytes(),
    )
    with pytest.raises(ssl.SSLCertVerificationError):
        _handshake(trusted, address, delegated)
    client_only, client_server = serve(
        "client-only", issue(key.public_key(), key, purpose=ExtendedKeyUsageOID.CLIENT_AUTH), key,
    )
    with pytest.raises(ssl.SSLCertVerificationError, match="unsuitable certificate purpose"):
        _handshake(load_certificate(str(client_only), str(tmp_path)), address, client_server)
    legacy_ca, _ = serve("legacy-ca", issue(key.public_key(), key, legacy_ca=True), key)
    with pytest.raises(CollectorCertificateError, match="classifies this server certificate as a CA") as ambiguous_ca:
        load_certificate(str(legacy_ca), str(tmp_path))
    assert ambiguous_ca.value.code == "collector_ca_trust"


@pytest.mark.parametrize(("verify_code", "message"), [
    (7, "Certificate signature verification failed"),
    (20, "Certificate trust verification failed"),
])
async def test_tls_diagnostics_report_signature_and_trust_without_credentials(verify_code, message, caplog) -> None:
    async def request():
        error = ssl.SSLCertVerificationError("synthetic-secret")
        error.verify_code = verify_code
        raise aiohttp.ClientConnectorCertificateError(None, error)

    collector = CollectorTLS("Zabbix")
    assert await collector.read(request) is None
    assert await collector.read(request) is None
    assert caplog.text.count(message) == 1
    assert "synthetic-secret" not in caplog.text


async def test_options_persist_ca_and_validate_file(hass: HomeAssistant, private_ca, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(hass.config, "config_dir", str(tmp_path))
    legacy = {"url": "https://192.0.2.200:8006", "token_id": TOKEN_ID, "token_secret": TOKEN_SECRET}
    entry = _entry(proxmox_clusters={"alpha": legacy, "beta": legacy})
    entry.add_to_hass(hass)

    async def form():
        flow = await hass.config_entries.options.async_init(entry.entry_id)
        return await hass.config_entries.options.async_configure(flow["flow_id"], {"next_step_id": "proxmox"})

    invalid = private_ca.directory / "invalid.pem"
    invalid.write_text("Synthetic invalid CA data")
    ambiguous = private_ca.directory / "two-leaves.pem"
    ambiguous.write_bytes(private_ca.server_cert.read_bytes() + private_ca.pinned.read_bytes())
    escape = private_ca.directory / "outside.pem"
    escape.symlink_to(private_ca.server_cert)
    flow = await form()
    for path, code in (
        (private_ca.directory / "missing.pem", "collector_ca_missing"),
        (invalid, "collector_ca_parse"),
        (ambiguous, "collector_ca_trust"),
        (escape, "collector_ca_path"),
        (private_ca.server_cert, "collector_ca_path"),
    ):
        flow = await hass.config_entries.options.async_configure(
            flow["flow_id"], {"cluster": "alpha", "ca_file": str(path)},
        )
        assert flow["errors"] == {"ca_file": code}
        assert entry.options["proxmox_clusters"]["alpha"] == legacy

    original_open = Path.open

    def open_file(path, *args, **kwargs):
        if path == private_ca.trusted:
            raise PermissionError
        return original_open(path, *args, **kwargs)

    with patch.object(Path, "open", open_file):
        flow = await hass.config_entries.options.async_configure(
            flow["flow_id"], {"cluster": "alpha", "ca_file": str(private_ca.trusted)},
        )
    assert flow["errors"] == {"ca_file": "collector_ca_unreadable"}
    result = await hass.config_entries.options.async_configure(
        flow["flow_id"], {"cluster": "alpha", "ca_file": str(private_ca.trusted)},
    )
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert entry.options["proxmox_clusters"]["alpha"] == {**legacy, "ca_file": str(private_ca.trusted)}
    assert entry.options["proxmox_clusters"]["beta"] == legacy
    flow = await form()
    await hass.config_entries.options.async_configure(flow["flow_id"], {"cluster": "alpha", "token_secret": "new-synthetic-token"})
    assert entry.options["proxmox_clusters"]["alpha"]["ca_file"] == str(private_ca.trusted)
    flow = await form()
    await hass.config_entries.options.async_configure(flow["flow_id"], {"cluster": "alpha", "use_system_ca": True})
    assert entry.options["proxmox_clusters"]["alpha"] == {**legacy, "token_secret": "new-synthetic-token"}


async def test_collector_stops_polling_when_saved_ca_is_removed(hass: HomeAssistant, fake_net, private_ca, tmp_path, caplog) -> None:
    # Store and reload the same path from entry options for each sweep.
    hass.config.config_dir = str(tmp_path)
    entry = _entry(proxmox_clusters={"synthetic": {
        "url": "https://192.0.2.200:8006", "token_id": TOKEN_ID, "token_secret": TOKEN_SECRET,
        "ca_file": str(private_ca.trusted),
    }})

    async def get(_session, connection, path):
        assert connection.ssl_context is not None and connection.ssl_context.check_hostname
        return [{"node": "synthetic", "status": "online"}] if path == "/nodes" else []

    with patch("custom_components.netorbit.coordinator.proxmox_get", side_effect=get) as collector:
        await _setup(hass, entry)
        assert collector.await_count
        diagnostics = str(await async_get_config_entry_diagnostics(hass, entry))
        assert str(private_ca.trusted) not in diagnostics and TOKEN_SECRET not in diagnostics
        private_ca.trusted.unlink()
        collector.reset_mock()
        entry.runtime_data.request_sweep()
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
        collector.assert_not_awaited()
    assert "Copy the certificate file to netorbit/certs" in caplog.text
    attrs = _node_states(hass)["Router"].attributes
    assert attrs["topology_collections"]["proxmox:synthetic:hosts"]["status"] == "failed"
    assert next(row for row in attrs["relationship_evidence"] if row["relationship_type"] == "virtual_host")["freshness"] == "stale"


def test_lxc_network_preserves_configured_interface_and_addresses() -> None:
    config = {"net0": f"name=eth0,bridge=vmbr2,hwaddr={NAS_MAC},ip=198.51.100.9/24,ip6=auto,type=veth,tag=23"}
    state = parse_guest_network(config, "node-a")
    nic = state.interfaces[0]
    assert state.host == "node-a" and nic["guest_name"] == "eth0"
    assert nic["addresses"] == ["198.51.100.9/24"] and nic["vlan_id"] == 23 and nic["mac"] == NAS_MAC


async def test_proxmox_migration_retains_scoped_network_evidence(hass: HomeAssistant, fake_net) -> None:
    _network(fake_net)
    cluster_a = {"url": "https://192.0.2.200:8006", "token_id": TOKEN_ID, "token_secret": TOKEN_SECRET}
    cluster_b = {**cluster_a, "url": "https://192.0.2.201:8006"}
    entry = _entry("auto", proxmox_clusters={"alpha": cluster_a, "beta": cluster_b})
    payloads = {
        "/nodes": [{"node": "pve1", "status": "online"}, {"node": "pve2", "status": "online"}],
        "/cluster/resources?type=vm": [{"vmid": 100, "type": "qemu", "node": "pve1", "status": "running"}],
        "/nodes/pve1/network": [
            {"iface": "vmbr0", "type": "bridge", "bridge_ports": "bond0", "bridge_vlan_aware": 1},
            {"iface": "bond0", "type": "bond", "slaves": "eno1 eno2", "bond_mode": "802.3ad"},
        ],
        "/nodes/pve2/network": [],
        "/nodes/pve1/qemu/100/config?current=1": {
            "net0": f"bridge=vmbr0,virtio={NAS_MAC},tag=42,trunks=12;24",
            "private-password": "omit-me",
        },
    }

    async def get(_session, connection, path):
        if connection.url == cluster_b["url"]:
            return [] if path in ("/nodes", "/cluster/resources?type=vm") else None
        return payloads.get(path)

    def relationship(kind):
        return next(row for row in _node_states(hass)["Router"].attributes["relationship_evidence"]
                    if row["relationship_type"] == kind)

    async def sweep():
        entry.runtime_data.request_sweep()
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()

    with patch("custom_components.netorbit.coordinator.proxmox_get", side_effect=get):
        await _setup(hass, entry)
        initial = relationship("guest_placement")
        assert initial["remote_device"] == "proxmox:alpha:node:pve1" and initial["context"]["status"] == "running"
        nic = relationship("virtual_interface")
        assert nic["remote_interface"] == "vmbr0" and nic["context"]["vlan_id"] == 42 and nic["context"]["trunk_vlans"] == [12, 24]
        assert nic["context"]["physical_reachability"][0]["classification"] == "inferred"
        assert "omit-me" not in str(nic)
        assert TOKEN_SECRET not in str(await async_get_config_entry_diagnostics(hass, entry))

        payloads["/cluster/resources?type=vm"][0]["node"] = "pve2"
        await sweep()
        moved = relationship("guest_placement")
        assert moved["local_device"] == initial["local_device"] and moved["remote_device"] == "proxmox:alpha:node:pve2"
        assert moved["context"]["previous_host"] == "pve1" and moved["context"]["placement_changed_at"]
        stale = relationship("virtual_interface")
        assert stale["remote_device"] == "proxmox:alpha:node:pve1" and stale["freshness"] == "stale"
        statuses = _node_states(hass)["Router"].attributes["topology_collections"]
        assert statuses["proxmox:beta:guests"]["status"] == "success"
        assert statuses[nic["source"]]["status"] == "failed"

        payloads["/nodes/pve2/qemu/100/config?current=1"] = {"net0": f"virtio={NAS_MAC},bridge=vmbr1"}
        await sweep()
        assert relationship("virtual_interface")["remote_interface"] == "vmbr1"
        assert relationship("virtual_interface")["freshness"] == "current"


async def test_zabbix_options_persist_and_clear_shared_trust(hass: HomeAssistant, private_ca, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(hass.config, "config_dir", str(tmp_path))
    settings = {"url": "https://192.0.2.202", "token": TOKEN_SECRET, "interval": 60}
    entry = _entry(zabbix=settings)
    entry.add_to_hass(hass)

    async def form():
        flow = await hass.config_entries.options.async_init(entry.entry_id)
        return await hass.config_entries.options.async_configure(flow["flow_id"], {"next_step_id": "zabbix"})

    inputs = {"url": settings["url"], "interval": 60}
    flow = await form()
    flow = await hass.config_entries.options.async_configure(
        flow["flow_id"], {**inputs, "ca_file": str(private_ca.directory / "missing.pem")},
    )
    assert flow["errors"] == {"ca_file": "collector_ca_missing"}
    result = await hass.config_entries.options.async_configure(
        flow["flow_id"], {**inputs, "ca_file": str(private_ca.pinned)},
    )
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert entry.options["zabbix"] == {**settings, "ca_file": str(private_ca.pinned)}
    flow = await form()
    await hass.config_entries.options.async_configure(flow["flow_id"], {**inputs, "use_system_ca": True})
    assert entry.options["zabbix"] == settings


@pytest.mark.parametrize(("second_host_address", "matched"), [("192.0.2.77/24", True), ("192.0.2.12/24", False)])
async def test_host_is_the_device_that_uses_its_bridge_address(hass: HomeAssistant, fake_net, second_host_address, matched) -> None:
    """Proxmox gives the bridge address but no MAC. Two hosts that claim one address prove nothing."""
    _network(fake_net)
    entry = _entry("auto", proxmox_clusters={"lab": {
        "url": "https://192.0.2.200:8006", "token_id": TOKEN_ID, "token_secret": TOKEN_SECRET}})
    payloads = {
        "/nodes": [{"node": "pve1", "status": "online"}, {"node": "pve2", "status": "online"}],
        "/cluster/resources?type=vm": [],
        "/nodes/pve1/network": [{"iface": "vmbr0", "type": "bridge", "bridge_ports": "eno1", "cidr": "192.0.2.12/24"}],
        "/nodes/pve2/network": [{"iface": "vmbr0", "type": "bridge", "bridge_ports": "eno1", "cidr": second_host_address}],
    }

    async def get(_session, _connection, path):
        return payloads.get(path)

    with patch("custom_components.netorbit.coordinator.proxmox_get", side_effect=get):
        await _setup(hass, entry)
    rows = _node_states(hass)["Router"].attributes["relationship_evidence"]
    nas = next(n.attributes["node_key"] for n in _node_states(hass).values() if n.attributes.get("ip") == "192.0.2.12")
    targets = [(row["remote_device"], row["classification"]) for row in rows
               if row["relationship_type"] == "identity_match" and row["local_device"] == nas]
    assert targets == ([("proxmox:lab:node:pve1", "inferred")] if matched else [])


def test_guest_use_is_a_share_of_what_the_guest_has():
    from custom_components.netorbit.proxmox import parse_guests

    base = {"node": "host1", "status": "running", "cpu": 0.253, "mem": 3, "maxmem": 4, "maxdisk": 100}
    guests = parse_guests([{**base, "vmid": 1, "type": "qemu", "disk": 0}, {**base, "vmid": 2, "type": "lxc", "disk": 40},
                           {**base, "vmid": 3, "type": "lxc", "status": "stopped", "disk": 0}, {**base, "vmid": 4, "type": "lxc", "cpu": "x", "mem": 9}], {}, "now")
    use = {vmid: (guest.cpu_pct, guest.memory_pct, guest.disk_pct) for vmid, guest in guests.items()}
    assert use == {1: (25.3, 75.0, None), 2: (25.3, 75.0, 40.0), 3: (None, None, None), 4: (None, None, None)}
