from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

import soundfile as sf

from acoustics.constants import (
    DEPENDENCIES,
    LOCK_PATH,
    SUBPROCESS_TIMEOUT_SECONDS,
    VOLUME_SCRIPT,
    WAV_SUBTYPE,
)


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def sha256(path: Path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@contextmanager
def atomic_file(path: Path, *, replace=False):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            yield stream
            stream.flush()
            os.fsync(stream.fileno())
            if replace:
                os.replace(temporary, path)
            else:
                os.link(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def write_json(path: Path, data, *, replace=False):
    content = json.dumps(data, indent=2, allow_nan=False) + "\n"
    with atomic_file(path, replace=replace) as stream:
        stream.write(content.encode("utf-8"))


def write_text(path: Path, text: str):
    with atomic_file(path) as stream:
        stream.write(text.encode("utf-8"))


def write_wav(path: Path, data, sample_rate: int):
    with atomic_file(path) as stream:
        sf.write(stream, data, sample_rate, subtype=WAV_SUBTYPE, format="WAV")


def reserve_run(parent: Path):
    parent.mkdir(parents=True, exist_ok=True)
    sequence = 1
    while True:
        path = parent / f"run-{sequence:03d}"
        try:
            path.mkdir()
        except FileExistsError:
            sequence += 1
        else:
            return path


@contextmanager
def audio_lock():
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOCK_PATH.open("a+") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError(f"Another acoustics process holds {LOCK_PATH}") from error
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def volume_snapshot():
    if sys.platform != "darwin":
        return {"source": "unavailable", "reason": "macOS volume query only"}
    try:
        result = subprocess.run(
            ["osascript", "-e", VOLUME_SCRIPT], capture_output=True, text=True,
            timeout=SUBPROCESS_TIMEOUT_SECONDS, check=True,
        )
    except (OSError, subprocess.SubprocessError) as error:
        return {"source": "unavailable", "reason": str(error)}
    return {"source": "osascript get volume settings", "value": result.stdout.strip()}


def runtime_provenance():
    versions = {}
    for name in DEPENDENCIES:
        try:
            versions[name] = version(name)
        except PackageNotFoundError:
            versions[name] = None
    package = Path(__file__).parent
    source_hashes = {path.name: sha256(path) for path in sorted(package.glob("*.py"))}
    git = {"revision": None, "dirty": None}
    try:
        revision = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=package, capture_output=True,
            text=True, check=True, timeout=SUBPROCESS_TIMEOUT_SECONDS,
        )
        status = subprocess.run(
            ["git", "status", "--porcelain"], cwd=package, capture_output=True,
            text=True, check=True, timeout=SUBPROCESS_TIMEOUT_SECONDS,
        )
        git = {"revision": revision.stdout.strip(), "dirty": bool(status.stdout.strip())}
    except (OSError, subprocess.SubprocessError):
        pass
    return {
        "python": sys.version,
        "executable": sys.executable,
        "platform": platform.platform(),
        "dependencies": versions,
        "source_sha256": source_hashes,
        "git": git,
    }
