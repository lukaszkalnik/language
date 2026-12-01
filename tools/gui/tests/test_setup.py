import sys
from pathlib import Path

import pytest

from gui import ollama, pipeline, setup


def test_need_only_for_the_packaged_app(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(setup, "data_dir", lambda: tmp_path)
    assert setup.need() is setup.Need.NOTHING  # from source: nothing to install
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert setup.need() is setup.Need.FIRST_START
    setup.save(setup.Installed(None, {"transcribe": "x"}))
    assert setup.need() is setup.Need.FIRST_START  # a first setup that stopped halfway
    setup.marker().write_text('{"version": "0.0.1"}')  # a marker from before fingerprints
    assert setup.need() is setup.Need.UPDATE
    setup.save(setup.Installed(setup.__version__, {}))
    assert setup.need() is setup.Need.NOTHING


def sources(root: Path) -> Path:
    """A small copy of the staged workspace: root settings, ingest and every tool."""
    (root / "pyproject.toml").parent.mkdir(parents=True, exist_ok=True)
    (root / "pyproject.toml").write_text("[tool.uv.workspace]\n")
    for top in ["packages/ingest", *(f"tools/{tool}" for tool in setup.TOOLS)]:
        (root / top / "src").mkdir(parents=True)
        (root / top / "pyproject.toml").write_text(f"[project]\nname = '{top}'\n")
        (root / top / "src" / "main.py").write_text("print()\n")
    return root


def test_an_old_marker_reinstalls_everything(tmp_path: Path):
    want = setup.wanted(sources(tmp_path))
    assert setup.outdated(setup.Installed("0.4.1"), want) == [*setup.TOOLS, "deno", "ffmpeg"]


def test_only_changed_tools_are_reinstalled(tmp_path: Path):
    src = sources(tmp_path)
    have = setup.Installed("0.4.1", setup.wanted(src))
    assert setup.outdated(have, setup.wanted(src)) == []  # only the window changed
    (src / "tools" / "vocals" / "src" / "main.py").write_text("print(1)\n")
    (src / "tools" / "vocals" / "tests").mkdir()
    (src / "tools" / "translate" / "tests").mkdir()
    (src / "tools" / "translate" / "tests" / "test_x.py").write_text("")  # tests are not installed
    assert setup.outdated(have, setup.wanted(src)) == ["vocals"]


def test_a_change_to_ingest_or_python_reinstalls_every_tool(monkeypatch, tmp_path: Path):
    src = sources(tmp_path)
    have = setup.Installed("0.4.1", setup.wanted(src))
    (src / "packages" / "ingest" / "src" / "new.py").write_text("")
    assert setup.outdated(have, setup.wanted(src)) == setup.TOOLS
    have = setup.Installed("0.4.1", setup.wanted(src))
    monkeypatch.setattr(setup, "PYTHON", "3.13")
    assert setup.outdated(have, setup.wanted(src)) == [*setup.TOOLS, "deno"]


def test_new_pinned_helpers_are_installed_again(monkeypatch, tmp_path: Path):
    src = sources(tmp_path)
    have = setup.Installed("0.4.1", setup.wanted(src))
    monkeypatch.setattr(setup, "DENO", "deno==9.9.9")
    monkeypatch.setattr(setup, "FFMPEG_WHEEL", "imageio-ffmpeg==9.9")
    assert setup.outdated(have, setup.wanted(src)) == ["deno", "ffmpeg"]


def test_commands_install_every_tool_into_our_folder(tmp_path: Path):
    steps = setup.commands("uv", tmp_path, [*setup.TOOLS, "deno", "ffmpeg"])
    installs = [step.command[-1] for step in steps if step.part in setup.TOOLS]
    assert installs == [str(tmp_path / "tools" / t) for t in setup.TOOLS]
    assert setup.DENO in steps[-2].command
    assert steps[-1].what == "Fetching ffmpeg"
    assert [step.part for step in setup.commands("uv", tmp_path, ["vocals"])] == ["vocals"]


def test_a_failed_step_keeps_the_finished_parts(monkeypatch, tmp_path: Path):
    bundle = sources(tmp_path / "bundle" / "src").parent
    monkeypatch.setattr(setup, "data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(setup, "bundle_dir", lambda: bundle)
    monkeypatch.setattr(setup, "uv_binary", lambda: "uv")
    setup.save(setup.Installed("0.0.1"))
    ran = []

    def run_step(step, env, on_status):
        if step.part == "accent":
            raise RuntimeError("Installing accent failed: offline")
        ran.append(step.part)

    monkeypatch.setattr(setup, "run_step", run_step)
    with pytest.raises(RuntimeError):
        setup.run_setup(lambda status: None)
    assert ran == ["transcribe", "vocals"]
    assert setup.installed().version == "0.0.1"  # still an update to finish
    monkeypatch.setattr(setup, "run_step", lambda step, env, on_status: ran.append(step.part))
    setup.run_setup(lambda status: None)
    assert ran == ["transcribe", "vocals", "accent", "translate", "deno", "ffmpeg"]
    assert setup.installed() == setup.Installed(setup.__version__, setup.wanted(bundle / "src"))
    ran.clear()
    setup.run_setup(lambda status: None)
    assert ran == []


def test_an_update_failure_says_the_tools_must_be_updated():
    assert "must be updated" in setup.failure(setup.Need.UPDATE, "offline")
    assert "“Set up”" in setup.failure(setup.Need.FIRST_START, "offline")


def test_tool_env_puts_our_bin_first(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(setup, "data_dir", lambda: tmp_path)
    env = setup.tool_env({"PATH": "/usr/bin"})
    assert env["PATH"].split(setup.os.pathsep)[0] == str(tmp_path / "bin")
    assert env["UV_TOOL_BIN_DIR"] == str(tmp_path / "bin")


def test_install_ffmpeg_copies_an_executable(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(setup, "data_dir", lambda: tmp_path)
    src = tmp_path / "ffmpeg-macos-aarch64-v9.0"
    src.write_bytes(b"bin")
    target = setup.install_ffmpeg(str(src))
    assert target.name == f"ffmpeg{setup.EXE}" and target.read_bytes() == b"bin"


def test_translator_uses_ollama_only_when_ready():
    assert pipeline.translator(ollama.Status.READY) == "llm"
    for state in (ollama.Status.NO_MODEL, ollama.Status.NOT_STARTED, ollama.Status.NOT_INSTALLED):
        assert pipeline.translator(state) == "nllb"


def test_plan_passes_the_translator():
    steps = pipeline.plan(pipeline.Options("URL", "speech", "de"), "nllb")
    assert steps[1][1][-2:] == ["--translator", "nllb"]
