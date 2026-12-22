"""Make the key that signs the Android app. Do this once, on your own computer, and keep the file for ever:

    uv run --with cryptography packaging/android_key.py

With the same key every release installs over the last one, and the app keeps its settings and keys. Without it each
build is signed with a throwaway key, and every update needs an uninstall first.

It writes jester-android.p12 (the key) and jester-android-secrets.txt (what to paste on GitHub) to your home folder,
never into this repository. Keep a copy of the .p12 and its password somewhere safe, then delete the .txt.
"""
import base64
import datetime
import os
import secrets
import sys
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import BestAvailableEncryption, pkcs12
from cryptography.x509.oid import NameOID

ALIAS = "jester"


def write(path: Path, data: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)      # never over a key that is there
    with os.fdopen(fd, "wb") as f:
        f.write(data)


def main(folder: Path) -> int:
    p12, txt = folder / "jester-android.p12", folder / "jester-android-secrets.txt"
    if (folder / ".git").exists() or any((p / ".git").exists() for p in folder.resolve().parents):
        print("Not inside a Git repository: the key must never be committed. Choose another folder.")
        return 1
    if p12.exists() or txt.exists():
        print(f"{p12 if p12.exists() else txt} is already there. Use that key; a new one would lock everybody out of updates.")
        return 1
    key = rsa.generate_private_key(public_exponent=65537, key_size=4096)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Jester")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=365 * 40)).sign(key, hashes.SHA256()))
    password = secrets.token_urlsafe(24)
    data = pkcs12.serialize_key_and_certificates(ALIAS.encode(), key, cert, None, BestAvailableEncryption(password.encode()))
    write(p12, data)
    write(txt, "\n".join([
        "GitHub → your Jester repository → Settings → Secrets and variables → Actions → New repository secret.",
        "Add these four, name and value, then delete this file. Keep the .p12 and the password.", "",
        "ANDROID_KEY_ALIAS", ALIAS, "", "ANDROID_KEY_PASSWORD", password, "", "ANDROID_KEYSTORE_PASSWORD", password, "",
        "ANDROID_KEYSTORE_BASE64", base64.b64encode(data).decode(), ""]).encode())
    print(f"The key:      {p12}\nWhat to paste: {txt}\n\nKeep a copy of the key and its password. If they are lost, nobody can update without "
          "uninstalling first.")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]).expanduser() if len(sys.argv) > 1 else Path.home()))
