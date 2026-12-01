import hashlib
import io
import json
import shutil
import sys
import tarfile

import pytest

from gui import ollama, ollama_get
from gui.errors import Cancelled, StepFailed
from gui.ollama_get import PullFailed, PullProgress, PullStatus

EXE = "ollama.exe" if sys.platform == "win32" else "ollama"


def test_pull_lines():
    assert ollama_get.pull_line(b'{"status":"pulling manifest"}\n') == PullStatus("pulling manifest")
    line = '{"status":"pulling 3a9f","digest":"sha256:3a9f","total":8000,"completed":2000}'
    assert ollama_get.pull_line(line) == PullProgress("sha256:3a9f", 2000, 8000)
    no_completed = '{"status":"pulling 3a9f","digest":"sha256:3a9f","total":8000}'
    assert ollama_get.pull_line(no_completed) == PullProgress("sha256:3a9f", 0, 8000)
    assert ollama_get.pull_line('{"error":"pull model manifest: file does not exist"}') == PullFailed(
        "pull model manifest: file does not exist")
    assert ollama_get.pull_line("not json") is None
    assert ollama_get.pull_line("[1]") is None
    assert ollama_get.pull_line("{}") is None


def _stream(*items: dict) -> list[bytes]:
    return [json.dumps(item).encode() + b"\n" for item in items]


def test_follow_pull_reports_one_fraction_over_all_layers():
    events = []
    ollama_get.follow_pull(_stream(
        {"status": "pulling manifest"},
        {"status": "pulling a", "digest": "a", "total": 900, "completed": 450},
        {"status": "pulling b", "digest": "b", "total": 100, "completed": 0},
        {"status": "pulling a", "digest": "a", "total": 900, "completed": 900},
        {"status": "pulling b", "digest": "b", "total": 100, "completed": 100},
        {"status": "success"},
    ), lambda kind, value: events.append((kind, value)), lambda: False)
    fractions = [value[0] for kind, value in events if kind == "progress"]
    assert fractions == [0.5, 0.45, 0.9, 1.0]
    assert events[0] == ("status", "Ollama: pulling manifest")
    assert events[-1] == ("status", "Ollama: success")
    assert all("translation model" in value[1] for kind, value in events if kind == "progress")


def test_follow_pull_fails_and_stops():
    with pytest.raises(StepFailed, match="file does not exist"):
        ollama_get.follow_pull(_stream({"error": "file does not exist"}), lambda kind, value: None, lambda: False)
    with pytest.raises(Cancelled):
        ollama_get.follow_pull(_stream({"status": "pulling manifest"}), lambda kind, value: None, lambda: True)


def _sums_for(path, data: bytes) -> str:
    return f"0000  ./other.zip\n{hashlib.sha256(data).hexdigest()}  ./{path.name}\n"


def test_checksum_accepts_the_listed_hash_and_refuses_others(tmp_path):
    archive = tmp_path / "ollama-darwin.tgz"
    archive.write_bytes(b"the real thing")
    ollama_get.checksum(archive, _sums_for(archive, b"the real thing"))
    with pytest.raises(StepFailed, match="checksum does not match"):
        ollama_get.checksum(archive, _sums_for(archive, b"something else"))
    with pytest.raises(StepFailed, match="checksum does not match"):
        ollama_get.checksum(archive, "0000  ./other.zip\n")  # not listed at all


def test_free_space_refuses_before_downloading(tmp_path, monkeypatch):
    monkeypatch.setattr(ollama_get.shutil, "disk_usage", lambda path: shutil._ntuple_diskusage(100, 90, 10))
    ollama_get.free_space(tmp_path / "not" / "there" / "yet", 10, "Ollama")  # a parent that exists counts
    with pytest.raises(StepFailed, match="not enough free disk space for Ollama"):
        ollama_get.free_space(tmp_path, 11, "Ollama")


def test_asset_per_system():
    assert ollama_get.asset("darwin", "arm64") == ollama_get.asset("darwin", "x86_64")
    assert ollama_get.asset("win32", "AMD64")[0] == "ollama-windows-amd64.zip"  # type: ignore[index]
    assert ollama_get.asset("linux", "aarch64")[0] == "ollama-linux-arm64.tar.zst"  # type: ignore[index]
    assert ollama_get.asset("freebsd", "amd64") is None


def _tgz(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o755
            tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


@pytest.fixture
def release(tmp_path, monkeypatch):
    """The window's data folder in tmp_path, no other Ollama, and a fake release served from memory."""
    monkeypatch.setattr(ollama.shutil, "which", lambda name: None)
    monkeypatch.setattr(ollama, "PLACES", [])
    monkeypatch.setattr(ollama.setup, "data_dir", lambda: tmp_path / "Language")
    monkeypatch.setattr(ollama_get, "asset", lambda: ("ollama-darwin.tgz", 100))
    archive = _tgz({EXE: b"#!/bin/sh\n", "libggml.dylib": b"lib"})
    served = {"archive": archive}

    def fetch(url, target, report, cancelled):
        assert url.endswith("/ollama-darwin.tgz")
        report("progress", (1.0, "Downloading Ollama"))
        target.write_bytes(served["archive"])

    monkeypatch.setattr(ollama_get, "fetch", fetch)
    monkeypatch.setattr(ollama_get, "_sums", lambda: _sums_for(tmp_path / "ollama-darwin.tgz", archive))
    return served


def test_install_unpacks_into_the_data_folder(release, tmp_path):
    events = []
    ollama_get.install(lambda kind, value: events.append(kind), lambda: False)
    assert ollama.binary() == str(tmp_path / "Language" / "ollama" / EXE)
    assert (tmp_path / "Language" / "ollama" / "libggml.dylib").read_bytes() == b"lib"
    assert "progress" in events
    assert [p.name for p in (tmp_path / "Language").iterdir()] == ["ollama"]  # no download left behind


def test_install_refuses_a_damaged_download(release, tmp_path):
    release["archive"] = _tgz({EXE: b"#!/bin/sh\necho evil\n"})
    with pytest.raises(StepFailed, match="checksum"):
        ollama_get.install(lambda kind, value: None, lambda: False)
    assert ollama.binary() is None
    assert list((tmp_path / "Language").iterdir()) == []


def test_get_installs_starts_and_pulls(monkeypatch):
    calls = []
    states = iter([ollama.Status.NO_MODEL, ollama.Status.READY])
    monkeypatch.setattr(ollama, "binary", lambda: None)
    monkeypatch.setattr(ollama_get, "install", lambda report, cancelled: calls.append("install"))
    monkeypatch.setattr(ollama, "status", lambda: next(states))
    monkeypatch.setattr(ollama_get, "pull", lambda report, cancelled: calls.append("pull"))
    assert ollama_get.get(lambda kind, value: None, lambda: False) is ollama.Status.READY
    assert calls == ["install", "pull"]


def test_get_fails_when_ollama_cannot_translate_after_all(monkeypatch):
    monkeypatch.setattr(ollama, "binary", lambda: "/opt/homebrew/bin/ollama")
    monkeypatch.setattr(ollama, "status", lambda: ollama.Status.NOT_STARTED)
    with pytest.raises(StepFailed, match="cannot translate"):
        ollama_get.get(lambda kind, value: None, lambda: False)


def test_download_size(monkeypatch, tmp_path):
    monkeypatch.setenv("OLLAMA_MODELS", str(tmp_path))
    monkeypatch.setattr(ollama_get, "asset", lambda: ("ollama-darwin.tgz", 200))
    monkeypatch.setattr(ollama, "binary", lambda: None)
    assert ollama_get.download_size() == 200 + ollama_get.MODEL_BYTES
    (tmp_path / "blobs").mkdir()
    (tmp_path / "blobs" / "sha256-abc-partial").write_bytes(b"x" * 1000)
    assert ollama_get.download_size() == 200 + ollama_get.MODEL_BYTES - 1000  # resumed, not fetched again
    monkeypatch.setattr(ollama, "binary", lambda: "/opt/homebrew/bin/ollama")
    monkeypatch.setattr(ollama, "model_on_disk", lambda: True)
    assert ollama_get.download_size() == 0


def test_https_falls_back_to_the_system_certificates(monkeypatch, tmp_path):
    import ssl

    loaded = []

    class Empty(ssl.SSLContext):
        def cert_store_stats(self):
            return {"x509_ca": 0}

        def load_verify_locations(self, cafile=None, capath=None, cadata=None):
            loaded.append(cafile)

    monkeypatch.setattr(ollama_get.ssl, "create_default_context", lambda: Empty(ssl.PROTOCOL_TLS_CLIENT))
    bundle = tmp_path / "cert.pem"
    bundle.write_text("", encoding="utf-8")
    ollama_get.https([str(tmp_path / "missing.pem"), str(bundle)])
    assert loaded == [str(bundle)]
