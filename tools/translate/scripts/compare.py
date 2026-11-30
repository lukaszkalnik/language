"""Compare translate's backends on real transcripts: NLLB against Ollama (task 0009).

Not shipped; run by hand from the repository's root, one model process at a time:

    uv run python tools/translate/scripts/compare.py add sv-ekot URL --language sv --kind speech --end 2:00
    uv run python tools/translate/scripts/compare.py run --to en de
    uv run python tools/translate/scripts/compare.py page     # blind side by side, to pick the better one
    uv run python tools/translate/scripts/compare.py report   # a table per language pair

Everything lives in docs/tasks/0009/: items/<id>/ holds source.txt (the transcript as the
window shows it), meta.json, the outputs <backend>.<target>.txt and, where someone wrote one,
the reference ref.<target>.txt; runs.json holds time, memory and failures per output;
picks.json the choices copied from the page.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections import Counter
from dataclasses import dataclass
from enum import Enum
from functools import cache
from itertools import product, zip_longest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "docs" / "tasks" / "0009"
BACKENDS = ("nllb", "llm")
OLLAMA = os.environ.get("OLLAMA_HOST", "127.0.0.1:11434")
MODEL = "gemma4:12b"
PICKS = {"A": "the first", "B": "the second", "same": "as good", "bad": "both bad"}


class Kind(Enum):
    SPEECH = "speech"
    SONG = "song"


@dataclass(frozen=True)
class Item:
    id: str
    language: str
    kind: Kind
    title: str
    folder: Path

    def text(self, name: str) -> str | None:
        path = self.folder / name
        return path.read_text(encoding="utf-8") if path.is_file() else None


def items() -> list[Item]:
    found = []
    for meta in sorted((DATA / "items").glob("*/meta.json")):
        m = json.loads(meta.read_text(encoding="utf-8"))
        found.append(Item(meta.parent.name, m["language"], Kind(m["kind"]), m.get("title", ""), meta.parent))
    return found


@cache
def command(tool: str) -> str:
    """The tool's executable in its environment, so each run is one process whose memory we see."""
    code = f"import shutil; print(shutil.which({tool!r}))"
    out = subprocess.run(["uv", "run", "--package", tool, "python", "-c", code], cwd=ROOT,
                         capture_output=True, text=True, check=True)
    return out.stdout.strip()


def run_tool(tool: str, args: list[str]) -> tuple[str, float, int]:
    """Run a tool (its progress shows on stderr); its stdout, the seconds and its peak memory in bytes."""
    with tempfile.TemporaryFile() as out:
        began = time.monotonic()
        proc = subprocess.Popen([command(tool), *args], stdin=subprocess.DEVNULL, stdout=out)
        peak = 0
        while True:  # sampled: RSS leaves out what PyTorch keeps in Metal (MPS) memory
            pid, status, usage = os.wait4(proc.pid, os.WNOHANG)
            if pid:
                break
            peak = max(peak, footprint(proc.pid))
            time.sleep(1)
        proc.returncode = os.waitstatus_to_exitcode(status)
        seconds = time.monotonic() - began
        if proc.returncode:
            raise RuntimeError(f"{tool} {' '.join(args)} failed ({proc.returncode})")
        out.seek(0)
        text = out.read().decode("utf-8")
    rss = usage.ru_maxrss if sys.platform == "darwin" else usage.ru_maxrss * 1024
    return text, seconds, max(peak, rss)


def ollama(path: str, body: dict | None = None) -> dict:
    url = (OLLAMA if OLLAMA.startswith("http") else f"http://{OLLAMA}") + path
    data = json.dumps(body).encode() if body is not None else None
    with urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=30) as resp:
        return json.loads(resp.read().splitlines()[-1] or b"{}")


def footprint(pid: int) -> int:
    """A process's peak physical footprint in bytes (as Activity Monitor counts memory, GPU included).

    macOS only; 0 elsewhere or when the process is gone.
    """
    try:
        out = subprocess.run(["footprint", "-p", str(pid)], capture_output=True, text=True, check=False).stdout
    except OSError:
        return 0
    units = {"B": 1, "KB": 2**10, "MB": 2**20, "GB": 2**30}
    for line in out.splitlines():
        name, _, value = line.strip().partition(": ")
        if name == "phys_footprint_peak" and len(value.split()) == 2:
            number, unit = value.split()
            return int(float(number) * units.get(unit, 1))
    return 0


def ollama_memory() -> int:
    """Memory of Ollama's model runner in bytes (/api/ps leaves out most of it; translate is small).

    The weights are a mapped file: resident, but outside the footprint, so the larger of the two.
    """
    found = subprocess.run(["pgrep", "-f", "llama-server|ollama runner"], capture_output=True, text=True, check=False)
    sizes = [0]
    for pid in found.stdout.split():
        rss = subprocess.run(["ps", "-o", "rss=", "-p", pid], capture_output=True, text=True, check=False).stdout
        sizes += [footprint(int(pid)), int(rss.strip() or 0) * 1024]
    return max(sizes)


def add(args: argparse.Namespace) -> None:
    """Transcribe an input as the window does and keep the transcript as a new item."""
    rng = [*(["--start", args.start] if args.start else []), *(["--end", args.end] if args.end else [])]
    lang = ["--language", args.language]
    if args.kind == "song":
        with tempfile.TemporaryDirectory() as tmp:
            vocals = str(Path(tmp) / "vocals.wav")
            run_tool("vocals", [args.input, *rng, "-o", vocals])
            transcript = run_tool("transcribe", [vocals, "--mode", "song", *lang])[0]
    else:
        transcript = run_tool("transcribe", [args.input, *rng, "--mode", "speech", *lang])[0]
    folder = DATA / "items" / args.id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "source.txt").write_text(transcript, encoding="utf-8")
    meta = {"language": args.language, "kind": args.kind, "title": args.title or args.id,
            "input": args.input, "start": args.start, "end": args.end}
    (folder / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(transcript)


def translate_one(item: Item, target: str, backend: str) -> dict:
    """Translate an item's transcript as the window does; the run's record for runs.json."""
    args = [str(item.folder / "source.txt"), "--to", target, "--from", item.language,
            "--only-translation", "--translator", backend]
    text, seconds, peak = run_tool("translate", args)
    if backend == "llm":
        peak = ollama_memory()
    (item.folder / f"{backend}.{target}.txt").write_text(text, encoding="utf-8")
    return {"seconds": round(seconds, 1), "peak_mb": round(peak / 2**20),
            "failures": failures(item.text("source.txt") or "", text)}


def run(args: argparse.Namespace) -> None:
    """Every item into every target, all with NLLB first, then all with Ollama: one model at a time."""
    path = DATA / "runs.json"
    runs = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    targets: list[str] = args.to
    for backend in BACKENDS:
        for item, target in product(items(), targets):
            key = f"{item.id}/{target}/{backend}"
            if target == item.language or (args.only and item.id not in args.only) or (key in runs and not args.again):
                continue
            print(f"== {key}", file=sys.stderr, flush=True)
            runs[key] = translate_one(item, target, backend)
            path.write_text(json.dumps(runs, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        if backend == "llm":
            ollama("/api/generate", {"model": MODEL, "keep_alive": 0})  # free its memory


def failures(source: str, output: str) -> dict[str, int]:
    """Lines that look wrong, counted by kind, to be looked at by hand.

    missing: a line without translation; short: a line of 8 words or more translated with
    under 70 % of its words (a sentence left out); long: far longer than its source (an added
    comment, or a model repeating itself); repeats: the same word four times in a row, not in
    the source; lines: the output's line count differs from the source's.
    """
    src, out = source.splitlines(), output.splitlines()
    found: Counter[str] = Counter()
    if len(src) != len(out):
        found["lines"] += 1
    for s, o in zip(src, out, strict=False):
        words, translated = len(s.split()), len(o.split())
        if s.strip() and not o.strip():
            found["missing"] += 1
        elif words >= 8 and translated < 0.7 * words:
            found["short"] += 1
        elif translated > 2.5 * words + 4:
            found["long"] += 1
        if repeats(o) and not repeats(s):
            found["repeats"] += 1
    return dict(found)


def repeats(line: str, times: int = 4) -> bool:
    words = [w.strip(".,!?;:").lower() for w in line.split()]
    return any(len(set(words[i:i + times])) == 1 for i in range(len(words) - times + 1))


def chrf(hypotheses: list[str], references: list[str], order: int = 6, beta: float = 2.0) -> float:
    """chrF (Popović 2015, as sacreBLEU computes it: whitespace removed), 0-100, over all pairs."""
    match, hyp, ref = [0] * order, [0] * order, [0] * order
    for h, r in zip(hypotheses, references, strict=True):
        h, r = "".join(h.split()), "".join(r.split())
        for n in range(1, order + 1):
            hc = Counter(h[i:i + n] for i in range(len(h) - n + 1))
            rc = Counter(r[i:i + n] for i in range(len(r) - n + 1))
            match[n - 1] += sum((hc & rc).values())
            hyp[n - 1] += hc.total()
            ref[n - 1] += rc.total()
    orders = [n for n in range(order) if hyp[n] and ref[n]]
    if not orders:
        return 0.0
    precision = sum(match[n] / hyp[n] for n in orders) / len(orders)
    recall = sum(match[n] / ref[n] for n in orders) / len(orders)
    if not precision + recall:
        return 0.0
    return 100 * (1 + beta**2) * precision * recall / (beta**2 * precision + recall)


def blind_order(item_id: str, target: str) -> tuple[str, str]:
    """Which backend is shown first (A) and second (B): fixed per item and target, but mixed."""
    first = hashlib.sha256(f"{item_id}/{target}".encode()).digest()[0] % 2
    return (BACKENDS[first], BACKENDS[1 - first])


def pair_html(item: Item, target: str) -> str:
    a, b = (item.text(f"{backend}.{target}.txt") or "" for backend in blind_order(item.id, target))
    rows = "".join(
        f"<tr><td>{html.escape(s)}</td><td>{html.escape(x)}</td><td>{html.escape(y)}</td></tr>"
        for s, x, y in zip_longest((item.text("source.txt") or "").splitlines(), a.splitlines(),
                                   b.splitlines(), fillvalue=""))
    key = f"{item.id}/{target}"
    choices = "".join(f'<label><input type="radio" name="{key}" value="{v}"> {html.escape(t)}</label> '
                      for v, t in PICKS.items())
    return (f'<section><h2>{html.escape(item.title)} ({item.language} → {target}, {item.kind.value})</h2>'
            f'<p class="pick">Better: {choices}</p><table><tr><th>Source</th><th>First</th><th>Second</th></tr>'
            f"{rows}</table></section>")


PAGE = """<!doctype html><meta charset="utf-8"><title>NLLB or Ollama</title>
<style>body{{font:15px system-ui;margin:2em}}table{{border-collapse:collapse;width:100%}}
td,th{{border-top:1px solid #ccc;padding:3px 8px;vertical-align:top;width:33%;text-align:left}}
section{{margin-bottom:3em}}.pick{{background:#eef;padding:6px}}textarea{{width:100%;height:8em}}</style>
<h1>Which translation is better?</h1><p>For each text pick the better translation; the choices are
kept in this browser. At the end, copy the box into docs/tasks/0009/picks.json.</p>
{sections}<h2>Choices</h2><textarea id="out" readonly></textarea>
<script>
const saved = JSON.parse(localStorage.getItem("picks") || "{{}}");
for (const [k, v] of Object.entries(saved)) {{
  const el = document.querySelector(`input[name="${{CSS.escape(k)}}"][value="${{v}}"]`); if (el) el.checked = true; }}
const show = () => document.getElementById("out").value = JSON.stringify(saved, null, 1);
document.addEventListener("change", e => {{ saved[e.target.name] = e.target.value;
  localStorage.setItem("picks", JSON.stringify(saved)); show(); }});
show();
</script>
"""


def page(args: argparse.Namespace) -> None:
    sections = [pair_html(item, target) for item in items() for target in args.to
                if all(item.text(f"{b}.{target}.txt") is not None for b in BACKENDS)]
    (DATA / "compare.html").write_text(PAGE.format(sections="\n".join(sections)), encoding="utf-8")
    print(f"{len(sections)} comparisons in {DATA / 'compare.html'}", file=sys.stderr)


def tally(pairs: list[tuple[Item, str]], runs: dict, picks: dict) -> dict[str, str]:
    """One table row: the numbers for these items in one language pair."""
    row: dict[str, str] = {"texts": str(len(pairs))}
    won: Counter[str] = Counter()
    for item, target in pairs:
        pick = picks.get(f"{item.id}/{target}")
        order = blind_order(item.id, target)
        won[{"A": order[0], "B": order[1]}.get(pick or "", pick or "unpicked")] += 1
    row["picked NLLB / Ollama / same / both bad"] = " / ".join(str(won[k]) for k in ("nllb", "llm", "same", "bad"))
    refs = [(item, target) for item, target in pairs if item.text(f"ref.{target}.txt")]
    for backend in BACKENDS:
        name = "NLLB" if backend == "nllb" else "Ollama"
        if refs:
            hyps = [i.text(f"{backend}.{t}.txt") or "" for i, t in refs]
            row[f"chrF {name}"] = f"{chrf(hyps, [i.text(f'ref.{t}.txt') or '' for i, t in refs]):.1f} ({len(refs)})"
        records = [runs[f"{i.id}/{t}/{backend}"] for i, t in pairs if f"{i.id}/{t}/{backend}" in runs]
        row[f"s {name}"] = f"{sum(r['seconds'] for r in records) / max(1, len(records)):.0f}"
        row[f"MB {name}"] = str(max((r["peak_mb"] for r in records), default=0))
        bad = Counter[str]()  # checked again here, so a new check covers earlier runs too
        for i, t in pairs:
            bad.update(failures(i.text("source.txt") or "", i.text(f"{backend}.{t}.txt") or ""))
        row[f"failures {name}"] = ", ".join(f"{k} {v}" for k, v in sorted(bad.items())) or "-"
    return row


def report(args: argparse.Namespace) -> None:
    """A Markdown table, one row per language pair."""
    def load(name: str) -> dict:
        path = DATA / name
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}

    runs, picks = load("runs.json"), load("picks.json")
    groups: dict[str, list[tuple[Item, str]]] = {}
    for item in items():
        for target in args.to:
            if f"{item.id}/{target}/nllb" in runs:
                groups.setdefault(f"{item.language} → {target}", []).append((item, target))
    rows = {pair: tally(pairs, runs, picks) for pair, pairs in sorted(groups.items())}
    columns = sorted({c for row in rows.values() for c in row}, key=lambda c: next(
        i for row in rows.values() for i, k in enumerate(row) if k == c))
    print("| pair | " + " | ".join(columns) + " |")
    print("|---" * (len(columns) + 1) + "|")
    for pair, row in rows.items():
        print(f"| {pair} | " + " | ".join(row.get(c, "") for c in columns) + " |")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(required=True)
    p = sub.add_parser("add", help="transcribe an input as the window does and keep it as an item")
    p.add_argument("id")
    p.add_argument("input", help="a URL or a file")
    p.add_argument("--language", required=True)
    p.add_argument("--kind", choices=[k.value for k in Kind], required=True)
    p.add_argument("--title")
    p.add_argument("--start")
    p.add_argument("--end")
    p.set_defaults(func=add)
    for name, func, text in (("run", run, "translate every item with both backends"),
                             ("page", page, "write the blind side-by-side page"),
                             ("report", report, "print the table")):
        p = sub.add_parser(name, help=text)
        p.add_argument("--to", nargs="+", default=["en", "de"])
        p.set_defaults(func=func)
        if name == "run":
            p.add_argument("--again", action="store_true", help="translate again what is translated already")
            p.add_argument("--only", nargs="+", metavar="ID", help="only these items")
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
