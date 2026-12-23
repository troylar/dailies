"""Connections: TLS 1.3 with a post-quantum key exchange. OpenSSL does all of the cryptography.

The key exchange protects traffic recorded today from a future quantum computer. The certificate's
signature is not post-quantum yet, because browsers do not accept such certificates.
"""

import datetime
import os
import socket
import ssl
from pathlib import Path

from ..tracker import Error, require

# OpenSSL picks the first group that both sides support.
GROUPS = {
    "compatible": ("X25519MLKEM768", "SecP384r1MLKEM1024", "X25519", "secp384r1"),
    "standard": ("X25519MLKEM768", "SecP384r1MLKEM1024"),
    "strict": ("SecP384r1MLKEM1024",),
}
CIPHER = "TLS_AES_256_GCM_SHA384"
SELF_SIGNED_DAYS = 397


def available() -> bool:
    """Choosing key exchange groups needs Python 3.15 with OpenSSL 3.5."""
    return hasattr(ssl.SSLContext, "set_groups") and ssl.OPENSSL_VERSION_INFO >= (3, 5)


def server_context(certificate: Path, private_key: Path, level: str) -> ssl.SSLContext:
    require(available(), "The server needs Python 3.15 or later with OpenSSL 3.5 or later.")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.set_ciphersuites(CIPHER)
    context.set_groups(":".join(GROUPS[level]))
    context.options |= ssl.OP_NO_TICKET
    context.num_tickets = 0
    context.set_alpn_protocols(["http/1.1"])
    try:
        context.load_cert_chain(certificate, private_key)
    except (OSError, ssl.SSLError) as exc:
        raise Error("Cannot use the certificate and private key. Check that they belong together.") from exc
    return context


def self_signed(folder: Path, host: str) -> tuple[Path, Path]:
    """Return a certificate made on this server, for a first try. Browsers warn about it."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    certificate, private_key = folder / "self-signed.crt", folder / "self-signed.key"
    now = datetime.datetime.now(datetime.timezone.utc)
    if certificate.exists() and private_key.exists():
        known = x509.load_pem_x509_certificate(certificate.read_bytes())
        names = known.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        if known.not_valid_after_utc > now and host in names.get_values_for_type(x509.DNSName):
            return certificate, private_key
    key = ec.generate_private_key(ec.SECP384R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Dailies self-signed")])
    made = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=SELF_SIGNED_DAYS))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(key, hashes.SHA384())
    )
    secret = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    for path, content in (
        (private_key, secret),
        (certificate, made.public_bytes(serialization.Encoding.PEM)),
    ):
        path.unlink(missing_ok=True)
        with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as file:
            file.write(content)
    return certificate, private_key


def client_context(certificate: Path | None, *groups: str) -> ssl.SSLContext:
    require(available(), "This check needs Python 3.15 or later with OpenSSL 3.5 or later.")
    try:
        context = ssl.create_default_context(cafile=certificate)
    except FileNotFoundError as exc:
        raise Error(f"There is no certificate at {certificate}. Start the server first.") from exc
    context.set_groups(":".join(groups))
    return context


def probe(address: str, port: int, host: str, certificate: Path | None = None) -> list[dict]:
    """Connect once with each kind of key exchange, and once with TLS 1.2. Report what really happened."""
    tries = [("TLS 1.3", group) for group in GROUPS["compatible"]] + [("TLS 1.2", "X25519")]
    results = []
    for version, group in tries:
        context = client_context(certificate, group)
        if version == "TLS 1.2":
            context.minimum_version = context.maximum_version = ssl.TLSVersion.TLSv1_2
        row = dict(offered=group, version=version, accepted=False, negotiated=None, cipher=None)
        with socket.create_connection((address, port), timeout=5) as raw:
            try:
                with context.wrap_socket(raw, server_hostname=host) as secure:
                    row.update(accepted=True, negotiated=secure.group(), cipher=secure.cipher()[0])
            except ssl.SSLCertVerificationError as exc:
                raise Error("The certificate is not trusted. Name it with --certificate.") from exc
            except (ssl.SSLError, ConnectionError):
                pass
        results.append(row)
    return results


def fetch(address: str, port: int, host: str, url: str, context: ssl.SSLContext) -> bool:
    """Return whether the server answers with its sign-in page."""
    # A server that listens everywhere also answers on this computer.
    address = {"0.0.0.0": "127.0.0.1", "::": "::1"}.get(address, address)
    try:
        with (
            socket.create_connection((address, port), timeout=5) as raw,
            context.wrap_socket(raw, server_hostname=host) as secure,
        ):
            name = url.removeprefix("https://")
            secure.sendall(f"GET /sign-in HTTP/1.1\r\nHost: {name}\r\nConnection: close\r\n\r\n".encode())
            return secure.recv(15).startswith(b"HTTP/1.1 200")
    except OSError:
        return False
