"""Who built this file? With the real proof of a real release, and with a play authority whose every part can be bent."""
import base64
import copy
import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from jester_desktop import update_proof as up

REAL = json.loads((Path(__file__).parent / "data" / "release-0.11.1-linux.json").read_text(encoding="utf-8"))
NAME, SHA = "jester-0.11.1-linux-x64.tar.gz", "acb5bcca2178e0239fa126da12ac6064caafaf22083fb35808ad0c1877e944b2"
b64 = lambda raw: base64.b64encode(raw).decode()  # noqa: E731


def test_the_real_release_is_proven():
    up.check(REAL, name=NAME, sha256=SHA, version="0.11.1")


@pytest.mark.parametrize("name,sha,version", [(NAME, SHA, "0.11.2"), (NAME, SHA, "0.11.0"), (NAME, "0" * 64, "0.11.1"),
                                              ("jester-0.11.1-windows-x64.zip", SHA, "0.11.1")])
def test_a_proof_holds_for_one_file_of_one_version(name, sha, version):
    with pytest.raises(up.NotProven):
        up.check(REAL, name=name, sha256=sha, version=version)


def _paths(node, at=()):
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _paths(v, (*at, k))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _paths(v, (*at, i))
    else:
        yield at


IGNORED = {"mediaType", "kindVersion", "inclusionProof", "timestampVerificationData"}     # not what the check rests on


@pytest.mark.parametrize("path", [p for p in _paths(REAL) if not IGNORED & set(p)], ids=lambda p: "-".join(map(str, p))[-50:])
def test_any_changed_part_breaks_the_real_proof(path):
    bent = copy.deepcopy(REAL)
    node = bent
    for k in path[:-1]:
        node = node[k]
    was = str(node[path[-1]])
    mid = len(was) // 2
    node[path[-1]] = was[:mid] + ("A" if was[mid] != "A" else "B") + was[mid + 1:] if not was.isdigit() else str(int(was) + 1)
    with pytest.raises(up.NotProven):
        up.check(bent, name=NAME, sha256=SHA, version="0.11.1")


@pytest.mark.parametrize("junk", [{}, {"verificationMaterial": {}}, {"verificationMaterial": {"certificate": {"rawBytes": "AAAA"}}}, []])
def test_junk_is_no_proof(junk):
    with pytest.raises(up.NotProven):
        up.check(junk, name=NAME, sha256=SHA, version="0.11.1")


# --- a play authority

def key():
    return ec.generate_private_key(ec.SECP256R1())


def der(k):
    return k.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


NOW = datetime(2027, 1, 5, 12, 0, tzinfo=UTC)
ROOT, MID, LOG, CTLOG = key(), key(), key(), key()


def name(cn):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def authority(subject, k, issuer, by):
    return (x509.CertificateBuilder().subject_name(name(subject)).issuer_name(name(issuer)).public_key(k.public_key()).serial_number(7)
            .not_valid_before(NOW - timedelta(days=900)).not_valid_after(NOW + timedelta(days=900))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True).sign(by, hashes.SHA256()))


ROOT_CERT, MID_CERT = authority("root", ROOT, "root", ROOT), authority("mid", MID, "root", ROOT)
KEYS = {"authorities": [{"from": "2022-01-01T00:00:00Z", "to": "", "chain": [b64(c.public_bytes(serialization.Encoding.DER)) for c in (MID_CERT, ROOT_CERT)]}],
        "logs": {b64(hashlib.sha256(der(LOG)).digest()): b64(der(LOG))},
        "certificate_logs": {b64(hashlib.sha256(der(CTLOG)).digest()): b64(der(CTLOG))}}


def text(s):
    raw = s.encode()
    return b"\x0c" + (bytes([len(raw)]) if len(raw) < 128 else b"\x81" + bytes([len(raw)])) + raw


def bundle(*, file="jester-1.0.0-linux-x64.tar.gz", sha="ab" * 32, tag="refs/tags/v1.0.0", workflow=up.WORKFLOW, fields=None, when=NOW,
           signed_by=None, ct=CTLOG, log=LOG, mid=MID, usage=ExtendedKeyUsageOID.CODE_SIGNING, logged_payload=None):
    leaf = key()
    said = {8: up.ISSUER, 11: "github-hosted", 12: up.REPO, 14: tag, 15: up.REPO_ID, **(fields or {})}
    b = (x509.CertificateBuilder().subject_name(x509.Name([])).issuer_name(name("mid")).public_key(leaf.public_key()).serial_number(9)
         .not_valid_before(NOW - timedelta(minutes=1)).not_valid_after(NOW + timedelta(minutes=9))
         .add_extension(x509.ExtendedKeyUsage([usage]), critical=False)
         .add_extension(x509.SubjectAlternativeName([x509.UniformResourceIdentifier(f"{workflow}@{tag}")]), critical=True))
    for n, v in said.items():
        b = b.add_extension(x509.UnrecognizedExtension(x509.ObjectIdentifier(up.FULCIO + str(n)), text(v)), critical=False)
    tbs = b.sign(mid, hashes.SHA256()).tbs_certificate_bytes
    ms = int(NOW.timestamp() * 1000)
    head = b"\0\0" + ms.to_bytes(8, "big") + b"\0\1" + hashlib.sha256(der(MID)).digest() + len(tbs).to_bytes(3, "big") + tbs + b"\0\0"
    sig = ct.sign(head, ec.ECDSA(hashes.SHA256()))
    sct = b"\0" + hashlib.sha256(der(CTLOG)).digest() + ms.to_bytes(8, "big") + b"\0\0" + b"\x04\x03" + len(sig).to_bytes(2, "big") + sig
    lst = (len(sct) + 2).to_bytes(2, "big") + len(sct).to_bytes(2, "big") + sct
    octets = b"\x04" + (bytes([len(lst)]) if len(lst) < 128 else b"\x81" + bytes([len(lst)])) + lst
    cert = b.add_extension(x509.UnrecognizedExtension(x509.ObjectIdentifier("1.3.6.1.4.1.11129.2.4.2"), octets), critical=False).sign(mid, hashes.SHA256())
    payload = json.dumps({"_type": "https://in-toto.io/Statement/v1", "predicateType": "https://slsa.dev/provenance/v1",
                          "subject": [{"name": file, "digest": {"sha256": sha}}]}).encode()
    kind = "application/vnd.in-toto+json"
    signature = (signed_by or leaf).sign(b"DSSEv1 %d %s %d %s" % (len(kind), kind.encode(), len(payload), payload), ec.ECDSA(hashes.SHA256()))
    body = b64(json.dumps({"apiVersion": "0.0.1", "kind": "dsse", "spec": {
        "payloadHash": {"algorithm": "sha256", "value": hashlib.sha256(logged_payload or payload).hexdigest()},
        "signatures": [{"signature": b64(signature), "verifier": b64(cert.public_bytes(serialization.Encoding.PEM))}]}}).encode())
    log_id = hashlib.sha256(der(LOG)).digest()
    entry = {"body": body, "integratedTime": int(when.timestamp()), "logID": log_id.hex(), "logIndex": 5}
    promise = log.sign(json.dumps(entry, separators=(",", ":"), sort_keys=True).encode(), ec.ECDSA(hashes.SHA256()))
    return {"verificationMaterial": {"certificate": {"rawBytes": b64(cert.public_bytes(serialization.Encoding.DER))},
                                     "tlogEntries": [{"logIndex": "5", "logId": {"keyId": b64(log_id)}, "integratedTime": str(entry["integratedTime"]),
                                                      "inclusionPromise": {"signedEntryTimestamp": b64(promise)}, "canonicalizedBody": body}]},
            "dsseEnvelope": {"payload": b64(payload), "payloadType": kind, "signatures": [{"sig": b64(signature)}]}}


def tried(**kw):
    up.check(bundle(**kw), name="jester-1.0.0-linux-x64.tar.gz", sha256="ab" * 32, version="1.0.0", keys=KEYS)


def test_the_play_authority_works():
    tried()


@pytest.mark.parametrize("kw", [
    {"workflow": "https://github.com/Projectmonetspace/Jester/.github/workflows/python.yml"},       # another workflow of ours
    {"workflow": "https://github.com/someone/Jester/.github/workflows/desktop-build.yml"},
    {"tag": "refs/heads/main"}, {"tag": "refs/tags/v0.9.0"}, {"tag": "refs/tags/v1.0.0-evil"},      # a branch, an old version
    {"fields": {8: "https://accounts.example"}}, {"fields": {11: "self-hosted"}}, {"fields": {12: "https://github.com/someone/Jester"}},
    {"fields": {14: "refs/heads/x"}}, {"fields": {15: "42"}},                                        # the name taken over by somebody
    {"signed_by": key()}, {"mid": key()}, {"log": key()}, {"ct": key()},
    {"when": NOW + timedelta(hours=1)}, {"when": NOW - timedelta(hours=1)},                          # not while the certificate was valid
    {"usage": ExtendedKeyUsageOID.SERVER_AUTH}, {"logged_payload": b"other"},
    {"file": "other.tar.gz"}, {"sha": "cd" * 32},
], ids=lambda kw: next(iter(kw)) if isinstance(kw, dict) else "")
def test_each_condition_counts(kw):
    with pytest.raises(up.NotProven):
        tried(**kw)


def test_the_play_authority_means_nothing_to_jester():
    with pytest.raises(up.NotProven):
        up.check(bundle(), name="jester-1.0.0-linux-x64.tar.gz", sha256="ab" * 32, version="1.0.0")
