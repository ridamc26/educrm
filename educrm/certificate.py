"""HTTPS for the office network, signed by the office's own small authority.

Browsers allow device keys only on localhost or over HTTPS. Office computers
install `office-authority.crt` once; after that the padlock is normal.
"""
from __future__ import annotations

import datetime as dt
import ipaddress
import os
import socket
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


def lan_addresses() -> list[str]:
    """This computer's addresses on the local network."""
    found = set()
    try:
        found.update(info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET))
    except OSError:
        pass
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("10.255.255.255", 1))  # sends nothing; only asks which address would be used
        found.add(probe.getsockname()[0])
    except OSError:
        pass
    finally:
        probe.close()
    return sorted(a for a in found if not a.startswith("127."))


def _save(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(handle, "wb") as f:
        f.write(data)


def _pem(key) -> bytes:
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


def office_certificate(folder: Path, institute: str) -> tuple[Path, Path, Path]:
    """Return (certificate, key, authority), creating or renewing them when needed."""
    ca_file, ca_key_file = folder / "office-authority.crt", folder / "office-authority.key"
    cert_file, key_file = folder / "server.crt", folder / "server.key"
    today = dt.datetime.now(dt.timezone.utc)
    if not (ca_file.exists() and ca_key_file.exists()):
        ca_key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"{institute[:40]} office authority")])
        ca = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(ca_key.public_key()).serial_number(x509.random_serial_number())
              .not_valid_before(today - dt.timedelta(days=1)).not_valid_after(today + dt.timedelta(days=1825))
              .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
              .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
              .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False).sign(ca_key, hashes.SHA256()))
        _save(ca_key_file, _pem(ca_key))
        ca_file.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    ca = x509.load_pem_x509_certificate(ca_file.read_bytes())
    ca_key = serialization.load_pem_private_key(ca_key_file.read_bytes(), None)
    own = socket.gethostname()
    names = [x509.DNSName("localhost"), x509.DNSName(own if own and own.isascii() else "educrm")]
    names += [x509.IPAddress(ipaddress.ip_address(a)) for a in ["127.0.0.1", *lan_addresses()]]
    if cert_file.exists() and key_file.exists():
        old = x509.load_pem_x509_certificate(cert_file.read_bytes())
        covered = old.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        if old.not_valid_after_utc > today + dt.timedelta(days=30) and all(n in covered for n in names):
            return cert_file, key_file, ca_file
    key = ec.generate_private_key(ec.SECP256R1())
    cert = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "EduCRM office server")])).issuer_name(ca.subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number()).not_valid_before(today - dt.timedelta(days=1)).not_valid_after(today + dt.timedelta(days=396))
            .add_extension(x509.SubjectAlternativeName(names), critical=False).add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False).sign(ca_key, hashes.SHA256()))
    _save(key_file, _pem(key))
    cert_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return cert_file, key_file, ca_file
