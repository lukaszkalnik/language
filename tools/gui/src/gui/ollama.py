"""Ollama, the better translator: is it installed, running, with translate's model? Start it if needed.

An installed Ollama whose server is not running (Homebrew's, the app not opened since a
restart, or the one the window installed into its data folder) is started here with
`ollama serve`, and stopped again when the window closes. Getting Ollama: `ollama_get`.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import assert_never

from . import setup
from .settings import Translator

MODEL = "gemma4:12b"  # translate's default Ollama model
# Apps started from the Finder get a minimal PATH, so the usual places are looked at too.
PLACES = [Path("/opt/homebrew/bin/ollama"), Path("/usr/local/bin/ollama"),
          Path("/Applications/Ollama.app/Contents/Resources/ollama")]
START_TIMEOUT = 20.0  # seconds for a started server to answer
MEMORY_NEEDED = 16 * 1024**3  # below this, the model (about 9 GB while translating) is slow or fails


class Status(Enum):
    READY = "ready"  # running, with the model
    NO_MODEL = "no model"  # running, without the model
    NOT_STARTED = "not started"  # installed, but its server did not come up
    NOT_INSTALLED = "not installed"


_started: subprocess.Popen | None = None


def url(path: str, host: str | None = None) -> str:
    """The server's address for an API path (OLLAMA_HOST if set)."""
    host = host or os.environ.get("OLLAMA_HOST", "127.0.0.1:11434")
    return (host if host.startswith("http") else f"http://{host}") + path


def models(host: str | None = None, timeout: float = 2) -> list[str] | None:
    """Models in a running Ollama, or None when it is not running."""
    try:
        with urllib.request.urlopen(url("/api/tags", host), timeout=timeout) as resp:
            return [m.get("name", "") for m in json.load(resp).get("models", [])]
    except (OSError, ValueError):
        return None


def has_model(names: list[str], model: str = MODEL) -> bool:
    return any(m == model or m.startswith(model + "-") for m in names)


def home() -> Path:
    """Where the window installs Ollama: its own folder in the app's data folder."""
    return setup.data_dir() / "ollama"


def binary() -> str | None:
    """The `ollama` command: on PATH, in the usual places, then the window's own, so the user's wins."""
    found = shutil.which("ollama")
    if found:
        return found
    exe = "ollama.exe" if sys.platform == "win32" else "ollama"
    own = [home() / exe, home() / "bin" / exe]  # macOS and Windows builds: flat; Linux: bin/
    return next((str(p) for p in [*PLACES, *own] if p.is_file()), None)


def models_dir() -> Path:
    """Ollama's models folder, the same for every Ollama of this user (OLLAMA_MODELS if set)."""
    return Path(os.environ.get("OLLAMA_MODELS") or Path.home() / ".ollama" / "models")


def model_on_disk(model: str = MODEL) -> bool:
    """The model's manifest is there: `manifests/registry.ollama.ai/...`, or `manifests-v2/ollama.com/...`
    since Ollama 0.40."""
    name, _, tag = model.partition(":")
    return any(p.is_file() for p in models_dir().glob(f"manifests*/*/library/{name}/{tag or 'latest'}"))


def start(command: str, timeout: float = START_TIMEOUT) -> list[str] | None:
    """Start `ollama serve` and wait until it answers; its models, or None if it does not come up."""
    global _started
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        _started = subprocess.Popen([command, "serve"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, creationflags=flags)
    except OSError:
        return None
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and _started.poll() is None:
        found = models(timeout=1)
        if found is not None:
            return found
        time.sleep(0.3)
    return None


def status(model: str = MODEL) -> Status:
    """Whether translate can use Ollama, starting its server when it is installed but not running."""
    found = models()
    if found is None:
        command = binary()
        if command is None:
            return Status.NOT_INSTALLED
        found = start(command)
        if found is None:
            return Status.NOT_STARTED
    return Status.READY if has_model(found, model) else Status.NO_MODEL


def quick_status(model: str = MODEL) -> Status:
    """Like status(), without starting a server: an installed Ollama is READY with the model on disk.

    Fast enough for the window to decide before a run whether to ask about Ollama.
    """
    found = models(timeout=0.5)
    if found is not None:
        return Status.READY if has_model(found, model) else Status.NO_MODEL
    if binary() is None:
        return Status.NOT_INSTALLED
    return Status.READY if model_on_disk(model) else Status.NO_MODEL


def stop() -> None:
    """Stop the server started here, if any (one the user started stays)."""
    global _started
    if _started is not None and _started.poll() is None:
        _started.terminate()
    _started = None


def tip(state: Status, model: str = MODEL) -> str | None:
    """Why NLLB translated instead, and what makes Ollama do it; None when Ollama translated."""
    match state:
        case Status.READY:
            return None
        case Status.NO_MODEL | Status.NOT_INSTALLED:
            return f"Translated offline with NLLB. {LINK}"
        case Status.NOT_STARTED:
            return ("Translated offline with NLLB. Ollama translates better, but it is installed and did "
                    "not start; open the Ollama app, or run: ollama serve, and translate again.")
    assert_never(state)


LINK = "Better translations: get Ollama"  # in the note, a link that brings the offer back


@dataclass(frozen=True)
class Offer:
    """The question before a translation: its text, and the button that answers it on Return."""

    text: str
    default: Translator  # OLLAMA (get it) or OFFLINE (translate with NLLB)


def offer(state: Status, choice: Translator, memory: int | None, download: int) -> Offer | None:
    """The question to ask before translating, or None to translate at once.

    Asked while Ollama could be got (not installed, or without its model) and the user has not
    chosen to translate offline; `download` is what getting it fetches, in bytes.
    """
    if state in (Status.READY, Status.NOT_STARTED) or choice is Translator.OFFLINE:
        return None
    what = "Ollama and its model" if state is Status.NOT_INSTALLED else "its translation model"
    text = (f"Better translations with Ollama: it runs on this computer and needs a one-time download of "
            f"about {download / 1e9:.0f} GB ({what}). It needs about 10 GB of free memory while translating.")
    if memory is not None and memory < MEMORY_NEEDED:
        text += (f"\n\nThis computer has {memory / 1024**3:.0f} GB of memory: Ollama will be slow there or "
                 "fail. The offline translator needs less.")
        return Offer(text, Translator.OFFLINE)
    return Offer(text, Translator.OLLAMA)


def memory() -> int | None:
    """This computer's memory in bytes, None when it cannot be found out."""
    if sys.platform == "win32":
        import ctypes

        class MemoryStatus(ctypes.Structure):  # MEMORYSTATUSEX
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                        ("free", ctypes.c_ulonglong), ("page_total", ctypes.c_ulonglong),
                        ("page_free", ctypes.c_ulonglong), ("virtual_total", ctypes.c_ulonglong),
                        ("virtual_free", ctypes.c_ulonglong), ("extended", ctypes.c_ulonglong)]

        found = MemoryStatus(length=ctypes.sizeof(MemoryStatus))
        ok = ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(found))  # type: ignore[attr-defined]
        return int(found.total) if ok else None
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (ValueError, OSError, AttributeError):
        return None
