import sys
import textwrap
from pathlib import Path

import pytest

from gui import info, languages, ollama, ollama_get, pipeline, resulttext
from gui.pipeline import Options, Runner, StepFailed

# Stands in for the real tools: behaves by tool name, takes no models.
FAKE = textwrap.dedent("""
    import sys
    tool, args = sys.argv[1], sys.argv[2:]
    lang = __import__("os").environ.get("FAKE_LANG", "en")
    if "--info" in args:
        if args[0] == "live":
            print(f"{tool}: error: Live streams and upcoming premieres are not supported", file=sys.stderr)
            sys.exit(1)
        print("IPv6 is not working on this network; using IPv4", file=sys.stderr)
        print('{"type": "youtube", "title": "T", "duration": 212.0}')
    elif tool == "vocals":
        open(args[args.index("-o") + 1], "wb").write(b"RIFF")
        print("Separating... 100%", file=sys.stderr)
    elif tool == "transcribe":
        print("Audio: 2:05", file=sys.stderr)
        if "--language" in args:
            print(f"Language: {args[args.index('--language') + 1]} (set with --language)", file=sys.stderr)
            if __import__("os").environ.get("FAKE_MIXED"):
                print("Warning: other languages may be spoken (detected en 60% at 0:10, 1:30; de 40% at 0:50, "
                      "in 3 window(s)): everything is transcribed as br; without --language each passage "
                      "gets its own language", file=sys.stderr)
        else:
            print(f"Language: {lang} (98%)", file=sys.stderr)
        print("@progress 0.500 Transcribing", file=sys.stderr)
        print("@partial " + __import__("json").dumps("hello\\n"), file=sys.stderr)
        print("@partial " + __import__("json").dumps("world\\n"), file=sys.stderr)
        print("hello world")
    elif tool == "translate":
        source = sys.stdin.read().strip()
        to = args[args.index("--to") + 1]
        src = args[args.index("--from") + 1] if "--from" in args else "?"
        print("@partial " + __import__("json").dumps("[draft]\\n"), file=sys.stderr)
        print(f"[{src}>{to}] " + {"de": "hallo Welt", "pl": "witaj świecie"}.get(to, source))
    elif tool == "accent":
        if not args[0]:
            sys.exit(1)
        print("us  80%")
    elif tool == "broken":
        print("broken: error: no such video", file=sys.stderr)
        sys.exit(1)
""")


@pytest.fixture
def fake(tmp_path: Path):
    script = tmp_path / "fake.py"
    script.write_text(FAKE, encoding="utf-8")
    return lambda tool: [sys.executable, str(script), tool]


def test_plan_speech_with_translation_and_accent():
    steps = pipeline.plan(Options("URL", "speech", "de", True))
    assert [t for t, _ in steps] == ["transcribe", "translate", "accent"]
    assert steps[0][1] == ["URL", "--mode", "speech"]
    assert steps[1][1] == ["-", "--to", "de", "--only-translation", "--translator", "llm"]
    assert steps[2][1] == ["URL"]  # accent keeps its 10-minute cap on the whole video


def test_plan_song_separates_vocals_first():
    steps = pipeline.plan(Options("URL", "song", None, True))
    assert [t for t, _ in steps] == ["vocals", "transcribe", "accent"]
    assert steps[0][1] == ["URL", "-o", "{vocals}"]
    assert steps[1][1] == ["{vocals}", "--mode", "song"]
    assert steps[2][1] == ["{vocals}"]


def test_plan_with_a_range():
    speech = pipeline.plan(Options("URL", "speech", None, True, start=60.0, end=120.0))
    assert speech[0][1] == ["URL", "--start", "60", "--end", "120", "--mode", "speech"]
    assert speech[1][1] == ["URL", "--start", "60", "--end", "120"]
    song = pipeline.plan(Options("URL", "song", None, True, start=60.0))
    assert song[0][1] == ["URL", "--start", "60", "-o", "{vocals}"]  # only vocals reads the URL
    assert song[1][1] == ["{vocals}", "--mode", "song"] and song[2][1] == ["{vocals}"]


def test_translate_args_pass_only_known_source_languages():
    assert pipeline.translate_args("de", "pl", "nllb") == [
        "-", "--to", "de", "--from", "pl", "--only-translation", "--translator", "nllb"]
    assert pipeline.translate_args("de", "br")[3:5] == ["--from", "br"]  # through French
    assert "--from" not in pipeline.translate_args("de", "haw")  # translate detects the rest
    assert "--from" not in pipeline.translate_args("de", None)


def test_detected_language_and_last_error():
    assert languages.detected_language("Mode: speech\nLanguage: de (91%); also found: en\n") == "de"
    assert languages.detected_language("Language: en (set with --language)") == "en"
    assert languages.detected_language("nothing here") is None
    assert pipeline.last_error("progress\nx: error: boom\nmore") == "x: error: boom"
    assert pipeline.last_error("") == "failed without a message"


def test_tool_command_prefers_path_then_uv(tmp_path: Path):
    assert pipeline.tool_command("accent", which=lambda n: f"/bin/{n}") == ["/bin/accent"]
    (tmp_path / "tools" / "accent").mkdir(parents=True)
    which = {"uv": "/bin/uv"}.get
    assert pipeline.tool_command("accent", which=which, root=tmp_path) == [
        "/bin/uv", "run", "--project", str(tmp_path), "--package", "accent", "accent"]
    with pytest.raises(StepFailed, match="uv tool install"):
        pipeline.tool_command("vocals", which=which, root=tmp_path)


def test_run_speech_translate_accent(fake, monkeypatch):
    monkeypatch.setattr(ollama, "status", lambda: ollama.Status.NOT_INSTALLED)
    events = []
    result = Runner(lambda kind, value: events.append((kind, value)), command=fake).run(
        Options("URL", "speech", "de", True))
    assert result.transcript.strip() == "hello world"
    assert result.translation.strip() == "[en>de] hallo Welt" and result.translated_to == "de"
    assert result.accent.strip() == "us  80%"
    tip = ollama.tip(ollama.Status.NOT_INSTALLED)
    assert resulttext.format_summary(result) == f"LANGUAGE\nEnglish (en, 98%)\n\nACCENT\nus  80%\n\n{tip}\n"
    text = resulttext.format_result(result)
    assert text.startswith(f"LANGUAGE\nEnglish (en, 98%)\n\nACCENT\nus  80%\n\n{tip}\n\nTRANSCRIPT\nhello world\n\n")
    assert text.endswith("TRANSLATION (German)\n[en>de] hallo Welt\n")  # the tip is not part of the translation
    assert ("status", "Language: en (98%)") in events
    assert ("language", "English (en, 98%)") in events
    assert ("progress", (0.5, "Transcribing")) in events
    assert [v for k, v in events if k == "step"] == [
        (1, 3, "Transcribing"), (2, 3, "Translating"), (3, 3, "Recognising the accent")]
    assert "NLLB" in result.translation_notes[0] and not result.notes  # no Ollama: offline, with a hint


def test_translate_afterwards_without_transcribing_again(fake, monkeypatch):
    monkeypatch.setenv("FAKE_LANG", "pl")
    monkeypatch.setattr(ollama, "status", lambda: ollama.Status.READY)
    result = Runner(command=fake).run(Options("URL"))
    assert result.translation == "" and result.language_code == "pl"
    tools = []
    events = []

    def command(tool):
        tools.append(tool)
        return fake(tool)

    runner = Runner(lambda kind, value: events.append((kind, value)), command=command)
    runner.translate(result, "de")
    assert result.translation.strip() == "[pl>de] hallo Welt" and result.translation_notes == []
    runner.translate(result, "pl")  # again, into another language: replaces the translation
    assert result.translation.strip() == "[pl>pl] witaj świecie" and result.translated_to == "pl"
    assert tools == ["translate", "translate"]
    assert [v for k, v in events if k == "step"] == [(1, 1, "Translating")] * 2
    assert result.transcript.strip() == "hello world"


def test_run_gets_ollama_after_transcribing_and_before_translating(fake, monkeypatch):
    order = []

    def get(report, cancelled):
        order.append("get ollama")
        report("progress", (0.5, "Downloading the translation model"))
        return ollama.Status.READY

    monkeypatch.setattr(ollama, "status", lambda: pytest.fail("checked before getting it"))
    monkeypatch.setattr(ollama_get, "get", get)
    events = []

    def command(tool):
        order.append(tool)
        return fake(tool)

    result = Runner(lambda kind, value: events.append((kind, value)), command=command).run(
        Options("URL", "speech", "de", get_ollama=True))
    assert order == ["transcribe", "get ollama", "translate"]
    assert [v for k, v in events if k == "step"] == [(1, 3, "Transcribing"), (2, 3, "Getting Ollama"),
                                                     (3, 3, "Translating")]
    assert ("progress", (0.5, "Downloading the translation model")) in events
    assert result.translation_notes == []  # translated with Ollama: no tip


def test_translate_gets_ollama_first_when_asked(fake, monkeypatch):
    monkeypatch.setattr(ollama, "status", lambda: ollama.Status.READY)
    result = Runner(command=fake).run(Options("URL"))
    gets = []
    monkeypatch.setattr(ollama_get, "get", lambda report, cancelled: gets.append(1) or ollama.Status.READY)
    events = []
    Runner(lambda kind, value: events.append((kind, value)), command=fake).translate(result, "de", get_ollama=True)
    assert gets == [1]
    assert [v for k, v in events if k == "step"] == [(1, 2, "Getting Ollama"), (2, 2, "Translating")]


def test_stop_while_getting_ollama_keeps_the_transcript(fake, monkeypatch):
    def get(report, cancelled):
        runner.cancel()
        assert cancelled()
        raise pipeline.Cancelled

    monkeypatch.setattr(ollama_get, "get", get)
    runner = Runner(command=fake)
    result = runner.run(Options("URL", "speech", "de", True, get_ollama=True))
    assert result.transcript.strip() == "hello world" and result.translation == "" and result.accent == ""
    assert "press Translate" in result.translation_notes[0] and not result.notes


def test_failing_to_get_ollama_translates_offline(fake, monkeypatch):
    def get(report, cancelled):
        raise StepFailed("could not download Ollama: no network")

    monkeypatch.setattr(ollama_get, "get", get)
    monkeypatch.setattr(ollama, "status", lambda: ollama.Status.NOT_INSTALLED)
    result = Runner(command=fake).run(Options("URL", "speech", "de", get_ollama=True))
    assert result.translation.strip() == "[en>de] hallo Welt"
    assert result.translation_notes[0] == "Getting Ollama failed: could not download Ollama: no network"
    assert ollama.LINK in result.translation_notes[1] and not result.notes
    monkeypatch.setattr(ollama, "status", lambda: ollama.Status.READY)
    Runner(command=fake).translate(result, "de")
    assert result.translation_notes == []  # translated with Ollama later: the failure is no longer news


def test_plan_gets_ollama_only_for_a_translation():
    steps = pipeline.plan(Options("URL", "speech", "de", get_ollama=True))
    assert [t for t, _ in steps] == ["transcribe", "ollama", "translate"]
    assert [t for t, _ in pipeline.plan(Options("URL", get_ollama=True))] == ["transcribe"]


def test_translate_needs_a_transcript(fake):
    with pytest.raises(StepFailed, match="nothing to translate"):
        Runner(command=fake).translate(pipeline.Result(), "de")


def test_info_query(fake):
    assert info.InfoQuery(command=fake).run("URL") == {"type": "youtube", "title": "T", "duration": 212.0}
    with pytest.raises(StepFailed, match="Live streams"):
        info.InfoQuery(command=fake).run("live")
    query = info.InfoQuery(command=fake)
    query.cancel()
    with pytest.raises(pipeline.Cancelled):
        query.run("URL")


def test_parse_info():
    assert info.parse_info('note\n{"duration": 5.0}\n') == {"duration": 5.0}
    with pytest.raises(StepFailed):
        info.parse_info("nothing\n")


def test_looks_like_input(tmp_path):
    song = tmp_path / "song.mp3"
    song.write_bytes(b"x")
    assert info.looks_like_input("https://www.youtube.com/watch?v=abc")
    assert info.looks_like_input("youtu.be/abc") and info.looks_like_input("youtube.com/watch?v=x")
    assert info.looks_like_input(str(song))
    assert not info.looks_like_input("") and not info.looks_like_input("https:/")
    assert not info.looks_like_input(str(tmp_path / "missing.mp3"))


def test_run_song_skips_accent_for_other_languages(fake, monkeypatch):
    monkeypatch.setenv("FAKE_LANG", "pl")
    result = Runner(command=fake).run(Options("URL", "song", None, True))
    assert result.transcript.strip() == "hello world"
    assert result.accent == ""
    assert "English only, this is Polish" in result.notes[0]
    assert resulttext.format_result(result).startswith("LANGUAGE\nPolish (pl, 98%)\n\nAccent recognition skipped")
    assert resulttext.format_transcript(result) == "hello world\n"


def test_failure_reports_the_error_line(fake, monkeypatch):
    monkeypatch.setattr(pipeline, "plan", lambda opts, backend="llm": [("broken", [])])
    with pytest.raises(StepFailed, match="broken: error: no such video"):
        Runner(command=fake).run(Options("URL"))


def test_languages_are_known_to_translate():
    from translate.languages import LANGUAGES

    assert set(languages.LANGUAGES) <= set(LANGUAGES)


def test_parse_line():
    assert pipeline.parse_line("@progress 0.425 Downloading audio") == ("progress", (0.425, "Downloading audio"))
    assert pipeline.parse_line("@progress 1.000") == ("progress", (1.0, None))
    assert pipeline.parse_line("model.safetensors:  45%|####      | 1.4G/3.1G [00:10<00:12]") == (
        "progress", (0.45, "Downloading model.safetensors"))
    assert pipeline.parse_line(" 12%|#         | 3000/25000 [00:03<00:22, 900frames/s]") == ("progress", (0.12, None))
    assert pipeline.parse_line("Language: en (97%)") == ("status", "Language: en (97%)")
    assert pipeline.parse_line("   \n") is None


def test_parse_partial_lines():
    line = '@partial "Za\\u017c\\u00f3\\u0142\\u0107\\nnext \\"line\\"\\n"\n'
    assert pipeline.parse_line(line, "transcribe") == ("partial", ("transcribe", 'Zażółć\nnext "line"\n'))
    assert pipeline.parse_line('@partial "broken', "translate") == ("status", '@partial "broken')
    assert pipeline.parse_line('@partial "a"b"', "translate") is None  # not one JSON string: dropped
    assert pipeline.parse_line('@partial 42', "translate") == ("status", "@partial 42")


def test_run_streams_text_as_the_tools_report_it(fake, monkeypatch):
    monkeypatch.setattr(ollama, "status", lambda: ollama.Status.READY)
    events = []
    result = Runner(lambda kind, value: events.append((kind, value)), command=fake).run(Options("URL", "speech", "de"))
    text = [(k, v) for k, v in events if k in ("partial", "transcribed", "step")]
    assert text == [
        ("step", (1, 2, "Transcribing")),
        ("partial", ("transcribe", "hello\n")), ("partial", ("transcribe", "world\n")),
        ("transcribed", "hello world\n"),  # the final transcript before translating starts
        ("step", (2, 2, "Translating")),
        ("partial", ("translate", "[draft]\n")),
    ]
    assert result.transcript == "hello world\n" and "[draft]" not in result.translation  # stdout is the result
    assert not any(k == "status" and "@partial" in v for k, v in events)


def test_describe_language():
    assert languages.describe_language("Language: br (81%); also found: fr (19%)") == (
        "Breton (br, 81%); also French (fr, 19%)")
    assert languages.describe_language("Language: de (set with --language)") == "German (de, chosen)"
    assert languages.describe_language("Language: xx (50%)") == "xx (xx, 50%)"
    assert languages.describe_language("Mode: speech") is None


def test_reported_duration():
    assert pipeline.reported_duration("Duration: 11:40", whole=False) == 700.0
    assert pipeline.reported_duration("Duration: 1:02:03", whole=False) == 3723.0
    assert pipeline.reported_duration("Duration: unknown", whole=True) is None
    assert pipeline.reported_duration("Audio: 4:51 (separated vocals)", whole=True) == 291.0
    assert pipeline.reported_duration("Audio: 1:00", whole=False) is None  # only the range's length
    assert pipeline.reported_duration("Audio:    cached /x/y.webm", whole=True) is None


def test_run_reports_the_length_when_info_gave_none(fake, tmp_path):
    events = []
    Runner(lambda kind, value: events.append((kind, value)), command=fake).run(Options("URL"))
    assert ("duration", 125.0) in events
    events.clear()
    Runner(lambda kind, value: events.append((kind, value)), command=fake).run(Options("URL", start=60.0))
    assert not [e for e in events if e[0] == "duration"]


def test_old_tools_without_info_get_a_clear_message():
    assert "older than this window" in info.explain_info_error(
        "transcribe: error: unrecognized arguments: --info")
    assert info.explain_info_error("x: error: private") == "x: error: private"


def test_plan_with_a_chosen_language():
    steps = pipeline.plan(Options("URL", "speech", None, True, language="br"))
    assert steps == [("transcribe", ["URL", "--mode", "speech", "--language", "br"])]  # no accent: not English
    steps = pipeline.plan(Options("URL", "song", None, True, language="en"))
    assert steps[1] == ("transcribe", ["{vocals}", "--mode", "song", "--language", "en"])
    assert steps[2][0] == "accent"
    assert pipeline.plan(Options("URL"))[0][1] == ["URL", "--mode", "speech"]  # automatic: no --language
    steps = pipeline.plan(Options("URL", "speech", "en", language="br"))
    assert steps[1] == ("translate", ["-", "--to", "en", "--from", "br", "--only-translation", "--translator", "llm"])


def test_run_with_a_chosen_language(fake, monkeypatch):
    monkeypatch.setattr(ollama, "status", lambda: ollama.Status.NOT_INSTALLED)
    result = Runner(command=fake).run(Options("URL", "speech", "de", language="sv"))
    assert result.language == "Swedish (sv, chosen)" and result.language_code == "sv"
    assert result.translation.strip() == "[sv>de] hallo Welt"  # the chosen language is the source
    assert not result.notes


def test_run_warns_about_other_languages(fake, monkeypatch):
    monkeypatch.setenv("FAKE_MIXED", "1")
    result = Runner(command=fake).run(Options("URL", language="br"))
    assert result.notes == [
        ("Other languages may be spoken: detection found English 60% at 0:10, 1:30; German 40% at 0:50 "
         "(in 3 parts checked). Everything was transcribed as Breton; choose Automatic as the spoken "
         "language to give each passage its own.")]
    assert "Other languages may be spoken" in resulttext.format_summary(result)


def test_spoken_language_choices():
    choices = languages.spoken_choices()
    assert choices[0] == "Automatic" and "Breton (br)" in choices and "English (en)" in choices
    assert len(choices) == len(languages.WHISPER_CODES) + 1 == 101
    assert all(languages.language_name(c) != c for c in languages.WHISPER_CODES)  # every one has a name
    assert choices[1:] == sorted(choices[1:], key=str.casefold)
    assert languages.choice_code("Breton (br)") == "br" and languages.choice_code("Automatic") is None
    assert languages.choice_code("Klingon (tlh)") is None
    assert languages.choice_for("br") == "Breton (br)"
    assert languages.choice_for(None) == languages.choice_for("tlh") == "Automatic"
    assert languages.accent_possible(None) and languages.accent_possible("en")
    assert not languages.accent_possible("br")


def test_typing_a_letter_jumps_to_the_next_language():
    choices = ["Automatic", "Basque (eu)", "Belarusian (be)", "Breton (br)", "Catalan (ca)"]
    assert languages.jump_choice(choices, "Automatic", "b") == "Basque (eu)"
    assert languages.jump_choice(choices, "Basque (eu)", "B") == "Belarusian (be)"
    assert languages.jump_choice(choices, "Breton (br)", "b") == "Basque (eu)"  # round to the first
    assert languages.jump_choice(choices, "Breton (br)", "c") == "Catalan (ca)"
    assert languages.jump_choice(choices, "Breton (br)", "z") is None
    assert languages.jump_choice(choices, "Breton (br)", "") is None


def test_settings_load_and_save(tmp_path):
    from gui import settings

    file = tmp_path / "Language" / "settings.json"
    assert settings.load(file) == {}  # none yet
    settings.save({"spoken_language": "br"}, file)
    settings.save({"other": 1}, file)
    assert settings.load(file) == {"spoken_language": "br", "other": 1}
    settings.save({"spoken_language": None}, file)
    assert settings.load(file)["spoken_language"] is None
    file.write_text("{broken", encoding="utf-8")
    assert settings.load(file) == {}
    file.write_text("[1, 2]", encoding="utf-8")
    assert settings.load(file) == {}


def test_translator_choice_is_remembered(tmp_path):
    from gui import settings
    from gui.settings import Translator

    file = tmp_path / "settings.json"
    assert settings.translator(file) is Translator.ASK  # missing means ask
    settings.remember_translator(Translator.OFFLINE, file)
    assert settings.translator(file) is Translator.OFFLINE
    settings.remember_translator(Translator.OLLAMA, file)
    assert settings.load(file)["translator"] == "ollama"
    settings.save({"translator": "something else"}, file)
    assert settings.translator(file) is Translator.ASK
