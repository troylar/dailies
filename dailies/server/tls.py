"""Connections: TLS 1.3 with a post-quantum key exchange. OpenSSL does all of the cryptography.

The key exchange protects traffic recorded today from a future quantum computer. Browsers do not accept
certificates with a post-quantum signature yet, so the server can hold a second one for computers that do.
"""

import datetime
import os
import socket
import ssl
from pathlib import Path
from typing import Any

from ..tracker import Error, require

# OpenSSL picks the first group that both sides support.
GROUPS = {
    "compatible": ("X25519MLKEM768", "SecP384r1MLKEM1024", "X25519", "secp384r1"),
    "standard": ("X25519MLKEM768", "SecP384r1MLKEM1024"),
    "strict": ("SecP384r1MLKEM1024",),
}
CIPHER = "TLS_AES_256_GCM_SHA384"
SELF_SIGNED_DAYS = 397
QUANTUM = "quantum"  # The name of the post-quantum certificate and its key.
QUANTUM_SIGNATURE = "mldsa65"
# What browsers accept from a server today.
SIGNATURES = (
    "ecdsa_secp256r1_sha256:ecdsa_secp384r1_sha384:ecdsa_secp521r1_sha512:ed25519:rsa_pss_rsae_sha256:"
    "rsa_pss_rsae_sha384:rsa_pss_rsae_sha512:rsa_pkcs1_sha256:rsa_pkcs1_sha384:rsa_pkcs1_sha512"
)


def available() -> bool:
    """Choosing key exchange groups needs Python 3.15 with OpenSSL 3.5."""
    return hasattr(ssl.SSLContext, "set_groups") and ssl.OPENSSL_VERSION_INFO >= (3, 5)


def server_context(
    certificate: Path, private_key: Path, level: str, second: tuple[Path, Path] | None = None
) -> ssl.SSLContext:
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
        if second:  # OpenSSL sends the one whose signature the other side supports.
            context.load_cert_chain(*second)
    except (OSError, ssl.SSLError) as exc:
        raise Error("Cannot use the certificate and private key. Check that they belong together.") from exc
    return context


def read_certificate(path: Path) -> Any:
    from cryptography import x509

    try:
        return x509.load_pem_x509_certificate(path.read_bytes())
    except ValueError as exc:
        raise Error(f"{path} is damaged. Remove it and its .key file, then start again.") from exc


def days_left(path: Path) -> int:
    return (read_certificate(path).not_valid_after_utc - datetime.datetime.now(datetime.timezone.utc)).days


def self_signed(
    folder: Path, host: str, name: str = "self-signed", days: int = SELF_SIGNED_DAYS
) -> tuple[Path, Path]:
    """Return a certificate made on this server. Browsers warn about it."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec, mldsa

    certificate, private_key = folder / f"{name}.crt", folder / f"{name}.key"
    now = datetime.datetime.now(datetime.timezone.utc)
    if certificate.exists() and private_key.exists():
        known = read_certificate(certificate)
        try:
            names = known.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        except (ValueError, x509.ExtensionNotFound) as exc:
            raise Error(
                f"{certificate} was not made by this server. Move it and its .key file away, then start again."
            ) from exc
        if known.not_valid_after_utc > now and host in names.get_values_for_type(x509.DNSName):
            return certificate, private_key
    quantum = name == QUANTUM
    key = mldsa.MLDSA65PrivateKey.generate() if quantum else ec.generate_private_key(ec.SECP384R1())
    title = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, f"Dailies {name}")])
    made = (
        x509.CertificateBuilder()
        .subject_name(title)
        .issuer_name(title)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=days))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(key, None if quantum else hashes.SHA384())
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


def client_context(certificate: Path | None, *groups: str, signatures: str = SIGNATURES) -> ssl.SSLContext:
    require(available(), "This check needs Python 3.15 or later with OpenSSL 3.5 or later.")
    try:
        context = ssl.create_default_context(cafile=certificate)
    except FileNotFoundError as exc:
        raise Error(f"There is no certificate at {certificate}. Start the server first.") from exc
    context.set_groups(":".join(groups))
    context.set_server_sigalgs(signatures)
    return context


def probe(
    address: str, port: int, host: str, certificate: Path | None = None, signatures: str = SIGNATURES
) -> list[dict]:
    """Connect once with each kind of key exchange, and once with TLS 1.2. Report what really happened."""
    tries = [("TLS 1.3", group) for group in GROUPS["compatible"]] + [("TLS 1.2", "X25519")]
    results = []
    for version, group in tries:
        context = client_context(certificate, group, signatures=signatures)
        if version == "TLS 1.2":
            context.minimum_version = context.maximum_version = ssl.TLSVersion.TLSv1_2
        row = dict(
            offered=group, version=version, accepted=False, negotiated=None, cipher=None, signature=None
        )
        with socket.create_connection((address, port), timeout=5) as raw:
            try:
                with context.wrap_socket(raw, server_hostname=host) as secure:
                    row.update(accepted=True, negotiated=secure.group(), cipher=secure.cipher()[0])
                    row.update(signature=secure.server_sigalg())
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
