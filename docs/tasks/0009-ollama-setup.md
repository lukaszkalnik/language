# 0009 Ollama installed from the window

Status: done

## Problem
The window translates with Ollama (gemma4:12b) when it can, and otherwise falls back to NLLB.
The window's tip says Ollama translates better, but that has never been measured here: it is
the general expectation for an LLM that sees the whole text, against a model that translates
sentence by sentence (and transcripts are full of fragments split across lines), while NLLB
covers more rare languages, is faster and needs far less memory. Since b5ca532 it starts an Ollama that is installed but not
running. When Ollama or its model is missing, though, all it does is show a tip with a URL and
an `ollama pull` command. People using the packaged app should not need a terminal or a second
installer to get the better translations, and they should be asked before their first
translation, not told afterwards that it could have been better.

## Proposal
Two parts, in this order: measure, then offer.

**1. Measure whether Ollama is better, and for which languages.** Translate the same real
transcripts with both backends and compare them (see Details). The result decides which
languages the window suggests Ollama for (`OLLAMA_BETTER` in `ollama.py`: source languages,
or source–target pairs if that is what the results show). If Ollama is not clearly better for
any language worth mentioning, the offer below is dropped and only the tip's wording is
corrected.

**2. Ask before the first translation.** When the user presses **Translate**, or starts a run
with "also right after each run" ticked, while Ollama cannot translate and the source language
is in `OLLAMA_BETTER`, the window asks first, once:

> Better translations with Ollama: it runs on this computer and needs a one-time download of
> about N GB (Ollama and its model). It needs about 10 GB of free memory while translating.
>
> **Get Ollama** · **Translate offline now**

- **Get Ollama** installs what is missing (the command, the model, or both), with progress on
  the progress bar and Stop to cancel; Ollama resumes a cancelled model download next time.
  It installs into the app's own data folder (like the tools in first-run setup), without
  admin rights and without touching an Ollama the user installs elsewhere. Then it translates.
  With "also right after each run", the question comes before the run starts, so the
  transcription does not wait for an answer and the download does not compete with it.
- **Translate offline now** translates with NLLB and remembers the choice: the window does not
  ask again. The note above the transcript keeps a short "Better translations: get Ollama"
  link so the choice can be changed later.
- A source language outside `OLLAMA_BETTER` is translated with NLLB without asking.
- Nothing is downloaded without the click. Below 16 GB of memory, the question says that
  Ollama will be slow or fail there and makes **Translate offline now** the default button.
- First-run setup mentions the option in its intro (replacing "not needed if you use Ollama")
  but does not install it: the download is large and only needed for translation.

## Details
- **The measurement** (`tools/translate/scripts/compare.py`, not shipped; run by hand, one
  model process at a time):
  - Material: 5–10 real transcripts from the window per source language, speech and songs,
    in Swedish, Polish, German, French, English and one rare language (Breton goes through its
    own model, so take e.g. Welsh or Basque). Not FLORES or another benchmark: NLLB was
    developed against FLORES, and its clean sentences are unlike transcript fragments.
  - Each transcript is translated by both backends into English and German (and Polish where
    the user can judge it): `translate --translator nllb` and `--translator llm`.
  - References: the user writes or corrects a reference translation for a few transcripts in
    languages they know; chrF (computed in the script, no extra library) is reported against
    those. For all of them the script writes a side-by-side HTML page (source, NLLB, Ollama,
    no labels, order shuffled per item) for the user to pick the better one, which counts more
    than the score.
  - Also recorded: time per transcript and peak memory for both backends, and failures (an
    LLM adding comments or leaving text out, NLLB repeating itself on short fragments).
  - Result written to this task file: a table per language pair, the decision for
    `OLLAMA_BETTER`, and the raw outputs kept under `docs/tasks/0009/` (small text files).
- **The remembered choice**: `settings.json` key `translator`, an `Enum` (`ASK`, `OLLAMA`,
  `OFFLINE`; missing means `ASK`). `OLLAMA` with Ollama gone again (uninstalled, model
  deleted) asks again instead of failing.
- **Model download**: Ollama's HTTP API `POST /api/pull` with `{"model": "gemma4:12b",
  "stream": true}` streams JSON lines with `status`, `total` and `completed`, enough for the
  progress bar; no `ollama` command is needed. Cancelling closes the connection; Ollama keeps
  the downloaded layers and resumes. Check the model's size at implementation time and show it
  before the click.
- **Installing Ollama** (`ollama.py`, the window's standard library only):
  - macOS: the stand-alone build from Ollama's GitHub releases (`ollama-darwin.tgz`: the
    `ollama` command and its libraries, no menu-bar app), unpacked into
    `<data folder>/ollama/`. Checked against the release's `sha256sum.txt` before unpacking;
    the version is pinned in the source like `DENO`, and updated deliberately.
  - Windows: the matching `ollama-windows-amd64.zip` (or `-arm64`), the same way.
  - Linux: `ollama-linux-amd64.tgz` (or `-arm64`), the same way.
  - `ollama.binary()` also looks in that folder (after PATH and the usual places, so a
    user's own Ollama wins). The server started from there uses the default models folder
    (`~/.ollama/models`), so a later own install of Ollama finds the model already there.
- **Decided: the stand-alone command only**, not the Ollama app with its menu-bar icon. It
  stays invisible, needs no move to Applications, does not start at login, and stops with the
  window.
- **Memory**: gemma4:12b needs roughly 8–10 GB of RAM while it translates. Below 16 GB of
  memory the offer says so and suggests staying with NLLB; transcription is finished before
  translation starts, so Whisper and the LLM never run at the same time.
- **Decided: ask before translating**, not after NLLB has translated: the user decides
  once, before waiting for a translation, and is not shown a worse one first.
- **Disk**: check the free space on the models folder's volume before downloading and refuse
  with a clear message if it is short.
- **Files**: `tools/gui/src/gui/ollama.py` (install, pull with progress), `pipeline.py` (a
  step that pulls), `settings.py` (the choice), `app.py` (`App` is at its size limits, so the
  question dialog and the note's link go into their own widget module, like `selector.py`),
  `setup.py` (intro text), the tip's wording in `ollama.py`, CHANGELOG.
- **Open question**: does the packaged app's code signing (task 0003, parked) matter for running a downloaded
    `ollama` binary? macOS quarantines files only when they are downloaded by a browser, so a
    download over `urllib` should run; check on a clean Mac.

## Measurement

Material in [0009/](0009/): 14 transcripts made as the window makes them (7 Swedish: 4 speech,
3 songs; French and English songs; Welsh, Basque, Polish, German and English speech), each
translated into en, de and pl with both backends by `tools/translate/scripts/compare.py` on
the 16 GB Mac: 38 pairs, shown blind in `0009/compare.html`.

The picks in `0009/picks.json` are Claude's (asked for by the user, who may overrule them on
the page); no references were written, so there is no chrF column. `s`: mean seconds per
transcript; `MB`: peak memory (NLLB: the translate process, Metal memory included;
Ollama: its model runner, the mapped weights included); failures: lines flagged by the
automatic checks (into Polish both get "short" often, since Polish needs fewer words).

| pair | texts | picked NLLB / Ollama / same / both bad | s NLLB | MB NLLB | failures NLLB | s Ollama | MB Ollama | failures Ollama |
|---|---|---|---|---|---|---|---|---|
| cy → de | 1 | 0 / 1 / 0 / 0 | 28 | 4787 | - | 86 | 8461 | - |
| cy → en | 1 | 0 / 1 / 0 / 0 | 29 | 4798 | - | 73 | 8463 | - |
| cy → pl | 1 | 0 / 1 / 0 / 0 | 26 | 4791 | short 1 | 88 | 8461 | - |
| de → en | 1 | 0 / 1 / 0 / 0 | 20 | 3788 | short 1 | 26 | 8491 | - |
| de → pl | 1 | 0 / 1 / 0 / 0 | 22 | 3798 | short 2 | 39 | 8460 | - |
| en → de | 2 | 0 / 2 / 0 / 0 | 80 | 4790 | - | 95 | 8642 | - |
| en → pl | 2 | 0 / 2 / 0 / 0 | 89 | 4795 | short 8 | 104 | 8464 | short 7 |
| eu → de | 1 | 0 / 1 / 0 / 0 | 26 | 4788 | - | 64 | 8462 | - |
| eu → en | 1 | 0 / 1 / 0 / 0 | 57 | 4797 | long 1 | 57 | 8462 | - |
| eu → pl | 1 | 0 / 1 / 0 / 0 | 26 | 4787 | - | 128 | 8465 | - |
| fr → de | 1 | 0 / 1 / 0 / 0 | 45 | 3723 | - | 70 | 8449 | - |
| fr → en | 1 | 0 / 1 / 0 / 0 | 57 | 3675 | - | 56 | 8449 | - |
| fr → pl | 1 | 0 / 1 / 0 / 0 | 45 | 3723 | - | 73 | 8449 | - |
| pl → de | 1 | 0 / 1 / 0 / 0 | 29 | 4789 | - | 61 | 9235 | - |
| pl → en | 1 | 0 / 1 / 0 / 0 | 26 | 4779 | - | 49 | 8679 | - |
| sv → de | 7 | 0 / 7 / 0 / 0 | 26 | 3780 | short 1 | 49 | 8452 | - |
| sv → en | 7 | 0 / 7 / 0 / 0 | 27 | 3773 | long 1, short 2 | 39 | 8449 | short 1 |
| sv → pl | 7 | 0 / 7 / 0 / 0 | 27 | 3780 | short 10 | 56 | 8450 | short 4 |

**Ollama was better in all 38 pairs.** NLLB's losses are mostly not wording but content:
- It leaves sentences out of a paragraph: the German speaker's first sentence, the Polish
  speaker's "Nazywa się Supraśl…", "Det tycker jag är en vinst" in the podcast, half of the
  easy-Swedish dialogue into Polish.
- It invents text on short song lines: Håkan Hellström's "Göteborg" became "This Regulation
  shall enter into force on the twentieth day following that of its publication in the
  Official Journal of the European Union."
- It gets names, set phrases and meaning wrong where the LLM does not: Białystok → "Belarus",
  Södertörn → "the South Tower", "hårresande" → "hair travel", "huissier" → "police officer",
  "Herr Mannelig" → "Mr. Manly", "nettoutvandring" → "Netto-Einwanderung"; it mixes formal
  "Sie" into German lyrics.
- Ollama's own faults: it smooths an unclear Basque transcript into plausible invented
  sentences ("today is my birthday … many gifts"), where NLLB's nonsense at least looks
  wrong; Welsh is weak in both (Ollama: "reader" for broadcaster, "the language of the
  Choir"/"Elfen"); into Polish it leaves Swedish party names untranslated; "friade" (proposed)
  became "freed".

Cost: Ollama needs about 8.5–9.2 GB while it translates against NLLB's 3.7–4.8 GB, and takes
1.5–3 times as long (40–130 s against 20–30 s per transcript of 1–3 minutes).

**Decision:** Ollama is better for every source language NLLB covers, the rare ones too
(Welsh, Basque: worse in both, still better with Ollama). So `OLLAMA_BETTER` is not a list:
the window asks before the first translation whatever the source language, and the
"source language outside `OLLAMA_BETTER`" case in the Proposal falls away. The tip's
"Ollama translates better" stays.

## Result

Built as proposed, without `OLLAMA_BETTER` (see Measurement): the window asks before every
first translation while Ollama cannot translate, whatever the source language.

- `settings.py`: `Translator` (`ASK`, `OLLAMA`, `OFFLINE`) under `translator`.
- `ollama_get.py` (its own module: `ollama.py` and `pipeline.py` were at the function limit):
  installs Ollama v0.40.19 (`ollama-darwin.tgz` 189 MB, unpacked 616 MB; Windows and Linux
  archives 0.4–1.7 GB) into `<data folder>/ollama/`, with `sha256sum.txt` pinned by its own
  hash and the archive checked against it; pulls gemma4:12b (8.0 GB) through `/api/pull`;
  checks free disk space first. Linux archives are `.tar.zst` now, unpacked with `tar --zstd`
  (Python's tarfile reads zstd only from 3.14).
- `ollama.py`: `binary()` looks in the data folder last; `quick_status()` decides without
  starting a server; `offer()` says when to ask and what (default "Translate offline now"
  below 16 GB of memory).
- `offer.py`: the question and the note's link. `pipeline.py`: the step "Getting Ollama"
  between transcribing and translating, and before Translate.
- To make room, `languages.py`, `resulttext.py` and `info.py` were split off `pipeline.py`,
  which is now within the limits (its baseline entry is gone).

Found in the real run on the Mac (16 GB) and fixed:
- python.org's Python has no certificate authorities until its "Install Certificates" script
  runs, so the download failed; the window now falls back to `/etc/ssl/cert.pem` (uv's Python,
  which the app is built with, finds it anyway).
- A failure or Stop while getting Ollama during a run replaced the finished transcript with
  the error; now the run keeps it, translates offline with a note why (or ends with a note
  that Translate goes on with the download), and the next translation replaces that note.
- Ollama 0.40 keeps manifests in `manifests-v2/ollama.com/`; `model_on_disk()` looked only in
  `manifests/`, so the window offered a download for a model that was there.
- One download failed once with GitHub's "HTTP Error 618: jwt:expired" and worked on the next
  try: transient, and the run fell back to NLLB as it should.

Open question answered for this Mac: the `ollama` command downloaded over `urllib` gets no
quarantine attribute (only `com.apple.provenance`) and runs without a prompt. The window was
run from source; the packaged app (task 0003, unsigned) was not tried.

## Done when
- ✅ The comparison is done and its table and decision are in this file; `OLLAMA_BETTER` follows
  it (or the offer is dropped, see Proposal).
- ✅ Unit tests (no network): progress parsing of `/api/pull` lines, checksum refusal, the
  binary search order including the data folder, when the question is asked (per status,
  language, remembered choice and memory), and that a run with "also right after each run"
  asks before transcribing.
- ✅ A real run on a Mac without Ollama (Homebrew's unlinked, the models folder moved aside): the question comes before the first translation;
  Get Ollama installs it, the model downloads with progress, Stop and a second click resume
  it, the transcript is translated with Ollama, and closing the window stops the server.
  Translate offline now is remembered across restarts, and the note's link brings the offer
  back. An Ollama installed later with Homebrew is preferred and sees the model.
- ✅ The setup intro and CHANGELOG describe it.
