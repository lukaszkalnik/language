import tkinter as tk
from typing import cast

import pytest

from gui import app, offer, ollama, ollama_get, settings
from gui.ollama import Status
from gui.settings import Translator

NO_ROOT = cast(tk.Misc, None)  # the dialog is replaced in these tests


@pytest.fixture
def world(tmp_path, monkeypatch):
    """Settings in tmp_path; Ollama not installed, 32 GB of memory; the dialog answers as told."""
    monkeypatch.setattr(settings.setup, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(ollama, "quick_status", lambda: Status.NOT_INSTALLED)
    monkeypatch.setattr(ollama, "memory", lambda: 32 * 1024**3)
    monkeypatch.setattr(ollama_get, "download_size", lambda: 8_200_000_000)
    asked = []

    def dialog(root, question):
        asked.append(question)
        return answers.pop(0)

    answers: list = []
    monkeypatch.setattr(offer, "_dialog", dialog)
    return asked, answers


def test_ask_remembers_the_answer(world):
    asked, answers = world
    answers.append(Translator.OFFLINE)
    assert offer.ask(None) is False  # type: ignore[arg-type]
    assert settings.translator() is Translator.OFFLINE
    assert offer.ask(None) is False  # type: ignore[arg-type]
    assert len(asked) == 1  # not asked again
    answers.append(Translator.OLLAMA)
    assert offer.ask(NO_ROOT, again=True) is True  # the note's link asks even after offline was chosen
    assert settings.translator() is Translator.OLLAMA


def test_ask_closed_translates_nothing_and_remembers_nothing(world):
    _, answers = world
    answers.append(None)
    assert offer.ask(None) is None  # type: ignore[arg-type]
    assert settings.translator() is Translator.ASK


def test_ask_not_needed_when_ollama_is_ready(world, monkeypatch):
    asked, _ = world
    monkeypatch.setattr(ollama, "quick_status", lambda: Status.READY)
    assert offer.ask(None) is False  # type: ignore[arg-type]
    assert asked == []


@pytest.fixture
def window(world, monkeypatch):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    started = []

    class Runner:
        def __init__(self, on_event):
            pass

        def run(self, opts):
            started.append(opts)
            raise app.Cancelled

    monkeypatch.setattr(app, "Runner", Runner)
    class Thread:  # runs the work at once
        def __init__(self, target, daemon):
            self.start = target

    monkeypatch.setattr(app.threading, "Thread", Thread)
    yield app.App(root), started
    root.destroy()


def test_a_run_with_translation_asks_before_transcribing(window, world):
    window_app, started = window
    asked, answers = world
    window_app.url.set("https://youtu.be/x")
    window_app.translate.set(True)
    answers.append(None)  # closed: no run
    window_app.start()
    assert len(asked) == 1 and started == [] and window_app.runner is None
    answers.append(Translator.OLLAMA)
    window_app.start()
    assert len(asked) == 2 and [o.get_ollama for o in started] == [True]


def test_a_run_without_translation_asks_nothing(window, world):
    window_app, started = window
    asked, _ = world
    window_app.url.set("https://youtu.be/x")
    window_app.start()
    assert asked == [] and [o.get_ollama for o in started] == [False]
