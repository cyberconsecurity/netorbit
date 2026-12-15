"""Verified, collector-specific HTTPS trust and credential-free diagnostics."""

from __future__ import annotations

import logging
from pathlib import Path
import ssl
import stat
from typing import Any, Literal

import aiohttp
from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization

_LOGGER = logging.getLogger(__name__)
MAX_CERTIFICATE_BYTES = 1024 * 1024


class CollectorCertificateError(ValueError):
    """A custom CA could not be loaded safely."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def load_certificate(ca_file: str, config_dir: str) -> ssl.SSLContext:
    """Load collector-specific trust from the Home Assistant config directory."""
    config = Path(config_dir)
    directory = config / "netorbit" / "certs"
    path = Path(ca_file)
    outside = "Use an absolute path to a certificate file under the Home Assistant config directory's netorbit/certs folder."
    invalid = "Use a PEM CA bundle or one self-signed server certificate."
    if not path.is_absolute() or not path.is_relative_to(directory) or ".." in path.parts:
        raise CollectorCertificateError("collector_ca_path", outside)
    try:
        resolved = path.resolve(strict=True)
        if not resolved.is_relative_to(config.resolve() / "netorbit" / "certs"):
            raise CollectorCertificateError("collector_ca_path", outside)
        if not stat.S_ISREG(resolved.stat().st_mode):
            raise CollectorCertificateError("collector_ca_invalid", invalid)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        with resolved.open("rb") as stream:
            pem = stream.read(MAX_CERTIFICATE_BYTES + 1)
        if len(pem) > MAX_CERTIFICATE_BYTES:
            raise CollectorCertificateError("collector_ca_invalid", invalid)
        certificates = x509.load_pem_x509_certificates(pem)
        authorities = [cert for cert in certificates if _is_ca(cert)]
        if not authorities:
            if len(certificates) != 1:
                raise CollectorCertificateError("collector_ca_invalid", invalid)
            # A non-CA leaf can serve as its own anchor only when it signed itself.
            certificates[0].verify_directly_issued_by(certificates[0])
            authorities = certificates
        context.load_verify_locations(cadata=b"".join(
            cert.public_bytes(serialization.Encoding.PEM) for cert in authorities
        ).decode("ascii"))
    except CollectorCertificateError:
        raise
    except (ValueError, ssl.SSLError, InvalidSignature, UnsupportedAlgorithm) as err:
        raise CollectorCertificateError("collector_ca_invalid", invalid) from err
    except FileNotFoundError as err:
        raise CollectorCertificateError("collector_ca_missing", "Copy the certificate file to netorbit/certs and check its filename.") from err
    except (OSError, RuntimeError) as err:
        raise CollectorCertificateError("collector_ca_unreadable", "Check that Home Assistant can read the certificate file and access its directory.") from err
    return context


def _is_ca(cert: x509.Certificate) -> bool:
    try:
        return cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
    except x509.ExtensionNotFound:
        return False


def certificate_path(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or (value and not value.isprintable()):
        raise CollectorCertificateError("collector_ca_path", "Enter the certificate path under netorbit/certs.")
    return value.strip() or None


def request_ssl(ca_file: str | None, context: ssl.SSLContext | None) -> ssl.SSLContext | Literal[True]:
    if ca_file is None:
        return True
    if context is None:
        raise CollectorCertificateError("collector_ca_unreadable", "Load the configured collector certificate before polling.")
    return context


class CollectorTLS:
    """Prepare trust and report at most one certificate failure per poll."""

    def __init__(self, label: str) -> None:
        self.label = label
        self.reported = False
        self.unavailable = False

    async def prepare(self, hass, ca_file: str | None) -> ssl.SSLContext | None:
        if ca_file is None:
            return None
        try:
            return await hass.async_add_executor_job(load_certificate, ca_file, hass.config.config_dir)
        except CollectorCertificateError as err:
            _LOGGER.warning("NetOrbit skipped a %s collection. %s", self.label, err)
            self.unavailable = True
            return None

    async def read(self, request, *args):
        if self.unavailable:
            return None
        try:
            return await request(*args)
        except aiohttp.ClientConnectorCertificateError as err:
            if not self.reported:
                code = getattr(err.certificate_error, "verify_code", None)
                detail = {
                    9: "Check the certificate's validity start date and the Home Assistant clock.",
                    10: "The certificate has expired. Check the served chain and its validity dates.",
                    62: "Use an HTTPS hostname listed in the server certificate.",
                    64: "Use an HTTPS IP address listed in the server certificate.",
                }.get(code, "Verify the server certificate chain and select the matching CA or self-signed certificate.")
                _LOGGER.warning("NetOrbit rejected a %s TLS certificate. %s", self.label, detail)
                self.reported = True
            return None
