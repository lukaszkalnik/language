"""Getting Ollama from the window: the stand-alone command into the app's data folder, then the model.

The command comes from Ollama's GitHub releases, the version pinned here and updated
deliberately (like `setup.DENO`). The release's `sha256sum.txt` is pinned by its own hash, and
the archive is checked against it before anything is unpacked. Nothing needs admin rights, and
an Ollama the user installs elsewhere is left alone (and preferred: `ollama.binary()`).

The model comes through the running server's `POST /api/pull`, so no command is run. It goes
into Ollama's usual models folder, where any other Ollama of this user finds it; Ollama keeps
what it has downloaded, so a stopped download resumes with the next pull.
"""

from __future__ import annotations

import hashlib
import json
import platform
import shutil
import ssl
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from . import ollama
from .errors import Cancelled, StepFailed

VERSION = "v0.40.19"
RELEASE = f"https://github.com/ollama/ollama/releases/download/{VERSION}/"
SUMS_SHA256 = "9f41f175fc86149112000b8d02c94beb2cb967cfb535880034dd2597ab8e96aa"  # its sha256sum.txt
_DARWIN = ("ollama-darwin.tgz", 189_225_505)  # one build for Apple silicon and Intel
ASSETS = {  # (sys.platform, machine) -> (archive, its size in bytes)
    ("darwin", "arm64"): _DARWIN,
    ("darwin", "x86_64"): _DARWIN,
    ("win32", "amd64"): ("ollama-windows-amd64.zip", 1_718_318_809),
    ("win32", "arm64"): ("ollama-windows-arm64.zip", 404_875_478),
    ("linux", "x86_64"): ("ollama-linux-amd64.tar.zst", 1_649_689_331),
    ("linux", "aarch64"): ("ollama-linux-arm64.tar.zst", 1_705_316_386),
    ("linux", "arm64"): ("ollama-linux-arm64.tar.zst", 1_705_316_386),
}
UNPACKED = 4  # free space for the archive and what it unpacks to, as a multiple of the archive
MODEL_BYTES = 8_021_618_941  # gemma4:12b, all its layers (Ollama's registry, December 2026)
CHUNK = 1 << 20
# Where systems keep their certificate authorities, for a Python that knows none (python.org's on macOS).
CA_FILES = ("/etc/ssl/cert.pem", "/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt")

# How the work reports to the window (Runner.on_event): ("progress", (fraction, label)) or ("status", text).
Report = Callable[[str, object], None]


def asset(system: str = sys.platform, machine: str = "") -> tuple[str, int] | None:
    """The release archive for this computer and its size; None where Ollama has no stand-alone build."""
    return ASSETS.get((system, (machine or platform.machine()).lower()))


def partial_bytes() -> int:
    """What a stopped model download has already fetched (Ollama's `*-partial*` files)."""
    blobs = ollama.models_dir() / "blobs"
    return sum(p.stat().st_size for p in blobs.glob("*-partial*") if p.is_file()) if blobs.is_dir() else 0


def download_size() -> int:
    """Bytes that getting Ollama will fetch: the command if there is none, the model if missing."""
    found = asset()
    command = found[1] if found and ollama.binary() is None else 0
    model = 0 if ollama.model_on_disk() else max(0, MODEL_BYTES - partial_bytes())
    return command + model


def free_space(path: Path, needed: int, what: str) -> None:
    """Refuse before downloading when the volume holding `path` is short of `needed` bytes."""
    existing = next((p for p in [path, *path.parents] if p.exists()), Path(path.anchor or "."))
    free = shutil.disk_usage(existing).free
    if free < needed:
        raise StepFailed(f"not enough free disk space for {what}: {needed / 1e9:.1f} GB needed, "
                         f"{free / 1e9:.1f} GB free on the disk of {existing}")


def checksum(archive: Path, sums: str) -> None:
    """Refuse an archive whose SHA-256 is not the one sha256sum.txt gives for its name."""
    expected = next((line.split()[0] for line in sums.splitlines()
                     if len(line.split()) == 2 and line.split()[1].removeprefix("./") == archive.name), None)
    digest = hashlib.sha256()
    with archive.open("rb") as file:
        for block in iter(lambda: file.read(CHUNK), b""):
            digest.update(block)
    if expected is None or digest.hexdigest() != expected.lower():
        raise StepFailed(f"the download of {archive.name} is damaged or not Ollama's (its checksum does not "
                         "match); nothing was installed. Try again.")


def https(ca_files: Iterable[str] = CA_FILES) -> ssl.SSLContext:
    """A verifying context for downloads, with the system's certificate authorities if Python has none."""
    context = ssl.create_default_context()
    if not context.cert_store_stats()["x509_ca"]:
        found = next((f for f in ca_files if Path(f).is_file()), None)
        if found:
            context.load_verify_locations(cafile=found)
    return context


def _sums() -> str:
    """The release's sha256sum.txt, refused unless it is the one pinned here."""
    try:
        with urllib.request.urlopen(RELEASE + "sha256sum.txt", timeout=60, context=https()) as resp:
            data = resp.read()
    except OSError as exc:
        raise StepFailed(f"could not download Ollama: {exc}") from None
    if hashlib.sha256(data).hexdigest() != SUMS_SHA256:
        raise StepFailed("Ollama's list of checksums is not the expected one; nothing was installed.")
    return data.decode("utf-8")


def fetch(url: str, target: Path, report: Report, cancelled: Callable[[], bool]) -> None:
    """Download url to target with progress; Cancelled when stopped."""
    try:
        with urllib.request.urlopen(url, timeout=60, context=https()) as resp, target.open("wb") as out:
            _copy(resp, out, int(resp.headers.get("Content-Length") or 0), report, cancelled)
    except OSError as exc:
        raise StepFailed(f"could not download Ollama: {exc}") from None


def _copy(source: BinaryIO, out: BinaryIO, total: int, report: Report, cancelled: Callable[[], bool]) -> None:
    label = f"Downloading Ollama ({VERSION})"
    done = 0
    for block in iter(lambda: source.read(CHUNK), b""):
        if cancelled():
            raise Cancelled
        out.write(block)
        done += len(block)
        if total:
            report("progress", (min(1.0, done / total), label))


def unpack(archive: Path, target: Path) -> None:
    target.mkdir(parents=True)
    try:
        if archive.name.endswith(".zip"):
            with zipfile.ZipFile(archive) as z:
                z.extractall(target)  # zipfile keeps every member inside target
        elif archive.name.endswith(".tgz"):
            with tarfile.open(archive, "r:gz") as t:
                t.extractall(target, filter="data")
        else:  # .tar.zst: Python's tarfile reads zstd only from 3.14, tar (GNU or bsdtar) does
            subprocess.run(["tar", "--zstd", "-xf", str(archive), "-C", str(target)], check=True,
                           capture_output=True)
    except (OSError, tarfile.TarError, zipfile.BadZipFile, subprocess.CalledProcessError) as exc:
        raise StepFailed(f"could not unpack Ollama ({exc}); install it from https://ollama.com instead") from None


def install(report: Report, cancelled: Callable[[], bool]) -> None:
    """The stand-alone `ollama` command and its libraries into ollama.home(), replacing what is there."""
    found = asset()
    if found is None:
        raise StepFailed("there is no Ollama for this computer to install from here; "
                         "install it from https://ollama.com")
    name, size = found
    home = ollama.home()
    home.parent.mkdir(parents=True, exist_ok=True)
    free_space(home.parent, size * UNPACKED, "Ollama")
    sums = _sums()
    with tempfile.TemporaryDirectory(prefix="ollama-", dir=home.parent) as tmp:
        archive = Path(tmp) / name
        fetch(RELEASE + name, archive, report, cancelled)
        report("status", "Checking the download...")
        checksum(archive, sums)
        report("status", "Unpacking Ollama...")
        unpacked = Path(tmp) / "ollama"
        unpack(archive, unpacked)
        if home.exists():
            shutil.rmtree(home)
        unpacked.replace(home)


@dataclass(frozen=True)
class PullProgress:
    digest: str  # the layer
    completed: int
    total: int


@dataclass(frozen=True)
class PullStatus:
    text: str  # "pulling manifest", "verifying sha256 digest", "success", ...


@dataclass(frozen=True)
class PullFailed:
    message: str


PullLine = PullProgress | PullStatus | PullFailed


def pull_line(line: str | bytes) -> PullLine | None:
    """One JSON line of `/api/pull`'s stream; None for anything else."""
    try:
        data = json.loads(line)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    if data.get("error"):
        return PullFailed(str(data["error"]))
    total = data.get("total")
    if isinstance(total, int) and total > 0 and data.get("digest"):
        return PullProgress(str(data["digest"]), int(data.get("completed") or 0), total)
    return PullStatus(str(data["status"])) if data.get("status") else None


def follow_pull(lines: Iterable[str | bytes], report: Report, cancelled: Callable[[], bool]) -> None:
    """Report a pull's stream: one fraction over all layers; Cancelled when stopped."""
    layers: dict[str, tuple[int, int]] = {}
    label = f"Downloading the translation model ({MODEL_BYTES / 1e9:.1f} GB)"
    for line in lines:
        if cancelled():
            raise Cancelled
        match pull_line(line):
            case PullProgress(digest, completed, total):
                layers[digest] = (completed, total)
                fraction = sum(c for c, _ in layers.values()) / sum(t for _, t in layers.values())
                report("progress", (min(1.0, fraction), label))
            case PullStatus(text):
                report("status", f"Ollama: {text}")
            case PullFailed(message):
                raise StepFailed(f"Ollama could not download its model: {message}")
            case None:
                pass


def pull(report: Report, cancelled: Callable[[], bool], model: str = ollama.MODEL) -> None:
    """Download the model through the running server; what is already there is not fetched again."""
    free_space(ollama.models_dir(), max(0, MODEL_BYTES - partial_bytes()), "the translation model")
    request = urllib.request.Request(ollama.url("/api/pull"), method="POST",
                                     data=json.dumps({"model": model, "stream": True}).encode(),
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=300) as resp:
            follow_pull(resp, report, cancelled)
    except OSError as exc:
        raise StepFailed(f"could not download the translation model: {exc}") from None


def get(report: Report, cancelled: Callable[[], bool]) -> ollama.Status:
    """The step "Getting Ollama": install it if there is none, start it, download the model if missing."""
    if ollama.binary() is None:
        install(report, cancelled)
    report("status", "Starting Ollama...")
    state = ollama.status()
    if state is ollama.Status.NO_MODEL:
        pull(report, cancelled)
        state = ollama.status()
    if state is not ollama.Status.READY:
        raise StepFailed(f"Ollama was set up but cannot translate ({state.value}); "
                         "press Translate again and choose to translate offline")
    return state
