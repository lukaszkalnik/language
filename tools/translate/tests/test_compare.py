"""The backend comparison script (scripts/compare.py, task 0009): its measures, not its runs."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "compare.py"
spec = importlib.util.spec_from_file_location("compare", SCRIPT)
assert spec and spec.loader
compare = importlib.util.module_from_spec(spec)
sys.modules["compare"] = compare  # dataclasses look their module up
spec.loader.exec_module(compare)


def test_chrf_is_100_for_the_same_text_and_0_for_nothing_in_common():
    assert compare.chrf(["the cat sat"], ["the cat sat"]) == pytest.approx(100)
    assert compare.chrf(["xyz"], ["abc"]) == 0


def test_chrf_ignores_whitespace_and_rewards_closer_text():
    assert compare.chrf(["thecat sat"], ["the cat sat"]) == pytest.approx(100)
    close = compare.chrf(["the cat sat down"], ["the cat sat on the mat"])
    far = compare.chrf(["a dog ran"], ["the cat sat on the mat"])
    assert 0 < far < close < 100


def test_failures_counts_missing_long_repeating_lines_and_a_wrong_line_count():
    source = "Hej då\nJag vet\nDet är bra\n"
    output = "Bye\n\nIt is good good good good\nextra\n"
    assert compare.failures(source, output) == {"lines": 1, "missing": 1, "repeats": 1}
    long = "This is the translation. Note: the speaker seems to refer to an earlier conversation here."
    assert compare.failures("Hej då", long) == {"long": 1}
    left_out = "Hej, jag heter Marta. Jag kommer från en liten stad nära Białystok."
    assert compare.failures(left_out, "Hi, my name is Marta.") == {"short": 1}


def test_repeats_in_the_source_are_not_failures():
    assert compare.failures("la la la la", "la la la la") == {}


def test_blind_order_is_stable_and_mixed():
    orders = {compare.blind_order(f"item{i}", "en") for i in range(20)}
    assert orders == {("nllb", "llm"), ("llm", "nllb")}
    assert compare.blind_order("x", "de") == compare.blind_order("x", "de")


def test_report_unblinds_the_picks(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(compare, "DATA", tmp_path)
    folder = tmp_path / "items" / "sv-1"
    folder.mkdir(parents=True)
    (folder / "meta.json").write_text(json.dumps({"language": "sv", "kind": "speech"}), encoding="utf-8")
    for backend in compare.BACKENDS:
        (folder / f"{backend}.en.txt").write_text("Hello\n", encoding="utf-8")
    (folder / "ref.en.txt").write_text("Hello\n", encoding="utf-8")
    record = {"seconds": 3, "peak_mb": 100, "failures": {}}
    runs = {f"sv-1/en/{b}": record for b in compare.BACKENDS}
    (tmp_path / "runs.json").write_text(json.dumps(runs), encoding="utf-8")
    first = compare.blind_order("sv-1", "en")[0]
    (tmp_path / "picks.json").write_text(json.dumps({"sv-1/en": "A"}), encoding="utf-8")

    compare.main(["report", "--to", "en"])
    row = capsys.readouterr().out.splitlines()[2]
    assert row.startswith("| sv → en | 1 | " + ("1 / 0" if first == "nllb" else "0 / 1"))
    assert "100.0 (1)" in row
