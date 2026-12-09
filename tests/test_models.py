import io
import json
import urllib.error
import urllib.request

import pytest
from conftest import LOADING_PHASE, MEASURED, MODEL

import tinkerkit.model.models as model_module
from tinkerkit.jobs import Jobs
from tinkerkit.messages import DIMMED, HEADING, say
from tinkerkit.model import quality
from tinkerkit.model.models import (
    Answer,
    Calibrator,
    Cut,
    GgufReading,
    LoadedModel,
    Model,
    Models,
    Ollama,
    OllamaError,
    Stream,
    ThinkLevels,
)
from tinkerkit.prompts import Part, PromptTooLarge, Reply
from tinkerkit.settings import (
    PROMPT_BUDGET_SHARE,
    QUALITY_REPLY_TOKENS,
    QUALITY_TASK_SECONDS,
    QUALITY_VERSION,
    STANDIN_SETTINGS,
    STARTING_CHARS_PER_TOKEN,
    Config,
    Home,
)

JOURNALED_CHAT = Ollama.__dict__["chat"]


class Body(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def stream_of(*chunks):
    return Body(b"".join(json.dumps(chunk).encode() + b"\n" for chunk in chunks))


def http_error(code, body=b""):
    return urllib.error.HTTPError("http://x", code, "err", {}, io.BytesIO(body))


HI = [{"role": "user", "content": "hi"}]


@pytest.mark.spec("MOD-1")
def test_measured_settings_are_kept_by_model_name(home_store):
    assert Models.settings("qwen3:8b") is None
    Models.keep("qwen3:8b", {"num_ctx": 1})
    assert Models.settings("qwen3:8b") == {"num_ctx": 1} and home_store.get("models", "qwen3:8b") == {
        "num_ctx": 1
    }
    home_store.put("models", "broken", "not a dict")
    assert Models.settings("broken") is None


@pytest.mark.spec("MOD-1")
def test_selected_needs_a_model_in_use_with_usable_measurements(tinker_home):
    with pytest.raises(SystemExit, match="No model in use"):
        Models.selected()
    Config.save(**{"model": "m"})
    assert Models.selected() == ("m", STANDIN_SETTINGS)
    assert STANDIN_SETTINGS == {
        "num_ctx": 4096,
        "max_prompt_tokens": 2048,
        "max_reply_tokens": 1024,
        "fix_max_tokens": 1024,
        "think": None,
        "chars_per_token": 3,
    }
    Models.keep("m", dict(MEASURED, num_ctx=0, fix_max_tokens=True))
    with pytest.raises(SystemExit, match="no usable num_ctx, fix_max_tokens"):
        Models.selected()
    Models.keep("m", MEASURED)
    assert Models.selected() == ("m", MEASURED)


@pytest.mark.spec("MOD-23")
def test_quick_calls_use_the_measured_model(measured_model, fake_ollama, tinker_home):
    assert Models.quick() == (MODEL, {"num_ctx": 32768}, False)
    Models.keep(MODEL, dict(MEASURED, think=None, num_batch=512))
    assert Models.quick() == (MODEL, {"num_ctx": 32768, "num_batch": 512}, None)
    fake_ollama.reply("  hi there \n")
    assert Models.quick_reply(HI, 7) == "hi there"
    call = fake_ollama.calls[-1]
    assert call["options"] == {"num_ctx": 32768, "num_batch": 512, "num_predict": 7}
    assert call["timeout"] == model_module.QUICK_REPLY_TIMEOUT and call["keep_alive"] is not None
    fake_ollama.reply(OllamaError("down"))
    with pytest.raises(OllamaError, match="down"):
        Models.quick_reply(HI, 7)
    Config.save(**{"model": None})
    assert Models.quick() is None


@pytest.mark.spec("MOD-23")
def test_quick_calls_use_stand_in_settings_for_a_model_never_measured(fake_ollama, tinker_home):
    Config.save(**{"model": "m"})
    assert Models.quick() == ("m", {"num_ctx": STANDIN_SETTINGS["num_ctx"]}, None)


@pytest.mark.spec("MOD-23")
@pytest.mark.parametrize(
    ("capabilities", "think"),
    [(["completion", "thinking"], False), (["completion"], None), ([], None), (None, None)],
)
def test_quick_calls_turn_off_thinking_for_a_never_measured_thinking_model(
    capabilities, think, fake_ollama, tinker_home
):
    fake_ollama.show("m", None if capabilities is None else {"capabilities": capabilities})
    Config.save(**{"model": "m"})
    assert Models.quick() == ("m", {"num_ctx": STANDIN_SETTINGS["num_ctx"]}, think)


@pytest.mark.spec("MOD-23")
def test_quick_calls_ask_no_capabilities_for_a_measured_model(measured_model, fake_ollama, tinker_home):
    Models.quick()
    assert fake_ollama.shown == []


@pytest.mark.spec("DRM-3")
def test_the_quick_prompt_budget_is_the_prompt_tokens_in_chars_less_the_system(measured_model):
    budget = int(MEASURED["max_prompt_tokens"] * MEASURED["chars_per_token"])
    assert Models.quick_prompt_chars("rules") == budget - len("rules")
    Config.save(**{"model": "m"})
    standin = int(STANDIN_SETTINGS["max_prompt_tokens"] * STANDIN_SETTINGS["chars_per_token"])
    assert Models.quick_prompt_chars("") == standin
    Config.save(**{"model": None})
    assert Models.quick_prompt_chars("rules") is None


@pytest.mark.spec("MOD-23")
def test_quick_reply_sends_images_as_they_are(measured_model, fake_ollama, tinker_home):
    seen = [{"role": "user", "content": "what is this?", "images": ["aGk=", "Ynll"]}]
    fake_ollama.reply("a cat")
    assert Models.quick_reply(seen, 7) == "a cat"
    assert fake_ollama.calls[-1]["messages"] == seen
    assert Ollama.chat_payload(MODEL, seen, "5m", {}, None)["messages"] == seen


@pytest.mark.spec("MOD-23")
@pytest.mark.parametrize(
    ("capabilities", "senses"),
    [
        (["completion", "vision", "audio"], ("vision", "audio")),
        (["completion", "vision"], ("vision",)),
        (["audio", "tools"], ("audio",)),
        (["completion", "tools"], ()),
        (None, ()),
    ],
)
def test_senses_come_from_the_quick_models_capabilities(
    capabilities, senses, measured_model, fake_ollama, tinker_home
):
    fake_ollama.show(MODEL, None if capabilities is None else {"capabilities": capabilities})
    assert Models.senses() == senses


@pytest.mark.spec("MOD-23")
def test_no_quick_model_has_no_senses(fake_ollama, tinker_home):
    fake_ollama.show(MODEL, {"capabilities": ["vision", "audio"]})
    Config.save(**{"model": None})
    assert Models.senses() == ()
    assert fake_ollama.shown == []


@pytest.mark.spec("MOD-30")
def test_hearing_is_the_quick_model_when_it_hears(measured_model, fake_ollama, tinker_home):
    fake_ollama.show("a-ear", {"capabilities": ["audio"]})
    fake_ollama.show(MODEL, {"capabilities": ["completion", "audio"]})
    assert Models.hearing() == MODEL


@pytest.mark.spec("MOD-30")
def test_hearing_is_else_the_first_installed_model_that_hears(measured_model, fake_ollama, tinker_home):
    fake_ollama.show(MODEL, {"capabilities": ["completion"]})
    fake_ollama.show("c-ear", {"capabilities": ["audio"]})
    fake_ollama.show("a-mute", {"capabilities": ["completion"]})
    fake_ollama.show("b-ear", {"capabilities": ["completion", "audio"]})
    assert Models.hearing() == "b-ear"
    Config.save(**{"model": None})
    assert Models.hearing() == "b-ear"


@pytest.mark.spec("MOD-30")
def test_no_model_that_hears_gives_no_hearing(measured_model, fake_ollama, tinker_home):
    assert Models.hearing() is None
    fake_ollama.show(MODEL, {"capabilities": ["completion"]}).show("other", None)
    assert Models.hearing() is None


@pytest.mark.spec("MOD-30")
def test_transcript_posts_the_recording_to_the_hearing_model(
    measured_model, fake_ollama, tinker_home, monkeypatch
):
    fake_ollama.show(MODEL, {"capabilities": ["audio"]})
    sent = []

    def urlopen(request, timeout):
        sent.append((request, timeout))
        return Body(b"  hello there \n")

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    assert Models.transcript(b"RIFFwav-bytes") == "hello there"
    request, timeout = sent[0]
    assert request.full_url == Config.ollama_url() + "/v1/audio/transcriptions"
    assert request.get_method() == "POST" and timeout == model_module.TRANSCRIBE_TIMEOUT
    boundary = request.get_header("Content-type").split("boundary=")[1]
    parts = request.data.split(b"--" + boundary.encode())
    assert any(b'name="file"' in part and b"RIFFwav-bytes" in part for part in parts)
    assert any(b'name="model"' in part and part.rstrip().endswith(MODEL.encode()) for part in parts)
    assert any(b'name="response_format"' in part and part.rstrip().endswith(b"text") for part in parts)


@pytest.mark.spec("MOD-30")
@pytest.mark.parametrize(
    ("failure", "message"),
    [
        (http_error(500, b"no audio"), "HTTP 500: no audio"),
        (urllib.error.URLError("refused"), "Could not reach Ollama"),
        (TimeoutError("slow"), "stopped responding"),
    ],
)
def test_a_failed_transcript_is_an_ollama_error(
    failure, message, measured_model, fake_ollama, tinker_home, monkeypatch
):
    fake_ollama.show(MODEL, {"capabilities": ["audio"]})

    def urlopen(request, timeout):
        raise failure

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    with pytest.raises(OllamaError, match=message):
        Models.transcript(b"wav")


@pytest.mark.spec("MOD-30")
def test_transcript_without_a_hearing_model_is_an_ollama_error(measured_model, fake_ollama, tinker_home):
    fake_ollama.show(MODEL, {"capabilities": ["completion"]})
    with pytest.raises(OllamaError):
        Models.transcript(b"wav")


@pytest.mark.spec("MOD-23")
def test_a_quick_reply_thinks_at_a_given_level_as_the_model_takes_it(
    measured_model, fake_ollama, tinker_home
):
    fake_ollama.reply("a", times=3)
    Models.quick_reply(HI, 7, "high")
    assert fake_ollama.calls[-1]["think"] is None
    fake_ollama.show(MODEL, {"thinking": {"values": [False, "low", "medium", "high"]}}, digest="d2")
    Models.quick_reply(HI, 7, "high")
    assert fake_ollama.calls[-1]["think"] == "high"
    Models.quick_reply(HI, 7)
    assert fake_ollama.calls[-1]["think"] is False


@pytest.mark.spec("CNV-18")
def test_a_quick_reply_stopped_at_length_comes_back_cut(measured_model, fake_ollama, tinker_home):
    fake_ollama.reply({"content": " half an ans ", "done_reason": "length"}).reply(" whole ")
    cut = Models.quick_reply(HI, 7)
    whole = Models.quick_reply(HI, 7)
    assert isinstance(cut, Cut) and cut == "half an ans"
    assert not isinstance(whole, Cut) and whole == "whole"


@pytest.mark.spec("MOD-23")
def test_a_quick_reply_cuts_a_think_block(measured_model, fake_ollama, tinker_home):
    fake_ollama.reply({"content": "<think>pondering</think>\n answer ", "done_reason": "length"})
    reply = Models.quick_reply(HI, 7)
    assert isinstance(reply, Cut) and reply == "answer"


@pytest.mark.spec("MOD-23")
def test_a_quick_reply_cuts_text_before_a_lone_think_end(measured_model, fake_ollama, tinker_home):
    fake_ollama.reply("leaked thought\n</think>\nanswer")
    assert Models.quick_reply(HI, 7) == "answer"


@pytest.mark.spec("MOD-23")
def test_a_quick_reply_asks_at_a_given_temperature(measured_model, fake_ollama, tinker_home):
    fake_ollama.reply("a", times=2)
    Models.quick_reply(HI, 7, temperature=0)
    assert fake_ollama.calls[-1]["options"] == {"num_ctx": 32768, "num_predict": 7, "temperature": 0}
    Models.quick_reply(HI, 7)
    assert "temperature" not in fake_ollama.calls[-1]["options"]


@pytest.mark.spec("MOD-2")
def test_installed(monkeypatch):
    monkeypatch.setattr(Ollama, "installed_models", staticmethod(lambda: None))
    with pytest.raises(SystemExit, match="Ollama does not answer"):
        Models.installed("qwen3")
    monkeypatch.setattr(
        Ollama, "installed_models", staticmethod(lambda: [{"name": "qwen3:8b"}, {"name": "llama3"}])
    )
    assert Models.installed("llama3") == "llama3"
    with pytest.raises(SystemExit, match="Did you mean qwen3:8b"):
        Models.installed("qwen3")


@pytest.mark.spec("MOD-24")
def test_named_splits_general_and_embedding_models(monkeypatch):
    monkeypatch.setattr(Ollama, "installed_models", staticmethod(lambda: None))
    with pytest.raises(SystemExit, match="Ollama does not answer"):
        Models.named(embedding=False)
    monkeypatch.setattr(
        Ollama,
        "installed_models",
        staticmethod(
            lambda: [{"name": "qwen3:8b"}, {"name": "nomic-embed"}, {"name": "llama3"}, {"name": "old"}]
        ),
    )
    capabilities = {
        "qwen3:8b": ["completion"],
        "nomic-embed": ["embedding"],
        "llama3": ["completion", "tools"],
    }
    monkeypatch.setattr(Ollama, "capabilities", staticmethod(capabilities.get))
    assert Models.named(embedding=False) == ["qwen3:8b", "llama3"]
    assert Models.named(embedding=True) == ["nomic-embed", "old"]


def installed(monkeypatch, models, capabilities):
    monkeypatch.setattr(Ollama, "installed_models", staticmethod(lambda: models))
    monkeypatch.setattr(Ollama, "capabilities", staticmethod(capabilities.get))


def measured(solved, seconds=40.0, retried=0, write=40.0, read=300.0):
    results = [
        {"id": task, "solved": task < solved, "attempts": 2 if task < retried else 1, "seconds": seconds}
        if task < solved
        else {"id": task, "solved": False, "attempts": 3, "seconds": 300.0}
        for task in range(8)
    ]
    return dict(
        MEASURED,
        quality_version=QUALITY_VERSION,
        quality_tasks=list(range(8)),
        solved=solved,
        quality_results=results,
        write_tokens_per_s=write,
        read_tokens_per_s=read,
    )


def older(solved, write=40.0):
    return dict(measured(solved, write=write), quality_version=QUALITY_VERSION - 1)


@pytest.mark.spec("MOD-27")
def test_rows(home_store, monkeypatch):
    installed(
        monkeypatch,
        [
            {"name": "qwen3:8b"},
            {"name": "nomic", "size": 274_000_000},
            {"name": "llama3"},
            {"name": "phi"},
            {"name": "old"},
        ],
        {
            "qwen3:8b": ["completion"],
            "nomic": ["embedding"],
            "llama3": ["completion"],
            "phi": ["completion"],
            "old": ["completion"],
        },
    )
    Models.keep("llama3", measured(5, retried=1, write=38.0))
    Models.keep("phi", dict(MEASURED))
    Models.keep("old", older(3))
    Config.save(model="llama3", embed_model="nomic")
    assert Models.rows() == [
        ("General models", HEADING),
        ("qwen3:8b  not measured yet · measured when Tinker is idle", DIMMED),
        "llama3    in use · writes ~19 words/s · reads ~150 words/s · solved 5 of 8 · 1 after a retry · ~40s an answer",
        "phi       writes ? words/s · reads ? words/s · test tasks not run · tinker model recipe all runs them",
        "old       writes ~20 words/s · reads ~150 words/s · test tasks not run · tinker model recipe all runs them",
        ("Embedding models", HEADING),
        "nomic     in use · 0.3 GB",
    ]


@pytest.mark.spec("MOD-27")
def test_rows_leave_out_a_group_with_no_model(home_store, monkeypatch):
    installed(monkeypatch, [{"name": "qwen3:8b"}], {"qwen3:8b": ["completion"]})
    assert Models.rows() == [
        ("General models", HEADING),
        ("qwen3:8b  not measured yet · measured when Tinker is idle", DIMMED),
    ]


@pytest.mark.spec("MOD-28")
@pytest.mark.parametrize(
    "settings,text",
    [
        (measured(5, 40.0, retried=1), "solved 5 of 8 · 1 after a retry · ~40s an answer"),
        (measured(3, 20.4), "solved 3 of 8 · ~20s an answer"),
        (measured(0), "solved 0 of 8"),
    ],
    ids=["retried", "no-retry", "none-solved"],
)
def test_solved_text_says_the_solved_count_retries_and_answer_time(settings, text):
    assert Models.solved_text(settings) == text


def recipe_for(monkeypatch, settings):
    names = list(settings) + ["unmeasured", "nomic"]
    capabilities = {name: ["completion"] for name in names} | {"nomic": ["embedding"]}
    installed(monkeypatch, [{"name": name} for name in names], capabilities)
    for name, kept in settings.items():
        Models.keep(name, kept)
    return Models.recipe()


@pytest.mark.spec("MOD-28")
def test_a_slow_model_that_solves_more_is_smartest_and_a_quick_one_fastest(home_store, monkeypatch):
    assert recipe_for(monkeypatch, {"a": measured(7, 80.0), "b": measured(5, 20.0)}) == [
        "🧠 Smartest: a (solved 7 of 8 · ~80s an answer)",
        "⚡ Fastest: b (~20s an answer · solved 5 of 8)",
    ]


@pytest.mark.spec("MOD-28")
def test_a_smartest_tie_goes_to_fewer_retries(home_store, monkeypatch):
    assert recipe_for(monkeypatch, {"a": measured(5, 20.0, retried=2), "b": measured(5, 40.0)}) == [
        "🧠 Smartest: b (solved 5 of 8 · ~40s an answer)",
        "⚡ Fastest: a (~20s an answer · solved 5 of 8)",
    ]


@pytest.mark.spec("MOD-28")
@pytest.mark.parametrize(
    "settings, line",
    [
        (
            {"a": measured(5, 40.0), "b": measured(5, 20.0)},
            "b is the smartest and the fastest (solved 5 of 8 · ~20s",
        ),
        (
            {"a": measured(3, 20.0), "b": measured(5, 20.0)},
            "b is the smartest and the fastest (solved 5 of 8 · ~20s",
        ),
        (
            {"a": measured(5, 20.0), "b": measured(5, 20.0)},
            "a is the smartest and the fastest (solved 5 of 8 · ~20s",
        ),
        ({"a": measured(2, 30.0)}, "a is the smartest and the fastest (solved 2 of 8 · ~30s"),
    ],
    ids=["smartest-tie-by-answer-time", "fastest-tie-by-solved", "full-tie-by-ollama-order", "one-model"],
)
def test_recipe_says_one_line_for_a_model_both_smartest_and_fastest(home_store, monkeypatch, settings, line):
    assert recipe_for(monkeypatch, settings) == [f"🧠⚡ {line} an answer)"]


@pytest.mark.spec("MOD-28")
@pytest.mark.parametrize(
    "other",
    [dict(MEASURED, write_tokens_per_s=80.0), older(8, 80.0), measured(0, write=80.0)],
    ids=["never-ran", "older-test", "solved-none"],
)
def test_only_a_model_that_solved_a_task_is_picked(home_store, monkeypatch, other):
    assert recipe_for(monkeypatch, {"a": measured(1, 20.0), "b": other}) == [
        "🧠⚡ a is the smartest and the fastest (solved 1 of 8 · ~20s an answer)"
    ]


@pytest.mark.spec("MOD-28")
def test_with_no_model_solving_a_task_the_fastest_writer_alone(home_store, monkeypatch):
    settings = {"c": measured(0, write=20.0), "d": measured(0, write=80.0), "e": older(3, 200.0)}
    assert recipe_for(monkeypatch, settings) == ["⚡ Fastest: d (writes ~40 words/s)"]


@pytest.mark.spec("MOD-28")
def test_the_recipe_needs_one_measured_model(home_store, monkeypatch):
    assert recipe_for(monkeypatch, {}) == []
    assert recipe_for(monkeypatch, {"a": older(3)}) == []
    assert recipe_for(monkeypatch, {"a": measured(3, 20.0)})[0].startswith("🧠⚡ a is the smartest")


@pytest.mark.spec("MOD-28")
def test_the_shown_recipe_needs_two_measured_models(home_store, monkeypatch):
    recipe_for(monkeypatch, {"a": measured(3, 20.0), "b": older(5)})
    assert Models.shown_recipe() == []
    recipe_for(monkeypatch, {"a": measured(3, 20.0), "b": measured(1, 40.0)})
    assert Models.shown_recipe() == Models.recipe() != []


@pytest.mark.spec("MOD-29")
def test_unmeasured_names_general_models_never_measured_or_with_an_older_test(home_store, monkeypatch):
    recipe_for(monkeypatch, {"a": measured(3, 20.0), "b": older(3), "c": dict(MEASURED)})
    assert Models.unmeasured() == ["b", "c", "unmeasured"]
    assert [name for name, _ in Models.measured()] == ["a"]


@pytest.mark.spec("MOD-24")
def test_capabilities_asks_show_once(monkeypatch):
    asked = []
    answers = {"qwen3": {"capabilities": ["completion", "tools"]}, "old": {}}
    monkeypatch.setattr(
        Ollama,
        "get_json",
        staticmethod(lambda path, payload=None, **_: asked.append(path) or answers.get(payload["model"])),
    )
    assert Ollama.capabilities("qwen3") == ["completion", "tools"]
    assert Ollama.capabilities("old") is None
    assert Ollama.capabilities("gone") is None
    assert asked == ["/api/show"] * 3


@pytest.mark.spec("MOD-24")
def test_picked_starts_at_the_model_in_use(home_store, monkeypatch):
    shown = []
    monkeypatch.setattr(say, "pick", lambda choices, start: shown.append((choices, start)) or 2)
    rows = [
        ("General models", HEADING),
        ("qwen3:8b  not measured yet", DIMMED),
        "llama3    solved 2 of 3",
        "phi",
    ]
    Config.save(model="phi")
    assert Models.picked(rows) == "llama3"
    Config.save(model="gone")
    assert Models.picked(rows) == "llama3"
    assert shown == [(rows, 3), (rows, 1)]


@pytest.mark.spec("MOD-3")
def test_context_for_and_reply_limits():
    assert Models.context_for(8192, 16384, None) == 25600
    assert Models.context_for(1000, 1000, None) == 3072
    assert Models.context_for(8192, 16384, 16000) == 16000
    assert Models.reply_limits(16384) == {"max_reply_tokens": 16384, "fix_max_tokens": 4096}
    assert Models.reply_limits(2000)["fix_max_tokens"] == 2000


@pytest.mark.spec("MOD-4")
def test_remember_keeps_the_learned_chars_per_token(measured_model, make_model, capsys):
    model = make_model()
    model.recent_chars_per_token = [3.5, 2.9, 3.1, 3.3, 3.0]
    model.crashes = 2
    model.max_tokens = 5000
    Models.remember(model)
    assert Models.settings(MODEL)["chars_per_token"] == 2.9
    assert "crashed 2 time(s)" in capsys.readouterr().out
    too_few_to_learn_from = [3.0] * 4
    model.recent_chars_per_token = too_few_to_learn_from
    Models.remember(model)
    assert Models.settings(MODEL)["chars_per_token"] == 2.9


@pytest.mark.spec("MOD-5")
def test_error_kinds():
    assert Ollama.is_oom("CUDA error: out of memory") and Ollama.is_oom(
        "model requires more system memory: insufficient memory"
    )
    assert not Ollama.is_oom(None)
    for crash in (
        "llama runner process has terminated: signal: killed",
        "runner failed",
        "panic: x",
        "Segmentation fault",
    ):
        assert Ollama.is_crash(crash)
    assert not Ollama.is_crash("model not found")


@pytest.mark.spec("MOD-6")
def test_get_json(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", lambda request, timeout: Body(b'{"models": []}'))
    assert Ollama.get_json("/api/tags") == {"models": []}

    def fail(request, timeout):
        raise http_error(404, b'{"error": "no such model"}')

    monkeypatch.setattr(urllib.request, "urlopen", fail)
    assert Ollama.get_json("/api/show", {"model": "x"}) is None
    assert Ollama.get_json("/api/show", {"model": "x"}, errors=True) == {"error": "no such model"}

    def fail_plain(request, timeout):
        raise http_error(500, b"<html>")

    monkeypatch.setattr(urllib.request, "urlopen", fail_plain)
    assert Ollama.get_json("/api/embed", {}, errors=True) == {"error": "HTTP 500"}


@pytest.mark.spec("MOD-6")
def test_get_json_without_ollama_gives_none():
    assert Ollama.get_json("/api/tags") is None
    assert Ollama.installed_models() is None and Ollama.loaded_models() is None


@pytest.mark.spec("PRJ-18")
@pytest.mark.parametrize(
    "loaded, phases",
    [
        ([], [LOADING_PHASE]),
        ([LoadedModel("other", 1)], [LOADING_PHASE]),
        ([LoadedModel(MODEL, 1)], []),
        (None, []),
    ],
)
def test_loading_shows_only_when_the_model_is_not_in_memory(loaded, phases, monkeypatch):
    shown = []
    monkeypatch.setattr(Ollama, "loaded_models", staticmethod(lambda: loaded))
    Ollama.loading(MODEL, shown.append)
    assert shown == phases


@pytest.mark.spec("SKL-6")
def test_loaded_models_carry_their_context(monkeypatch):
    ps = {"models": [{"name": "qwen", "size": 9, "context_length": 131072}, {"name": "old", "size": 2}]}
    monkeypatch.setattr(Ollama, "get_json", staticmethod(lambda path, *rest, **options: ps))
    assert Ollama.loaded_models() == [LoadedModel("qwen", 9, 131072), LoadedModel("old", 2)]


def loads_seen(monkeypatch, capabilities):
    seen = []
    monkeypatch.setattr(Ollama, "capabilities", staticmethod(lambda name: capabilities))
    monkeypatch.setattr(
        Ollama,
        "chat",
        staticmethod(lambda name, messages, keep_alive, options: seen.append(("chat", options))),
    )
    monkeypatch.setattr(
        Ollama, "get_json", staticmethod(lambda path, payload=None, **options: seen.append((path, payload)))
    )
    return seen


@pytest.mark.spec("SKL-6")
def test_load_gives_a_chat_model_the_context_it_had(monkeypatch):
    seen = loads_seen(monkeypatch, ["completion", "vision"])
    Ollama.load(LoadedModel("qwen", 9, 131072))
    assert seen == [("chat", {"num_ctx": 131072})]


@pytest.mark.spec("SKL-6")
def test_load_of_a_model_without_a_known_context_asks_for_none(monkeypatch):
    seen = loads_seen(monkeypatch, ["completion"])
    Ollama.load(LoadedModel("qwen", 9))
    assert seen == [("chat", None)]


@pytest.mark.spec("SKL-6")
def test_load_of_an_embedding_model_goes_through_embedding(monkeypatch):
    seen = loads_seen(monkeypatch, ["embedding"])
    Ollama.load(LoadedModel("embed", 1, 32768))
    assert seen == [
        ("/api/embed", {"model": "embed", "input": [], "keep_alive": model_module.EMBED_KEEP_ALIVE})
    ]


@pytest.mark.spec("MOD-7")
def test_chat_streams_and_gives_the_final_chunk(monkeypatch):
    sent = []

    def urlopen(request, timeout):
        sent.append(json.loads(request.data))
        return stream_of(
            {"message": {"content": "", "thinking": "let me "}},
            {"message": {"content": "Hel"}},
            {"message": {"content": "lo"}},
            {"done": True, "done_reason": "stop", "eval_count": 3},
        )

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    final = Ollama.chat("m", HI, 0, {"num_ctx": 2048}, think="high")
    assert final["message"] == {"role": "assistant", "content": "Hello", "thinking": "let me "}
    assert final["done_reason"] == "stop"
    assert sent[0] == {
        "model": "m",
        "messages": HI,
        "stream": True,
        "keep_alive": 0,
        "think": "high",
        "options": {"num_ctx": 2048},
    }
    Ollama.chat("m", [], "5m", None)
    assert "think" not in sent[1] and "options" not in sent[1] and sent[1]["keep_alive"] == "5m"


@pytest.mark.spec("MOD-7")
def test_chat_errors(monkeypatch):
    def oom(request, timeout):
        raise http_error(500, b'{"error":"model requires more system memory: out of memory"}')

    monkeypatch.setattr(urllib.request, "urlopen", oom)
    with pytest.raises(OllamaError) as error:
        Ollama.chat("m", [], 0, None)
    assert error.value.oom and not error.value.crashed and "HTTP 500" in str(error.value)


@pytest.mark.spec("MOD-7")
def test_chat_without_ollama():
    with pytest.raises(OllamaError, match="Could not reach Ollama"):
        Ollama.chat("m", [{"role": "user", "content": "x"}], 0, None)


@pytest.mark.spec("MOD-8")
def test_stream_keeps_the_end_of_the_thought(monkeypatch):
    monkeypatch.setattr(model_module, "UNFINISHED_THOUGHT_KEPT_CHARS", 10)
    stream = Stream(None, None)
    for piece in ("a" * 8, "b" * 8):
        stream.take({"message": {"thinking": piece}})
    assert stream.thought_tail == "aa" + "b" * 8 and stream.thinking == 2


def stream_clock(monkeypatch, *ticks):
    clock = iter(ticks)
    monkeypatch.setattr(model_module.time, "perf_counter", lambda: next(clock))


def heard_of(*kinds):
    heard = []
    say.follow(lambda message: heard.append((message.kind, message.text)) if message.kind in kinds else None)
    return heard


@pytest.mark.spec("MOD-8")
def test_stream_says_live_the_step_never_what_the_model_is_doing(monkeypatch):
    stream_clock(monkeypatch, 0, 3, 6)
    seen = heard_of("live")
    say.step("Writing the spec…", "📝")
    stream = Stream("Write calc.py", None)
    stream.take({"message": {"thinking": "hm"}})
    stream.take({"message": {"content": "x"}})
    assert seen == [("live", "Writing the spec")] * 2


@pytest.mark.spec("MOD-8")
def test_what_the_command_works_on_is_said_live_and_heard(monkeypatch):
    stream_clock(monkeypatch, 0, 3, 6)
    seen = heard_of("live", "working")
    stream = Stream("Read: chapter 2", None)
    with say.working_on("Reading chapter 2, Habits (1 of 3)"):
        stream.take({"message": {"thinking": "hm"}})
        stream.take({"message": {"content": "x"}})
    assert seen == [
        ("working", "Reading chapter 2, Habits (1 of 3)"),
        ("live", "Reading chapter 2, Habits (1 of 3)"),
        ("live", "Reading chapter 2, Habits (1 of 3)"),
        ("live", "Reading chapter 2, Habits (1 of 3)"),
        ("working", ""),
    ]
    assert say.doing == ""


@pytest.mark.spec("MOD-8")
def test_a_stream_tells_its_tokens_on_each_update_and_its_thinking_when_it_turns(monkeypatch):
    stream_clock(monkeypatch, 0, 1, 3, 4)
    told = heard_of("tokens", "thinking")
    stream = Stream("Write calc.py", None)
    stream.take({"message": {"thinking": "hm"}})
    stream.take({"message": {"content": "x"}})
    stream.take({"message": {"content": "y"}})
    stream.close()
    assert told == [("thinking", "on"), ("thinking", ""), ("tokens", "2"), ("tokens", "1")]


@pytest.mark.spec("MOD-8")
def test_a_stream_that_writes_one_line_again_and_again_is_cut(monkeypatch):
    monkeypatch.setattr(model_module, "LOOPING_REPEATED_LINES", 4)
    stream = Stream(None, None)
    ends = [
        stream.take({"message": {"content": line}}) for line in ["[tool]\n", "x = 1\n", "x = 1\n", "x = 1\n"]
    ]
    assert ends == [False] * 4
    assert stream.take({"message": {"content": "x = 1\n"}}) and stream.final["done_reason"] == "length"
    calm = Stream(None, None)
    assert not any(calm.take({"message": {"content": piece}}) for piece in ["\n"] * 6 + ["a\n", "b\n"] * 4)


@pytest.mark.spec("MOD-8")
def test_stream_error_chunks():
    stream = Stream(None, None)
    stream.take({"message": {"content": "partial "}})
    with pytest.raises(OllamaError) as error:
        stream.take({"error": "failed to parse tool call"})
    assert error.value.in_reply and error.value.partial == "partial " and error.value.streamed == 1
    with pytest.raises(OllamaError) as error:
        Stream(None, None).take({"error": "runner process has terminated"})
    assert error.value.crashed and not error.value.in_reply


@pytest.mark.spec("MOD-8")
def test_stream_stops_soon_after_the_reply_is_complete(monkeypatch):
    clock = iter(range(0, 1000))
    monkeypatch.setattr(model_module.time, "perf_counter", lambda: next(clock))
    stream = Stream(None, lambda content: content.endswith("}"))
    response = [
        json.dumps({"message": {"content": piece}}).encode()
        for piece in ['{"a": 1', "}", " junk", " more junk", " and more", " and more"]
    ]
    stream.read(response)
    assert (
        stream.reply == '{"a": 1}'
        and stream.final["early_stop"]
        and stream.final["done_reason"] == "complete"
    )
    assert stream.content.startswith('{"a": 1} junk')


@pytest.mark.spec("MOD-9")
@pytest.mark.parametrize(
    "context,shared",
    [(24576, (8192, 16384)), (4096, (1365, 2731)), (1200, (512, 1024)), (100000, (33333, 66667))],
)
def test_shared(context, shared):
    assert Calibrator.shared(context) == shared


@pytest.mark.spec("MOD-9")
def test_safe_ratio():
    calibrator = Calibrator("m")
    assert calibrator.safe_ratio() == STARTING_CHARS_PER_TOKEN
    calibrator.measured_chars_per_token = 3.0
    assert calibrator.safe_ratio() == 2.91
    calibrator.measured_chars_per_token = 9.0
    assert calibrator.safe_ratio() == 4.0
    calibrator.measured_chars_per_token = 1.0
    assert calibrator.safe_ratio() == 2.0


class Probed(Calibrator):
    def __init__(self, limit):
        super().__init__("m")
        self.limit, self.tried = limit, []

    def probe(self, tokens, num_ctx):
        self.tried.append((tokens, num_ctx))
        return num_ctx <= self.limit


GGUF = {"format": "gguf"}


@pytest.mark.spec("MOD-10")
def test_capacity():
    probed = Probed(30000)
    assert probed.capacity(24576, GGUF) == (24576, None) and probed.tried == [(2048, 24576)]
    probed = Probed(10000)
    good, bad = probed.capacity(24576, GGUF)
    assert good <= 10000 < bad and bad - good <= 0.1 * bad
    with pytest.raises(SystemExit, match="cannot hold even 1536"):
        Probed(1000).capacity(24576, GGUF)


def growing(monkeypatch, sizes, memory):
    sizes = iter(sizes)
    monkeypatch.setattr(Ollama, "loaded_models", staticmethod(lambda: next(sizes)))
    monkeypatch.setattr(Calibrator, "gpu_memory", classmethod(lambda cls: memory))
    return Probed(30000)


@pytest.mark.spec("MOD-10")
def test_a_growing_model_that_fits_is_read_once_in_a_sample(monkeypatch):
    probed = growing(
        monkeypatch,
        [[LoadedModel("other", 1e9, 4096), LoadedModel("m", 5e9, 2048)], [LoadedModel("m", 5.1e9, 2048)]],
        20e9,
    )
    assert probed.capacity(24576, {}) == (24576, None) and probed.tried == [(2048, 24576)]


@pytest.mark.spec("MOD-10")
def test_a_growing_model_that_does_not_fit_gets_the_capacity_from_its_rate(monkeypatch):
    probed = growing(monkeypatch, [[LoadedModel("m", 5e9, 2048)], [LoadedModel("m", 5.1e9, 2048)]], 7.03e9)
    assert probed.capacity(24576, {}) == (10240, 24576) and probed.tried == [(2048, 24576)]


@pytest.mark.spec("MOD-10")
def test_a_growing_model_whose_rate_fits_too_little_stops(monkeypatch):
    probed = growing(monkeypatch, [[LoadedModel("m", 5e9, 2048)], [LoadedModel("m", 5.1e9, 2048)]], 6.5e9)
    with pytest.raises(SystemExit, match="cannot hold even 1536"):
        probed.capacity(24576, {})


@pytest.mark.spec("MOD-10")
@pytest.mark.parametrize(
    ("sizes", "memory", "tried"),
    [
        ([None], 20e9, [(24576, 24576)]),
        (
            [[LoadedModel("m", 5e9, 2048)], [LoadedModel("m", 5.1e9, 2048)]],
            None,
            [(2048, 24576), (24576, 24576)],
        ),
        (
            [[LoadedModel("m", 5e9, 2048)], [LoadedModel("m", 5e9, 2048)]],
            4e9,
            [(2048, 24576), (24576, 24576)],
        ),
    ],
)
def test_a_growing_model_of_unknown_size_reads_the_whole_target(monkeypatch, sizes, memory, tried):
    probed = growing(monkeypatch, sizes, memory)
    assert probed.capacity(24576, {}) == (24576, None) and probed.tried == tried


@pytest.mark.spec("MOD-11")
def test_check_fit(monkeypatch):
    calibrator = Calibrator("big")
    monkeypatch.setattr(Calibrator, "gpu_memory", classmethod(lambda cls: 16e9))
    monkeypatch.setattr(Calibrator, "total_memory", staticmethod(lambda: 24e9))
    with pytest.raises(SystemExit, match="needs 15.0 GB for its weights alone"):
        calibrator.check_fit({"size": 15e9})
    calibrator.check_fit({"size": 10e9})
    calibrator.check_fit({"size": None})
    monkeypatch.setattr(Calibrator, "gpu_memory", classmethod(lambda cls: None))
    calibrator.check_fit({"size": 99e9})


@pytest.mark.spec("MOD-12", "MOD-14")
def test_calibrate_writes_the_measured_settings(fake_ollama, monkeypatch, no_sleep, tinker_home, capsys):
    monkeypatch.setattr(
        Ollama,
        "model_facts",
        staticmethod(
            lambda name: {
                "context_length": 40960,
                "capabilities": ["completion", "thinking"],
                "format": "gguf",
                "size": 5e9,
            }
        ),
    )
    monkeypatch.setattr(Calibrator, "gpu_memory", classmethod(lambda cls: 20e9))
    monkeypatch.setattr(
        Ollama,
        "read_raw",
        staticmethod(
            lambda name, prompt, options, keep_alive=0, timeout=0: {
                "prompt_eval_count": len(prompt),
                "prompt_eval_duration": 2e9,
            }
        ),
    )
    fake_ollama.reply({"content": "OK", "prompt_eval_count": 400, "eval_count": 2, "eval_duration": 1e8})
    answers = {task["prompt"]: task["answer"] for task in quality.tasks()}
    fake_ollama.reply(
        lambda messages: {"content": answers[messages[0]["content"]], "total_duration": 3e9}, times=2
    )
    fake_ollama.reply("not the answer", times=6)
    ids = [task["id"] for tier in quality.tiers() for task in tier]
    settings = Calibrator("m").run()
    saved = Models.settings("m")
    assert saved == settings and Home.store().get("models", "m") == settings
    assert saved["max_prompt_tokens"] == 13653 and saved["max_reply_tokens"] == 27307
    assert saved["fix_max_tokens"] == 4096 and saved["num_ctx"] == 40960 and saved["think"] == "high"
    assert saved["probes"] == [[2048, "read"]] and 2.0 <= saved["chars_per_token"] <= 4.0
    assert (
        saved["solved"] == 2 and saved["quality_tasks"] == ids and saved["quality_version"] == QUALITY_VERSION
    )
    assert saved["quality_results"] == [
        {"id": ids[0], "solved": True, "attempts": 1, "seconds": 3.0},
        {"id": ids[1], "solved": True, "attempts": 1, "seconds": 3.0},
        {"id": ids[2], "solved": False, "attempts": 3, "seconds": 0.0},
        {"id": ids[3], "solved": False, "attempts": 3, "seconds": 0.0},
    ]
    asked = fake_ollama.calls[-8:]
    assert all(call["think"] == "high" for call in asked)
    first_try = {"num_ctx": 40960, "num_predict": int(QUALITY_TASK_SECONDS * saved["write_tokens_per_s"])}
    assert all(call["options"] == first_try for call in asked)
    assert [dict(entry.entry, time=None) for entry in Home.store().entries("calibrations")] == [
        dict(settings, time=None)
    ]
    assert fake_ollama.unloaded[-1] == "m"
    out = capsys.readouterr().out
    ratio, read, write = saved["chars_per_token"], saved["read_tokens_per_s"], saved["write_tokens_per_s"]
    for line in (
        "Testing m on this machine (once per model, about a minute)",
        "m needs 5 GB (weights); this machine's GPU can use 20 GB",
        f"Checking it can read about {Calibrator.words(2048, ratio)} words at once (2,048 tokens, about",
        "Read it in 2s",
        "Solving 8 test tasks, easy to hard, up to 2 minutes each…",
        f"✅ Task {ids[0]} (1 attempt, 3s)",
        f"❌ Task {ids[2]} (3 attempts, 0s)",
        "Stopped after tier 2: neither task solved",
        "Solved 2 of 8",
    ):
        assert line in out
    assert (
        "✅ m is ready\n"
        f"   📖 Reads about {Calibrator.words(read, ratio)} words a second ({read:g} tok/s)\n"
        f"   ✍️ Writes about {Calibrator.words(write, ratio)} words a second ({write:g} tok/s)\n"
        f"   📥 Takes requests up to about {Calibrator.words(13653, ratio)} words (13,653 tokens)\n"
        f"   📤 Replies up to about {Calibrator.words(27307, ratio)} words (27,307 tokens)\n"
        "   🧠 Solved 2 of 8 test tasks (~3s an answer)\n"
        "   💭 Thinks before it answers (think: high)\n"
    ) in out
    assert all(len(line) <= 80 for line in out.splitlines() if "Testing" not in line)


@pytest.mark.spec("MOD-12", "JOB-3")
def test_a_resumed_calibration_keeps_its_measurement_and_asks_only_the_tasks_left(
    fake_ollama, monkeypatch, no_sleep, home_store
):
    monkeypatch.setattr(Ollama, "chat", JOURNALED_CHAT)
    monkeypatch.setattr(Ollama, "streamed", staticmethod(fake_ollama.chat))
    facts = {"context_length": 40960, "capabilities": ["completion"], "format": "gguf", "size": 5e9}
    monkeypatch.setattr(Ollama, "model_facts", staticmethod(lambda name: facts))
    monkeypatch.setattr(Calibrator, "gpu_memory", classmethod(lambda cls: 20e9))
    reads = []

    def read_raw(name, prompt, options, keep_alive=0, timeout=0):
        reads.append(options["num_ctx"])
        return {"prompt_eval_count": len(prompt), "prompt_eval_duration": 2e9}

    monkeypatch.setattr(Ollama, "read_raw", staticmethod(read_raw))
    answers = {task["prompt"]: task["answer"] for task in quality.tasks()}
    solved = lambda messages: {"content": answers[messages[0]["content"]], "total_duration": 3e9}
    fake_ollama.reply({"content": "OK", "prompt_eval_count": 400, "eval_count": 2, "eval_duration": 1e8})
    fake_ollama.reply(solved).reply(KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt), Jobs.run_here(["model", "calibrate", "m"]):
        Calibrator("m").run()
    first = fake_ollama.calls[-1]
    monkeypatch.setattr(Calibrator, "gpu_memory", classmethod(lambda cls: 8e9))
    reads.clear()
    fake_ollama.calls.clear()
    fake_ollama.reply(solved).reply("not the answer", times=6)
    with Jobs.run_here(Jobs.arguments(["resume", "#1"])):
        settings = Calibrator("m").run()
    assert reads == [] and settings["num_ctx"] == 40960 and settings["solved"] == 2
    assert len(fake_ollama.calls) == 7 and fake_ollama.calls[0]["options"] == first["options"]


@pytest.mark.spec("MOD-26")
@pytest.mark.parametrize(
    "tokens,ratio,text", [(10922, 4.4, "8,000"), (8192, 4.4, "6,000"), (300, 4.5, "225"), (25.1, 4.5, "19")]
)
def test_words_are_rounded_from_tokens(tokens, ratio, text):
    assert Calibrator.words(tokens, ratio) == text


@pytest.mark.spec("MOD-26")
def test_a_model_that_does_not_think_says_so_and_an_unmeasured_speed_is_a_question_mark():
    settings = {
        "think": None,
        "chars_per_token": 4.0,
        "read_tokens_per_s": None,
        "write_tokens_per_s": 12.5,
        "max_prompt_tokens": 2048,
        "max_reply_tokens": 4096,
        "solved": 0,
        "quality_tasks": [1, 2, 3],
        "quality_results": [],
    }
    summary = Calibrator("m").summary(settings)
    assert "📖 Reads ? words a second (? tok/s)" in summary and "(12.5 tok/s)" in summary
    assert summary.endswith("💭 Answers without thinking (think: false)") and "Solved 0 of 3" in summary


@pytest.mark.spec("MOD-12")
@pytest.mark.parametrize("tokens_per_s,text", [(None, "?"), (12.0, "12"), (12.5, "12.5")])
def test_speed_text(tokens_per_s, text):
    assert Calibrator.speed_text(tokens_per_s) == text


@pytest.mark.spec("MOD-25")
def test_a_reply_cut_off_before_an_answer_fails_its_task(fake_ollama):
    task = quality.tiers()[0][0]
    fake_ollama.reply({"content": task["answer"], "done_reason": "length"})
    fake_ollama.reply("not the answer", times=2)
    result = Calibrator("m").solve_task(task, True, 8192, None)
    assert result == {"id": task["id"], "solved": False, "attempts": 3, "seconds": 0.0}
    assert all(call["options"]["num_predict"] == QUALITY_REPLY_TOKENS for call in fake_ollama.calls)


@pytest.mark.spec("MOD-25")
def test_a_wrong_answer_is_asked_again_in_the_same_chat(fake_ollama):
    task = quality.tiers()[1][0]
    fake_ollama.reply({"content": "not the answer", "total_duration": 10e9})
    fake_ollama.reply({"content": task["answer"], "total_duration": 5e9})
    result = Calibrator("m").solve_task(task, "high", 8192, 10.0)
    assert result == {"id": task["id"], "solved": True, "attempts": 2, "seconds": 15.0}
    assert fake_ollama.calls[1]["messages"] == [
        {"role": "user", "content": task["prompt"]},
        {"role": "assistant", "content": "not the answer"},
        {"role": "user", "content": "That answer is wrong. Check your work and answer again."},
    ]
    assert [call["options"]["num_predict"] for call in fake_ollama.calls] == [1200, 1100]


@pytest.mark.spec("MOD-25")
def test_a_task_stops_when_its_seconds_run_out(fake_ollama):
    task = quality.tiers()[0][0]
    fake_ollama.reply({"content": "not the answer", "total_duration": 100e9})
    fake_ollama.reply({"content": "not the answer", "total_duration": 19.5e9})
    result = Calibrator("m").solve_task(task, None, 8192, 10.0)
    assert result == {"id": task["id"], "solved": False, "attempts": 2, "seconds": 119.5}
    assert [call["options"]["num_predict"] for call in fake_ollama.calls] == [1200, 200]


@pytest.mark.spec("MOD-25")
@pytest.mark.spec("MOD-26")
def test_the_probe_stops_after_a_tier_with_neither_task_solved(fake_ollama, capsys):
    fake_ollama.reply("not the answer", times=6)
    probe = Calibrator("m").quality(None, 8192, None)
    assert probe["solved"] == 0 and len(probe["quality_tasks"]) == 8 and len(probe["quality_results"]) == 2
    assert len(fake_ollama.calls) == 6
    assert "Stopped after tier 1: neither task solved" in capsys.readouterr().out


@pytest.mark.spec("MOD-29")
def test_retest_reruns_only_the_quality_probe_and_keeps_the_other_settings(fake_ollama, tinker_home, capsys):
    Models.keep("m", dict(MEASURED, write_tokens_per_s=10, quality_version=0, solved=5))
    fake_ollama.reply("not the answer", times=6)
    settings = Calibrator("m").retest()
    saved = Models.settings("m")
    assert saved == settings and saved == dict(saved, **MEASURED, write_tokens_per_s=10)
    assert saved["quality_version"] == QUALITY_VERSION and saved["solved"] == 0
    assert len(saved["quality_tasks"]) == 8 and len(saved["quality_results"]) == 2
    assert all(call["think"] == "high" for call in fake_ollama.calls)
    assert all(call["options"]["num_ctx"] == MEASURED["num_ctx"] for call in fake_ollama.calls)
    assert fake_ollama.calls[0]["options"]["num_predict"] == int(QUALITY_TASK_SECONDS * 10)
    assert fake_ollama.unloaded[-1] == "m"
    out = capsys.readouterr().out
    assert "Testing m again on the current test tasks" in out
    assert "✅ m is ready\n   🧠 Solved 0 of 8 test tasks" in out and "📖" not in out


@pytest.mark.spec("MOD-26")
@pytest.mark.spec("MOD-28")
@pytest.mark.parametrize(
    "results,line",
    [
        ([{"solved": False, "attempts": 3, "seconds": 9.0}], "🧠 Solved 0 of 8 test tasks\n"),
        (
            [
                {"solved": True, "attempts": 1, "seconds": 30.0},
                {"solved": True, "attempts": 1, "seconds": 49.0},
            ],
            "🧠 Solved 2 of 8 test tasks (~40s an answer)\n",
        ),
        (
            [
                {"solved": True, "attempts": 2, "seconds": 30.0},
                {"solved": False, "attempts": 3, "seconds": 99.0},
            ],
            "🧠 Solved 1 of 8 test tasks (1 after a retry, ~30s an answer)\n",
        ),
    ],
    ids=["none-solved", "no-retries", "with-a-retry"],
)
def test_the_summary_tells_retries_and_answer_time(results, line):
    settings = {
        "think": None,
        "chars_per_token": 4.0,
        "read_tokens_per_s": 10.0,
        "write_tokens_per_s": 12.5,
        "max_prompt_tokens": 2048,
        "max_reply_tokens": 4096,
        "solved": sum(result["solved"] for result in results),
        "quality_tasks": list(range(8)),
        "quality_results": results,
    }
    assert line in Calibrator("m").summary(settings)


@pytest.mark.spec("MOD-15")
def test_model_settings(make_model):
    model = make_model(num_batch=256, chars_per_token=9)
    assert (model.max_tokens, model.num_ctx, model.max_reply, model.fix_max) == (8192, 32768, 16384, 4096)
    assert model.options == {"num_batch": 256} and model.chars_per_token == 4.0
    assert model.level is None and model.think_now() == "high"
    assert model.limit_chars("s" * 100) == int(8192 * PROMPT_BUDGET_SHARE * 4.0) - 140
    assert model.limit_chars("", tokens=1000) == int(1000 * PROMPT_BUDGET_SHARE * 4.0) - 40


@pytest.mark.spec("MOD-16")
def test_ask_once(make_model, fake_ollama, model_log):
    fake_ollama.reply("the answer")
    model = make_model()
    assert model.ask("You help.", [Part("Question", "what?", True), Part("Empty", "")], "Ask") == Answer(
        "the answer"
    )
    messages = fake_ollama.calls[0]["messages"]
    assert messages[0] == {"role": "system", "content": "You help.\nNever call a tool or function."}
    assert messages[1] == {"role": "user", "content": "## Question\nwhat?"}
    assert fake_ollama.calls[0]["think"] == "high" and fake_ollama.calls[0]["options"]["num_ctx"] == 32768
    log = [entry for _, entry in model_log.store.entries("calls")]
    assert log[0]["reply"] == "the answer" and log[0]["label"].startswith("Ask [think high")


@pytest.mark.spec("TCH-9")
def test_an_ask_goes_on_a_conversation_and_adds_its_turns(make_model, fake_ollama):
    fake_ollama.reply("first").reply("second")
    model, conversation = make_model(), []
    model.ask("You help.", [Part("Question", "what?", True)], "Ask", conversation=conversation)
    model.ask("You help.", [Part("Check", "it printed 42", True)], "Ask", conversation=conversation)
    first, second = (call["messages"] for call in fake_ollama.calls)
    assert second[:2] == first and second[2] == {"role": "assistant", "content": "first"}
    assert second[3] == {"role": "user", "content": "## Check\nit printed 42"}
    assert conversation == [*second[1:], {"role": "assistant", "content": "second"}]


@pytest.mark.spec("MOD-22")
def test_a_model_logs_its_details_and_says_only_when_it_asks_again(model_log, fake_ollama, capsys):
    fake_ollama.reply("not json").reply('{"ok": 1}')
    model = Model(MODEL, MEASURED, 0, model_log)
    answer = model.ask_until_usable("s", [Part("Q", "q", True)], "Plan", lambda reply: reply.json()["ok"])
    assert answer.value == 1
    assert capsys.readouterr().out == "🔁 Working on it: no usable result yet, trying again\n"
    notes = [entry["note"] for _, entry in model_log.store.entries("calls") if "note" in entry]
    assert any(note.startswith("Plan (attempt 1)") for note in notes) and any(
        "not usable" in note for note in notes
    )
    stream = Stream("Plan", None)
    stream.thinking = 3
    assert stream.status() == "Working on it"


@pytest.mark.spec("MOD-16")
def test_an_answer_gives_its_value_when_it_is_usable_and_ends_when_it_is_not():
    assert Answer("ok").needed("No plan") == "ok"
    with pytest.raises(SystemExit, match=r"^No plan \(it ran out\)$"):
        Answer("", why="it ran out").needed("No plan")


def ask_a_question(model, **options):
    return model.ask("s", [Part("Q", "q", True)], "Ask", **options)


def cut(thinking="I was thinking about it", content=""):
    return {"content": content, "thinking": thinking, "done_reason": "length", "eval_count": 4096}


@pytest.mark.spec("MOD-17")
def test_a_reply_cut_while_thinking_gets_more_room(make_model, fake_ollama):
    fake_ollama.reply(cut()).reply("done")
    assert ask_a_question(make_model(), budget=2048) == Answer("done")
    assert [call["options"]["num_predict"] for call in fake_ollama.calls] == [2048, 4096]


@pytest.mark.spec("MOD-17")
def test_then_it_is_asked_without_thinking_to_conclude(make_model, fake_ollama):
    fake_ollama.reply(cut("the plan is to add")).reply("concluded")
    assert ask_a_question(make_model()) == Answer("concluded")
    second = fake_ollama.calls[1]
    assert second["think"] is False and "the plan is to add" in second["messages"][1]["content"]


@pytest.mark.spec("MOD-17")
def test_without_unthinking_retry_it_gives_up(make_model, fake_ollama):
    fake_ollama.reply(cut("half a thought"))
    assert ask_a_question(make_model(), unthinking_retry=False) == Answer(
        "", why="the reply ran out of room while still thinking", thought="half a thought"
    )


@pytest.mark.spec("MOD-17")
def test_a_cut_reply_whose_blocks_have_ended_is_kept(make_model, fake_ollama):
    answer = "<<<FILE a.py>>>\nx = 1\n<<<END>>>\nI"
    fake_ollama.reply(cut("t", answer))
    assert ask_a_question(make_model(), done_when=Reply.files_complete) == Answer(answer)
    assert len(fake_ollama.calls) == 1


@pytest.mark.spec("MOD-18")
def test_out_of_memory_shrinks_the_prompt_then_gives_up(make_model, fake_ollama, capsys):
    fake_ollama.reply(OllamaError("oom", oom=True)).reply("ok")
    assert ask_a_question(make_model()) == Answer("ok")
    assert "Out of GPU memory; trying again with a shorter prompt" in capsys.readouterr().out
    fake_ollama.reply(OllamaError("oom", oom=True), times=3)
    with pytest.raises(OllamaError, match="oom"):
        ask_a_question(make_model())


@pytest.mark.spec("MOD-18")
def test_a_stall_reloads_the_model(make_model, fake_ollama):
    fake_ollama.reply(OllamaError("stuck", stalled=True), times=2).reply("ok")
    assert ask_a_question(make_model()) == Answer("ok")
    assert fake_ollama.unloaded == [MODEL, MODEL]
    fake_ollama.reply(OllamaError("stuck", stalled=True), times=3)
    with pytest.raises(OllamaError):
        ask_a_question(make_model())


@pytest.mark.spec("MOD-18")
def test_a_rejected_think_level_falls_back(make_model, fake_ollama):
    fake_ollama.reply(OllamaError('invalid think value "high"')).reply(
        OllamaError("model does not support think")
    )
    fake_ollama.reply("ok")
    model = make_model()
    assert ask_a_question(model) == Answer("ok")
    assert [call["think"] for call in fake_ollama.calls] == ["high", True, None]
    assert model.think is None and model.think_rejected


@pytest.mark.spec("MOD-18")
def test_a_rejected_request_level_falls_back_to_true_then_none(make_model, fake_ollama, tinker_home):
    fake_ollama.show(MODEL, {"thinking": {"values": [False, "low", "medium"]}})
    fake_ollama.reply(OllamaError('invalid think value "medium"')).reply(
        OllamaError("model does not support think")
    )
    fake_ollama.reply("ok").reply("ok")
    model = make_model(level="medium")
    assert ask_a_question(model) == Answer("ok") and ask_a_question(model) == Answer("ok")
    assert [call["think"] for call in fake_ollama.calls] == ["medium", True, None, None]
    assert model.level == "medium" and model.think is None and model.think_rejected


@pytest.mark.spec("MOD-15")
@pytest.mark.parametrize(
    ("level", "values", "think"),
    [
        ("off", [False, "low", "high"], False),
        ("high", [False, "low", "high"], "high"),
        ("medium", [False, True], True),
        ("high", [], None),
    ],
)
def test_the_model_asks_at_the_requests_level_as_it_takes_it(
    make_model, fake_ollama, tinker_home, level, values, think
):
    fake_ollama.show(MODEL, {"thinking": {"values": values}} if values else {})
    fake_ollama.reply("ok")
    model = make_model(level=level)
    assert model.think == think and model.think_now() == think
    ask_a_question(model)
    assert [call["think"] for call in fake_ollama.calls] == [think]


@pytest.mark.spec("MOD-18")
def test_a_reply_error_is_asked_once_more_then_the_partial_is_used(make_model, fake_ollama, capsys):
    error = OllamaError("parse error", in_reply=True, partial="<<<FILE a.py>>>\nx")
    fake_ollama.reply(error, times=2)
    assert ask_a_question(make_model()) == Answer("<<<FILE a.py>>>\nx")
    assert len(fake_ollama.calls) == 2


@pytest.mark.spec("MOD-18")
def test_crashes_lower_a_limit_for_the_run_then_stop(make_model, fake_ollama, no_sleep, capsys):
    model = make_model(max_prompt_tokens=700)
    fake_ollama.reply(OllamaError("runner process has terminated", crashed=True), times=2).reply("ok")
    assert model.ask("s", [Part("Q", "q" * 5000, True)], "Ask") == Answer("ok")
    assert model.max_tokens == 630 and model.crashes == 2 and model.calibrated[0] == 700
    assert no_sleep.count(model_module.CRASH_RECOVERY_SECONDS) == 2
    fake_ollama.reply(OllamaError("runner failed", crashed=True), times=4)
    with pytest.raises(OllamaError, match="crashed 4 times on this call"):
        ask_a_question(make_model())


@pytest.mark.spec("MOD-18")
def test_a_crash_while_writing_lowers_the_longest_reply(make_model, fake_ollama, no_sleep):
    model = make_model()
    crash = OllamaError("runner failed", crashed=True, streamed=12000)
    fake_ollama.reply(crash, times=2).reply("ok")
    assert ask_a_question(model) == Answer("ok")
    assert model.max_reply == int(16384 * 0.9) and model.max_tokens == 8192


@pytest.mark.spec("MOD-18")
def test_any_other_error_is_raised(make_model, fake_ollama):
    fake_ollama.reply(OllamaError("model not found"))
    with pytest.raises(OllamaError, match="model not found"):
        ask_a_question(make_model())


@pytest.mark.spec("MOD-19")
def test_a_prompt_too_large_is_relaxed_then_refused(make_model, fake_ollama, model_log):
    fake_ollama.reply("ok")
    model = make_model(max_prompt_tokens=512)
    exact = Part("File", "c" * 3000, True, exact=True)
    assert model.ask("s", [exact], "Ask") == Answer("ok")
    assert any(
        "shortening every part" in entry.get("note", "") for _, entry in model_log.store.entries("calls")
    )
    assert "[...]" in fake_ollama.calls[0]["messages"][1]["content"]
    with pytest.raises(PromptTooLarge):
        model.ask("s", [Part(f"P{number}", "p" * 1000, True) for number in range(10)], "Ask")


@pytest.mark.spec("MOD-20")
def test_ask_until_usable(make_model, fake_ollama, monkeypatch):
    fake_ollama.reply("not json").reply('{"ok": true}')
    answer = make_model().ask_until_usable(
        "s", [Part("Q", "q", True)], "Plan", lambda reply: reply.json()["ok"]
    )
    assert answer == Answer(True)
    assert (
        "Your previous reply was not usable (no JSON object in reply)"
        in fake_ollama.calls[1]["messages"][1]["content"]
    )
    assert [call["label"].split(" [")[0] for call in fake_ollama.calls] == [
        "Plan (attempt 1)",
        "Plan (attempt 2)",
    ]
    fake_ollama.reply("no", times=2)
    answer = make_model().ask_until_usable(
        "s", [Part("Q", "q", True)], "Plan", lambda reply: reply.json(), attempts=2
    )
    assert (
        answer.value is None and answer.why == "no usable reply after 2 attempt(s): no JSON object in reply"
    )
    model = make_model()

    def too_large(*args, **kwargs):
        raise PromptTooLarge("too big")

    monkeypatch.setattr(model, "ask", too_large)
    answer = model.ask_until_usable("s", [], "Plan", lambda reply: reply)
    assert answer.value is None and "even shortened, the prompt does not fit" in answer.why
    assert "(too big)" in answer.why and "tinker model calibrate" in answer.why


@pytest.mark.spec("MOD-4")
def test_learn_chars_per_token(make_model):
    model = make_model()
    too_few_tokens = 40
    model.learn_chars_per_token(3000, too_few_tokens)
    assert model.recent_chars_per_token == [] and model.learned_chars_per_token() is None
    for chars in (3100, 2900, 3300, 3500, 3200):
        model.learn_chars_per_token(chars, 1000)
    assert model.chars_per_token == 2.9 and model.learned_chars_per_token() == 2.9
    model.learn_chars_per_token(1000, 1000)
    assert model.chars_per_token == 2.0
    for _ in range(25):
        model.learn_chars_per_token(3000, 1000)
    assert len(model.recent_chars_per_token) == 20 and model.chars_per_token == 3.0


@pytest.mark.spec("MOD-21")
def test_other_models_are_unloaded_and_a_grown_model_too(make_model, fake_ollama, monkeypatch):
    monkeypatch.setattr(
        Ollama,
        "loaded_models",
        staticmethod(
            lambda: [LoadedModel("other", 1, 4096), LoadedModel("embed", 1), LoadedModel(MODEL, 1, 2048)]
        ),
    )
    Ollama.embedders.add("embed")
    fake_ollama.reply("ok")
    ask_a_question(make_model())
    assert fake_ollama.unloaded == ["other"]
    sizes = iter([10e9, 11e9, 12e9, 15e9])
    monkeypatch.setattr(
        Ollama, "loaded_models", staticmethod(lambda: [LoadedModel(MODEL, next(sizes), 2048)])
    )
    monkeypatch.setattr(Calibrator, "gpu_memory", classmethod(lambda cls: 16e9))
    model = Model(MODEL, MEASURED, 300, make_model().log, max_growth=1.15)
    for _ in range(3):
        model.check_memory()
    assert fake_ollama.unloaded == ["other"]
    model.check_memory()
    assert fake_ollama.unloaded == ["other", MODEL]


@pytest.mark.spec("MOD-13")
def test_a_failed_probe_is_recorded_and_waited_out(monkeypatch, fake_ollama, no_sleep, capsys):
    def crash(name, prompt, options, keep_alive=0, timeout=0):
        raise OllamaError("llama runner process has terminated", crashed=True)

    monkeypatch.setattr(Ollama, "read_raw", staticmethod(crash))
    monkeypatch.setattr(Ollama, "installed_models", staticmethod(lambda: [{"name": "m"}]))
    calibrator = Calibrator("m")
    assert calibrator.probe(4096, 8192) is None
    assert calibrator.probe_history == [[4096, "crashed"]] and model_module.CRASH_RECOVERY_SECONDS in no_sleep
    assert (
        fake_ollama.unloaded == ["m"]
        and "Too much for this machine (llama runner process has terminated)" in capsys.readouterr().out
    )
    monkeypatch.setattr(Ollama, "installed_models", staticmethod(lambda: None))
    with pytest.raises(SystemExit, match="Ollama stopped answering during calibration"):
        calibrator.probe(4096, 8192)


@pytest.mark.spec("MOD-10")
def test_a_probe_keeps_the_model_loaded(monkeypatch):
    kept = []

    def read(name, prompt, options, keep_alive=0, timeout=0):
        kept.append(keep_alive)
        return {"prompt_eval_count": len(prompt), "prompt_eval_duration": 1e9}

    monkeypatch.setattr(Ollama, "read_raw", staticmethod(read))
    Calibrator("m").probe(2048, 4096)
    assert kept == [model_module.CALIBRATION_KEEP_ALIVE]


def test_a_raw_read_sends_its_keep_alive(monkeypatch):
    sent = []

    def urlopen(request, timeout):
        sent.append(json.loads(request.data))
        return Body(b'{"response": "1"}')

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    Ollama.read_raw("gone", "12", {})
    Ollama.read_raw("stays", "12", {}, "5m")
    assert [payload["keep_alive"] for payload in sent] == [0, "5m"]


@pytest.mark.spec("MOD-13")
def test_a_gguf_model_that_crashes_is_read_in_pieces(monkeypatch, no_sleep, fake_ollama, capsys):
    reads = []

    def read(name, prompt, options, keep_alive=0, timeout=0):
        reads.append(dict(options))
        if "num_batch" not in options:
            raise OllamaError("runner failed", crashed=True)
        return {"prompt_eval_count": len(prompt), "prompt_eval_duration": 1e9}

    monkeypatch.setattr(Ollama, "read_raw", staticmethod(read))
    monkeypatch.setattr(Ollama, "installed_models", staticmethod(lambda: [{"name": "m"}]))
    calibrator = Calibrator("m")
    assert GgufReading(calibrator).reads(16384) is True and calibrator.options == {"num_batch": 256}
    assert reads[0]["num_ctx"] == 16384 and reads[1]["num_batch"] == 256
    assert "Read it in smaller pieces (num_batch 256)" in capsys.readouterr().out


@pytest.mark.spec("MOD-14")
def test_the_first_chat_finds_the_think_setting(fake_ollama):
    fake_ollama.reply(OllamaError('invalid think value "high"')).reply(
        {"content": "OK", "prompt_eval_count": 300}
    )
    assert Calibrator("m").first_chat({"capabilities": ["thinking"]}, 4096) is True
    assert [call["think"] for call in fake_ollama.calls] == ["high", True]
    fake_ollama.reply("OK")
    assert Calibrator("m").first_chat({"capabilities": ["completion"]}, 4096) is None
    assert fake_ollama.calls[-1]["think"] is None
    fake_ollama.reply(OllamaError("model requires more system memory"))
    with pytest.raises(SystemExit, match="m does not run"):
        Calibrator("m").first_chat({"capabilities": []}, 4096)


@pytest.mark.spec("MOD-14")
def test_the_first_chat_asks_again_at_4096_when_the_target_does_not_run(fake_ollama, no_sleep):
    fake_ollama.reply(OllamaError("runner process has terminated", crashed=True)).reply("OK")
    assert Calibrator("m").first_chat({"capabilities": ["completion"]}, 24576) is None
    assert [call["options"]["num_ctx"] for call in fake_ollama.calls] == [24576, 4096]
    assert fake_ollama.calls[0]["keep_alive"] not in (0, "0") and fake_ollama.unloaded == ["m"]
    fake_ollama.reply(OllamaError("crashed", crashed=True), times=2)
    with pytest.raises(SystemExit, match="m does not run"):
        Calibrator("m").first_chat({"capabilities": []}, 24576)


@pytest.mark.spec("RVW-2")
@pytest.mark.parametrize(
    "level, values, taken",
    [
        ("off", [False, True], False),
        ("high", [False, True], True),
        ("medium", [False, True], True),
        ("low", [False, True], False),
        ("low", [True], True),
        ("medium", [False, "low", "medium", "xhigh"], "medium"),
        ("high", [False, "low", "medium", "xhigh"], "xhigh"),
        ("high", [False, "low", "medium"], "medium"),
        ("low", ["medium", "high"], "medium"),
        ("off", [False, "low", "medium", "xhigh"], False),
        ("high", [], None),
        ("off", [], None),
    ],
)
def test_think_levels_map_a_level_to_the_setting_the_model_takes(level, values, taken):
    assert ThinkLevels.taken(level, values) == taken


@pytest.mark.spec("RVW-2")
def test_think_levels_are_read_once_per_model_and_digest(fake_ollama, tinker_home):
    fake_ollama.show("m", {"thinking": {"values": [False, "low", "medium", "xhigh"]}})
    assert ThinkLevels.values("m") == [False, "low", "medium", "xhigh"]
    assert ThinkLevels.values("m") == [False, "low", "medium", "xhigh"]
    assert fake_ollama.shown == ["m"]
    fake_ollama.show("m", {"thinking": {"values": [False, True]}}, digest="d2")
    assert ThinkLevels.values("m") == [False, True] and fake_ollama.shown == ["m", "m"]
    fake_ollama.show("m", {"thinking": {"values": [False, "low", "high"]}}, digest="d2")
    assert ThinkLevels.read("m") == [False, "low", "high"]
    assert ThinkLevels.values("m") == [False, "low", "high"] and fake_ollama.shown == ["m", "m", "m"]


@pytest.mark.spec("RVW-2")
def test_think_levels_keep_a_model_without_thinking_as_empty(fake_ollama, tinker_home):
    fake_ollama.show("embed", {"capabilities": ["embedding"]})
    assert ThinkLevels.values("embed") == [] and ThinkLevels.values("embed") == []
    assert fake_ollama.shown == ["embed"]


@pytest.mark.spec("RVW-2")
def test_think_levels_do_not_keep_a_failed_read(fake_ollama, tinker_home):
    assert ThinkLevels.values("gone") == [] and ThinkLevels.values("gone") == []
    assert fake_ollama.shown == ["gone", "gone"]


GIB = 2**30


@pytest.mark.spec("MOD-30")
@pytest.mark.parametrize(
    "memory, offered",
    [
        (8 * GIB, "lfm3-audio:2b"),
        (16 * GIB, "lfm3-audio:2b"),
        (24 * GIB, "gemma4:e2b"),
        (64 * GIB, "gemma4:e4b"),
        (4 * GIB, "lfm3-audio:2b"),
        (None, "lfm3-audio:2b"),
    ],
)
def test_the_audio_offer_is_the_largest_model_within_a_quarter_of_memory(monkeypatch, memory, offered):
    monkeypatch.setattr(Calibrator, "total_memory", staticmethod(lambda: memory))
    assert Models.audio_offer() == offered


@pytest.mark.spec("MOD-30")
def test_the_audio_offer_asks_with_the_download_size():
    assert Models.audio_question("lfm3-audio:2b") == (
        "🎧 To hear it I can get lfm3-audio:2b (1.7 GB), which fits this machine. Get it?"
    )


def pull_lines(*lines):
    return Body(b"".join(json.dumps(line).encode() + b"\n" for line in lines))


@pytest.mark.spec("MOD-30")
def test_a_pull_streams_the_model_and_shows_how_much_is_downloaded(monkeypatch):
    sent = []
    heard = heard_of("live")

    def urlopen(request, timeout):
        sent.append((request.full_url, json.loads(request.data)))
        return pull_lines(
            {"status": "pulling manifest"},
            {"status": "pulling abc", "total": 1_700_000_000, "completed": 800_000_000},
            {"status": "success"},
        )

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    Ollama.pull("lfm3-audio:2b")
    assert sent[0][0].endswith("/api/pull")
    assert sent[0][1] == {"model": "lfm3-audio:2b", "stream": True}
    assert ("live", "Getting lfm3-audio:2b: 0.8 / 1.7 GB") in heard


@pytest.mark.spec("MOD-30")
def test_a_pull_error_line_is_an_ollama_error(monkeypatch):
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda request, timeout: pull_lines({"error": "pull model manifest: not found"}),
    )
    with pytest.raises(OllamaError, match="not found"):
        Ollama.pull("nope")


@pytest.mark.spec("MOD-30")
def test_a_pull_that_never_succeeds_is_an_ollama_error(monkeypatch):
    monkeypatch.setattr(
        urllib.request, "urlopen", lambda request, timeout: pull_lines({"status": "pulling abc"})
    )
    with pytest.raises(OllamaError):
        Ollama.pull("cut-off")


@pytest.mark.spec("MOD-30")
def test_a_pull_that_cannot_reach_ollama_is_an_ollama_error(monkeypatch):
    def fail(request, timeout):
        raise urllib.error.URLError("refused")

    monkeypatch.setattr(urllib.request, "urlopen", fail)
    with pytest.raises(OllamaError, match="Could not reach Ollama"):
        Ollama.pull("lfm3-audio:2b")
