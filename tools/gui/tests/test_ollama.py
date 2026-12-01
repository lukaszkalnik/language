import sys

import pytest

from gui import ollama
from gui.ollama import Status
from gui.settings import Translator


def test_models_none_when_not_running():
    assert ollama.models("127.0.0.1:9", timeout=0.5) is None


def test_has_model():
    assert ollama.has_model(["gemma4:12b", "llama3:8b"])
    assert ollama.has_model(["gemma4:12b-it-q4_K_M"])
    assert not ollama.has_model(["llama3:8b"])


@pytest.mark.parametrize(("running", "installed", "started", "expected"), [
    (["gemma4:12b"], None, None, Status.READY),
    (["llama3:8b"], None, None, Status.NO_MODEL),
    (None, None, None, Status.NOT_INSTALLED),
    (None, "/opt/homebrew/bin/ollama", None, Status.NOT_STARTED),
    (None, "/opt/homebrew/bin/ollama", ["gemma4:12b"], Status.READY),  # installed, not running: started
])
def test_status_starts_an_installed_ollama(monkeypatch, running, installed, started, expected):
    calls = []
    monkeypatch.setattr(ollama, "models", lambda: running)
    monkeypatch.setattr(ollama, "binary", lambda: installed)
    monkeypatch.setattr(ollama, "start", lambda command: calls.append(command) or started)
    assert ollama.status() is expected
    assert calls == ([installed] if running is None and installed else [])


def test_start_gives_up_when_the_server_exits(tmp_path):
    fake = tmp_path / "ollama"
    fake.write_text("#!/bin/sh\nexit 1\n")
    fake.chmod(0o755)
    assert ollama.start(str(fake), timeout=5) is None
    ollama.stop()


def test_tip_says_what_is_missing():
    assert ollama.tip(Status.READY) is None
    assert ollama.LINK in (ollama.tip(Status.NO_MODEL) or "")
    assert ollama.LINK in (ollama.tip(Status.NOT_INSTALLED) or "")
    assert "open the Ollama app" in (ollama.tip(Status.NOT_STARTED) or "")


@pytest.fixture
def places(tmp_path, monkeypatch):
    """No Ollama anywhere: PATH, the usual places and the data folder all point into tmp_path."""
    monkeypatch.setattr(ollama.shutil, "which", lambda name: None)
    monkeypatch.setattr(ollama, "PLACES", [tmp_path / "homebrew" / "ollama"])
    monkeypatch.setattr(ollama.setup, "data_dir", lambda: tmp_path / "Language")
    monkeypatch.setenv("OLLAMA_MODELS", str(tmp_path / "models"))
    return tmp_path


def _touch(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("", encoding="utf-8")
    return path


def test_binary_prefers_path_then_the_usual_places_then_the_window_own(places, monkeypatch):
    assert ollama.binary() is None
    exe = "ollama.exe" if sys.platform == "win32" else "ollama"
    own = _touch(places / "Language" / "ollama" / "bin" / exe)  # Linux's layout
    assert ollama.binary() == str(own)
    own = _touch(places / "Language" / "ollama" / exe)  # macOS and Windows: flat
    assert ollama.binary() == str(own)
    brew = _touch(places / "homebrew" / "ollama")
    assert ollama.binary() == str(brew)
    monkeypatch.setattr(ollama.shutil, "which", lambda name: "/somewhere/on/path/ollama")
    assert ollama.binary() == "/somewhere/on/path/ollama"


def test_quick_status_starts_nothing(places, monkeypatch):
    monkeypatch.setattr(ollama, "start", lambda command: pytest.fail("started a server"))
    monkeypatch.setattr(ollama, "models", lambda timeout=2: None)
    assert ollama.quick_status() is Status.NOT_INSTALLED
    _touch(places / "homebrew" / "ollama")
    assert ollama.quick_status() is Status.NO_MODEL
    _touch(places / "models" / "manifests" / "registry.ollama.ai" / "library" / "gemma4" / "12b")
    assert ollama.model_on_disk()
    assert ollama.quick_status() is Status.READY  # installed with the model: it will start when needed
    (places / "models" / "manifests").rename(places / "models" / "old")
    assert not ollama.model_on_disk()
    _touch(places / "models" / "manifests-v2" / "ollama.com" / "library" / "gemma4" / "12b")  # Ollama 0.40
    assert ollama.model_on_disk()
    monkeypatch.setattr(ollama, "models", lambda timeout=2: ["llama3:8b"])
    assert ollama.quick_status() is Status.NO_MODEL  # running: its own answer counts


GB = 1024**3


@pytest.mark.parametrize(("state", "choice", "memory", "asked", "default"), [
    (Status.READY, Translator.ASK, 32 * GB, False, None),
    (Status.READY, Translator.OFFLINE, 32 * GB, False, None),
    (Status.NOT_STARTED, Translator.ASK, 32 * GB, False, None),  # installed: nothing to get
    (Status.NOT_INSTALLED, Translator.ASK, 32 * GB, True, Translator.OLLAMA),
    (Status.NO_MODEL, Translator.ASK, 32 * GB, True, Translator.OLLAMA),
    (Status.NOT_INSTALLED, Translator.OLLAMA, 32 * GB, True, Translator.OLLAMA),  # gone again: ask again
    (Status.NO_MODEL, Translator.OLLAMA, None, True, Translator.OLLAMA),  # memory unknown
    (Status.NOT_INSTALLED, Translator.OFFLINE, 32 * GB, False, None),  # chosen once: not asked again
    (Status.NO_MODEL, Translator.OFFLINE, 8 * GB, False, None),
    (Status.NOT_INSTALLED, Translator.ASK, 8 * GB, True, Translator.OFFLINE),  # too little memory
    (Status.NO_MODEL, Translator.OLLAMA, 16 * GB - 1, True, Translator.OFFLINE),
    (Status.NO_MODEL, Translator.ASK, 16 * GB, True, Translator.OLLAMA),
])
def test_when_the_offer_is_made(state, choice, memory, asked, default):
    found = ollama.offer(state, choice, memory, download=8_200_000_000)
    assert (found is not None) is asked
    if found is not None:
        assert found.default is default
        assert "about 8 GB" in found.text
        assert ("slow" in found.text) is (default is Translator.OFFLINE)


def test_offer_says_what_is_downloaded():
    command = ollama.offer(Status.NOT_INSTALLED, Translator.ASK, None, 1)
    model = ollama.offer(Status.NO_MODEL, Translator.ASK, None, 1)
    assert command and "Ollama and its model" in command.text
    assert model and "its translation model" in model.text


def test_memory_is_found():
    found = ollama.memory()
    assert found is None or found > 512 * 1024**2
