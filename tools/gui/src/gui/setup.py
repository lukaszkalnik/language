"""First-run setup for the packaged app: installs the tools and their helpers with uv.

The app ships the workspace sources and a `uv` binary. On first start it copies the sources to
the app's data folder and runs `uv tool install` for each tool into that folder, so nothing
touches the user's own Python. `installed.json` remembers a fingerprint of every part it
installed, so an update reinstalls only the parts whose sources or pinned versions changed. uv fetches Python itself. ffmpeg and
Deno (yt-dlp's JavaScript runtime for YouTube) come from PyPI wheels, so no other download
site is involved. Models are not fetched here: each tool downloads its model on first use.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import NamedTuple

from . import __version__

TOOLS = ["transcribe", "vocals", "accent", "translate"]
PYTHON = "3.12"
FFMPEG_WHEEL = "imageio-ffmpeg==0.8.1"
DENO = "deno==2.9.8"
EXE = ".exe" if sys.platform == "win32" else ""

# One line per paragraph or list item: the window wraps them and indents wrapped list items.
INTRO = """\
Welcome! Before the first use, Language installs its tools on this computer.

Now, once (about 2–3 GB):
• Python and PyTorch, which run the speech and music models
• the four tools: transcription, song vocals (separates the singing from the music), accent recognition and translation
• ffmpeg, which reads audio and video files, and Deno, which YouTube downloads need

Later, the first time you use a feature, its model is downloaded:
• transcription: 3.1 GB
• song vocals: 0.3 GB
• accent recognition: 0.1 GB
• offline translation: 2.5 GB

Translations are better with Ollama, which also runs on this computer. It is not installed now: before your first translation the window asks whether to get it (8–10 GB once, and about 10 GB of free memory while it translates) or to translate offline.

Everything then runs on this computer: nothing is uploaded, and no accounts or tokens are needed.

Setup needs an internet connection and takes 10–30 minutes. Everything goes into:
{folder}

Press “Set up” to start.
"""

UPDATING = """\
Updating the tools for version {version}.

This takes a few minutes at most; nothing large is downloaded again, and your models stay where they are.

The status line below shows progress.
"""


def data_dir() -> Path:
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    elif sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "Language"


def bin_dir() -> Path:
    return data_dir() / "bin"


def frozen() -> bool:
    """Running as the packaged app (PyInstaller), not from source."""
    return bool(getattr(sys, "frozen", False))


def bundle_dir() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def tool_env(base: dict | None = None) -> dict:
    """Environment for every subprocess: our bin folder first, so tools find ffmpeg and deno.

    Apps started from the Finder get a minimal PATH, so this matters there even when the user
    has Homebrew tools.
    """
    env = dict(os.environ if base is None else base)
    env["PATH"] = os.pathsep.join([str(bin_dir()), env.get("PATH", "")])
    env["UV_TOOL_DIR"] = str(data_dir() / "tools")
    env["UV_TOOL_BIN_DIR"] = str(bin_dir())
    env["UV_PYTHON_PREFERENCE"] = "only-managed"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    return env


def marker() -> Path:
    return data_dir() / "installed.json"


class Need(Enum):
    NOTHING = "nothing"  # running from source, or installed for this version
    FIRST_START = "first start"  # no setup has finished yet
    UPDATE = "update"  # installed for another version


@dataclass(frozen=True)
class Installed:
    """The marker: the version whose setup finished (None before the first) and each part's fingerprint."""

    version: str | None = None
    parts: dict[str, str] = field(default_factory=dict)


def installed() -> Installed:
    """What the marker says; older markers hold only the version, so every part counts as changed."""
    try:
        data = json.loads(marker().read_text())
    except (OSError, ValueError):
        return Installed()
    if not isinstance(data, dict):
        return Installed()
    parts = data.get("parts")
    return Installed(data.get("version"), parts if isinstance(parts, dict) else {})


def save(state: Installed) -> None:
    marker().parent.mkdir(parents=True, exist_ok=True)
    marker().write_text(json.dumps({"version": state.version, "parts": state.parts}, indent=1))


def need() -> Need:
    """Only the packaged app installs anything; from source the tools are on PATH or in the workspace."""
    if not frozen():
        return Need.NOTHING
    version = installed().version
    if version is None:
        return Need.FIRST_START
    return Need.NOTHING if version == __version__ else Need.UPDATE


def fingerprint(src: Path, tool: str) -> str:
    """What installing a tool depends on: its sources, ingest's, the workspace's settings and Python.

    `uv tool install` resolves the dependencies from the tools' `pyproject.toml` files, not from
    `uv.lock`, so the lock file is left out. Tests do not go into the install and are left out too.
    """
    digest = hashlib.sha256(f"python {PYTHON}\0".encode())
    files = [src / "pyproject.toml"]
    for top in (src / "tools" / tool, src / "packages" / "ingest"):
        files += [path for path in top.rglob("*") if path.is_file()
                  and not {"tests", "__pycache__"} & set(path.relative_to(src).parts)]
    for path in sorted(files):
        if path.is_file():
            digest.update(f"{path.relative_to(src).as_posix()}\0".encode())
            digest.update(path.read_bytes() + b"\0")
    return digest.hexdigest()


def wanted(src: Path) -> dict[str, str]:
    """Every part this version installs, in install order, with the fingerprint it must have."""
    parts = {tool: fingerprint(src, tool) for tool in TOOLS}
    parts["deno"] = f"{DENO} python {PYTHON}"
    parts["ffmpeg"] = FFMPEG_WHEEL
    return parts


def outdated(have: Installed, want: dict[str, str]) -> list[str]:
    """The parts to install: missing ones and those whose fingerprint changed."""
    return [part for part, value in want.items() if have.parts.get(part) != value]


def failure(need: Need, error: str) -> str:
    """The text the window shows when setup or an update fails."""
    if need is Need.UPDATE:
        return (f"Update failed: {error}\n\nThe tools must be updated before Language can be used. "
                "Check the internet connection and press “Update” to try again; finished parts are kept.\n")
    return (f"Setup failed: {error}\n\nCheck the internet connection and "
            "press “Set up” to try again; finished parts are kept.\n")


def uv_binary() -> str:
    bundled = bundle_dir() / "uv" / f"uv{EXE}"
    if bundled.is_file():
        return str(bundled)
    found = shutil.which("uv")
    if not found:
        raise RuntimeError("uv was not found; install it from https://docs.astral.sh/uv/")
    return found


class Step(NamedTuple):
    part: str  # the key in `wanted()`
    what: str  # shown in the window
    command: list[str]


def commands(uv: str, src: Path, parts: list[str]) -> list[Step]:
    """The install step of every part given, in that order."""
    steps = {tool: Step(tool, f"Installing {tool}", [
        uv, "tool", "install", "--python", PYTHON, "--reinstall-package", tool,
        "--reinstall-package", "ingest", str(src / "tools" / tool)]) for tool in TOOLS}
    steps["deno"] = Step("deno", "Installing Deno (for YouTube)",
                         [uv, "tool", "install", "--python", PYTHON, DENO])
    steps["ffmpeg"] = Step("ffmpeg", "Fetching ffmpeg", [
        uv, "run", "--no-project", "--python", PYTHON, "--with", FFMPEG_WHEEL, "python", "-c",
        "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())"])
    return [steps[part] for part in parts]


def install_ffmpeg(path: str) -> Path:
    target = bin_dir() / f"ffmpeg{EXE}"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, target)
    target.chmod(target.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return target


def run_step(step: Step, env: dict, on_status: Callable[[str], None]) -> None:
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    proc = subprocess.Popen(step.command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace", env=env, creationflags=flags)
    assert proc.stdout is not None
    lines = []
    for raw in proc.stdout:
        if line := raw.strip():
            lines.append(line)
            on_status(line)
    if proc.wait() != 0:
        raise RuntimeError(f"{step.what} failed: {lines[-1] if lines else 'no output'}")
    if step.part == "ffmpeg":
        install_ffmpeg(lines[-1])


def run_setup(on_status: Callable[[str], None],
              on_step: Callable[[int, int, str], None] = lambda i, n, title: None) -> None:
    """Install what is missing or changed. Safe to run again after a failure or an update.

    Each finished part is saved in the marker at once, so a failed run repeats only the rest;
    the version is saved last, so until everything is installed the window asks for setup.
    """
    uv = uv_binary()
    src = data_dir() / "src"
    on_status("Copying the tools...")
    if src.exists():
        shutil.rmtree(src)
    shutil.copytree(bundle_dir() / "src", src)
    have, want = installed(), wanted(src)
    steps = commands(uv, src, outdated(have, want))
    parts = dict(have.parts)
    for index, step in enumerate(steps, 1):
        on_step(index, len(steps), step.what)
        on_status(f"{step.what}...")
        run_step(step, tool_env(), on_status)
        parts[step.part] = want[step.part]
        save(Installed(have.version, parts))
    save(Installed(__version__, {part: want[part] for part in want}))
    on_status("Setup finished.")
