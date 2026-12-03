Paste a YouTube link (or pick a file path), choose **Speech** or **Song**, optionally a time
**Range** and **Accent recognition**, press **Run**; then **Translate** the transcript into any
listed language. Everything runs on your computer.

## Download

- **Mac** (Apple Silicon: M1 or newer): `Language-…-macos-arm64.dmg`
- **Windows** (64-bit): `Language-…-windows-x64.exe`

## Install

**Mac**
1. Open the `.dmg` and drag **Language** onto **Applications**.
2. Open Language from Applications. macOS says it cannot check the app for malware (it is not
   signed with an Apple developer certificate). Click **Done**, then open
   **System Settings → Privacy & Security**, scroll down and click **Open Anyway** next to
   “Language was blocked”. You only need to do this once.

**Windows**
1. Double-click `Language-…-windows-x64.exe`. If Windows shows “Windows protected your PC”, click
   **More info → Run anyway** (the app is not code-signed).
2. Optional: right-click the file → **Pin to Start**, or keep it on the desktop.

## First start

The app installs its tools once (about 2–3 GB, 10–30 minutes, needs internet) — press **Set up**
and wait. Then, the first time you use each feature, its model is downloaded:
transcription 3.1 GB, song vocals 0.3 GB, accent 0.1 GB, offline translation 2.5 GB.
No account or token is needed.

**Updating:** Mac: drag the new **Language** onto Applications and replace the old one; Windows: run
the new `.exe`.
On its first start the window updates its tools by itself, reinstalling only what changed;
your models are kept.

**Better translations (optional):** before your first translation the window asks whether to get
Ollama; **Get Ollama** downloads it and its model (about 8 GB once on a Mac). It needs about 10 GB of
free memory while translating; without it Language translates offline with NLLB, which is simpler
and less accurate.

On Windows everything runs on the processor, so transcription takes about as long as the audio
(or longer); on a Mac it is several times faster.
