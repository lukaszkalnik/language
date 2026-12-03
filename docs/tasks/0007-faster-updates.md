# 0007 Faster and clearer updates

Status: done

## Problem
After an update the app runs its setup again (`setup.needed()` compares the version in
`installed.json` with the app's). That is mostly reuse already: Python stays, PyTorch and the
other large dependencies come from uv's cache, Deno and ffmpeg too, and models are never
touched; only our own packages are reinstalled (`--reinstall-package` for each tool and
`ingest`). It takes a few minutes. But:

- **The window shows the first-start welcome** (`app.py`, `setup.INTRO`): "Before the first
  use", "about 2–3 GB", "10–30 minutes", and waits for **Set up**. For an update that is wrong
  and alarming.
- **Every tool is reinstalled**, even when its sources did not change between versions.
- **Fast updates depend on uv's cache** in its default place (`~/Library/Caches/uv`,
  `%LOCALAPPDATA%\uv\cache`). If the user or a disk-cleaning app empties it, the next update
  downloads the 2–3 GB again.

## Proposal
- An update gets its own short screen and starts on its own: "Updating the tools for version
  X (a few minutes; nothing large is downloaded again)", with the same progress line as setup.
  The first-start welcome stays for the first start only (no `installed.json`).
- Setup remembers a fingerprint of each tool's sources (its files and those of `ingest`, plus
  the lock entries it depends on) in `installed.json` and reinstalls only the tools whose
  fingerprint changed; Deno and ffmpeg only when their pinned versions changed. An update that
  changes only the window then needs no install step at all.

## Details
- Files: `tools/gui/src/gui/setup.py` (marker contents, `needed()`, `commands()`),
  `tools/gui/src/gui/app.py` (update screen), unit tests for which steps run for a given old
  marker.
- Old markers hold only `{"version": ...}`: treat them as "reinstall everything" once.
- Decided: uv's cache stays in its default place. Moving it under the app's folder would make
  the first update after the move download everything again, grow the app's folder by several
  GB and duplicate the cache of anyone who uses uv themselves; a cleaned cache only costs one
  full download.
- Decided: a failed update says so clearly ("The tools must be updated before Language can be
  used") and keeps the window on the update screen with an **Update** button. Every finished
  part is saved in the marker at once and the version last, so the next try repeats only the
  rest (a failed first setup likewise keeps the welcome and its finished parts).
- `uv tool install` from a path resolves from the `pyproject.toml` files, not `uv.lock`, so the
  fingerprint covers the tool's files, `ingest`'s, the root `pyproject.toml` and the Python
  version (tests left out); Deno's is its pin and the Python version, ffmpeg's its wheel pin.
- `RELEASE_NOTES.md` and the changelog's "after updating" line change accordingly.

## Done when
Updating from the previous release on a Mac shows the update screen, starts by itself and
finishes in under a minute when only the window changed; a version that changes one tool
reinstalls only that tool; a first start still shows the welcome. Unit tests cover the step
selection.

## Result
Built as described. Checked with the real `run_setup` (real uv, a scratch data folder, sources
staged like `build.py` does): first setup 6 s from uv's cache, a version that changes only the
window 0.1 s with no install step, a change to vocals reinstalled only vocals, and all four
tools started afterwards; the window opened in the update state showed the update screen,
started by itself and ended ready to run.

Checked later with the packaged macOS app (test builds with raised version numbers, a scratch
home folder set up by 0.4.1's setup code, uv's cache full): from 0.4.1 the update started by
itself and reinstalled every tool in 2.6 s; a version that changes only the window took 0.8 s
with no install step; a change to vocals reinstalled only vocals (0.7 s). With the connection
cut the window showed the failure and an enabled **Update**, the marker kept the old version,
and starting the app again finished the update. The **Update** button itself was only pressed
from code, in the window run from source: the retry finished. Not checked: an empty uv cache,
a transcription after the update, replacing the app in `/Applications`, Windows.
