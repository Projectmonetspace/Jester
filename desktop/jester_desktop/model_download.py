"""An explicit, one-file public model download. No cache, key, model loading or configuration writes."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

from jester_core.fetch import BadDownload, fetch


def _validate(repo, filename, revision, digest, size, dest):
    name = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,126}"
    if not (re.fullmatch(f"{name}/{name}", repo) and re.fullmatch(name + r"\.gguf", filename)
            and re.fullmatch("[a-f0-9]{40}", revision) and re.fullmatch("[a-f0-9]{64}", digest)
            and size > 4 and dest.suffix.lower() == ".gguf"):
        raise BadDownload("Use a public owner/repository, one .gguf filename, a full revision and SHA-256, "
                          "a positive byte count and a .gguf output file.")


def obtain(*, repo, filename, revision, digest, size, dest: Path, client=None, progress=lambda _: None):
    _validate(repo, filename, revision, digest, size, dest)
    if dest.is_symlink():
        raise FileExistsError
    if dest.exists():
        if dest.is_file() and dest.stat().st_size == size:
            with dest.open("rb") as existing:
                if existing.read(4) == b"GGUF":
                    existing.seek(0)
                    if hashlib.file_digest(existing, "sha256").hexdigest() == digest:
                        return "present"
        raise FileExistsError
    if shutil.disk_usage(dest.parent).free < size + 64 * 1024**2:
        raise BadDownload("Insufficient disk space for the file and 64 MiB of headroom.")
    url = f"https://huggingface.co/{repo}/resolve/{revision}/{filename}"
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".jester-model-") as scratch:
        verified = fetch(url, Path(scratch) / "model", sha256=digest, size=size, on_progress=progress, client=client)
        with verified.open("rb") as f:
            if f.read(4) != b"GGUF":
                raise BadDownload("The downloaded file lacks the GGUF header.")
        # An atomic, no-replace publish on the same volume. Never truncate an existing model.
        os.link(verified, dest)
    return "downloaded"


def run(args) -> int:
    options = dict(repo=args.repo, filename=args.filename, revision=args.revision, digest=args.sha256,
                   size=args.bytes, dest=args.out)
    last = -1

    def report(fraction):
        nonlocal last
        percent = int(fraction * 100)
        if percent >= last + 5 or percent == 100:
            print(f"{percent}% received", flush=True)
            last = percent

    try:
        _validate(**options)
        print(f"Public Hugging Face model {args.repo}/{args.filename} at {args.revision} ({args.bytes:,} bytes).")
        print("The host and its download servers receive the request. Use only a trusted publisher and checksum.")
        print("Jester will verify the file without loading it or changing providers. Large models can exceed available RAM.")
        if input("Type download to continue > ").strip().lower() != "download":
            return 1
        result = obtain(**options, progress=report)
        print(f"Model {result}. Size, SHA-256 and GGUF header verified. Load it separately in your model server.")
        return 0
    except FileExistsError:
        print("The destination already exists and could not be verified. Choose a new file.", file=sys.stderr)
    except (EOFError, KeyboardInterrupt):
        print("Cancelled.", file=sys.stderr)
    except (BadDownload, OSError, ValueError):
        # Network exceptions can include a temporary signed redirect URL.
        print("Could not verify or save the model. Check the public revision, file, checksum, space and "
              "hard-link support. Retry with the same arguments.", file=sys.stderr)
    return 1
