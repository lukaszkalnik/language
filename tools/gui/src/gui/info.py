"""The input's title and length before a run (`<tool> INPUT --info`), for the range slider."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from . import setup
from .errors import Cancelled, StepFailed
from .pipeline import last_error, tool_command


def explain_info_error(message: str) -> str:
    if "unrecognized arguments: --info" in message:
        return ("the installed tools are older than this window (no --info); update them "
                "(uv tool install --editable ./tools/<tool>, or Set up in the app)")
    return message


INFO_TOOL = "transcribe"  # needed for every run anyway; --info loads no model


def looks_like_input(text: str) -> bool:
    """Worth asking for the length: a URL, or a path to an existing file."""
    text = text.strip()
    if not text:
        return False
    if re.match(r"^(https?://|(www\.|m\.|music\.)?youtube\.com/|youtu\.be/)", text, re.IGNORECASE):
        return True
    return Path(text).expanduser().is_file()


def parse_info(stdout: str) -> dict:
    """The JSON line `--info` prints; StepFailed when there is none."""
    for line in reversed(stdout.strip().splitlines()):
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if isinstance(data, dict):
            return data
    raise StepFailed("no information about the input")


class InfoQuery:
    """`<tool> INPUT --info` in the background of the window: the title and duration."""

    def __init__(self, command: Callable[[str], list[str]] = tool_command):
        self.command = command
        self._proc: subprocess.Popen | None = None
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True
        if self._proc and self._proc.poll() is None:
            self._proc.kill()

    def run(self, url: str, timeout: float = 60) -> dict:
        if self._cancelled:
            raise Cancelled
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        self._proc = subprocess.Popen(
            [*self.command(INFO_TOOL), url, "--info"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", env=setup.tool_env(),
            creationflags=flags,
        )
        try:
            out, err = self._proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            self._proc.kill()
            raise StepFailed("no answer about the input") from None
        if self._cancelled:
            raise Cancelled
        if self._proc.returncode != 0:
            raise StepFailed(explain_info_error(last_error(err)))
        return parse_info(out)
