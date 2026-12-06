import _socket
import datetime
import json
import socket
import threading
import urllib.error
import urllib.request

import pytest
from conftest import ask, confirmed_trait, quick_model_replying

from tinkerkit.build.project import TrackedWork, ending
from tinkerkit.jobs import Jobs, Queue
from tinkerkit.knowledge.principles import Principle, Principles
from tinkerkit.memory import dream as dream_module
from tinkerkit.memory import memories as memory_views
from tinkerkit.memory import routes as route_views
from tinkerkit.memory.dream import (
    Dream,
    LiveGraph,
    MemoryGraph,
    Mind,
    batch_json,
    by_speaker,
    episode_chars,
    gist_alone,
    show_dream,
    show_memory_graph,
    show_self,
)
from tinkerkit.memory.memories import Memories, Notes, Questions, Scratchpad, Traits
from tinkerkit.memory.reflection import asked, shown_memory
from tinkerkit.model.models import Models, Ollama, OllamaError
from tinkerkit.prompts import Prompts
from tinkerkit.ranking import Retriever
from tinkerkit.settings import DREAM_BATCH_EPISODES, REFLECT_THOUGHTS, Config, Home
from tinkerkit.store import Log

NOW = datetime.datetime(2026, 11, 11, 12, 0, 0)
EARLIER = datetime.datetime(2026, 11, 1, 9, 0, 0)


@pytest.fixture(autouse=True)
def ollama_in_reach(monkeypatch):
    monkeypatch.setattr(Ollama, "installed_models", staticmethod(lambda: []))


def episode(chat="telegram:1", message="list the files"):
    return Scratchpad.write(
        {"chat": chat, "message": message, "reply": "Done.", "status": "answered"}, EARLIER
    )


def memories():
    return Memories(Retriever(None))


def dream(phase=lambda step: None):
    return Dream(Retriever(None), phase)


def stored(memory_id):
    return Home.store().get(Memories.MEMORIES, memory_id)


def replying(monkeypatch, *replies, lasts=None, digest=None):
    queue = list(replies)

    def reply(messages):
        if messages[0]["content"] == Prompts.DREAM_LASTS_SYSTEM:
            return json.dumps({"lasts": lasts or {}})
        if messages[0]["content"] == Prompts.DREAM_DIGEST_SYSTEM:
            return digest_reply(digest, json.loads(messages[1]["content"])["text"])
        return json.dumps(queue.pop(0))

    return quick_model_replying(monkeypatch, reply)


def digest_reply(digest, text):
    if digest is None:
        return "no summary"
    return json.dumps({"summary": digest(text)})


def digest_texts(asked):
    return [
        json.loads(messages[1]["content"])["text"]
        for messages in asked
        if messages[0]["content"] == Prompts.DREAM_DIGEST_SYSTEM
    ]


def lasts_calls(asked):
    return [
        json.loads(messages[1]["content"])
        for messages in asked
        if messages[0]["content"] == Prompts.DREAM_LASTS_SYSTEM
    ]


def dream_events():
    return [
        {key: value for key, value in logged.entry.items() if key != "time"}
        for logged in Home.store().entries("dream events")
    ]


@pytest.mark.spec("DRM-3")
def test_consolidate_adds_a_memory_citing_the_batch_and_dreams_it(home_store, monkeypatch):
    first = episode()
    asked = replying(
        monkeypatch,
        {
            "add": [
                {
                    "kind": "person",
                    "gist": "likes short replies",
                    "text": "Wants it brief.",
                    "sources": [first["id"]],
                }
            ]
        },
    )
    dream().consolidate(NOW)
    memory = memories().living()[0]
    assert (memory["gist"], memory["strength"], memory["sources"]) == (
        "likes short replies",
        1,
        [first["id"]],
    )
    assert asked[0][0]["content"] == Prompts.DREAM_CONSOLIDATE_SYSTEM
    assert first["id"] in asked[0][1]["content"]
    assert Scratchpad.fresh() == []
    assert "gist" not in Home.store().get(Scratchpad.EPISODES, first["id"])


@pytest.mark.spec("DRM-3")
def test_consolidate_gists_an_episode_answered_in_words_as_what_tinker_said():
    assert (
        "An episode where Tinker ran no command is gisted as what Tinker said (advice, an answer), "
        "never as an action it took, even when the reply names a command"
    ) in Prompts.DREAM_CONSOLIDATE_SYSTEM


@pytest.mark.spec("DRM-3")
def test_consolidate_gists_a_routed_episode_as_the_command_chosen():
    assert (
        "An episode with routed lines is gisted as the command Tinker chose, never as its result"
    ) in Prompts.DREAM_CONSOLIDATE_SYSTEM


@pytest.mark.spec("DRM-3")
def test_a_routed_episode_is_not_a_question_answered_in_words():
    words = {"message": "how tall is everest", "reply": "8.8 km", "status": "answered"}
    routed = {"message": "list my files", "reply": "/ls", "routed": ["/ls"], "status": "answered"}
    assert dream_module.answered_in_words([words, routed]) == [words]


@pytest.mark.spec("DRM-3", "INS-4")
def test_an_instruction_episode_is_not_a_question_answered_in_words():
    words = {"message": "how tall is everest", "reply": "8.8 km", "status": "answered"}
    proposed = {
        "message": "/instruct create an empty file",
        "reply": "🖥 I think you meant `touch x`",
        "instruction": True,
        "status": "answered",
    }
    assert dream_module.answered_in_words([words, proposed]) == [words]


@pytest.mark.spec("DRM-3")
def test_a_failed_episode_is_not_a_question_answered_in_words():
    words = {"message": "how tall is everest", "reply": "8.8 km", "status": "answered"}
    failed = {"message": "how tall is k2", "reply": "9 km", "status": "failed"}
    assert dream_module.answered_in_words([words, failed]) == [words]


@pytest.mark.spec("DRM-3")
def test_consolidate_names_who_said_each_part_of_an_episode(home_store, monkeypatch):
    chat = Scratchpad.write(
        {"chat": "console", "message": "who are you?", "reply": "I'm Tinker.", "status": "answered"}, EARLIER
    )
    run = Scratchpad.write(
        {"chat": "console", "request": "list files", "line": "ls", "output": "a.py", "code": 0}, EARLIER
    )
    asked = replying(monkeypatch, {})
    dream().consolidate(NOW)
    shown = json.loads(asked[0][1]["content"])["episodes"]
    assert [(episode["id"], episode["chat"], episode["person"], episode["tinker"]) for episode in shown] == [
        (chat["id"], "console", {"message": "who are you?"}, {"reply": "I'm Tinker.", "status": "answered"}),
        (run["id"], "console", {"request": "list files"}, {"line": "ls", "output": "a.py", "code": 0}),
    ]
    assert {"message", "reply", "request", "line"}.isdisjoint(shown[0] | shown[1])


def question(message="what is the capital of France?", reply="Paris.", **changes):
    return Scratchpad.write(
        dict({"chat": "telegram:1", "message": message, "reply": reply, "status": "answered"}, **changes),
        EARLIER,
    )


@pytest.mark.spec("DRM-3")
def test_dream_asks_how_long_each_question_lasts_and_adds_an_answer_with_its_lasts(home_store, monkeypatch):
    asked = question()
    replying(monkeypatch, {}, lasts={asked["id"]: "month"})
    dream().consolidate(NOW)
    memory = memories().living()[0]
    assert (memory["kind"], memory["gist"], memory["text"], memory["lasts"], memory["sources"]) == (
        "answer",
        "what is the capital of France?",
        "Paris.",
        "month",
        [asked["id"]],
    )


@pytest.mark.spec("DRM-3")
def test_lasts_is_asked_apart_with_only_the_questions_and_no_memories(home_store, monkeypatch):
    memories().add("person", "files", "likes to list the files", ["e0"], EARLIER)
    ran = question("list the files", "a.py.", commands=[])
    asked = question()
    asked_model = replying(monkeypatch, {})
    dream().consolidate(NOW)
    assert lasts_calls(asked_model) == [
        {"episodes": [dream_module.by_speaker(asked)], "questions": [asked["id"]]}
    ]
    consolidate = json.loads(asked_model[0][1]["content"])
    assert asked_model[0][0]["content"] == Prompts.DREAM_CONSOLIDATE_SYSTEM
    assert [shown["id"] for shown in consolidate["episodes"]] == [ran["id"], asked["id"]]
    assert "questions" not in consolidate


@pytest.mark.spec("DRM-3")
def test_dream_asks_no_lasts_when_no_question_was_answered_in_words(home_store, monkeypatch):
    question("list the files", "a.py.", commands=[])
    asked_model = replying(monkeypatch, {})
    dream().consolidate(NOW)
    assert len(asked_model) == 1
    assert lasts_calls(asked_model) == []


@pytest.mark.spec("DRM-3")
def test_the_lasts_prompt_says_how_long_an_answer_holds_and_the_consolidate_prompt_does_not():
    assert "always for a fact that does not change" in Prompts.DREAM_LASTS_SYSTEM
    assert Prompts.DREAM_LASTS_SYSTEM.endswith('{"lasts":{"e1":"always|month|day|never"}}')
    assert "lasts" not in Prompts.DREAM_CONSOLIDATE_SYSTEM
    assert Prompts.DREAM_CONSOLIDATE_SYSTEM.count('"gists":{"e1":"..."}}') == 1


@pytest.mark.spec("DRM-3")
def test_lasts_in_the_consolidate_reply_makes_no_answer(home_store, monkeypatch):
    asked = question()
    replying(monkeypatch, {"lasts": {asked["id"]: "always"}})
    dream().consolidate(NOW)
    assert memories().living() == []


@pytest.mark.spec("DRM-3")
def test_an_unreadable_lasts_reply_makes_no_answers_but_the_batch_is_dreamt(home_store, monkeypatch):
    asked = question()

    def reply(messages):
        if messages[0]["content"] == Prompts.DREAM_LASTS_SYSTEM:
            return "no lasts"
        return json.dumps({"gists": {asked["id"]: "asked the capital of France"}})

    quick_model_replying(monkeypatch, reply)
    dream().consolidate(NOW)
    assert memories().living() == []
    assert Scratchpad.fresh() == []
    assert Home.store().get(Scratchpad.EPISODES, asked["id"])["gist"] == "asked the capital of France"


@pytest.mark.spec("DRM-3")
def test_dream_makes_no_answer_from_commands_memory_never_or_the_model(home_store, monkeypatch):
    plain = question()
    ran = question("free space?", "9 GB.", commands=[])
    recalled = question("my shell?", "zsh.", status="remembered")
    changing = question("what time is it?", "12:00.")
    asked_model = replying(
        monkeypatch,
        {
            "add": [
                {
                    "kind": "answer",
                    "gist": "capital?",
                    "text": "Paris.",
                    "sources": [plain["id"]],
                    "lasts": "always",
                }
            ],
        },
        lasts={
            ran["id"]: "always",
            recalled["id"]: "always",
            changing["id"]: "never",
            plain["id"]: "week",
            "e99": "always",
        },
    )
    dream().consolidate(NOW)
    assert memories().living() == []
    assert lasts_calls(asked_model)[0]["questions"] == [plain["id"], changing["id"]]


@pytest.mark.spec("DRM-3")
def test_consolidate_leaves_an_answer_the_model_updates_or_retires(home_store, monkeypatch):
    updated = memories().add("answer", "what is the capital of France?", "Paris.", ["e0"], EARLIER, "always")
    retired = memories().add("answer", "how high is Everest?", "8,849 m.", ["e0"], EARLIER, "always")
    asked = episode()
    replying(
        monkeypatch,
        {
            "update": [{"id": updated["id"], "text": "Lyon.", "sources": [asked["id"]]}],
            "retire": [{"id": retired["id"], "why": "stale", "sources": [asked["id"]]}],
        },
    )
    dream().consolidate(NOW)
    assert [(memory["id"], memory["text"]) for memory in memories().living()] == [
        (updated["id"], "Paris."),
        (retired["id"], "8,849 m."),
    ]


@pytest.mark.spec("DRM-3")
def test_consolidate_recalls_no_answer_memories(home_store, monkeypatch):
    answer = memories().add("answer", "list the files?", "a.py and b.py.", ["e0"], EARLIER, "always")
    person = memories().add("person", "files", "likes to list the files", ["e0"], EARLIER)
    episode()
    asked = replying(monkeypatch, {})
    dream().consolidate(NOW)
    shown = [memory["id"] for memory in json.loads(asked[0][1]["content"])["memories"]]
    assert person["id"] in shown
    assert answer["id"] not in shown


@pytest.mark.spec("DRM-3")
def test_consolidate_updates_the_living_answer_to_the_same_message(home_store, monkeypatch):
    kept = memories().add("answer", "what is the capital of France?", "Lyon.", ["e0"], EARLIER, "day")
    asked = question()
    replying(monkeypatch, {}, lasts={asked["id"]: "always"})
    dream().consolidate(NOW)
    [memory] = memories().living()
    assert (memory["id"], memory["text"], memory["lasts"], memory["sources"], memory["last_seen"]) == (
        kept["id"],
        "Paris.",
        "always",
        ["e0", asked["id"]],
        NOW.isoformat(timespec="seconds"),
    )


@pytest.mark.spec("DRM-3")
def test_consolidate_puts_a_correcting_answer_under_the_question_first_asked(home_store, monkeypatch):
    corrected = question(
        "no, I meant the capital of Spain", "Madrid.", corrects="what is the capital of France?"
    )
    replying(monkeypatch, {}, lasts={corrected["id"]: "always"})
    dream().consolidate(NOW)
    [memory] = memories().living()
    assert (memory["gist"], memory["text"], memory["sources"]) == (
        "what is the capital of France?",
        "Madrid.",
        [corrected["id"]],
    )


@pytest.mark.spec("DRM-3")
def test_consolidate_updates_the_living_answer_to_the_corrected_question(home_store, monkeypatch):
    kept = memories().add("answer", "what is the capital of France?", "Lyon.", ["e0"], EARLIER, "day")
    corrected = question("no, the real capital", "Paris.", corrects="what is the capital of France?")
    replying(monkeypatch, {}, lasts={corrected["id"]: "always"})
    dream().consolidate(NOW)
    [memory] = memories().living()
    assert (memory["id"], memory["gist"], memory["text"], memory["lasts"], memory["sources"]) == (
        kept["id"],
        "what is the capital of France?",
        "Paris.",
        "always",
        ["e0", corrected["id"]],
    )


@pytest.mark.spec("REM-3")
def test_an_answer_memory_needs_how_long_it_lasts():
    with pytest.raises(ValueError):
        memories().add("answer", "what is 2+2?", "4.", ["e1"], NOW)


@pytest.mark.spec("DRM-3")
def test_consolidate_stores_the_gist_of_each_batch_episode(home_store, monkeypatch):
    first = episode()
    second = episode(message="read the log")
    replying(
        monkeypatch,
        {
            "gists": {
                first["id"]: "listed 12 files in ~/notes",
                second["id"]: "",
                "e99": "not in the batch",
            }
        },
    )
    dream().consolidate(NOW)
    assert Home.store().get(Scratchpad.EPISODES, first["id"])["gist"] == "listed 12 files in ~/notes"
    assert "gist" not in Home.store().get(Scratchpad.EPISODES, second["id"])
    assert Home.store().get(Scratchpad.EPISODES, "e99") is None


@pytest.mark.spec("DRM-3")
def test_dream_drops_gists_and_lasts_not_given_as_maps_of_strings(home_store, monkeypatch):
    first = episode()
    asked = question()
    replying(
        monkeypatch,
        {"gists": [{"id": first["id"], "gist": "listed 12 files"}]},
        lasts={asked["id"]: ["always"]},
    )
    dream().consolidate(NOW)
    assert "gist" not in Home.store().get(Scratchpad.EPISODES, first["id"])
    assert memories().living() == []


@pytest.mark.spec("DRM-3")
def test_a_change_citing_no_episode_or_one_outside_the_batch_is_dropped(home_store, monkeypatch):
    first = episode()
    replying(
        monkeypatch,
        {
            "add": [
                {"kind": "fact", "gist": "none cited", "text": "x", "sources": []},
                {"kind": "fact", "gist": "outside", "text": "x", "sources": [first["id"], "e99"]},
            ]
        },
    )
    dream().consolidate(NOW)
    assert memories().living() == []
    assert Scratchpad.fresh() == []


@pytest.mark.spec("DRM-3")
def test_confirm_adds_strength_and_update_keeps_its_sources(home_store, monkeypatch):
    first = episode()
    kept = memories().add("fact", "uses zsh", "The shell is zsh.", ["e0"], EARLIER)
    changed = memories().add("fact", "likes tabs", "Indents with tabs.", ["e0"], EARLIER)
    replying(
        monkeypatch,
        {
            "confirm": [{"id": kept["id"], "sources": [first["id"]]}],
            "update": [
                {
                    "id": changed["id"],
                    "gist": "likes spaces",
                    "text": "Indents with spaces.",
                    "sources": [first["id"]],
                }
            ],
        },
    )
    dream().consolidate(NOW)
    assert (stored(kept["id"])["strength"], stored(kept["id"])["last_seen"]) == (2, NOW.isoformat())
    assert stored(kept["id"])["sources"] == ["e0", first["id"]]
    assert stored(changed["id"])["gist"] == "likes spaces"
    assert stored(changed["id"])["sources"] == ["e0", first["id"]]


@pytest.mark.spec("DRM-3", "KNW-11")
def test_an_add_like_a_living_memory_of_its_kind_confirms_that_one(home_store, monkeypatch):
    first = episode()
    kept = memories().add("person", "likes short replies", "Wants replies brief.", ["e0"], EARLIER)
    other_kind = memories().add("fact", "uses zsh", "The shell is zsh.", ["e0"], EARLIER)
    replying(
        monkeypatch,
        {
            "add": [
                {
                    "kind": "person",
                    "gist": "likes short replies",
                    "text": "Wants replies brief.",
                    "sources": [first["id"]],
                },
                {"kind": "person", "gist": "uses zsh", "text": "The shell is zsh.", "sources": [first["id"]]},
            ]
        },
    )
    dream().consolidate(NOW)
    assert (stored(kept["id"])["strength"], stored(kept["id"])["last_seen"]) == (2, NOW.isoformat())
    assert stored(kept["id"])["sources"] == ["e0", first["id"]]
    assert stored(other_kind["id"])["strength"] == 1
    assert [(memory["kind"], memory["gist"]) for memory in memories().living()] == [
        ("person", "likes short replies"),
        ("fact", "uses zsh"),
        ("person", "uses zsh"),
    ]
    assert [(event["change"], event["gist"]) for event in dream_events()] == [
        ("confirm", "likes short replies"),
        ("add", "uses zsh"),
    ]


def failed_episode():
    return Scratchpad.write(
        {"chat": "telegram:1", "message": "list the files", "reply": "Oops.", "status": "failed"}, EARLIER
    )


def failed_run():
    return Scratchpad.write({"chat": "telegram:1", "request": "rm x", "line": "rm x", "code": 1}, EARLIER)


@pytest.mark.spec("DRM-3")
def test_a_confirm_leaves_out_failed_episodes_and_runs_and_drops_with_none_left(home_store, monkeypatch):
    sound, failed, broken = episode(), failed_episode(), failed_run()
    mixed = memories().add("fact", "uses zsh", "The shell is zsh.", ["e0"], EARLIER)
    unsound = memories().add("fact", "likes tabs", "Indents with tabs.", ["e0"], EARLIER)
    replying(
        monkeypatch,
        {
            "confirm": [
                {"id": mixed["id"], "sources": [sound["id"], failed["id"], broken["id"]]},
                {"id": unsound["id"], "sources": [failed["id"], broken["id"]]},
            ]
        },
    )
    dream().consolidate(NOW)
    assert (stored(mixed["id"])["strength"], stored(mixed["id"])["sources"]) == (2, ["e0", sound["id"]])
    assert stored(unsound["id"]) == unsound
    assert [event["id"] for event in dream_events()] == [mixed["id"]]


@pytest.mark.spec("DRM-3", "KNW-11")
def test_an_add_confirming_a_like_memory_leaves_out_failed_sources_and_a_new_add_keeps_them(
    home_store, monkeypatch
):
    failed, broken = failed_episode(), failed_run()
    kept = memories().add("person", "likes short replies", "Wants replies brief.", ["e0"], EARLIER)
    replying(
        monkeypatch,
        {
            "add": [
                {
                    "kind": "person",
                    "gist": "likes short replies",
                    "text": "Wants replies brief.",
                    "sources": [failed["id"], broken["id"]],
                },
                {"kind": "fact", "gist": "uses zsh", "text": "The shell is zsh.", "sources": [failed["id"]]},
            ]
        },
    )
    dream().consolidate(NOW)
    assert stored(kept["id"]) == kept
    assert [(memory["gist"], memory["sources"]) for memory in memories().living()] == [
        ("likes short replies", ["e0"]),
        ("uses zsh", [failed["id"]]),
    ]


@pytest.mark.spec("DRM-3")
def test_retire_says_why_and_an_unknown_id_is_dropped(home_store, monkeypatch):
    first = episode()
    old = memories().add("fact", "uses vim", "Edits with vim.", ["e0"], EARLIER)
    replying(
        monkeypatch,
        {
            "retire": [{"id": old["id"], "why": "moved to emacs", "sources": [first["id"]]}],
            "confirm": [{"id": "m99", "sources": [first["id"]]}],
        },
    )
    dream().consolidate(NOW)
    assert stored(old["id"])["retired"] == "moved to emacs"
    assert stored("m99") is None


@pytest.mark.spec("DRM-3")
def test_an_added_memory_of_an_unknown_kind_is_dropped(home_store, monkeypatch):
    first = episode()
    replying(
        monkeypatch,
        {
            "add": [
                {"kind": "mood", "gist": "is happy", "text": "x", "sources": [first["id"]]},
                {"kind": "done", "gist": "listed files", "text": "x", "sources": [first["id"]]},
            ]
        },
    )
    dream().consolidate(NOW)
    assert [memory["gist"] for memory in memories().living()] == ["listed files"]


@pytest.mark.spec("DRM-3")
def test_a_failed_quick_call_replies_none(home_store, monkeypatch):
    def failing(*args, **kwargs):
        raise OllamaError("down")

    monkeypatch.setattr(Models, "quick_reply", failing)
    assert asked("system", "content") is None


@pytest.mark.spec("PRM-2")
def test_a_reply_copying_the_prompt_example_loses_the_copy(home_store, monkeypatch):
    replying(monkeypatch, {"gist": "a short gist", "kind": "done"})
    assert asked('Reply {"gist":"a short gist","kind":"done"}', "content") == {"kind": "done"}


@pytest.mark.spec("DRM-3")
def test_a_tool_memory_is_kept_only_when_the_tool_is_found(home_store, monkeypatch):
    first = episode()
    monkeypatch.setattr("shutil.which", lambda tool: "/bin/ls" if tool == "ls" else None)
    replying(
        monkeypatch,
        {
            "add": [
                {
                    "kind": "tool",
                    "gist": "lists with ls",
                    "text": "x",
                    "tool": "ls",
                    "sources": [first["id"]],
                },
                {"kind": "tool", "gist": "uses nope", "text": "x", "tool": "nope", "sources": [first["id"]]},
                {"kind": "tool", "gist": "no tool named", "text": "x", "sources": [first["id"]]},
            ]
        },
    )
    dream().consolidate(NOW)
    assert [memory["gist"] for memory in memories().living()] == ["lists with ls"]


@pytest.mark.spec("DRM-3")
def test_batches_go_chat_by_chat_at_most_the_batch_size(home_store, monkeypatch):
    for _ in range(DREAM_BATCH_EPISODES + 1):
        episode("telegram:1")
    episode("console")
    asked = replying(monkeypatch, {}, {}, {})
    dream().consolidate(NOW)
    sizes = [
        len(json.loads(messages[1]["content"])["episodes"])
        for messages in asked
        if messages[0]["content"] == Prompts.DREAM_CONSOLIDATE_SYSTEM
    ]
    assert sizes == [DREAM_BATCH_EPISODES, 1, 1]
    assert Scratchpad.fresh() == []


def prompt_room(home_store, room, system=Prompts.DREAM_CONSOLIDATE_SYSTEM):
    home_store.put("config", "model", "m")
    home_store.put("models", "m", {"max_prompt_tokens": len(system) + room, "chars_per_token": 1})


def consolidate_episodes(asked):
    return [
        json.loads(messages[1]["content"])["episodes"]
        for messages in asked
        if messages[0]["content"] == Prompts.DREAM_CONSOLIDATE_SYSTEM
    ]


@pytest.mark.spec("DRM-3")
def test_a_batch_closes_before_the_episode_that_would_pass_the_prompt_budget(home_store, monkeypatch):
    size = episode_chars(episode())
    episode()
    episode()
    prompt_room(home_store, 2 * size + size // 2)
    asked = replying(monkeypatch, {}, {})
    dream().consolidate(NOW)
    assert [len(episodes) for episodes in consolidate_episodes(asked)] == [2, 1]
    assert Scratchpad.fresh() == []


@pytest.mark.spec("DRM-3")
def test_an_episode_over_the_budget_goes_alone_cut_when_its_digest_fails(home_store, monkeypatch):
    before = episode()
    oversize = episode(message="x" * 2000)
    episode()
    room = 2 * episode_chars(before)
    prompt_room(home_store, room)
    asked = replying(monkeypatch, {}, "not an object", {})
    dream().consolidate(NOW)
    sent = consolidate_episodes(asked)
    assert [len(episodes) for episodes in sent] == [1, 1, 1]
    cut = sent[1][0]
    assert cut["id"] == oversize["id"] and cut["person"]["message"].startswith("x")
    assert len(json.dumps(cut, ensure_ascii=False)) <= room
    assert [kept["message"] for kept in Scratchpad.fresh()] == ["x" * 2000]


@pytest.mark.spec("DRM-3")
def test_lasts_calls_split_where_the_questions_would_pass_the_prompt_budget(home_store, monkeypatch):
    questions = [question(f"what is {number} squared?", f"{number * number}.") for number in (2, 3, 4)]
    size = episode_chars(questions[0])
    prompt_room(home_store, 2 * size + size // 2, Prompts.DREAM_LASTS_SYSTEM)
    ids = [asked["id"] for asked in questions]
    asked_model = replying(monkeypatch, lasts=dict.fromkeys(ids, "month"))
    dream().answers(questions, NOW)
    calls = [
        ([shown["id"] for shown in call["episodes"]], call["questions"]) for call in lasts_calls(asked_model)
    ]
    assert calls == [(ids[:2], ids[:2]), (ids[2:], ids[2:])]
    assert sorted(source for memory in memories().living() for source in memory["sources"]) == sorted(ids)


@pytest.mark.spec("DRM-3")
def test_a_question_over_the_budget_reaches_lasts_cut_when_its_digest_fails(home_store, monkeypatch):
    before = question()
    oversize = question(reply="x" * 2000)
    room = 2 * episode_chars(before)
    prompt_room(home_store, room)
    asked_model = replying(monkeypatch, {}, {}, lasts={oversize["id"]: "month"})
    dream().consolidate(NOW)
    sent = [shown for call in lasts_calls(asked_model) for shown in call["episodes"]]
    cut = next(shown for shown in sent if shown["id"] == oversize["id"])
    assert cut["tinker"]["reply"].startswith("x") and len(json.dumps(cut, ensure_ascii=False)) <= room
    assert [memory["text"] for memory in memories().living()] == ["x" * 2000]


@pytest.mark.spec("DRM-3")
def test_the_digest_prompt_keeps_numbers_names_and_the_conclusion_and_answers_json():
    assert "numbers, names" in Prompts.DREAM_DIGEST_SYSTEM
    assert "conclusion" in Prompts.DREAM_DIGEST_SYSTEM
    assert Prompts.DREAM_DIGEST_SYSTEM.endswith('{"summary":"..."}')


@pytest.mark.spec("DRM-3")
def test_an_episode_over_the_budget_goes_alone_with_its_message_digested(home_store, monkeypatch):
    before = episode()
    oversize = episode(message="x" * 2000)
    episode()
    room = 2 * episode_chars(before)
    prompt_room(home_store, room)
    asked = replying(monkeypatch, {}, "not an object", {}, digest=lambda text: "a short summary")
    dream().consolidate(NOW)
    sent = consolidate_episodes(asked)
    assert [len(episodes) for episodes in sent] == [1, 1, 1]
    digested = sent[1][0]
    assert digested["id"] == oversize["id"] and set(digested["person"]["message"].split("\n")) == {
        "a short summary"
    }
    assert len(json.dumps(digested, ensure_ascii=False)) <= room
    assert [kept["message"] for kept in Scratchpad.fresh()] == ["x" * 2000]


@pytest.mark.spec("DRM-3")
def test_an_episode_with_any_long_text_is_cut_to_fit_and_dreamt(home_store, monkeypatch):
    room = 2 * episode_chars(episode())
    oversize = Scratchpad.write(
        {"chat": "telegram:1", "message": "build it", "task": "t" * 8000, "reply": "Done."}, EARLIER
    )
    prompt_room(home_store, room)
    asked = replying(monkeypatch, {}, {}, digest=lambda text: text)
    dream().consolidate(NOW)
    cut = next(shown for shown in consolidate_episodes(asked)[1] if shown["id"] == oversize["id"])
    assert cut["person"]["message"] == "build it" and cut["tinker"]["reply"] == "Done."
    assert cut["person"]["task"].startswith("t") and len(json.dumps(cut, ensure_ascii=False)) == room
    assert Scratchpad.fresh() == []


@pytest.mark.spec("DRM-3")
def test_a_long_text_is_digested_in_segments_and_the_joined_summaries_again(home_store, monkeypatch):
    room = 2 * episode_chars(episode())
    total = len(Prompts.DREAM_CONSOLIDATE_SYSTEM) + room
    oversize = episode(message="x" * (3 * total))
    prompt_room(home_store, room)
    asked = replying(monkeypatch, {}, {}, digest=lambda text: "s" * (len(text) // 3))
    dream().consolidate(NOW)
    texts = digest_texts(asked)
    assert len([text for text in texts if text.startswith("x")]) >= 3
    assert any(text.startswith("s") for text in texts)
    digested = next(shown for shown in consolidate_episodes(asked)[1] if shown["id"] == oversize["id"])
    assert set(digested["person"]["message"]) <= {"s", "\n"}
    assert len(json.dumps(digested, ensure_ascii=False)) <= room


@pytest.mark.spec("DRM-3")
def test_a_digest_that_does_not_shrink_leaves_the_text_cut(home_store, monkeypatch):
    before = episode()
    episode(message="x" * 2000)
    room = 2 * episode_chars(before)
    prompt_room(home_store, room)
    asked = replying(monkeypatch, {}, {}, digest=lambda text: text)
    dream().consolidate(NOW)
    cut = consolidate_episodes(asked)[1][0]
    assert cut["person"]["message"].startswith("x") and len(json.dumps(cut, ensure_ascii=False)) <= room


@pytest.mark.spec("DRM-3")
def test_a_text_full_of_escapes_is_cut_to_fit_as_sent(home_store, monkeypatch):
    before = episode()
    episode(message='"' * 2000)
    room = 2 * episode_chars(before)
    prompt_room(home_store, room)
    asked = replying(monkeypatch, {}, {})
    dream().consolidate(NOW)
    cut = consolidate_episodes(asked)[1][0]
    assert cut["person"]["message"].startswith('"') and len(json.dumps(cut, ensure_ascii=False)) <= room


@pytest.mark.spec("DRM-3")
def test_digest_segments_fit_the_budget_as_sent_escapes_included(home_store, monkeypatch):
    room = 2 * episode_chars(episode())
    total = len(Prompts.DREAM_CONSOLIDATE_SYSTEM) + room
    message = 'say "hi"\n' * (total // 2)
    episode(message=message)
    prompt_room(home_store, room)
    asked = replying(monkeypatch, {}, {}, digest=lambda text: "s")
    dream().consolidate(NOW)
    sent = [
        messages[1]["content"] for messages in asked if messages[0]["content"] == Prompts.DREAM_DIGEST_SYSTEM
    ]
    assert sent and all(len(content) <= total - len(Prompts.DREAM_DIGEST_SYSTEM) for content in sent)
    assert "".join(text for text in digest_texts(asked) if set(text) - {"s", "\n"}) == message


@pytest.mark.spec("DRM-3")
def test_a_question_is_digested_once_and_both_calls_show_that_digest(home_store, monkeypatch):
    room = 2 * episode_chars(question())
    message = "y" * (3 * (len(Prompts.DREAM_CONSOLIDATE_SYSTEM) + room))
    oversize = question(message=message)
    prompt_room(home_store, room)
    asked = replying(monkeypatch, {}, {}, lasts={oversize["id"]: "month"}, digest=lambda text: "s")
    dream().consolidate(NOW)
    assert "".join(text for text in digest_texts(asked) if "y" in text) == message
    shown = [
        shown["person"]["message"]
        for episodes in [*consolidate_episodes(asked), *(call["episodes"] for call in lasts_calls(asked))]
        for shown in episodes
        if shown["id"] == oversize["id"]
    ]
    assert len(shown) == 2 and shown[0] == shown[1] and "y" not in shown[0]
    assert [memory["text"] for memory in memories().living()] == ["Paris."]
    assert memories().same_answer(message)


@pytest.mark.spec("DRM-3")
def test_a_question_over_the_budget_reaches_lasts_digested(home_store, monkeypatch):
    before = question()
    oversize = question(reply="x" * 2000)
    room = 2 * episode_chars(before)
    prompt_room(home_store, room)
    asked_model = replying(
        monkeypatch, {}, {}, lasts={oversize["id"]: "month"}, digest=lambda text: "a short summary"
    )
    dream().consolidate(NOW)
    sent = [shown for call in lasts_calls(asked_model) for shown in call["episodes"]]
    digested = next(shown for shown in sent if shown["id"] == oversize["id"])
    assert set(digested["tinker"]["reply"].split("\n")) == {"a short summary"}
    assert len(json.dumps(digested, ensure_ascii=False)) <= room
    assert [memory["text"] for memory in memories().living()] == ["x" * 2000]


@pytest.mark.spec("DRM-3")
def test_a_reply_that_cannot_be_read_leaves_its_batch_fresh(home_store, monkeypatch):
    first = episode("telegram:1")
    episode("console")
    replies = iter(["no json here", "{}", "{}"])
    quick_model_replying(monkeypatch, lambda messages: next(replies))
    dream().consolidate(NOW)
    assert [item["id"] for item in Scratchpad.fresh()] == [first["id"]]


@pytest.mark.spec("DRM-2", "DRM-3")
def test_a_failed_call_ends_the_dream_blocked_and_leaves_its_batch_fresh(home_store, monkeypatch):
    episode()
    Home.store().put("dream", "state", {"done": [], "changed": [], "counts": {}, "last": "earlier"})

    def failed(messages):
        raise OllamaError("down")

    quick_model_replying(monkeypatch, failed)
    ended = dream().run(NOW)
    assert (ended["status"], ended["headline"]) == ("blocked", "Ollama failed mid-dream: down")
    assert len(Scratchpad.fresh()) == 1
    assert Home.store().get("dream", "state")["last"] == "earlier"


@pytest.mark.spec("DRM-3")
def test_the_batch_is_shown_the_memories_it_recalls(home_store, monkeypatch):
    episode(message="list the files")
    memories().add("fact", "files are listed with ls", "x", ["e0"], EARLIER)
    memories().add("fact", "likes tea", "x", ["e0"], EARLIER)
    asked = replying(monkeypatch, {})
    dream().consolidate(NOW)
    shown = json.loads(asked[0][1]["content"])["memories"]
    assert [memory["gist"] for memory in shown] == ["files are listed with ls"]
    assert all(memory["recalled"] == 0 for memory in memories().living())


def batch_chars(written, shown_memories):
    return len(batch_json([by_speaker(written)], shown_memories))


def living_shown(memory_id):
    return next(shown_memory(memory) for memory in memories().living() if memory["id"] == memory_id)


@pytest.mark.spec("DRM-3")
def test_a_recalled_memory_whose_text_does_not_fit_is_shown_by_its_gist_alone(home_store, monkeypatch):
    written = episode(message="list the files")
    added = memories().add("fact", "files are listed with ls", "y" * 500, ["e0"], EARLIER)
    whole = living_shown(added["id"])
    prompt_room(home_store, batch_chars(written, [gist_alone(whole)]))
    asked = replying(monkeypatch, {})
    dream().consolidate(NOW)
    sent = json.loads(asked[0][1]["content"])
    assert sent["memories"] == [gist_alone(whole)]
    assert len(asked[0][1]["content"]) <= batch_chars(written, [gist_alone(whole)])


@pytest.mark.spec("DRM-3")
def test_recalled_memories_fill_what_the_episodes_leave_best_ranked_first(home_store, monkeypatch):
    written = episode(message="list the files")
    first = memories().add("fact", "files are listed with ls", "y" * 500, ["e0"], EARLIER)
    second = memories().add("fact", "files are listed with ls -la", "z" * 500, ["e0"], EARLIER)
    ranked = json.loads(dream().batch_text([written]))["memories"]
    assert {memory["id"] for memory in ranked} == {first["id"], second["id"]}
    best = living_shown(ranked[0]["id"])
    prompt_room(home_store, batch_chars(written, [best]) + 10)
    asked = replying(monkeypatch, {})
    dream().consolidate(NOW)
    assert json.loads(asked[0][1]["content"])["memories"] == [best]


@pytest.mark.spec("DRM-3")
def test_no_memory_is_shown_when_the_episodes_fill_the_budget(home_store, monkeypatch):
    written = episode(message="list the files")
    memories().add("fact", "files are listed with ls", "x", ["e0"], EARLIER)
    prompt_room(home_store, batch_chars(written, []))
    asked = replying(monkeypatch, {})
    dream().consolidate(NOW)
    assert json.loads(asked[0][1]["content"])["memories"] == []


@pytest.mark.spec("DRM-7")
def test_each_change_is_logged_as_a_dream_event(home_store, monkeypatch):
    first = episode()
    replying(
        monkeypatch, {"add": [{"kind": "fact", "gist": "uses zsh", "text": "x", "sources": [first["id"]]}]}
    )
    dream().consolidate(NOW)
    assert dream_events() == [{"step": "consolidate", "change": "add", "id": "m1", "gist": "uses zsh"}]


@pytest.mark.spec("DRM-7", "DRM-3")
def test_a_consolidate_retire_of_a_fact_is_logged_as_a_dream_event(home_store, monkeypatch):
    first = episode()
    old = memories().add("fact", "uses vim", "Edits with vim.", ["e0"], EARLIER)
    replying(monkeypatch, {"retire": [{"id": old["id"], "why": "moved to emacs", "sources": [first["id"]]}]})
    dream().consolidate(NOW)
    assert stored(old["id"])["retired"] == "moved to emacs"
    assert dream_events() == [
        {"step": "consolidate", "change": "retire", "id": old["id"], "gist": "uses vim"}
    ]


@pytest.mark.spec("DRM-6")
def test_consolidate_keeps_the_episodes_it_dreamt_in_the_state(home_store, monkeypatch):
    first = episode()
    replying(monkeypatch, {"add": []})
    dreaming = dream()
    dreaming.consolidate(NOW)
    assert dreaming.state["dreamt"] == [first["id"]]


def living_trait(do="keep replies short", when="", at=EARLIER):
    delta = {"op": "add", "about": "tinker", "when": when, "do": do, "sources": ["e1"]}
    return Traits().apply([delta], at)[0]


def dreamt_in(dreaming, episodes=(), changed=()):
    dreaming.state = dict(dreaming.state, dreamt=list(episodes), changed=list(changed))
    return dreaming


def added_trait(
    do,
    sources,
    question="Do you code in Rust?",
    thought="They listed rust crates.",
    expected="Yes, mostly Rust.",
):
    return {
        "about": "tinker",
        "when": "coding",
        "do": do,
        "sources": list(sources),
        "question": question,
        "thought": thought,
        "expected": expected,
    }


@pytest.mark.spec("DRM-6", "DRM-7", "REM-15")
def test_traits_reads_the_dream_and_adds_a_candidate_with_its_question_and_supports_a_trait(
    home_store, monkeypatch
):
    first = episode()
    Scratchpad.dreamt([first["id"]], NOW, {first["id"]: "listed the rust crates"})
    person = remembered("writes rust", "Writes Rust daily.", "person")
    fact = remembered("uses zsh", "The shell is zsh.")
    known = living_trait()
    asked = replying(
        monkeypatch,
        {
            "add": [added_trait("answer with rust examples", [first["id"], "e99"])],
            "support": [{"id": known["id"], "sources": [person["id"]]}],
        },
    )
    dreamt_in(dream(), [first["id"]], [person["id"], fact["id"]]).traits(NOW)
    assert asked[0][0]["content"] == Prompts.DREAM_TRAITS_SYSTEM
    shown = asked[0][1]["content"]
    assert json.loads(shown)["episodes"] == [{"id": first["id"], "words": "list the files"}]
    assert all(text in shown for text in ("writes rust", "keep replies short"))
    assert all(text not in shown for text in ("uses zsh", "listed the rust crates", "Done."))
    added = Home.store().get("traits", "t2")
    assert (added["status"], added["when"], added["sources"]) == ("candidate", "coding", [first["id"]])
    assert Home.store().get("traits", known["id"])["sources"] == ["e1", person["id"]]
    question = Questions().all()[0]
    assert {key: question[key] for key in ("kind", "about", "text", "thought", "expected", "traits")} == {
        "kind": "confirm",
        "about": "tinker",
        "text": "Do you code in Rust?",
        "thought": "They listed rust crates.",
        "expected": "Yes, mostly Rust.",
        "traits": ["t2"],
    }
    assert dream_events() == [
        {"step": "traits", "change": "add", "id": "t2", "gist": "answer with rust examples"},
        {"step": "traits", "change": "question", "id": question["id"], "gist": "Do you code in Rust?"},
        {"step": "traits", "change": "support", "id": known["id"], "gist": "keep replies short"},
    ]


@pytest.mark.spec("DRM-6", "DRM-7")
def test_traits_amends_a_living_trait_the_persons_own_words_now_say_otherwise_about(home_store, monkeypatch):
    first = episode()
    known = living_trait()
    status = known["status"]
    replying(
        monkeypatch,
        {
            "change": [
                {"id": known["id"], "when": "chatting", "do": "give full answers", "sources": [first["id"]]}
            ]
        },
    )
    dreamt_in(dream(), [first["id"]]).traits(NOW)
    amended = Home.store().get("traits", known["id"])
    assert (amended["when"], amended["do"], amended["status"]) == ("chatting", "give full answers", status)
    assert amended["history"][-1]["event"] == "amend"
    assert Questions().all() == []
    assert dream_events() == [
        {"step": "traits", "change": "amend", "id": known["id"], "gist": "give full answers"}
    ]


@pytest.mark.spec("DRM-6")
def test_traits_drops_a_change_without_own_words_a_do_or_a_living_trait(home_store, monkeypatch):
    first = episode()
    known, other = living_trait(), living_trait("use rust", "coding")
    replying(
        monkeypatch,
        {
            "change": [
                {"id": known["id"], "do": "give full answers", "sources": [other["id"], "e99"]},
                {"id": known["id"], "do": "give full answers"},
                {"id": known["id"], "when": "chatting", "sources": [first["id"]]},
                {"id": "t99", "do": "give full answers", "sources": [first["id"]]},
            ]
        },
    )
    dreamt_in(dream(), [first["id"]]).traits(NOW)
    assert Home.store().get("traits", known["id"]) == known
    assert dream_events() == []


def merged_reply(first, second):
    return {
        "merge": [{"ids": [first["id"], second["id"]], "when": "chatting", "do": "keep replies short, plain"}]
    }


@pytest.mark.spec("DRM-7", "DRM-12", "REM-14")
def test_merge_traits_joins_a_changed_group_of_similar_traits_into_one(home_store, monkeypatch):
    first = living_trait("keep replies short", "chatting")
    second = living_trait("keep every reply brief", "chatting")
    living_trait("answer with rust examples", "coding")
    asked = replying(monkeypatch, merged_reply(first, second))
    merging = dream()
    merging.merge_traits(NOW)
    assert asked[0][0]["content"] == Prompts.DREAM_MERGE_TRAITS_SYSTEM
    shown = asked[0][1]["content"]
    assert all(text in shown for text in (first["id"], second["id"], "chatting", EARLIER.isoformat()))
    assert "rust" not in shown
    merged = Home.store().get("traits", "t4")
    assert (merged["when"], merged["do"], merged["status"]) == (
        "chatting",
        "keep replies short, plain",
        "candidate",
    )
    assert {Home.store().get("traits", old["id"])["status"] for old in (first, second)} == {"retired"}
    assert dream_events() == [
        {"step": "merge_traits", "change": "merge", "id": "t4", "gist": "keep replies short, plain"},
        {"step": "merge_traits", "change": "retire", "id": first["id"], "gist": "keep replies short"},
        {"step": "merge_traits", "change": "retire", "id": second["id"], "gist": "keep every reply brief"},
    ]
    assert merging.changed == []


@pytest.mark.spec("DRM-12")
def test_merge_traits_gives_the_group_newest_first(home_store, monkeypatch):
    older = living_trait("keep replies short", "chatting")
    newer = living_trait("keep every reply brief", "chatting", EARLIER + datetime.timedelta(days=1))
    asked = replying(monkeypatch, {"merge": []})
    dream().merge_traits(NOW)
    assert [trait["id"] for trait in json.loads(asked[0][1]["content"])] == [newer["id"], older["id"]]


@pytest.mark.spec("DRM-12")
def test_merge_traits_asks_nothing_for_a_group_unchanged_since_the_last_dream(home_store, monkeypatch):
    living_trait("keep replies short", "chatting")
    living_trait("keep every reply brief", "chatting")
    asked = replying(monkeypatch)
    merging = dream()
    merging.state = dict(merging.state, last=NOW.isoformat())
    merging.merge_traits(NOW)
    assert asked == []


@pytest.mark.spec("DRM-12")
def test_merge_traits_asks_nothing_without_similar_traits(home_store, monkeypatch):
    living_trait("keep replies short", "chatting")
    living_trait("answer with rust examples", "coding")
    asked = replying(monkeypatch)
    dream().merge_traits(NOW)
    assert asked == []


@pytest.mark.spec("DRM-12")
def test_merge_traits_reads_a_trait_changed_since_the_last_dream(home_store, monkeypatch):
    first = living_trait("keep replies short", "chatting")
    living_trait("keep every reply brief", "chatting")
    Traits().apply([{"op": "support", "id": first["id"], "sources": ["e2"]}], NOW)
    asked = replying(monkeypatch, {"merge": []})
    merging = dream()
    merging.state = dict(merging.state, last=EARLIER.isoformat())
    merging.merge_traits(NOW)
    assert len(asked) == 1


@pytest.mark.spec("DRM-12")
def test_merge_traits_drops_a_merge_outside_the_group_or_without_a_do(home_store, monkeypatch):
    first = living_trait("keep replies short", "chatting")
    second = living_trait("keep every reply brief", "chatting")
    other = living_trait("answer with rust examples", "coding")
    replying(
        monkeypatch,
        {
            "merge": [
                {"ids": [first["id"], other["id"]], "when": "", "do": "x"},
                {"ids": [first["id"], second["id"]], "when": "chatting"},
                {"ids": [first["id"], first["id"]], "when": "", "do": "x"},
            ]
        },
    )
    dream().merge_traits(NOW)
    assert [trait["id"] for trait in Traits().living()] == [first["id"], second["id"], other["id"]]
    assert dream_events() == []


def living_principle(do="keep replies short", when="chatting", scope="python", at=EARLIER):
    principle = Principle.new(when, do, scope=scope, run="run-1", because="people skim")
    principle.history = [dict(entry, at=at.isoformat()) for entry in principle.history]
    Principles(None).put(principle)
    return principle


def merged_principles_reply(first, second, **fields):
    merge = {"ids": [first.id, second.id], "when": "chatting", "do": "keep replies short, plain"}
    return {"merge": [merge | {"because": "people skim"} | fields]}


def living_dos():
    return sorted(principle.do for principle in Principles(None).live())


@pytest.mark.spec("DRM-7", "DRM-13", "PRI-3")
def test_merge_principles_joins_a_changed_group_of_alike_principles_into_one(home_store, monkeypatch):
    first = living_principle("keep replies short")
    second = living_principle("keep every reply brief")
    living_principle("answer with rust examples", "coding")
    asked = replying(monkeypatch, merged_principles_reply(first, second))
    merging = dream()
    merging.merge_principles(NOW)
    assert asked[0][0]["content"] == Prompts.DREAM_MERGE_PRINCIPLES_SYSTEM
    shown = asked[0][1]["content"]
    assert all(
        text in shown for text in (first.id, second.id, "chatting", "people skim", EARLIER.isoformat())
    )
    assert "rust" not in shown
    merged = next(
        principle for principle in Principles(None).live() if principle.do == "keep replies short, plain"
    )
    assert (merged.when, merged.because, merged.scope) == ("chatting", "people skim", "python")
    assert living_dos() == ["answer with rust examples", "keep replies short, plain"]
    assert Principles(None).get(first.id).history[-1]["reason"] == f"merged into {merged.id}"
    assert dream_events() == [
        {"step": "merge_principles", "change": "merge", "id": merged.id, "gist": "keep replies short, plain"},
        {"step": "merge_principles", "change": "retire", "id": first.id, "gist": "keep replies short"},
        {"step": "merge_principles", "change": "retire", "id": second.id, "gist": "keep every reply brief"},
    ]
    assert merging.count == 3
    assert merging.changed == []


@pytest.mark.spec("DRM-13")
def test_merge_principles_gives_the_group_newest_first(home_store, monkeypatch):
    older = living_principle("keep replies short")
    newer = living_principle("keep every reply brief", at=EARLIER + datetime.timedelta(days=1))
    asked = replying(monkeypatch, {"merge": []})
    dream().merge_principles(NOW)
    assert [principle["id"] for principle in json.loads(asked[0][1]["content"])] == [newer.id, older.id]


@pytest.mark.spec("DRM-13")
def test_merge_principles_asks_nothing_for_a_group_unchanged_since_the_last_dream(home_store, monkeypatch):
    living_principle("keep replies short")
    living_principle("keep every reply brief")
    asked = replying(monkeypatch)
    merging = dream()
    merging.state = dict(merging.state, last=NOW.isoformat())
    merging.merge_principles(NOW)
    assert asked == []


@pytest.mark.spec("DRM-13")
def test_merge_principles_asks_for_a_group_born_a_second_after_the_last_dream(home_store, monkeypatch):
    last = datetime.datetime.now().replace(microsecond=0) - datetime.timedelta(seconds=1)
    for do in ("keep replies short", "keep every reply brief"):
        Principles(None).put(
            Principle.new("chatting", do, scope="python", run="run-1", because="people skim")
        )
    asked = replying(monkeypatch, {"merge": []})
    merging = dream()
    merging.state = dict(merging.state, last=last.isoformat())
    merging.merge_principles(NOW)
    assert len(asked) == 1


@pytest.mark.spec("DRM-13")
@pytest.mark.parametrize(
    ("at", "changed"),
    [("2026-11-11 12:01", True), ("2026-11-11T12:00:00", True), ("2026-11-11 11:59", False)],
)
def test_changed_since_counts_a_change_at_or_after_the_dream_stamp_by_time(at, changed):
    principle = Principle.new(
        "chatting", "keep replies short", scope="python", run="run-1", because="people skim"
    )
    history = [dict(entry, at=at) for entry in principle.history]
    assert dream_module.changed_since(history, memory_views.stamp(NOW)) is changed


@pytest.mark.spec("DRM-13")
def test_merge_principles_asks_nothing_without_alike_principles(home_store, monkeypatch):
    living_principle("keep replies short")
    living_principle("answer with rust examples", "coding")
    asked = replying(monkeypatch)
    dream().merge_principles(NOW)
    assert asked == []


@pytest.mark.spec("DRM-13")
def test_merge_principles_never_groups_principles_of_two_scopes(home_store, monkeypatch):
    living_principle("keep replies short")
    living_principle("keep every reply brief", scope="rust")
    asked = replying(monkeypatch)
    dream().merge_principles(NOW)
    assert asked == []


@pytest.mark.spec("DRM-13", "PRI-3")
def test_merge_principles_drops_a_merge_outside_the_group_or_without_a_do(home_store, monkeypatch):
    first = living_principle("keep replies short")
    second = living_principle("keep every reply brief")
    other = living_principle("answer with rust examples", "coding")
    replying(
        monkeypatch,
        {
            "merge": [
                {"ids": [first.id, other.id], "when": "", "do": "x"},
                {"ids": [first.id, second.id], "when": "chatting"},
                {"ids": [first.id, first.id], "when": "", "do": "x"},
            ]
        },
    )
    dream().merge_principles(NOW)
    assert living_dos() == ["answer with rust examples", "keep every reply brief", "keep replies short"]
    assert dream_events() == []


@pytest.mark.spec("DRM-6")
def test_traits_asks_nothing_without_a_dreamt_episode_or_a_changed_person(home_store, monkeypatch):
    fact = remembered("uses zsh", "The shell is zsh.")
    asked = replying(monkeypatch)
    dreamt_in(dream(), [], [fact["id"]]).traits(NOW)
    assert asked == []


@pytest.mark.spec("DRM-6")
def test_traits_gives_each_kinds_own_words_and_leaves_failed_episodes_out(home_store, monkeypatch):
    request = Scratchpad.write(
        {"chat": "telegram:1", "request": "list files", "line": "ls", "code": 0}, EARLIER
    )
    task = Scratchpad.write({"chat": "telegram:1", "task": "make a game", "status": "done"}, EARLIER)
    failed = Scratchpad.write(
        {"chat": "telegram:1", "message": "hi", "reply": "Oops.", "status": "failed"}, EARLIER
    )
    broken = Scratchpad.write({"chat": "telegram:1", "request": "rm x", "line": "rm x", "code": 1}, EARLIER)
    blocked = Scratchpad.write({"chat": "telegram:1", "task": "make a site", "status": "blocked"}, EARLIER)
    asked = replying(
        monkeypatch, {"add": [added_trait("answer with rust examples", [failed["id"]])], "support": []}
    )
    dreamt_in(dream(), [request["id"], task["id"], failed["id"], broken["id"], blocked["id"]]).traits(NOW)
    assert json.loads(asked[0][1]["content"])["episodes"] == [
        {"id": request["id"], "words": "list files"},
        {"id": task["id"], "words": "make a game"},
    ]
    assert Traits().all() == []


@pytest.mark.spec("DRM-6")
def test_traits_asks_nothing_when_every_dreamt_episode_failed_and_no_person_memory_changed(
    home_store, monkeypatch
):
    failed = Scratchpad.write(
        {"chat": "telegram:1", "message": "hi", "reply": "Oops.", "status": "failed"}, EARLIER
    )
    broken = Scratchpad.write({"chat": "telegram:1", "request": "rm x", "line": "rm x", "code": 1}, EARLIER)
    asked = replying(monkeypatch, {"add": [], "support": []})
    dreamt_in(dream(), [failed["id"], broken["id"]]).traits(NOW)
    assert asked == []


@pytest.mark.spec("DRM-6", "REM-14")
def test_an_added_trait_like_a_living_one_supports_it_and_asks_nothing(home_store, monkeypatch):
    episode()
    second = episode()
    known = living_trait("answer with rust examples", "coding")
    replying(monkeypatch, {"add": [added_trait("answer with rust examples", [second["id"]])], "support": []})
    dreamt_in(dream(), [second["id"]]).traits(NOW)
    assert Home.store().get("traits", known["id"])["sources"] == ["e1", second["id"]]
    assert Questions().all() == []
    assert [event["change"] for event in dream_events()] == ["support"]


@pytest.mark.spec("DRM-6", "REM-14")
def test_an_add_or_support_citing_nothing_given_is_dropped(home_store, monkeypatch):
    first = episode()
    known = living_trait()
    replying(
        monkeypatch,
        {
            "add": [added_trait("answer with rust examples", ["e99"])],
            "support": [{"id": known["id"], "sources": ["m99"]}, {"id": "t9", "sources": [first["id"]]}],
        },
    )
    dreamt_in(dream(), [first["id"]]).traits(NOW)
    assert [trait["id"] for trait in Traits().all()] == [known["id"]]
    assert Home.store().get("traits", known["id"])["sources"] == ["e1"]
    assert dream_events() == []


@pytest.mark.spec("REM-15")
def test_a_confirm_question_without_a_written_thought_or_guess_keeps_them_empty(home_store, monkeypatch):
    first = episode()
    replying(
        monkeypatch,
        {"add": [added_trait("answer with rust examples", [first["id"]], thought=None, expected=3)]},
    )
    dreamt_in(dream(), [first["id"]]).traits(NOW)
    question = Questions().all()[0]
    assert (question["thought"], question["expected"]) == ("", "")


@pytest.mark.spec("DRM-6", "REM-5")
def test_traits_adds_only_traits_about_the_person_or_tinker(home_store, monkeypatch):
    first = episode()
    replying(
        monkeypatch,
        {
            "add": [
                dict(added_trait("answer with rust examples", [first["id"]]), about="style"),
                dict(added_trait("works on codeforge", [first["id"]]), about="person"),
                dict(added_trait("start with the test", [first["id"]]), about="tinker"),
            ]
        },
    )
    dreamt_in(dream(), [first["id"]]).traits(NOW)
    assert [(trait["about"], trait["do"]) for trait in Traits().all()] == [
        ("person", "works on codeforge"),
        ("tinker", "start with the test"),
    ]


@pytest.mark.spec("DRM-10", "DRM-7")
def test_gists_shortens_the_confirmed_traits_without_a_gist(home_store, monkeypatch):
    short = confirmed_trait("always keep the replies you give short", about="tinker")
    long = confirmed_trait("use rust", about="tinker")
    gisted = confirmed_trait("answer with rust examples", about="tinker", gist="rust examples")
    candidate = living_trait("start every change with the test")
    asked = replying(
        monkeypatch,
        {
            "gists": {
                short["id"]: "short replies",
                long["id"]: "write it in rust",
                candidate["id"]: "test first",
            }
        },
    )
    dream().gists(NOW)
    assert asked[0][0]["content"] == Prompts.DREAM_GISTS_SYSTEM
    shown = json.loads(asked[0][1]["content"])
    assert shown == [
        {"id": short["id"], "do": "always keep the replies you give short"},
        {"id": long["id"], "do": "use rust"},
    ]
    assert [
        Home.store().get("traits", trait["id"])["gist"] for trait in (short, long, gisted, candidate)
    ] == [
        "short replies",
        "",
        "rust examples",
        "",
    ]
    assert Home.store().get("traits", short["id"])["history"] == short["history"]
    assert dream_events() == [{"step": "gists", "change": "gist", "id": short["id"], "gist": "short replies"}]


@pytest.mark.spec("DRM-10")
def test_gists_asks_nothing_when_every_confirmed_trait_has_a_gist(home_store, monkeypatch):
    confirmed_trait("answer with rust examples", about="tinker", gist="rust examples")
    living_trait("start every change with the test")
    asked = replying(monkeypatch)
    dream().gists(NOW)
    assert asked == []


@pytest.mark.spec("DRM-11", "DRM-7", "REF-2")
def test_reflect_runs_rounds_and_logs_each_thought_and_kept_question(home_store, monkeypatch):
    work = {
        "about": "person",
        "text": "What do you work on most days?",
        "thought": "",
        "expected": "web apps",
    }
    tone = {"about": "tinker", "text": "How formal should I sound?", "thought": "", "expected": "casual"}
    asked = replying(
        monkeypatch,
        {"thought": "Their work is unknown.", "add": [], "questions": [work], "done": False},
        {"thought": "", "add": [], "questions": [tone], "done": False},
        {"thought": "I know enough.", "add": [], "questions": [], "done": True},
    )
    reflecting = dream()
    reflecting.state = new_dream_state()
    reflecting.reflect(NOW)
    assert len(asked) == 3
    assert asked[0][0]["content"] == Prompts.REFLECT_SYSTEM
    assert json.loads(asked[0][1]["content"])["thoughts"] == ["They write Rust."]
    pending = Questions().pending()
    assert [(question["about"], question["text"]) for question in pending] == [
        ("person", work["text"]),
        ("tinker", tone["text"]),
    ]
    assert dream_events() == [
        {"step": "reflect", "change": "question", "id": pending[0]["id"], "gist": work["text"]},
        {"step": "reflect", "change": "thought", "id": "", "gist": "Their work is unknown."},
        {"step": "reflect", "change": "question", "id": pending[1]["id"], "gist": tone["text"]},
        {"step": "reflect", "change": "thought", "id": "", "gist": "I know enough."},
    ]
    assert reflecting.state["thoughts"] == ["They write Rust.", "Their work is unknown.", "I know enough."]


@pytest.mark.spec("DRM-11", "DRM-7", "REF-6")
def test_reflect_logs_each_retire_learn_and_note(home_store, monkeypatch):
    route = route_views.Routes().apply(
        [{"op": "add", "pattern": "show files", "line": "ls", "source": "chat"}]
    )[0]
    Scratchpad.write(
        {
            "chat": "telegram:1",
            "message": "show files",
            "reply": "",
            "status": "failed",
            "route": route["id"],
        },
        NOW,
    )
    replying(
        monkeypatch,
        {
            "thought": "",
            "add": [],
            "questions": [],
            "notes": ["I miss file listings"],
            "retire": [{"id": route["id"], "why": "keeps failing"}],
            "learn": "shell globbing",
            "done": True,
        },
    )
    reflecting = dream()
    reflecting.state = new_dream_state()
    reflecting.reflect(NOW)
    assert dream_events() == [
        {"step": "reflect", "change": "retire", "id": route["id"], "gist": "keeps failing"},
        {"step": "reflect", "change": "learn", "id": "", "gist": "shell globbing"},
        {"step": "reflect", "change": "note", "id": "", "gist": "I miss file listings"},
    ]


@pytest.mark.spec("DRM-7", "REF-6")
def test_reflect_logs_no_note_event_for_a_note_alike_to_a_kept_one(home_store, monkeypatch):
    Notes.keep("I miss file listings", NOW)
    replying(
        monkeypatch,
        {"thought": "", "add": [], "questions": [], "notes": ["I miss the file listings"], "done": True},
    )
    reflecting = dream()
    reflecting.state = new_dream_state()
    reflecting.reflect(NOW)
    assert dream_events() == []
    assert [note["text"] for note in Notes.listed()] == ["I miss the file listings"]


@pytest.mark.spec("DRM-7", "REF-2")
def test_reflect_logs_each_round_before_the_next_round_is_asked(home_store, monkeypatch):
    replies = iter(
        [
            {
                "thought": "Their work is unknown.",
                "add": [],
                "questions": [],
                "notes": ["I miss file listings"],
                "done": False,
            },
            {"thought": "I know enough.", "add": [], "questions": [], "done": True},
        ]
    )
    seen_when_asked = []

    def answered(messages):
        seen_when_asked.append([event["gist"] for event in dream_events()])
        return json.dumps(next(replies))

    quick_model_replying(monkeypatch, answered)
    reflecting = dream()
    reflecting.state = new_dream_state()
    reflecting.reflect(NOW)
    assert seen_when_asked == [[], ["Their work is unknown.", "I miss file listings"]]


def new_dream_state():
    return {
        "done": [],
        "changed": [],
        "dreamt": [],
        "counts": {},
        "last": "",
        "thoughts": ["They write Rust."],
    }


@pytest.mark.spec("DRM-11")
def test_reflect_keeps_only_the_newest_thoughts(home_store, monkeypatch):
    older = [f"thought {number}" for number in range(REFLECT_THOUGHTS)]
    replying(monkeypatch, {"thought": "a new thought", "add": [], "questions": [], "done": True})
    reflecting = dream()
    reflecting.state = dict(new_dream_state(), thoughts=older)
    reflecting.reflect(NOW)
    assert reflecting.state["thoughts"] == (older + ["a new thought"])[-REFLECT_THOUGHTS:]


@pytest.mark.spec("DRM-11")
def test_reflect_ends_on_a_reply_that_is_not_a_dict(home_store, monkeypatch):
    confirmed_trait("use rust", about="tinker")
    asked = replying(monkeypatch, ["What do you work on?"])
    reflecting = dream()
    reflecting.reflect(NOW)
    assert (len(asked), Questions().all(), dream_events(), reflecting.state["thoughts"]) == (1, [], [], [])


@pytest.mark.spec("DRM-2")
def test_run_walks_its_steps_and_saves_the_state(home_store, monkeypatch):
    first = episode()
    replying(
        monkeypatch,
        {"add": [{"kind": "fact", "gist": "uses zsh", "text": "x", "sources": [first["id"]]}]},
        {"add": [], "support": []},
        {"thought": "", "add": [], "questions": [], "done": True},
    )
    doing = []
    dream(doing.append).run(NOW)
    state = Home.store().get("dream", "state")
    assert doing == [
        "consolidate",
        "revise",
        "decay",
        "traits",
        "merge_traits",
        "merge_principles",
        "gists",
        "reflect",
        "compact",
    ]
    assert state == {
        "done": [],
        "changed": [],
        "dreamt": [],
        "counts": {
            "consolidate": 1,
            "revise": 0,
            "decay": 0,
            "traits": 0,
            "merge_traits": 0,
            "merge_principles": 0,
            "gists": 0,
            "reflect": 0,
            "compact": 0,
        },
        "last": NOW.isoformat(),
        "thoughts": [],
    }


@pytest.mark.spec("DRM-2", "DRM-7", "DRM-14")
def test_run_compacts_last_and_logs_each_compacted_one(home_store, monkeypatch):
    route_views.Routes().apply(
        [{"op": "add", "pattern": "show jobs", "line": "/jobs", "source": "model"}], NOW
    )
    route_views.Routes().apply([{"op": "retire", "id": "r1", "why": "wrong"}], NOW)
    monkeypatch.setattr("tinkerkit.memory.housekeeping.RETIRED_KEPT_BYTES", 0)
    replying(monkeypatch, {"thought": "", "add": [], "questions": [], "done": True})
    dream().run(NOW)
    assert dream_events() == [
        {"step": "compact", "change": "stub", "id": "r1", "gist": "route"},
        {"step": "compact", "change": "delete", "id": "r1", "gist": "route"},
    ]
    assert Home.store().get("dream", "state")["counts"]["compact"] == 2
    assert Home.store().get("dream", "state")["changed"] == []


@pytest.mark.spec("DRM-7", "DRM-8")
def test_run_counts_trait_changes_but_keeps_trait_ids_out_of_the_changed_memories(home_store, monkeypatch):
    first = living_trait("keep replies short", "chatting")
    second = living_trait("keep every reply brief", "chatting")
    replying(
        monkeypatch, merged_reply(first, second), {"thought": "", "add": [], "questions": [], "done": True}
    )
    seen = []
    dream(lambda step: seen.append(Home.store().get("dream", "state") or {})).run(NOW)
    assert Home.store().get("dream", "state")["counts"]["merge_traits"] == 3
    assert all(not state.get("changed") for state in seen)


@pytest.mark.spec("DRM-2")
def test_run_skips_the_steps_already_done(home_store, monkeypatch):
    episode()
    Home.store().put("dream", "state", {"done": list(Dream.STEPS), "changed": [], "counts": {}, "last": ""})
    asked = replying(monkeypatch)
    doing = []
    dream(doing.append).run(NOW)
    assert (doing, asked) == ([], [])
    assert Home.store().get("dream", "state")["last"] == NOW.isoformat()


@pytest.mark.spec("DRM-2")
def test_a_model_call_failing_mid_dream_keeps_the_steps_done_for_the_next_dream(home_store, monkeypatch):
    first = episode()
    Home.store().put("dream", "state", {"done": [], "changed": [], "counts": {}, "last": "earlier"})
    queue = [
        {"add": [{"kind": "fact", "gist": "uses zsh", "text": "x", "sources": [first["id"]]}]},
        {"add": [], "support": []},
    ]

    def reply(messages):
        if messages[0]["content"] == Prompts.DREAM_LASTS_SYSTEM:
            return json.dumps({"lasts": {}})
        if messages[0]["content"].startswith(Prompts.REFLECT_SYSTEM):
            raise OllamaError("down")
        return json.dumps(queue.pop(0))

    quick_model_replying(monkeypatch, reply)
    ended = dream().run(NOW)
    state = Home.store().get("dream", "state")
    assert ended["status"] == "blocked"
    assert state["done"] == list(Dream.STEPS[: Dream.STEPS.index("reflect")])
    assert (state["counts"]["consolidate"], state["last"], Scratchpad.fresh()) == (1, "earlier", [])
    replying(monkeypatch, {"thought": "", "add": [], "questions": [], "done": True})
    doing = []
    assert dream(doing.append).run(NOW)["status"] == "done"
    assert doing == ["reflect", "compact"]
    assert Home.store().get("dream", "state")["last"] == NOW.isoformat()


@pytest.mark.spec("DRM-8")
def test_a_dream_is_dated_by_when_it_began_so_a_change_it_made_is_seen_next_time(home_store, monkeypatch):
    clock = iter(["2026-11-11T12:00:00", "2026-11-11T12:00:05"])
    monkeypatch.setattr(dream_module, "stamp", lambda now: next(clock))
    first, *rest = Dream.STEPS
    Home.store().put("dream", "state", {"done": list(rest), "changed": [], "counts": {}, "last": ""})
    replying(monkeypatch)
    dreaming = dream()
    made = []
    monkeypatch.setattr(dreaming, first, lambda now: made.append({"at": dream_module.stamp(now)}))
    dreaming.run()
    last = Home.store().get("dream", "state")["last"]
    assert last == "2026-11-11T12:00:00"
    assert dream_module.changed_since(made, last)


@pytest.mark.spec("DRM-2")
def test_run_ignores_a_saved_step_it_no_longer_has(home_store, monkeypatch):
    episode()
    saved = {"done": ["consolidate", "portrait"], "changed": [], "counts": {}, "last": ""}
    Home.store().put("dream", "state", saved)
    replying(monkeypatch, {"thought": "", "add": [], "questions": [], "done": True})
    doing = []
    dream(doing.append).run(NOW)
    assert doing == [
        "revise",
        "decay",
        "traits",
        "merge_traits",
        "merge_principles",
        "gists",
        "reflect",
        "compact",
    ]
    assert Home.store().get("dream", "state")["done"] == []


@pytest.mark.spec("DRM-2")
def test_run_without_a_quick_model_does_nothing(home_store, monkeypatch):
    episode()
    monkeypatch.setattr(Models, "quick", staticmethod(lambda: None))
    dream().run(NOW)
    assert Home.store().get("dream", "state") is None
    assert len(Scratchpad.fresh()) == 1


@pytest.mark.spec("DRM-1", "DRM-2", "DRM-8", "PRJ-15")
def test_run_ends_saying_each_steps_count(home_store, monkeypatch):
    monkeypatch.setattr(Models, "quick", staticmethod(lambda: "quick"))
    counts = {"consolidate": 2, "revise": 1, "decay": 0}
    Home.store().put(
        "dream", "state", {"done": list(Dream.STEPS), "changed": [], "counts": counts, "last": ""}
    )
    ended = dream().run(NOW)
    assert ended["status"] == "done"
    assert ended["headline"].startswith("Dreamt: consolidate 2 · revise 1 · decay 0 · ")


@pytest.mark.spec("DRM-2", "PRJ-15")
def test_run_without_a_quick_model_ends_saying_no_model_is_in_use(home_store, monkeypatch):
    monkeypatch.setattr(Models, "quick", staticmethod(lambda: None))
    headline = dream().run(NOW)["headline"]
    assert "No model is in use yet" in headline and "`tinker model NAME` picks one" in headline


@pytest.mark.spec("DRM-2")
def test_run_with_ollama_out_of_reach_ends_blocked_naming_its_url(home_store, monkeypatch):
    walks = []
    monkeypatch.setattr(Models, "quick", staticmethod(lambda: "quick"))
    monkeypatch.setattr(Ollama, "installed_models", staticmethod(lambda: None))
    monkeypatch.setattr(Dream, "walked", lambda self, now: walks.append(now))
    ended = dream().run(NOW)
    assert ended["status"] == "blocked"
    assert ended["headline"] == f"Ollama is out of reach at {Config.ollama_url()}"
    assert walks == []


LONG_AGO = datetime.datetime(2026, 8, 1, 9, 0, 0)


def remembered(gist, text, kind="fact", sources=("e1",), now=EARLIER, **changes):
    memory = memories().add(kind, gist, text, sources, now)
    return memories().update(memory["id"], changes) if changes else memory


class FakeEmbeddings:
    name = "fake"
    failed = ""

    def __init__(self, vector_of):
        self.vector_of = vector_of

    def vectors(self, texts, keep=True, prune=False):
        return [self.vector_of(text) for text in texts]


@pytest.mark.spec("DRM-4")
def test_revise_merges_a_changed_group_into_one_memory(home_store, monkeypatch):
    first = remembered("likes short replies", "Wants it brief.", "person", ("e1",), LONG_AGO, strength=2)
    second = remembered("likes short replies", "Wants it brief always.", "person", ("e2",), EARLIER)
    remembered("uses zsh", "The shell is zsh.")
    asked = replying(
        monkeypatch,
        {
            "merge": [
                {"ids": [first["id"], second["id"]], "kind": "person", "gist": "brief", "text": "Brief."}
            ],
            "retire": [],
        },
    )
    revising = dream()
    revising.changed = [second["id"]]
    revising.revise(NOW)
    merged = stored("m4")
    assert (merged["sources"], merged["first_seen"], merged["strength"]) == (
        ["e1", "e2"],
        LONG_AGO.isoformat(),
        3,
    )
    assert stored(first["id"])["retired"] == stored(second["id"])["retired"] == "merged into m4"
    assert asked[0][0]["content"] == Prompts.DREAM_REVISE_SYSTEM
    assert "uses zsh" not in asked[0][1]["content"]
    assert revising.changed == [second["id"], "m4", first["id"], second["id"]]
    assert [event["change"] for event in dream_events()] == ["merge", "retire", "retire"]
    assert {event["step"] for event in dream_events()} == {"revise"}


@pytest.mark.spec("DRM-4")
def test_revise_keeps_kind_person_when_any_merged_memory_was(home_store, monkeypatch):
    liked = remembered("likes short replies", "Wants it brief.", "person", ("e1",), LONG_AGO)
    known = remembered("likes short replies", "Replies are brief.", "fact", ("e2",), EARLIER)
    replying(
        monkeypatch,
        {
            "merge": [{"ids": [liked["id"], known["id"]], "kind": "fact", "gist": "brief", "text": "Brief."}],
            "retire": [],
        },
    )
    revising = dream()
    revising.changed = [known["id"]]
    revising.revise(NOW)
    assert stored("m3")["kind"] == "person"


@pytest.mark.spec("DRM-4")
def test_revise_keeps_similar_answers_apart(home_store, monkeypatch):
    feet = memories().add("answer", "how high is Everest?", "29,032 feet.", ["e1"], EARLIER, "always")
    km = memories().add("answer", "how high is Everest?", "8.8 km.", ["e2"], EARLIER, "always")
    asked = replying(monkeypatch)
    revising = dream()
    revising.changed = [km["id"]]
    revising.revise(NOW)
    assert asked == []
    assert [memory["id"] for memory in memories().living()] == [feet["id"], km["id"]]


@pytest.mark.spec("DRM-4")
def test_revise_leaves_a_group_with_nothing_changed(home_store, monkeypatch):
    remembered("likes short replies", "Wants it brief.")
    remembered("likes short replies", "Wants it brief always.")
    asked = replying(monkeypatch)
    dream().revise(NOW)
    assert asked == []


@pytest.mark.spec("DRM-4")
def test_revise_reads_what_changed_earlier_in_the_dream(home_store, monkeypatch):
    first = remembered("likes short replies", "Wants it brief.")
    second = remembered("likes short replies", "Wants it brief always.")
    replying(monkeypatch, {"merge": [], "retire": [{"id": first["id"], "why": "the newer one holds"}]})
    revising = dream()
    revising.state = dict(revising.state, changed=[second["id"]])
    revising.revise(NOW)
    assert stored(first["id"])["retired"] == "the newer one holds"


@pytest.mark.spec("DRM-4")
def test_revise_drops_ids_outside_the_group(home_store, monkeypatch):
    first = remembered("likes short replies", "Wants it brief.")
    second = remembered("likes short replies", "Wants it brief always.")
    other = remembered("uses zsh", "The shell is zsh.")
    replying(
        monkeypatch,
        {
            "merge": [{"ids": [first["id"], other["id"]], "kind": "fact", "gist": "x", "text": "x"}],
            "retire": [{"id": other["id"], "why": "no"}],
        },
    )
    revising = dream()
    revising.changed = [first["id"]]
    revising.revise(NOW)
    assert [memory["id"] for memory in memories().living()] == [first["id"], second["id"], other["id"]]


@pytest.mark.spec("DRM-4")
def test_revise_groups_by_meaning_when_the_embeddings_are_given(home_store, monkeypatch):
    first = remembered("likes short replies", "Wants it brief.")
    second = remembered("hates long answers", "Keep it tight.")
    asked = replying(monkeypatch, {"merge": [], "retire": []})
    revising = Dream(Retriever(FakeEmbeddings(lambda text: [1.0, 0.0])))
    revising.changed = [first["id"]]
    revising.revise(NOW)
    assert second["id"] in asked[0][1]["content"]


@pytest.mark.spec("DRM-12")
def test_merge_traits_groups_by_words_when_meaning_finds_them_apart(home_store, monkeypatch):
    living_trait("keep replies short", "chatting")
    living_trait("keep every reply brief", "chatting")
    asked = replying(monkeypatch, {"merge": []})
    apart = iter([[1.0, 0.0], [0.0, 1.0]])
    Dream(Retriever(FakeEmbeddings(lambda text: next(apart, [0.0, 1.0])))).merge_traits(NOW)
    assert len(asked) == 1


def memory_bytes(*kept):
    return sum(len(json.dumps(stored(memory["id"]))) for memory in kept)


@pytest.mark.spec("DRM-5")
def test_decay_retires_the_least_used_memory_over_the_budget_and_prunes_old_episodes(home_store, monkeypatch):
    strong = remembered("strong", "Strong.", now=LONG_AGO, strength=3)
    used = remembered("used", "Used.", now=LONG_AGO, recalled=2)
    least = remembered("least", "Least.", now=LONG_AGO)
    newer = remembered("newer", "Newer.", now=EARLIER)
    monkeypatch.setattr(dream_module, "MEMORIES_KEPT_BYTES", memory_bytes(strong, used, newer))
    old, young = episode(), episode()
    Scratchpad.dreamt([old["id"]], LONG_AGO)
    Scratchpad.dreamt([young["id"]], EARLIER)
    young_size = len(json.dumps(Home.store().get(Scratchpad.EPISODES, young["id"])))
    monkeypatch.setattr(memory_views, "EPISODES_KEPT_BYTES", young_size)
    asked = replying(monkeypatch)
    dream().decay(NOW)
    assert stored(least["id"])["retired"] == "faded"
    assert [memory["id"] for memory in memories().living()] == [strong["id"], used["id"], newer["id"]]
    assert list(Home.store().items(Scratchpad.EPISODES)) == [young["id"]]
    assert dream_events() == [{"step": "decay", "change": "retire", "id": least["id"], "gist": "least"}]
    assert asked == []


@pytest.mark.spec("DRM-5")
def test_decay_keeps_old_memories_within_the_budget_and_never_retires_strong_ones(home_store, monkeypatch):
    old = remembered("old", "Old.", now=LONG_AGO)
    strong = remembered("strong", "Strong.", now=LONG_AGO, strength=3)
    dream().decay(NOW)
    assert [memory["id"] for memory in memories().living()] == [old["id"], strong["id"]]
    monkeypatch.setattr(dream_module, "MEMORIES_KEPT_BYTES", 0)
    dream().decay(NOW)
    assert stored(old["id"])["retired"] == "faded"
    assert [memory["id"] for memory in memories().living()] == [strong["id"]]


@pytest.mark.spec("DRM-5")
def test_decay_retires_stale_answers_before_other_least_used_memories(home_store, monkeypatch):
    def answer(lasts, seen):
        return memories().add("answer", f"{lasts} question?", "Answer.", ["e1"], seen, lasts)

    stale_day = answer("day", NOW - datetime.timedelta(days=2))
    today = answer("day", NOW - datetime.timedelta(hours=2))
    stale_month = answer("month", NOW - datetime.timedelta(days=31))
    this_month = answer("month", NOW - datetime.timedelta(days=20))
    always = answer("always", LONG_AGO)
    oldest = remembered("oldest", "Oldest.", now=LONG_AGO)
    kept = (today, this_month, always, oldest)
    monkeypatch.setattr(dream_module, "MEMORIES_KEPT_BYTES", memory_bytes(*kept))
    dream().decay(NOW)
    assert [stored(memory["id"])["retired"] for memory in (stale_day, stale_month)] == ["faded", "faded"]
    assert [memory["id"] for memory in memories().living()] == [memory["id"] for memory in kept]


@pytest.mark.spec("DRM-8")
def test_show_dream_says_the_last_dream_its_counts_the_waiting_episodes_and_questions_and_a_queued_dream(
    home_store, capsys
):
    episode()
    episode(message="show the date")
    ask("Do you write Rust daily?", "confirm", traits=["t1"], now=NOW)
    counts = {"consolidate": 2, "revise": 1, "decay": 0}
    Home.store().put("dream", "state", {"done": [], "changed": [], "counts": counts, "last": NOW.isoformat()})
    Queue.add_front(Jobs.save(dict(Jobs.new(["ask", "why"]), state="queued"))["number"])
    dream = Jobs.save(dict(Jobs.new(["dream", "run"]), state="queued"))["number"]
    Queue.place(dream, lambda others: others + [dream])
    show_dream()
    out = capsys.readouterr().out
    assert f"Last dream {NOW.isoformat()}" in out
    assert "consolidate 2 · revise 1 · decay 0" in out
    assert "2 fresh episodes wait for a dream" in out and "A dream is queued" in out
    assert "1 question waits for tinker interact" in out


@pytest.mark.spec("DRM-8")
def test_show_dream_without_a_dream_says_none_yet_and_how_to_dream(home_store, capsys):
    show_dream()
    out = capsys.readouterr().out
    assert "No dream yet" in out and "0 fresh episodes wait for a dream" in out and "tinker dream run" in out
    assert "0 questions wait for tinker interact" in out


@pytest.mark.spec("DRM-8")
def test_show_dream_says_one_fresh_episode_waits_and_two_questions_wait(home_store, capsys):
    episode()
    ask("Do you write Rust daily?", "confirm", traits=["t1"], now=NOW)
    ask("Do you use Python?", "confirm", traits=["t2"], now=NOW)
    show_dream()
    out = capsys.readouterr().out
    assert "1 fresh episode waits for a dream" in out
    assert "2 questions wait for tinker interact" in out


MEASURED_SELF = {
    "routes living": 12,
    "routes confirmed": 5,
    "routes started with": 9,
    "routes taught": 3,
    "route uses": 80,
    "routes turned down": 2,
    "failed": {
        "chat": {"failed": 3, "all": 40},
        "instruction": {"failed": 0, "all": 0},
        "build": {"failed": 1, "all": 6},
    },
    "builds done": {"done": 4, "all": 6},
}


@pytest.mark.spec("REF-5", "REF-7")
def test_show_self_says_the_measured_facts_the_notes_newest_first_and_tinkers_confirmed_traits(
    home_store, capsys, monkeypatch
):
    monkeypatch.setattr(dream_module, "self_facts", lambda: MEASURED_SELF)
    Notes.keep("I answer chats about files well", now=EARLIER)
    Notes.keep("builds of games often stop half way", now=NOW)
    confirmed_trait("answers in short lines", about="tinker")
    confirmed_trait("writes Rust daily")
    show_self()
    out = capsys.readouterr().out
    assert "12 routes I use: 9 I started with, 3 you taught me, used 80 times" in out
    assert "2 routes you turned down" in out
    assert "3 of 40 chats went wrong" in out and "1 of 6 builds went wrong" in out
    assert "instruction" not in out
    assert "4 of 6 builds done" in out
    assert out.index("builds of games often stop half way") < out.index("I answer chats about files well")
    assert "answers in short lines" in out and "writes Rust daily" not in out
    assert "routes living" not in out and "tinker dream" not in out


def failed_chat(message, minutes):
    return Scratchpad.write(
        {"chat": "telegram:1", "message": message, "reply": "", "status": "failed"},
        EARLIER + datetime.timedelta(minutes=minutes),
    )


@pytest.mark.spec("REF-4", "REF-7")
def test_show_self_lists_the_newest_few_failures_by_gist_under_the_failed_counts(home_store, capsys):
    failed_chat("oldest broken thing", 1)
    failed_chat("second broken thing", 2)
    failed_chat("third broken thing", 3)
    failed_chat("newest   broken\nthing " + "x" * 400, 4)
    show_self()
    out = capsys.readouterr().out
    assert "oldest broken thing" not in out
    assert out.index("4 of 4 chats went wrong") < out.index("newest broken thing")
    assert (
        out.index("newest broken thing") < out.index("third broken thing") < out.index("second broken thing")
    )
    assert "x" * 300 not in out
    assert out.index("second broken thing") < out.index("Notes")


@pytest.mark.spec("REF-7")
def test_show_self_with_nothing_measured_or_kept_says_there_is_nothing_yet(home_store, capsys):
    show_self()
    out = capsys.readouterr().out
    assert "Nothing measured yet" in out
    assert "No notes yet" in out
    assert "No traits of my own yet" in out


@pytest.mark.spec("DRM-9")
def test_the_memory_graph_links_memories_to_their_episodes_and_a_merged_memory_to_its_successor(home_store):
    episode()
    episode(message="show the date")
    remembered("Lists files often", "The person lists files.", sources=("e1",), retired="merged into m2")
    remembered(
        "Likes listings", "The person likes file and date listings.", kind="person", sources=("e1", "e2")
    )
    graph = MemoryGraph.build()
    assert {
        node_id: (node["kind"], node["status"], node["group"]) for node_id, node in graph.nodes.items()
    } == {
        "e1": ("episode", "", "episode"),
        "e2": ("episode", "", "episode"),
        "m1": ("memory", "retired", "fact"),
        "m2": ("memory", "", "person"),
    }
    assert graph.nodes["m2"]["label"] == "Likes listings" and graph.nodes["e2"]["label"] == "show the date"
    assert sorted((link["source"], link["target"], link["kind"]) for link in graph.links) == [
        ("m1", "e1", "source"),
        ("m1", "m2", "merged into"),
        ("m2", "e1", "source"),
        ("m2", "e2", "source"),
    ]
    assert graph.summary() == "2 episodes, 1 memory, 1 retired; 4 links"


@pytest.mark.spec("DRM-9", "CNV-23")
def test_show_memory_graph_writes_the_still_page_and_says_where(home_store, capsys):
    episode()
    remembered("Lists files often", "The person lists files.")
    show_memory_graph()
    out = capsys.readouterr().out
    page = Home.memory_page().read_text()
    assert "Likes" not in page and "Lists files often" in page and "1 episode, 1 memory; 1 links" in page
    assert "1 episode, 1 memory; 1 links" in out and f"Page: {Home.memory_page()}" in out


@pytest.fixture
def live_graph(home_store, monkeypatch):
    monkeypatch.setattr(LiveGraph, "POLL_SECONDS", 0.01)
    refused = socket.socket.connect
    monkeypatch.setattr(
        socket.socket,
        "connect",
        lambda self, address: (_socket.socket.connect if address[0] == "127.0.0.1" else refused)(
            self, address
        ),
    )
    live = LiveGraph()
    thread = threading.Thread(target=live.server.serve_forever, daemon=True)
    thread.start()
    yield live
    live.server.shutdown()
    live.server.server_close()


@pytest.mark.spec("DRM-9")
def test_live_graph_serves_the_graph_page_only_behind_its_token(live_graph):
    episode()
    remembered("Lists files often", "The person lists files.")
    with urllib.request.urlopen(live_graph.url, timeout=5) as response:
        page = response.read().decode()
    assert response.status == 200 and "Lists files often" in page
    assert 'new EventSource("events")' in page and page.index("EventSource") < page.index("</body>")
    with pytest.raises(urllib.error.HTTPError) as refused:
        urllib.request.urlopen(live_graph.url.replace(live_graph.token, "wrong"), timeout=5)
    assert refused.value.code == 403


@pytest.mark.spec("DRM-9")
def test_live_graph_streams_each_new_dream_event(live_graph):
    Log(Home.store(), "dream events").add({"step": "old"})
    with urllib.request.urlopen(live_graph.url + "events", timeout=5) as response:
        assert response.headers["Content-Type"] == "text/event-stream"
        Log(Home.store(), "dream events").add({"step": "new"})
        newest = Home.store().entries("dream events")[-1].id
        lines = iter(response.readline, b"")
        assert next(line for line in lines if line.startswith(b"data:")).decode() == f"data: {newest}\n"


@pytest.mark.spec("DRM-9")
def test_the_memory_graph_page_names_its_episodes(home_store):
    episode()
    remembered("Lists files often", "The person lists files.")
    show_memory_graph()
    page = Home.memory_page().read_text()
    assert "Episodes (1)" in page
    assert "Memories (1)" in page


@pytest.mark.spec("DRM-9")
def test_the_memory_graph_page_draws_and_colours_every_kind_it_made(home_store):
    episode()
    remembered("Lists files often", "The person lists files.")
    show_memory_graph()
    page = Home.memory_page().read_text()
    data = page.split('id="data">', 1)[1].split("</script>", 1)[0]
    made = {node["kind"] for node in json.loads(data)["nodes"]}
    drawn = json.loads(page.split("var KINDS=", 1)[1].split(";", 1)[0].replace("'", '"'))
    assert made == {"episode", "memory"}
    assert made <= set(drawn)
    assert all(f"--{kind}:" in page for kind in made)


class ClosedBrowser:
    def write(self, data):
        raise BrokenPipeError

    def flush(self):
        pass


@pytest.mark.spec("DRM-9")
def test_live_graph_writes_a_keepalive_so_a_closed_browser_ends_its_stream(live_graph, monkeypatch):
    def polled_without_writing(seconds):
        raise AssertionError("polled without writing")

    monkeypatch.setattr("tinkerkit.memory.dream.time.sleep", polled_without_writing)
    with pytest.raises(BrokenPipeError):
        live_graph.stream(ClosedBrowser(), live_graph.newest_event())


class Heard:
    def follow(self, follower):
        pass


class Told(Heard):
    def __init__(self, seen):
        self.seen = seen

    def title(self, text, icon):
        self.seen.append(("said", text, icon))


class PhaseTracker:
    def phase(self, step):
        return f"phase {step}"


def tracked_work(monkeypatch):
    seen = []

    def run(work, title, setup, ended, blocked=None):
        seen.append(("follow", title))
        seen.append(("ended", ended(PhaseTracker(), *setup(PhaseTracker()))))

    monkeypatch.setattr(TrackedWork, "run", run)
    return seen


@pytest.mark.spec("TNK-1", "REM-7", "REM-8", "REM-9", "REM-10", "SET-8", "RTE-8")
def test_mind_handles_the_memory_views_and_gives_forget_the_persons_yes(home_store, monkeypatch):
    seen = []
    for views, view in (
        (memory_views, "show_memories"),
        (memory_views, "show_remembered"),
        (memory_views, "forget"),
        (memory_views, "show_traits"),
        (route_views, "show_routes"),
        (route_views, "forget_route"),
    ):
        monkeypatch.setattr(views, view, lambda *given, view=view: seen.append((view, *given)))
    monkeypatch.setattr(dream_module, "show_memory_graph", lambda: seen.append(("show_memory_graph",)))
    assert Mind.COMMANDS == ("memory", "dream")
    for yes, words in (
        (False, []),
        (False, ["2"]),
        (False, ["show", "a1b2c3"]),
        (True, ["forget", "a1b2c3"]),
        (False, ["forget", "d4e5f6"]),
        (False, ["traits"]),
        (False, ["routes"]),
        (True, ["forget", "r2"]),
        (False, ["graph"]),
    ):
        Mind(yes).handle(["memory", *words], Heard())
    assert seen == [
        ("show_memories", 1),
        ("show_memories", 2),
        ("show_remembered", "a1b2c3"),
        ("forget", "a1b2c3", True),
        ("forget", "d4e5f6", False),
        ("show_traits",),
        ("show_routes",),
        ("forget_route", "r2"),
        ("show_memory_graph",),
    ]


@pytest.mark.spec("TNK-1", "DRM-1", "DRM-8", "DRM-9", "REF-7")
def test_mind_shows_the_dream_and_dream_run_is_a_job_with_the_tracker_phases(home_store, monkeypatch):
    seen = tracked_work(monkeypatch)
    monkeypatch.setattr(dream_module, "show_dream", lambda: seen.append("show_dream"))
    monkeypatch.setattr(dream_module, "show_self", lambda: seen.append("show_self"))
    monkeypatch.setattr(dream_module.sys.stdout, "isatty", lambda: False)
    monkeypatch.setattr(dream_module, "show_memory_graph", lambda: seen.append("show_memory_graph"))
    monkeypatch.setattr(Retriever, "__init__", lambda retriever, embeddings: None)
    monkeypatch.setattr("tinkerkit.ranking.Embeddings.configured", staticmethod(lambda: None))
    dreamt = ending("done", "Dreamt: consolidate 1 · revise 0")
    monkeypatch.setattr(
        Dream, "run", lambda dream: seen.append(("run", dream.phase("consolidate"))) or dreamt
    )
    for words in ([], ["status"], ["self"], ["graph"], ["run"]):
        Mind().handle(["dream", *words], Told(seen))
    assert seen == [
        "show_dream",
        "show_dream",
        "show_self",
        "show_memory_graph",
        ("follow", "Dreaming"),
        ("run", "phase consolidate"),
        ("said", "Dreamt: consolidate 1 · revise 0", "✅"),
        ("ended", dreamt),
    ]


@pytest.mark.spec("DRM-1", "PRJ-19")
def test_dream_run_leaves_a_blocked_ending_for_the_tracked_work_to_say(home_store, monkeypatch):
    seen = tracked_work(monkeypatch)
    monkeypatch.setattr(Retriever, "__init__", lambda retriever, embeddings: None)
    monkeypatch.setattr("tinkerkit.ranking.Embeddings.configured", staticmethod(lambda: None))
    blocked = ending("blocked", "No model is in use yet")
    monkeypatch.setattr(Dream, "run", lambda dream: blocked)
    Mind().handle(["dream", "run"], Told(seen))
    assert seen == [("follow", "Dreaming"), ("ended", blocked)]


@pytest.mark.spec("DRM-9")
def test_mind_serves_the_live_dream_graph_in_a_terminal(home_store, monkeypatch):
    seen = []
    monkeypatch.setattr(dream_module.sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(dream_module, "serve_dream_graph", lambda: seen.append("serve_dream_graph"))
    Mind().handle(["dream", "graph"], Heard())
    assert seen == ["serve_dream_graph"]
