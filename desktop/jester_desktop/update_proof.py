"""Was this file built by Jester's own release workflow on GitHub? GitHub signs a statement for every release file through
Sigstore. This checks that statement with keys that ship inside Jester, so a changed download is refused even if the web page,
the checksums and the file itself were all swapped together.

What must hold: the certificate comes from Sigstore's authority and names our workflow, at the tag of that version; the
statement is signed with it; Sigstore's public log has the same statement; and the statement names this file and its SHA-256."""
from __future__ import annotations

import base64
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa
from cryptography.x509.oid import ExtendedKeyUsageOID

REPO = "https://github.com/Projectmonetspace/Jester"
REPO_ID = "1503672833"                       # stays the same if the name is ever taken over by somebody else
WORKFLOW = f"{REPO}/.github/workflows/desktop-build.yml"
ISSUER = "https://token.actions.githubusercontent.com"
KEYS = Path(__file__).parent / "assets" / "sigstore.json"
FULCIO = "1.3.6.1.4.1.57264.1."               # what Sigstore writes into a certificate about the build


class NotProven(RuntimeError):
    """The file has no valid proof. The text is for the log; the user is told that the update was refused."""


def _need(ok: Any, what: str) -> None:
    if not ok:
        raise NotProven(what)


def _verify(key: Any, signature: bytes, data: bytes, algorithm: Any = None) -> None:
    if isinstance(key, ec.EllipticCurvePublicKey):
        key.verify(signature, data, ec.ECDSA(algorithm or hashes.SHA256()))
    elif isinstance(key, ed25519.Ed25519PublicKey):
        key.verify(signature, data)
    elif isinstance(key, rsa.RSAPublicKey):
        key.verify(signature, data, padding.PKCS1v15(), algorithm or hashes.SHA256())
    else:
        raise NotProven("unknown kind of key")


def _said(cert: x509.Certificate, number: int) -> str:
    """One of Sigstore's own fields: a DER UTF8String."""
    try:
        raw = cert.extensions.get_extension_for_oid(x509.ObjectIdentifier(FULCIO + str(number))).value.value  # type: ignore[attr-defined]
    except x509.ExtensionNotFound:
        return ""
    if len(raw) < 2 or raw[0] != 0x0C:
        return ""
    at, size = 2, raw[1]
    if size & 0x80:
        n = size & 0x7F
        at, size = 2 + n, int.from_bytes(raw[2:2 + n], "big")
    return raw[at:at + size].decode("utf-8", "replace") if at + size == len(raw) else ""


def _chain(cert: x509.Certificate, keys: dict[str, Any], when: datetime) -> x509.Certificate:
    """The authority's certificate that signed this one, checked up to a root that ships with Jester."""
    for a in keys["authorities"]:
        if when < datetime.fromisoformat(a["from"]) or (a["to"] and when > datetime.fromisoformat(a["to"])):
            continue
        links = [cert] + [x509.load_der_x509_certificate(base64.b64decode(c)) for c in a["chain"]]
        try:
            for low, high in zip(links, links[1:]):
                low.verify_directly_issued_by(high)
        except (InvalidSignature, ValueError, TypeError):
            continue
        if links[-1].subject != links[-1].issuer:
            continue
        if all(c.not_valid_before_utc <= when <= c.not_valid_after_utc for c in links):
            return links[1]
    raise NotProven("the certificate is not from Sigstore, or was not valid when the file was built")


def _publicly_logged(cert: x509.Certificate, issuer: x509.Certificate, keys: dict[str, Any]) -> None:
    """The certificate itself is in a public certificate log (its receipt is inside)."""
    try:
        receipts = cert.extensions.get_extension_for_class(x509.PrecertificateSignedCertificateTimestamps).value
    except x509.ExtensionNotFound:
        raise NotProven("the certificate has no log receipt") from None
    spki = issuer.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    tbs = cert.tbs_precertificate_bytes
    for r in receipts:
        raw = keys["certificate_logs"].get(base64.b64encode(r.log_id).decode())
        if not raw:
            continue
        ms = round((r.timestamp.replace(tzinfo=UTC) - datetime(1970, 1, 1, tzinfo=UTC)).total_seconds() * 1000)
        signed = (b"\0\0" + ms.to_bytes(8, "big") + b"\0\1" + hashlib.sha256(spki).digest() + len(tbs).to_bytes(3, "big") + tbs
                  + len(r.extension_bytes).to_bytes(2, "big") + r.extension_bytes)
        try:
            _verify(serialization.load_der_public_key(base64.b64decode(raw)), r.signature, signed, r.signature_hash_algorithm)
            return
        except InvalidSignature:
            continue
    raise NotProven("no valid log receipt for the certificate")


def _entry(bundle: dict[str, Any], cert: x509.Certificate, payload: bytes, signature: bytes, keys: dict[str, Any]) -> datetime:
    """When Sigstore's log took in exactly this statement."""
    entries = bundle["verificationMaterial"]["tlogEntries"]
    _need(len(entries) == 1, "expected one log entry")
    e = entries[0]
    raw = keys["logs"].get(e["logId"]["keyId"])
    _need(raw, "an unknown log")
    said = json.dumps({"body": e["canonicalizedBody"], "integratedTime": int(e["integratedTime"]),
                       "logID": base64.b64decode(e["logId"]["keyId"]).hex(), "logIndex": int(e["logIndex"])},
                      separators=(",", ":"), sort_keys=True).encode()
    _verify(serialization.load_der_public_key(base64.b64decode(raw)),
            base64.b64decode(e["inclusionPromise"]["signedEntryTimestamp"]), said)
    body = json.loads(base64.b64decode(e["canonicalizedBody"]))
    _need(body["kind"] == "dsse" and body["apiVersion"] == "0.0.1", "an unknown kind of log entry")
    spec = body["spec"]
    _need(spec["payloadHash"] == {"algorithm": "sha256", "value": hashlib.sha256(payload).hexdigest()}, "the log has another statement")
    _need(len(spec["signatures"]) == 1 and base64.b64decode(spec["signatures"][0]["signature"]) == signature, "the log has another signature")
    logged = x509.load_pem_x509_certificate(base64.b64decode(spec["signatures"][0]["verifier"]))
    _need(logged == cert, "the log has another certificate")
    return datetime.fromtimestamp(int(e["integratedTime"]), UTC)


def check(bundle: dict[str, Any], *, name: str, sha256: str, version: str, keys: dict[str, Any] | None = None) -> None:
    """Raises NotProven unless Jester's workflow built `name` with this SHA-256 for exactly this version."""
    try:
        _check(bundle, name, sha256, version, keys or json.loads(KEYS.read_text(encoding="utf-8")))
    except NotProven:
        raise
    except InvalidSignature:
        raise NotProven("a signature doesn't fit") from None
    except Exception as e:              # whatever a strange proof trips over is a proof that doesn't hold
        raise NotProven(f"the proof can't be read ({type(e).__name__})") from e


def _check(bundle: dict[str, Any], name: str, sha256: str, version: str, keys: dict[str, Any]) -> None:
    cert = x509.load_der_x509_certificate(base64.b64decode(bundle["verificationMaterial"]["certificate"]["rawBytes"]))
    envelope = bundle["dsseEnvelope"]
    payload, kind = base64.b64decode(envelope["payload"]), envelope["payloadType"]
    _need(kind == "application/vnd.in-toto+json" and len(envelope["signatures"]) == 1, "an unknown kind of statement")
    signature = base64.b64decode(envelope["signatures"][0]["sig"])

    when = _entry(bundle, cert, payload, signature, keys)
    issuer = _chain(cert, keys, when)
    _publicly_logged(cert, issuer, keys)
    _need(ExtendedKeyUsageOID.CODE_SIGNING in cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value, "not a certificate for signing")
    _verify(cert.public_key(), signature, b"DSSEv1 %d %s %d %s" % (len(kind), kind.encode(), len(payload), payload))

    tag = f"refs/tags/v{version}"
    names = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.UniformResourceIdentifier)
    _need(names == [f"{WORKFLOW}@{tag}"], "built by another workflow or for another version")
    for number, want in ((8, ISSUER), (11, "github-hosted"), (12, REPO), (14, tag), (15, REPO_ID)):
        _need(_said(cert, number) == want, f"the certificate says something else (field {number})")

    said = json.loads(payload)
    _need(said["_type"] == "https://in-toto.io/Statement/v1" and said["predicateType"] == "https://slsa.dev/provenance/v1", "an unknown statement")
    _need(any(s["name"] == name and s["digest"].get("sha256") == sha256 for s in said["subject"]), "the statement is about other files")
