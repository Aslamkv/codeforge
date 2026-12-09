import contextlib
import datetime
import io
import json
import os
import re
import signal
import subprocess
import sys
import textwrap
import threading
import time
import types
from pathlib import Path

import pytest
from conftest import ACCENT, DIM, add_back, ask, confirmed_trait, quick_model_replying, tinker_runs
from test_console import (
    Recorder,
    colour_terminal,
    drawn_after,
    piped_console,
    ruled_console,
    sent_back_shown,
    typing,
    wait_until,
)
from test_jobs import put_job
from test_reports import PLAN, everyone, keep_job, snapshot
from test_shell import REMEMBERED_REPLY, chatted_episode, pausing_into, remembering
from test_skills import made_skill, two_form_skill

import tinkerkit.chat.channels as channels
import tinkerkit.chat.reports as reports
import tinkerkit.desk as desk_module
import tinkerkit.jobs as jobs
from tinkerkit.build.project import Runs
from tinkerkit.chat.console import ConsoleChannel, ConsoleScreen
from tinkerkit.chat.ledger import DONE_NOTE_KEPT_SECONDS, Ledger
from tinkerkit.chat.markup import Message
from tinkerkit.chat.reports import Progress, Reporter
from tinkerkit.chat.shell import (
    CANT_BE_UNDONE,
    Checked,
    PlainLine,
    Question,
    Replaced,
    RootLine,
    Shell,
    first_words,
    text_of,
)
from tinkerkit.commands import BY_NAME, COMMANDS, GROUPS, command_of
from tinkerkit.desk import (
    ALL_FOR_NOW,
    CHAT_COMMAND_OUTPUT_READ_CHARS,
    PAUSE_OUTSIDE,
    STILL_THINKING,
    UNDO_OUTSIDE,
    ChatState,
    Desk,
    InsideInstruction,
    InsideInterview,
    InsideJob,
    InsideReading,
    JobFollower,
    NoInterview,
    NoWaitingPlan,
    Questions,
    Talk,
    WaitingName,
    WaitingPlan,
    after_word,
    built_project,
    first_lines,
    last_run_state,
    quiet_line,
    thread_episodes,
    thread_line,
    welcome,
)
from tinkerkit.instructions import INSTRUCTIONS, Instructions, Run, RunEnd
from tinkerkit.jobs import Queue, Runner, began_at
from tinkerkit.memory.interview import UNREADABLE, Interview
from tinkerkit.memory.memories import Questions as KeptQuestions
from tinkerkit.memory.memories import Scratchpad
from tinkerkit.memory.routes import SAID_FILLER, RouteFeedback, Routes, mask
from tinkerkit.messages import DIMMED, HEADING, Messages, Text, next_page_words
from tinkerkit.messages import say as shared_say
from tinkerkit.model.models import Cut, Models, QuickModel, ThinkLevels
from tinkerkit.settings import EPISODE_GIST_CHARS, Config, Home
from tinkerkit.shelf import Readings, Shelf
from tinkerkit.skills import Skills


@pytest.fixture(autouse=True)
def runner_calls(monkeypatch):
    calls = []
    monkeypatch.setattr(Runner, "host", classmethod(lambda cls: calls.append("host") or True))
    return calls


@pytest.mark.spec("CNV-3")
@pytest.mark.parametrize(
    "text,command",
    [
        ("/status", "status"),
        ("/Status", "status"),
        ("/status of my build please", "status"),
        ("status", ""),
        ("/task a calculator", "task"),
        ("models are getting better", ""),
        ("hello", ""),
        ("/hello", ""),
        ("", ""),
        ("/", ""),
        ("/use_model", ""),
        ("/model calibrate", "model"),
        ("/status@tinker_bot", "status"),
    ],
)
def test_command_of(text, command):
    assert command_of(text, Desk.COMMANDS) == command


def said_line(desk, text):
    matched = desk.said_match(text, "1")
    return matched.line if matched else ""


@pytest.mark.spec("CNV-3")
def test_a_said_fixed_phrase_of_a_chat_command_matches_it_as_slash(desk):
    desk, _, _ = desk
    for said in ("clear chat", "status", "jobs running", "model recipe all", "exercise status"):
        assert said_line(desk, said) == f"/{said}"
    for said in ("task", "fix", "ask"):
        assert said_line(desk, said) == ""
    assert said_line(desk, "Clear the chat, please!") == "/clear chat"
    assert said_line(desk, "clear the chat and the history") == ""
    assert said_line(desk, "status of my build") == ""


@pytest.mark.spec("CNV-3")
def test_a_said_phrase_takes_show_words_and_a_left_out_command_name(desk):
    desk, _, _ = desk
    assert said_line(desk, "show model recipe") == "/model recipe"
    assert said_line(desk, "show recipe") == "/model recipe"
    assert said_line(desk, "see the recipe all") == "/model recipe all"
    assert said_line(desk, "chat") == ""
    assert said_line(desk, "show me the chat") == ""


@pytest.mark.spec("CNV-3", "SYS-3")
def test_a_said_phrase_drops_question_words(desk):
    desk, _, _ = desk
    assert said_line(desk, "What's the time now?") == "/system time"
    assert said_line(desk, "what time is it now?") == "/system time"
    assert said_line(desk, "what is my battery") == "/system battery"
    assert said_line(desk, "ram usage") == "/system ram"
    assert said_line(desk, "disk usage") == "/system disk"


def test_said_filler_holds_no_word_of_a_phrase():
    words = {word for phrase in desk_module.said_phrases() for word in phrase}
    assert not words & set(SAID_FILLER)


@pytest.mark.spec("RTE-3", "CNV-3")
def test_seed_routes_are_the_said_phrases_their_left_out_names_and_the_route_seeds():
    seeds = dict(desk_module.seed_routes())

    assert seeds["model recipe"] == "/model recipe"
    assert seeds["recipe"] == "/model recipe"
    assert seeds["system battery"] == "/system battery"
    assert seeds["clear chat"] == "/clear chat"
    assert "chat" not in seeds
    assert seeds["how do i learn skill"] == "/help"
    assert seeds["black hole"] == "none"
    assert all(len(seed) == 2 and seed[0] for seed in desk_module.seed_routes())


@pytest.mark.spec("CNV-6")
def test_console_shows_a_line_sent_again_after_the_prompt_it_was_typed_at(monkeypatch):
    monkeypatch.setattr("tinkerkit.chat.console.typed_here", lambda: True)
    console = ruled_console(monkeypatch, 30)
    console.now_inside("console", InsideInterview(NoInterview()))
    assert drawn_after(lambda: console.show_again("hi")) == sent_back_shown(
        "hi", columns=30, prompt="💬 interact › "
    )


@pytest.mark.spec("CNV-6")
@pytest.mark.parametrize("mode", [InsideReading(((3, "Small Craft"),)), InsideInterview(NoInterview())])
def test_console_keeps_the_plain_prompt_for_piped_input_inside_a_mode(monkeypatch, mode):
    colour_terminal(monkeypatch)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    prompts = typing(monkeypatch, "hello there")
    console = ConsoleChannel()
    console.now_inside("console", mode)
    console.read()
    assert prompts == [ConsoleScreen.PROMPT] * 2


@pytest.mark.spec("CNV-6")
def test_the_banner_names_tinker_the_model_the_projects_folder_and_the_chats(monkeypatch):
    settings = {"model": "qwen3", "embed_model": "nomic-embed"}
    monkeypatch.setattr(Config, "get", lambda key: settings.get(key))
    root = Path.home() / "Projects"
    with_chats = Desk([ConsoleChannel(), Recorder("telegram")], root)
    assert with_chats.banner_lines() == [
        "🔧 Tinker",
        "model qwen3",
        "embedding nomic-embed",
        "projects ~/Projects",
        "chats telegram",
        "help lists commands · exit quits",
    ]
    settings.clear()
    alone = Desk([ConsoleChannel()], "/tmp")
    assert alone.banner_lines()[1:4] == [
        "model no model yet",
        "embedding none",
        f"projects {Path('/tmp').resolve()}",
    ]
    assert len(alone.banner_lines()) == 5


@pytest.mark.spec("CNV-6", "CHN-11")
def test_the_terminal_banner_and_a_chat_banner_name_the_chats_only(desk, monkeypatch):
    monkeypatch.setattr(Config, "get", lambda key: None)
    console, telegram, stateless, drawn = ConsoleChannel(), Recorder("Telegram"), Recorder("rec"), []
    telegram.state = "connecting…"
    monkeypatch.setattr(console, "banner", lambda lines: drawn.append(list(lines)))
    listening = Desk([console, telegram, stateless], Path.cwd())
    listening.said_status = "🟢 **Tinker** · idle"
    listening.open_banner()
    assert "chats Telegram, rec" in drawn[0] and not any("connecting" in line for line in drawn[0])
    listening.start_chat(telegram)
    assert any("chats Telegram, rec" in text and "connecting" not in text for text in telegram.texts("send"))


@pytest.mark.spec("CNV-6", "CHN-11")
def test_a_chat_state_that_changes_after_the_banner_prints_a_dimmed_line_and_draws_no_banner(
    desk, monkeypatch
):
    terminal = colour_terminal(monkeypatch, 80)
    console, telegram, drawn = ConsoleChannel(), Recorder("Telegram"), []
    telegram.state = "connecting…"
    monkeypatch.setattr(console, "banner", lambda lines: drawn.append(list(lines)))
    listening = Desk([console, telegram], Path.cwd())
    listening.open_banner()
    listening.say_state_changes()
    telegram.state = "connected (IPv4)"
    listening.say_state_changes()
    listening.say_state_changes()
    shown = terminal.getvalue()
    assert "connecting…" not in shown and shown.count("Telegram · connected (IPv4)") == 1
    assert f"{DIM}Telegram · connected (IPv4)" in shown and len(drawn) == 1


@pytest.mark.spec("CNV-6")
def test_the_conversation_opens_with_the_banner_before_the_status(monkeypatch):
    terminal = colour_terminal(monkeypatch, 80)
    typing(monkeypatch)
    desk = Desk([ConsoleChannel()], Path.cwd())
    monkeypatch.setattr(desk.talk, "warm", lambda: None)
    desk.run()
    shown = terminal.getvalue()
    assert shown.startswith(f"{ACCENT}╭") and shown.index("🔧 Tinker") < shown.index("╰") < shown.index(
        "idle"
    )


@pytest.mark.spec("REM-6")
def test_a_chat_reply_adds_what_tinker_remembers(measured_model, fake_ollama):
    remembering("fact", "the person keeps bees", "they keep bees in the garden")
    fake_ollama.reply("none").reply("hi")
    assert Talk("task").reply(Recorder(), Message("1", "tell me about the bees")) == "hi"
    system = fake_ollama.calls[-1]["messages"][0]["content"]
    assert "What you remember" in system and "the person keeps bees" in system


def remembered_answer(question, answer):
    from tinkerkit.memory.memories import Memories
    from tinkerkit.ranking import Retriever

    now = datetime.datetime(2026, 11, 2, 9, 0)
    return Memories(Retriever(None)).add("answer", question, answer, ["e1"], now, "always")


@pytest.mark.spec("REM-12", "CNV-24")
def test_a_chat_reply_comes_from_a_remembered_answer_without_the_model(measured_model, fake_ollama):
    from tinkerkit.memory.memories import Memories
    from tinkerkit.ranking import Retriever

    memory = remembered_answer("how tall is everest in km", "About 8.85 km.")
    reply = Talk("task").reply(Recorder(), Message("1", "How tall is Everest in km?"))
    assert reply == (
        '💭 From memory (you asked "how tall is everest in km" on 2026-11-02):\n'
        "About 8.85 km.\n_`/fresh` asks the model again._"
    )
    assert fake_ollama.calls == []
    [kept] = [item for item in Memories(Retriever(None)).living() if item["id"] == memory["id"]]
    assert kept["recalled"] == 1


@pytest.mark.spec("REM-12")
def test_a_remembered_answer_needs_every_word_of_the_message(measured_model, fake_ollama):
    remembered_answer("how tall is everest in km", "About 8.85 km.")
    fake_ollama.reply("none").reply("29,032 feet")
    assert Talk("task").reply(Recorder(), Message("1", "how tall is everest in feet")) == "29,032 feet"


@pytest.mark.spec("REM-12")
def test_a_retired_answer_or_another_kind_is_not_a_reply(measured_model, fake_ollama):
    from tinkerkit.memory.memories import Memories
    from tinkerkit.ranking import Retriever

    memory = remembered_answer("how tall is everest in km", "About 8.85 km.")
    Memories(Retriever(None)).retire(memory["id"], "outdated")
    remembering("fact", "how tall is everest in km", "About 8.85 km.")
    fake_ollama.reply("none").reply("8.8 km")
    assert Talk("task").reply(Recorder(), Message("1", "how tall is everest in km")) == "8.8 km"


@pytest.mark.spec("REM-1")
def test_a_reply_from_memory_makes_a_remembered_episode():
    reply = desk_module.Remembered("💭 From memory (you asked ...):\nAbout 8.85 km.")
    episode = desk_module.answered_episode(Message("1", "how tall is everest in km"), [reply], [])
    assert episode["status"] == "remembered"
    assert desk_module.answered_episode(Message("1", "hi"), ["hello"], [])["status"] == "answered"


@pytest.mark.spec("REM-1")
def test_a_reply_naming_routed_lines_keeps_them_as_routed_not_run():
    episode = desk_module.answered_episode(Message("1", "list my files"), ["/ls"], ["/ls"])
    assert episode["routed"] == ["/ls"]
    assert "commands" not in episode


@pytest.mark.spec("REM-6")
def test_a_chat_reply_with_nothing_recalled_keeps_its_prompt(measured_model, fake_ollama):
    remembering("fact", "the person keeps bees", "they keep bees in the garden")
    fake_ollama.reply("none").reply("hi")
    assert Talk("task").reply(Recorder(), Message("1", "weather today")) == "hi"
    system = fake_ollama.calls[-1]["messages"][0]["content"]
    assert system == desk_module.Prompts.CHAT_SYSTEM.format(style=Recorder.STYLE, state="")


THREAD_NOW = datetime.datetime(2026, 11, 11, 12, 0, 0)


def written_minutes_ago(episode, minutes):
    return Scratchpad.write(episode, THREAD_NOW - datetime.timedelta(minutes=minutes))


def thread_lines(chat):
    return [thread_line(episode) for episode in thread_episodes(chat, THREAD_NOW)]


@pytest.mark.spec("REM-11")
def test_the_thread_is_the_last_turns_of_the_chat_oldest_first(home_store):
    for number in range(6):
        written_minutes_ago(chatted_episode(number), 10 - number)
    assert thread_lines("1") == [f"question {number} → Answer {number}. More." for number in range(2, 6)]


@pytest.mark.spec("REM-11")
def test_the_thread_keeps_only_this_chats_recent_messages(home_store):
    written_minutes_ago(chatted_episode(0), 31)
    written_minutes_ago(chatted_episode(1), 29)
    written_minutes_ago(chatted_episode(2, chat="2"), 5)
    written_minutes_ago({"chat": "1", "task": "make a game", "status": "done"}, 5)
    assert thread_lines("1") == ["question 1 → Answer 1. More."]
    assert thread_lines("3") == []


@pytest.mark.spec("REM-11")
def test_a_thread_line_is_the_gist_once_dreamt_and_is_cut(home_store):
    for number, changes in enumerate(({"gist": "asked about zero"}, {}, {})):
        episode = written_minutes_ago(chatted_episode(number), 3 - number)
        home_store.put(Scratchpad.EPISODES, episode["id"], dict(episode, dreamt=number < 2, **changes))
    written_minutes_ago(chatted_episode(3, message="x" * 300), 0)
    assert thread_lines("1") == [
        "asked about zero",
        "question 1 → Answer 1. More.",
        "question 2 → Answer 2. More.",
        "x" * EPISODE_GIST_CHARS,
    ]


@pytest.mark.spec("REM-11")
def test_a_thread_line_keeps_the_whole_reply_on_one_line(home_store):
    reply = "First part. Second part!\n\n  Third   part?\nFourth " + "y" * 300
    written_minutes_ago(chatted_episode(0, reply=reply), 0)
    line = "question 0 → First part. Second part! Third part? Fourth " + "y" * 300
    assert thread_lines("1") == [line[:EPISODE_GIST_CHARS]]


@pytest.mark.spec("REM-11")
def test_a_remembered_thread_line_gives_only_the_answer(home_store):
    written_minutes_ago(chatted_episode(0, reply=REMEMBERED_REPLY, status="remembered"), 0)
    assert thread_lines("1") == ["question 0 → The answer. More of it."]


@pytest.mark.spec("CNV-18")
def test_talk_reply(measured_model, fake_ollama):
    talk, channel = Talk("task; status"), Recorder()
    Scratchpad.write(chatted_episode(0))
    fake_ollama.reply("none").reply("answer 1")
    assert talk.reply(channel, Message("1", "question 1")) == "answer 1"
    route, messages = fake_ollama.calls[-2]["messages"], fake_ollama.calls[-1]["messages"]
    assert route[0]["content"].startswith(
        desk_module.Prompts.CHAT_ROUTE_SYSTEM.format(index=desk_module.chat_index())
    )
    assert "question 0 → Answer 0." not in route[0]["content"] and route[1:] == messages[1:]
    assert "question 0 → Answer 0." in messages[0]["content"]
    assert messages[0]["role"] == "system" and desk_module.chat_index() not in messages[0]["content"]
    assert "Earlier in this chat" in messages[0]["content"]
    assert "question 0 → Answer 0." in messages[0]["content"]
    assert [message["content"] for message in messages[1:]] == ["question 1"]
    fake_ollama.reply("none").reply("answer 2")
    talk.reply(channel, Message("2", "question 2"))
    assert "Earlier in this chat" not in system_of(fake_ollama.calls[-1])
    assert fake_ollama.calls[-1]["think"] is None
    assert fake_ollama.calls[-1]["options"]["num_predict"] == (
        desk_module.CHAT_MAX_REPLY_TOKENS + desk_module.CHAT_THINK_TOKENS
    )
    from tinkerkit.model.models import OllamaError

    fake_ollama.reply("none").reply(OllamaError("runner failed"))
    assert talk.reply(channel, Message("1", "x")).startswith("⚠️ **The model did not answer:**")


class FakeChatState:
    def __init__(self):
        self.named = []

    def everyday(self):
        return "Running now:\nbuild x"

    def for_commands(self, names):
        self.named.append(names)
        return "A spec waits: calc"

    def opened(self):
        return ""


OPEN_LINE = "open: #3 Small Craft (book, /reading/craft.md)"


class OpenChatState(FakeChatState):
    def __init__(self):
        super().__init__()
        self.read = []

    def opened(self):
        return OPEN_LINE

    def answered_from_readings(self, text):
        self.read.append(text)
        return "It is a boat."


def system_of(call):
    return call["messages"][0]["content"]


@pytest.mark.spec("CNV-18")
def test_the_state_reaches_the_prompt(measured_model, fake_ollama):
    fake_ollama.reply("none").reply("hi")
    Talk("cmds").reply(Recorder(), Message("1", "hello"), FakeChatState())
    assert system_of(fake_ollama.calls[-1]).endswith("\n\nRunning now:\nbuild x")
    fake_ollama.reply("none").reply("hi")
    Talk("cmds").reply(Recorder(), Message("1", "hello"))
    assert "Running now" not in system_of(fake_ollama.calls[-1])


@pytest.mark.spec("CNV-18")
def test_a_named_command_taking_words_gets_a_second_call(measured_model, fake_ollama):
    talk, state = Talk("cmds"), FakeChatState()
    fake_ollama.reply("`/amend`").reply("/amend handle negatives")
    assert talk.reply(Recorder(), Message("1", "also handle negatives"), state) == "/amend handle negatives"
    fill = system_of(fake_ollama.calls[-1])
    assert desk_module.command_details(["amend"]) in fill and fill.endswith("\n\nA spec waits: calc")
    assert "Running now" not in fill and state.named == [["amend"]]
    assert [message["content"] for message in fake_ollama.calls[-1]["messages"][1:]] == [
        "also handle negatives"
    ]
    Scratchpad.write(chatted_episode(0))
    fake_ollama.reply("`/amend`").reply("/amend handle zero")
    talk.reply(Recorder(), Message("1", "and zero"), state)
    route, fill = fake_ollama.calls[-2:]
    assert "question 0 → Answer 0." not in system_of(route) and "question 0 → Answer 0." in system_of(fill)


@pytest.mark.spec("CNV-18", "CNV-25", "REM-12")
def test_inside_a_reading_the_route_call_names_it_and_none_is_answered_from_its_passages(
    measured_model, fake_ollama, monkeypatch
):
    monkeypatch.setattr(desk_module, "remembered_answer", lambda text: pytest.fail("answer memory looked up"))
    state = OpenChatState()
    fake_ollama.reply("none")
    assert Talk("cmds").reply(Recorder(), Message("1", "what is it"), state) == "It is a boat."
    [route] = fake_ollama.calls
    assert system_of(route) == (
        desk_module.Prompts.CHAT_ROUTE_READING_SYSTEM.format(index=desk_module.chat_index())
        + "\n\n"
        + OPEN_LINE
    )
    assert 'With a reading open, "make a collage of these" is `/instruct`.\n' in system_of(route)
    assert state.read == ["what is it"]


@pytest.mark.spec("CNV-18")
def test_outside_a_reading_the_route_call_names_none(measured_model, fake_ollama):
    fake_ollama.reply("none").reply("hi")
    Talk("cmds").reply(Recorder(), Message("1", "hello"), FakeChatState())
    route = system_of(fake_ollama.calls[-2])
    assert route == desk_module.Prompts.CHAT_ROUTE_SYSTEM.format(index=desk_module.chat_index())


@pytest.mark.spec("CNV-25")
def test_inside_a_reading_a_routed_command_is_filled_and_given_back_to_run(measured_model, fake_ollama):
    state = OpenChatState()
    fake_ollama.reply("`/amend`").reply("/amend use the craft notes")
    reply = Talk("cmds").reply(Recorder(), Message("1", "use these notes in the spec"), state)
    assert reply == "/amend use the craft notes" and state.read == [] and state.named == [["amend"]]
    assert system_of(fake_ollama.calls[-2]).endswith(OPEN_LINE)


TRAITS_PART = "Who the person is and how they want you to be"


@pytest.mark.spec("REM-16")
def test_both_calls_of_a_chat_reply_get_the_persons_traits(measured_model, fake_ollama):
    confirmed_trait("Answers in short sentences")
    confirmed_trait("Uses metric units", when="on numbers")
    fake_ollama.reply("`/amend`").reply("/amend handle negatives")
    Talk("cmds").reply(Recorder(), Message("1", "also handle negatives"), FakeChatState())
    fill = fake_ollama.calls[-1]
    fake_ollama.reply("none").reply("hi")
    Talk("cmds").reply(Recorder(), Message("1", "tell me about the bees"), FakeChatState())
    for call in (fill, fake_ollama.calls[-1]):
        assert f"## {TRAITS_PART}\n- Answers in short sentences" in system_of(call)


@pytest.mark.spec("REM-16")
def test_a_chat_reply_without_confirmed_traits_has_no_traits_part(measured_model, fake_ollama):
    from tinkerkit.memory.memories import Traits

    Traits().apply([{"op": "add", "about": "person", "when": "", "do": "Likes tea", "sources": ["e1"]}])
    fake_ollama.reply("`/amend`").reply("/amend handle negatives")
    Talk("cmds").reply(Recorder(), Message("1", "also handle negatives"), FakeChatState())
    assert all(TRAITS_PART not in system_of(call) for call in fake_ollama.calls)


@pytest.mark.spec("REM-16")
def test_the_command_tell_gets_the_persons_traits(measured_model, fake_ollama):
    fake_ollama.reply("told")
    Talk("cmds").tell(Recorder(), "1", "how much ram", "/system ram", "", "8 GB free", "low")
    assert TRAITS_PART not in system_of(fake_ollama.calls[-1])
    confirmed_trait("Answers in short sentences")
    fake_ollama.reply("told")
    Talk("cmds").tell(Recorder(), "1", "how much ram", "/system ram", "", "8 GB free", "low")
    assert system_of(fake_ollama.calls[-1]).endswith(f"## {TRAITS_PART}\n- Answers in short sentences")


@pytest.mark.spec("CNV-12")
def test_the_command_tell_gets_what_the_command_does(measured_model, fake_ollama):
    fake_ollama.reply("told")
    Talk("cmds").tell(Recorder(), "1", "how much ram", "/system ram", "", "8 GB free", "low")
    user = fake_ollama.calls[-1]["messages"][1]["content"]
    assert f"Command: /system ram — {BY_NAME['system'].what}\n" in user


def told_output(fake_ollama, output):
    fake_ollama.reply("told")
    Talk("cmds").tell(Recorder(), "1", "help", "/help", "", output, "low")
    return fake_ollama.calls[-1]["messages"][1]["content"].split("Output:\n", 1)[1]


@pytest.mark.spec("CNV-12")
def test_the_command_tell_cuts_a_long_output_at_a_line_start(measured_model, fake_ollama):
    lines = [f"[PROJECT] line {number}" for number in range(CHAT_COMMAND_OUTPUT_READ_CHARS // 10)]
    output = "\n".join(lines)
    sent = told_output(fake_ollama, output)
    assert len(sent) <= CHAT_COMMAND_OUTPUT_READ_CHARS
    assert sent.split("\n", 1)[0] in lines
    assert output.endswith(sent)


@pytest.mark.spec("CNV-12")
def test_the_command_tell_keeps_a_tail_already_at_a_line_start_whole(measured_model, fake_ollama):
    tail = "\n".join(f"line {number:05d}" for number in range(CHAT_COMMAND_OUTPUT_READ_CHARS))
    tail = tail[:CHAT_COMMAND_OUTPUT_READ_CHARS]
    assert told_output(fake_ollama, "head one\nhead two\n" + tail) == tail


@pytest.mark.spec("CNV-12")
def test_the_command_tell_cuts_a_one_line_output_at_a_word_start(measured_model, fake_ollama):
    words = [f"w{number:05d}" for number in range(CHAT_COMMAND_OUTPUT_READ_CHARS)]
    output = "x" + " ".join(words)
    sent = told_output(fake_ollama, output)
    assert len(sent) <= CHAT_COMMAND_OUTPUT_READ_CHARS and output.endswith(sent)
    assert sent.split(" ", 1)[0] in words and output[-len(sent) - 1] == " "


@pytest.mark.spec("CNV-12")
def test_the_command_tell_sends_a_short_output_whole(measured_model, fake_ollama):
    output = "first line\nsecond line\nthird line"
    assert told_output(fake_ollama, output) == output


@pytest.mark.spec("CNV-12")
def test_the_tell_of_a_self_view_speaks_as_tinker(measured_model, fake_ollama):
    fake_ollama.reply("told")
    Talk("cmds").tell(Recorder(), "1", "what do you know about yourself", "/dream self", "", "notes", "low")
    assert desk_module.Prompts.COMMAND_TELL_SELF in system_of(fake_ollama.calls[-1])
    fake_ollama.reply("told")
    Talk("cmds").tell(Recorder(), "1", "how much ram", "/system ram", "", "8 GB free", "low")
    assert desk_module.Prompts.COMMAND_TELL_SELF not in system_of(fake_ollama.calls[-1])


@pytest.mark.spec("CNV-18")
def test_talk_without_a_model_says_so():
    assert Talk("cmds").reply(Recorder(), Message("1", "hi")).startswith("⚠️ **No model is in use yet**")
    assert (
        Talk.busy_note([{"brief": "**calc**"}])
        == "⏸ **Pausing** **calc** to answer you.\nIt goes on once you have your answer."
    )
    assert "Getting ready to answer" in Talk.busy_note([])


@pytest.mark.spec("CNV-19")
def test_the_note_behind_a_memory_holder_says_the_answer_waits_for_it():
    assert Talk.busy_note([{"brief": "**mgen**", "number": 7, "holds": "mgen"}]) == (
        "⏳ Waiting for **mgen** (#7), which needs the memory; I'll answer when it's done."
    )


def chatted(desk, channel, monkeypatch, asked):
    replies = []
    monkeypatch.setattr(Models, "quick", staticmethod(lambda: QuickModel("m", {}, None)))

    def quick_reply(messages, *rest, **options):
        asked.append(messages)
        return replies.pop(0)

    monkeypatch.setattr(Models, "quick_reply", staticmethod(quick_reply))

    def chat(reply, shown, *more, ahead=("none",), confirm=False):
        unlearned(desk)
        replies.extend([*ahead, reply, *more])
        say(desk, channel, "do it for me")
        if confirm:
            confirmed(desk, channel)
        wait_until(lambda: shown("".join(channel.texts()[-1:])))

    return chat


def unlearned(desk):
    desk.feedback.last.clear()
    desk.episodes.since_heard.clear()
    retired = [{"op": "retire", "id": route["id"], "why": "test"} for route in model_routes()]
    desk.routes.apply(retired, datetime.datetime.now())


def confirmed(desk, channel):
    wait_until(lambda: channel.log[-1][0] == "yes_no")
    say(desk, channel, "/confirm")


@pytest.mark.spec("CNV-18")
def test_a_chat_reply_that_is_a_command_line_is_run_at_once(desk, monkeypatch):
    desk, channel, _ = desk
    chat = chatted(desk, channel, monkeypatch, [])
    chat("/clear chat", lambda last: last.startswith("🧹 **Chat cleared:**"))
    chat("`/status`", lambda last: last == "Tinker is up.", "/status", "Tinker is up.", ahead=())
    handled = []
    monkeypatch.setattr(desk, "answer", lambda message, channel: handled.append(message.text))
    chat("/fix the login bug", lambda last: handled == ["/fix the login bug"], confirm=True)
    chat(
        "/clear chat\n/fix the login bug",
        lambda last: handled[1:] == ["/clear chat", "/fix the login bug"],
    )
    chat("status is fine", lambda last: "status is fine" in last)
    assert all("`/status`" not in text and "/confirm" not in text for text in channel.texts())
    handled.clear()
    chat("`/system time`\n`/system date`", lambda last: len(handled) == 2)
    chat("/system time and /system date", lambda last: len(handled) == 3)
    chat("The time is shown by `/system time` for you.", lambda last: len(handled) == 4)
    assert handled == ["/system time", "/system date", "/system time and /system date", "/system time"]


@pytest.mark.spec("CNV-18")
def test_a_chat_reply_never_confirms_or_skips_the_ask_for_the_person(desk, monkeypatch):
    desk, channel, _ = desk
    chat = chatted(desk, channel, monkeypatch, [])
    handled = []
    monkeypatch.setattr(desk, "answer", lambda message, channel: handled.append(message.text))
    chat("/clear memory --yes", lambda last: handled == ["/clear memory"])
    chat("/clear memory\n/confirm", lambda last: last.startswith("/clear memory\n/confirm"))
    assert handled == ["/clear memory"]


@pytest.mark.spec("REM-1")
def test_each_chat_request_writes_one_episode(desk, monkeypatch):
    from tinkerkit.memory.memories import Scratchpad

    desk, channel, _ = desk
    chat = chatted(desk, channel, monkeypatch, [])
    monkeypatch.setattr(desk, "answer", lambda message, channel: None)
    chat("status is fine", lambda last: "status is fine" in last)
    wait_until(lambda: len(Scratchpad.fresh()) == 1)
    chat("/clear chat\n/fix the login bug", lambda last: len(Scratchpad.fresh()) == 2)
    answered, commanded = sorted(Scratchpad.fresh(), key=lambda episode: int(episode["id"][1:]))
    assert answered["message"] == "do it for me" and answered["reply"] == "status is fine"
    assert answered["status"] == "answered" and answered["chat"] == "1" and "routed" not in answered
    assert commanded["routed"] == ["/clear chat", "/fix the login bug"] and commanded["status"] == "answered"
    assert "commands" not in commanded


def budgeted(monkeypatch, replies):
    calls = []
    monkeypatch.setattr(Models, "quick", staticmethod(lambda: QuickModel("m", {}, None)))

    def quick_reply(messages, tokens, think=None, temperature=None):
        calls.append((tokens, think))
        return replies.pop(0)

    monkeypatch.setattr(Models, "quick_reply", staticmethod(quick_reply))
    return calls


@pytest.mark.spec("CNV-18")
def test_a_thinking_chat_answer_gets_a_thinking_budget_and_an_empty_cut_is_asked_again_without(
    desk, monkeypatch
):
    desk, channel, _ = desk
    calls = budgeted(monkeypatch, ["none", Cut(""), "the answer"])
    say(desk, channel, "why does this function fail with a bug")
    wait_until(lambda: "the answer" in "".join(channel.texts()[-1:]))
    assert calls[-2:] == [
        (desk_module.CHAT_MAX_REPLY_TOKENS + desk_module.CHAT_THINK_TOKENS, "high"),
        (desk_module.CHAT_MAX_REPLY_TOKENS, "off"),
    ]


@pytest.mark.spec("CNV-18")
def test_a_chat_answer_without_thinking_gets_only_the_reply_budget(desk, monkeypatch):
    desk, channel, _ = desk
    calls = budgeted(monkeypatch, ["none", Cut("")])
    say(desk, channel, "hello")
    wait_until(lambda: "_(no answer)_" in "".join(channel.texts()[-1:]))
    assert calls[-1] == (desk_module.CHAT_MAX_REPLY_TOKENS, "off")


@pytest.mark.spec("CNV-18", "REM-1")
def test_a_chat_answer_cut_off_at_length_is_shown_but_kept_as_no_episode(desk, monkeypatch):
    desk, channel, _ = desk
    budgeted(monkeypatch, ["none", Cut("half an ans")])
    say(desk, channel, "do it for me")
    wait_until(lambda: "half an ans" in "".join(channel.texts()[-1:]))
    assert Scratchpad.fresh() == []


@pytest.mark.spec("CNV-24", "REM-12")
def test_fresh_asks_the_model_again_what_the_chat_last_asked(desk, monkeypatch):
    desk, channel, _ = desk
    asked = []
    chat = chatted(desk, channel, monkeypatch, asked)
    chat("first answer", lambda last: "first answer" in last)
    wait_until(lambda: len(Scratchpad.fresh()) == 1)
    remembered_answer("do it for me", "Done from memory.")
    unlearned(desk)
    replies = ["none", "fresh answer"]
    monkeypatch.setattr(
        Models, "quick_reply", staticmethod(lambda messages, *rest, **options: replies.pop(0))
    )
    say(desk, channel, "/fresh")
    wait_until(lambda: "fresh answer" in "".join(channel.texts()[-1:]))
    assert all("Done from memory." not in text for text in channel.texts())
    wait_until(lambda: len(Scratchpad.fresh()) == 2)
    episodes = sorted(Scratchpad.fresh(), key=lambda episode: int(episode["id"][1:]))
    assert [episode["message"] for episode in episodes] == ["do it for me", "do it for me"]
    assert episodes[-1]["reply"] == "fresh answer"


@pytest.mark.spec("CNV-24")
def test_only_a_reply_from_memory_offers_a_fresh_answer(desk, monkeypatch):
    desk, channel, _ = desk
    chat = chatted(desk, channel, monkeypatch, [])
    chat("first answer", lambda last: "first answer" in last)
    assert [entry for entry in channel.log if entry[0] == "fresh"] == []
    remembered_answer("do it for me", "Done from memory.")
    say(desk, channel, "do it for me")
    wait_until(lambda: any(entry[0] == "fresh" for entry in channel.log))
    [(_, chat_id, shown, _)] = [entry for entry in channel.log if entry[0] == "fresh"]
    assert chat_id == "1" and shown == channel.newest["1"]
    assert "Done from memory." in channel.texts()[-1]


@pytest.mark.spec("CNV-24")
def test_fresh_with_no_question_yet_says_so(desk, monkeypatch):
    desk, channel, _ = desk
    chatted(desk, channel, monkeypatch, [])
    say(desk, channel, "/fresh")
    assert channel.texts()[-1] == "❓ **No question yet** to ask again."


@pytest.mark.spec("CNV-12", "CNV-18")
def test_a_command_asked_in_words_is_answered_in_words(desk, monkeypatch):
    desk, channel, _ = desk
    asked = []
    chat = chatted(desk, channel, monkeypatch, asked)
    monkeypatch.setattr(desk, "answer", lambda message, channel: f"raw {message.text}")
    chat("/system time", lambda last: last == "It is **10:00**.", "It is **10:00**.")
    assert "raw /system time" in asked[-1][-1]["content"] and "do it for me" in asked[-1][-1]["content"]
    assert all("raw /system time" not in text for text in channel.texts())
    chat("/rename jarvis", lambda last: last == "✅ raw /rename jarvis", confirm=True)
    chat("/run tests", lambda last: last == "✅ raw /run tests", confirm=True)
    monkeypatch.setattr(desk, "answer", lambda message, channel: "fix started")
    chat("/fix the login bug", lambda last: last == "fix started", confirm=True)


def newest_episode():
    return max(Home.store().items(Scratchpad.EPISODES).values(), key=lambda episode: int(episode["id"][1:]))


@pytest.mark.spec("REM-1", "CNV-12", "CNV-18")
def test_words_told_for_a_routed_line_become_its_chat_episodes_reply(desk, monkeypatch):
    desk, channel, _ = desk
    chat = chatted(desk, channel, monkeypatch, [])
    monkeypatch.setattr(desk, "answer", lambda message, channel: f"raw {message.text}")
    chat("/system time", lambda last: last == "It is **10:00**.", "It is **10:00**.")
    wait_until(lambda: newest_episode()["reply"] == "It is **10:00**.")
    assert newest_episode()["routed"] == ["/system time"]
    chat("/rename jarvis", lambda last: last == "✅ raw /rename jarvis", confirm=True)
    wait_until(lambda: newest_episode()["reply"] == "✅ raw /rename jarvis")
    assert newest_episode()["routed"] == ["/rename jarvis"]


@pytest.mark.spec("REM-1", "CNV-12")
def test_words_told_for_several_routed_lines_become_one_reply_in_turn(desk, monkeypatch):
    desk, channel, _ = desk
    chat = chatted(desk, channel, monkeypatch, [])
    monkeypatch.setattr(desk, "answer", lambda message, channel: f"raw {message.text}")
    chat("/system time\n/system date", lambda last: last == "Date words.", "Time words.", "Date words.")
    wait_until(lambda: newest_episode()["reply"] == "Time words.\nDate words.")
    assert newest_episode()["routed"] == ["/system time", "/system date"]
    assert len(Home.store().items(Scratchpad.EPISODES)) == 1


@pytest.mark.spec("RVW-3")
def test_a_chat_reply_asks_at_its_messages_level(measured_model, fake_ollama, monkeypatch):
    monkeypatch.setattr(ThinkLevels, "values", staticmethod(lambda name: ["low", "medium", "high"]))
    fake_ollama.reply("none").reply("Look at the loop.")
    text = Talk("cmds").reply(Recorder(), Message("1", "why does this function fail with a bug"))
    assert text == "Look at the loop." and [call["think"] for call in fake_ollama.calls] == [False, "high"]


@pytest.mark.spec("REM-13")
def test_a_chat_reply_is_not_told_the_threads_earlier_answer(measured_model, fake_ollama):
    Scratchpad.write(chatted_episode(0))
    Scratchpad.write(chatted_episode(1))
    fake_ollama.reply("none").reply("answer 1")
    Talk("cmds").reply(Recorder(), Message("1", "question 1"))
    system = fake_ollama.calls[-1]["messages"][0]["content"]
    assert "Answer 0. More." in system and "Answer 1" not in system


@pytest.mark.spec("REM-13", "CNV-24")
def test_a_fresh_reply_is_not_told_a_remembered_answer(measured_model, fake_ollama):
    remembered_answer("how tall is everest in km", "About 8.85 km.")
    remembered_answer("how tall is everest in feet", "About 29,032 feet.")
    fake_ollama.reply("none").reply("8.8 km")
    Talk("cmds").asked_reply(Recorder(), Message("1", "How tall is Everest in km?"))
    system = fake_ollama.calls[-1]["messages"][0]["content"]
    assert "how tall is everest in feet" in system
    assert "how tall is everest in km" not in system


@pytest.mark.spec("REM-13")
def test_a_chat_reply_is_not_told_a_recalled_episodes_answer(measured_model, fake_ollama):
    Scratchpad.write(chatted_episode("about bees", chat="2"))
    Scratchpad.write(chatted_episode("about bees and honey", chat="2"))
    fake_ollama.reply("none").reply("bees")
    Talk("cmds").asked_reply(Recorder(), Message("1", "question about bees"))
    system = fake_ollama.calls[-1]["messages"][0]["content"]
    assert "Answer about bees and honey. More." in system
    assert "Answer about bees. More." not in system


FAKE_TINKER = """
import json, os, signal, sys, time
sys.path.insert(0, os.environ["TINKER_SOURCE"])
from tinkerkit.store import Store
store = Store(os.environ["FAKE_TINKER_DB"])
args = sys.argv[1:]
folder = sys.argv[0].rsplit("/", 1)[0] + "/calc"
with open(sys.argv[0] + ".calls", "a") as calls:
    calls.write(" ".join(args) + "\\n")
if args[:1] == ["help"]:
    print("- `task WHAT`\\n- `status`")
    sys.exit(0)
state = {"title": "calc: a calculator", "run": "abc123", "folder": folder, "step": "spec", "doing": "📝 Writing the spec",
         "began": time.time(), "steps": [], "passing": None, "live": "", "latest": "", "waiting": None, "ended": None,
         "before": 0.0, "seconds": 1.0}
job = {"number": os.getpid(), "command": "task", "title": "task", "state": "running", "pid": os.getpid()}
if os.environ.get("FAKE_TINKER_FOLLOWS"):
    job.update(pid=os.getpid() + 100000, follower=os.getpid())
store.put("jobs", str(os.getpid()), dict(job, progress=state))
print("Plan: the spec (project)", flush=True)
if args[:1] == ["slow"]:
    signal.signal(signal.SIGINT, lambda *a: (print("Interrupted.", flush=True), sys.exit(1)))
    time.sleep(30)
if args[:1] == ["task"]:
    state["waiting"] = {"name": "calc", "run": "abc123", "language": "Python", "start": "python3 calc.py",
                        "kind": "project", "criteria": [["C1", "calc.add(2, 3) is 5"]], "folder": folder}
elif args[:1] == ["research"]:
    state["ended"] = {"status": "done", "headline": "Researched it.", "details": [], "next": [],
                      "text": "**Python 3.14** came out in October [1]."}
    if os.environ.get("FAKE_TINKER_FOLLOWS"):
        picture = sys.argv[0].rsplit("/", 1)[0] + "/chart.png"
        open(picture, "wb").write(b"\\x89PNG\\r\\n\\x1a\\nrest")
        state["ended"]["files"] = [picture]
else:
    state["ended"] = {"status": "done", "headline": "Done. All 1 spec tests pass (SPEC.md).", "details": [], "next": []}
store.put("jobs", str(os.getpid()), dict(job, progress=state))
"""


@pytest.fixture
def desk(tmp_path, monkeypatch, home_store):
    script = tmp_path / "fake_tinker.py"
    script.write_text(textwrap.dedent(FAKE_TINKER))
    monkeypatch.setenv("TINKER_SOURCE", str(Path(__file__).resolve().parent.parent))
    monkeypatch.setenv("FAKE_TINKER_DB", str(home_store.path))
    tinker_runs(monkeypatch, script)
    monkeypatch.setattr(reports, "PROGRESS_EDIT_SECONDS", 0.2)
    channel = Recorder(chats=("1",))
    desk = Desk([channel], tmp_path, shelf=Shelf())
    desk.ran = []
    ran = lambda words, **options: desk.ran.append(words) or f"output of {' '.join(words)}"
    monkeypatch.setattr(desk, "tinker", ran)
    monkeypatch.setattr(desk, "previewed", lambda words: (True, ran(words)))
    monkeypatch.setattr(desk, "apart", lambda work: work())
    yield desk, channel, script
    settled_confirms_ended()
    desk.stop_task()
    if desk.last_task:
        desk.last_task.wait(10)
    if desk.reporter:
        desk.reporter.ended = True


def settled_confirms_ended():
    for thread in threading.enumerate():
        if thread.name.endswith("(settled)"):
            thread.join(10)


class EndingTask:
    pid = 4242

    def poll(self):
        return None


@pytest.mark.spec("JOB-7")
@pytest.mark.parametrize("ended", [PermissionError, ProcessLookupError])
def test_stopping_a_task_that_just_ended_stops_nothing(tmp_path, monkeypatch, ended):
    desk = Desk([ConsoleChannel()], tmp_path)
    desk.last_task = EndingTask()

    def group_gone(pid, sig):
        raise ended

    monkeypatch.setattr(os, "killpg", group_gone)
    assert desk.stop_task() is False


def say(desk, channel, text):
    desk.hear(channel, Message("1", text, "you", id=len(channel.log) + 1000))


def calls_of(script):
    path = Path(str(script) + ".calls")
    return path.read_text().splitlines() if path.exists() else []


@pytest.mark.spec("CNV-9")
def test_desk_answers_commands(desk):
    desk, channel, _ = desk
    assert desk.talk.commands == "- `task WHAT`\n- `status`"
    replies = {
        text: desk.answer(Message("1", text), channel)
        for text in (
            "task",
            "status",
            "stop",
            "stop #9",
            "resume",
            "resume #9",
            "resume abc123",
            "channel add",
            "channel remove bot",
            "channel start",
            "model",
            "/Runs",
        )
    }
    assert replies["task"].startswith("✍️ Write `/task WHAT TO BUILD`")
    assert (
        replies["status"] == "🟢 **Tinker** · idle: send a task"
        and replies["stop"] == "💤 No job is running."
    )
    assert replies["stop #9"] == "🤷 Job #9 is not in the queue (`/queue list` shows it)."
    assert replies["resume"] == "🤷 No job is stopped (jobs lists them)."
    assert replies["resume #9"] == "🤷 No job #9 (jobs lists them)."
    assert replies["resume abc123"].startswith("✍️ Write `/resume [#JOB | @PROJECT]`")
    assert replies["channel add"].startswith(
        "🖥 Channels are set up from the terminal: `tinker channel add` there"
    )
    assert [replies[text] for text in ("channel remove bot", "channel start")] == [
        f"🖥 `channel {action}` asks in a terminal: `tinker channel {action}` there"
        for action in ("remove", "start")
    ]
    assert replies["model"] == "⚙️ **model**\n```\noutput of model\n```"
    assert replies["/Runs"] == "📚 **Runs**\n```\noutput of runs\n```"


@pytest.mark.spec("CNV-9")
def test_desk_answers_a_command_while_its_channel_says_it_waits(desk):
    desk, channel, _ = desk
    waited = []

    @contextlib.contextmanager
    def waiting(chat, text):
        waited.append((chat, text))
        yield
        waited.append("done")

    channel.waiting = waiting
    desk.answer(Message("1", "/knowledge graph"), channel)
    assert waited == [("1", "Running /knowledge graph"), "done"]


@pytest.mark.spec("CNV-9")
def test_a_command_that_deletes_and_exit_ask_first(desk):
    desk, channel, _ = desk
    assert desk.answer(Message("1", "/clear memory"), channel) is None
    assert desk.ran == [["clear", "memory"]] and "👉 `/confirm` to delete it" in channel.texts()[-1]
    assert desk.answer(Message("1", "/exit"), channel) is None and "**Stop Tinker?**" in channel.texts()[-2]
    assert channel.texts()[-1].startswith("🚫 _Not done:_ `clear memory`")
    say(desk, channel, "/confirm")
    wait_until(lambda: channel.closed)


def rebooted(monkeypatch):
    happened = []
    monkeypatch.setattr(desk_module, "terminal_mode", lambda: "as before")
    monkeypatch.setattr(desk_module, "restore_terminal", lambda mode: happened.append(("restore", mode)))
    monkeypatch.setattr(
        desk_module.os, "execv", lambda path, arguments: happened.append(("exec", path, arguments))
    )
    monkeypatch.setattr(sys, "argv", [sys.argv[0], "channel", "start"])
    return happened


def exec_again():
    command = desk_module.tinker_command()
    return ("exec", command[0], command + ["channel", "start"])


@pytest.mark.spec("CNV-9")
def test_reboot_in_a_chat_asks_nothing_hands_no_goodbye_and_execs_tinker_with_the_same_arguments(
    desk, home_store, monkeypatch
):
    monkeypatch.setattr(desk_module, "ENDED_LOOK_SECONDS", 0.05)
    handed, happened = goodbyes_handed(monkeypatch), rebooted(monkeypatch)
    channel = Listening("bot", inbox=[Message("1", "/reboot", id=1)])
    Desk([channel], Path.cwd()).run()
    assert channel.closed and handed == []
    assert not any("Stop Tinker?" in text for text in channel.texts())
    assert happened == [("restore", "as before"), exec_again()]
    channel.claimed.close()


@pytest.mark.spec("CNV-9")
def test_reboot_at_the_terminal_restores_it_and_execs_tinker_with_the_same_arguments(monkeypatch):
    handed, happened = typed_at_the_terminal(monkeypatch, "/reboot")
    assert handed == [] and happened == [("restore", "as before"), exec_again()]


@pytest.mark.spec("CNV-6")
def test_exit_at_the_terminal_restores_it_and_execs_nothing(monkeypatch):
    _, happened = typed_at_the_terminal(monkeypatch, "/exit")
    assert happened == [("restore", "as before")]


@pytest.mark.spec("CNV-6")
def test_ctrl_c_restores_the_terminal(desk, home_store, monkeypatch):
    goodbyes_handed(monkeypatch)
    happened = rebooted(monkeypatch)
    channel = Listening("bot")

    def interrupted(self):
        raise KeyboardInterrupt

    monkeypatch.setattr(Desk, "listen_until_ended", interrupted)
    Desk([channel], Path.cwd()).run()
    assert happened == [("restore", "as before")]
    channel.claimed.close()


def typed_at_the_terminal(monkeypatch, line):
    colour_terminal(monkeypatch, 80)
    typing(monkeypatch, line)
    handed, happened = goodbyes_handed(monkeypatch), rebooted(monkeypatch)
    monkeypatch.setattr(desk_module, "ENDED_LOOK_SECONDS", 0.05)
    desk = Desk([ConsoleChannel()], Path.cwd())
    monkeypatch.setattr(desk.talk, "warm", lambda: None)
    desk.run()
    return handed, happened


def previewing(desk, monkeypatch, returncode, stdout, stderr=""):
    done = subprocess.CompletedProcess([], returncode, stdout, stderr)
    monkeypatch.setattr(desk, "run_tinker", lambda arguments, timeout, env=None: done)
    monkeypatch.setattr(desk, "previewed", Desk.previewed.__get__(desk))


@pytest.mark.spec("CNV-9")
def test_a_deletion_whose_preview_fails_answers_with_the_error_and_waits_for_nothing(desk, monkeypatch):
    desk, channel, _ = desk
    previewing(desk, monkeypatch, 1, "", "No reading #15\n")
    answer = desk.answer(Message("1", "/read forget #15"), channel)
    assert "No reading #15" in answer and "/confirm" not in answer
    assert not any("/confirm" in text for text in channel.texts())
    assert desk.questions.waiting(channel, "1") is None


@pytest.mark.spec("SET-8")
def test_a_deletion_with_nothing_to_delete_answers_its_preview_and_waits_for_nothing(desk, monkeypatch):
    desk, channel, _ = desk
    previewing(desk, monkeypatch, 0, "Nothing to clear.\n")
    answer = desk.answer(Message("1", "/clear memory"), channel)
    assert "Nothing to clear." in answer and "/confirm" not in answer
    assert not any("/confirm" in text for text in channel.texts())
    assert desk.questions.waiting(channel, "1") is None


@pytest.mark.spec("SET-8")
def test_a_deletion_whose_preview_would_ask_waits_for_confirm(desk, monkeypatch):
    desk, channel, _ = desk
    previewing(desk, monkeypatch, 1, "Forgets 2 memories.\n")
    assert desk.answer(Message("1", "/clear memory"), channel) is None
    assert "Forgets 2 memories." in channel.texts()[-1] and "👉 `/confirm`" in channel.texts()[-1]
    assert desk.questions.waiting(channel, "1") is not None


@pytest.mark.spec("CNV-9", "REM-9", "REM-10")
def test_memory_forget_asks_first_and_the_other_memory_views_are_glances(desk, monkeypatch):
    desk, channel, _ = desk
    assert desk.answer(Message("1", "/memory forget a1b2c3"), channel) is None
    assert (
        desk.ran == [["memory", "forget", "a1b2c3"]] and "👉 `/confirm` to delete it" in channel.texts()[-1]
    )
    monkeypatch.setattr(desk, "tinker", lambda words: desk.ran.append(words) or "🧠 Memories")
    assert (
        desk.answer(Message("1", "/memory traits"), channel) == "⚙️ **memory traits**\n```\n🧠 Memories\n```"
    )
    assert desk.ran[-1] == ["memory", "traits"]
    assert (
        desk.answer(Message("1", "/memory forget t3"), channel)
        == "⚙️ **memory forget t3**\n```\n🧠 Memories\n```"
    )
    assert desk.ran[-1] == ["memory", "forget", "t3"]


@pytest.mark.spec("CNV-9", "DRM-8", "REF-7")
def test_dream_status_is_a_glance_in_a_chat(desk, monkeypatch):
    desk, channel, _ = desk
    monkeypatch.setattr(desk, "tinker", lambda words: desk.ran.append(words) or "💤 Dream")
    assert desk.answer(Message("1", "/dream"), channel) == "⚙️ **dream**\n```\n💤 Dream\n```"
    assert desk.ran[-1] == ["dream"]
    monkeypatch.setattr(desk, "tinker", lambda words: desk.ran.append(words) or "🪞 Myself")
    assert desk.answer(Message("1", "/dream self"), channel) == "⚙️ **dream self**\n```\n🪞 Myself\n```"
    assert desk.ran[-1] == ["dream", "self"]


@pytest.fixture
def terminal_desk(desk, monkeypatch):
    desk, console, _ = desk
    desk.consoles.append(console)
    desk.listened, desk.checked, desk.renewed = [], [], []
    monkeypatch.setattr(desk, "listen", desk.listened.append)
    monkeypatch.setattr(desk, "renew_banner", lambda: desk.renewed.append(True))
    monkeypatch.setattr(channels.ChannelCommand, "check", desk.checked.append)
    return desk, console


def kept_telegram(monkeypatch, settings):
    telegram = Recorder("Telegram")
    monkeypatch.setattr(channels.Channels, "settings", lambda: {"Telegram": settings})
    monkeypatch.setattr(channels.Channels, "make", lambda name: telegram)
    return telegram


ROUTED_ADD = "/channel add --kind telegram --name jarvis"


def added_jarvis(monkeypatch, console, name):
    kept, jarvis = {"jarvis": {"kind": "telegram", "enabled": False}}, Recorder("jarvis")
    console.added = []
    console.channel_added = lambda words: console.added.append(words) or name
    monkeypatch.setattr(channels.Channels, "settings", lambda: kept)
    monkeypatch.setattr(channels.Channels, "keep", lambda name, settings: kept.update({name: settings}))
    monkeypatch.setattr(channels.Channels, "make", lambda name: jarvis)
    return kept, jarvis


@pytest.mark.spec("CNV-6", "CNV-9")
def test_the_terminal_adds_a_channel_asked_for_in_words_then_enables_and_listens_on_it(
    terminal_desk, monkeypatch
):
    desk, console = terminal_desk
    monkeypatch.setattr(desk_module, "typed_here", lambda: True)
    kept, jarvis = added_jarvis(monkeypatch, console, "jarvis")
    assert desk.answer(Message("1", ROUTED_ADD), console) == "📡 Listening on jarvis."
    wait_until(lambda: desk.listened == [jarvis])
    assert console.added == [["--kind", "telegram", "--name", "jarvis"]] and kept["jarvis"]["enabled"]
    assert desk.ran == [] and desk.channels == [console, jarvis]


@pytest.mark.spec("CNV-6")
def test_the_terminal_starts_nothing_when_a_channel_add_asked_for_in_words_fails(terminal_desk, monkeypatch):
    desk, console = terminal_desk
    monkeypatch.setattr(desk_module, "typed_here", lambda: True)
    kept, _ = added_jarvis(monkeypatch, console, None)
    assert not desk.answer(Message("1", ROUTED_ADD), console)
    assert not kept["jarvis"]["enabled"] and desk.channels == [console] and desk.listened == []


@pytest.mark.spec("CNV-9")
def test_a_chat_or_piped_console_is_told_to_add_a_channel_from_the_terminal(desk, monkeypatch):
    desk, channel, _ = desk
    monkeypatch.setattr(desk_module, "typed_here", lambda: False)
    answer = (
        "🖥 Channels are set up from the terminal: `tinker channel add` there "
        "(its token would land in the chat's history, and pairing needs the terminal)"
    )
    assert desk.answer(Message("1", ROUTED_ADD), channel) == answer
    desk.consoles.append(channel)
    assert desk.answer(Message("1", ROUTED_ADD), channel) == answer
    assert desk.ran == []


@pytest.mark.spec("CNV-9")
def test_the_terminal_removes_a_channel_once_confirmed(terminal_desk):
    desk, console = terminal_desk
    assert desk.answer(Message("1", "/channel remove bot"), console) is None
    assert desk.ran == [["channel", "remove", "bot"]] and "👉 `/confirm` to delete it" in console.texts()[-1]


@pytest.mark.spec("CNV-9")
def test_the_terminal_starts_listening_on_enabled_channels_not_yet_listened_to(terminal_desk, monkeypatch):
    desk, console = terminal_desk
    telegram, again = Recorder("Telegram"), Recorder("rec")
    monkeypatch.setattr(channels.Channels, "enabled", lambda: [telegram, again])
    assert desk.answer(Message("1", "/channel start"), console) == "📡 Listening on Telegram."
    wait_until(lambda: desk.listened == [telegram])
    assert desk.checked == [telegram] and desk.channels == [console, telegram] and desk.renewed == [True]


@pytest.mark.spec("CNV-18")
def test_the_chat_state_names_the_model_and_each_channel_with_whether_it_is_listened_to(desk, monkeypatch):
    desk, _, _ = desk
    desk.channels.append(Recorder("jarvis"))
    settings = {
        "jarvis": {"kind": "telegram", "enabled": True},
        "bot": {"kind": "telegram", "enabled": False},
    }
    monkeypatch.setattr(channels.Channels, "settings", lambda: settings)
    Config.save(model="n")
    state = ChatState(desk, "1")
    assert state.model() == "Model in use: n"
    assert (
        "jarvis (telegram, enabled): listening" in state.channels()
        and "bot (telegram, disabled): not listening" in state.channels()
    )
    monkeypatch.setattr(channels.Channels, "settings", lambda: {})
    Config.save(model="")
    assert state.model() == "Model in use: none picked yet" and state.channels() == "Channels: none set up"


def quiet_chat_state(desk, monkeypatch, running=(), plan="", entries=()):
    monkeypatch.setattr(desk, "running_now", lambda: list(running))
    monkeypatch.setattr(desk, "waiting_plan", types.SimpleNamespace(shown=lambda: plan))
    monkeypatch.setattr(Runs, "entries", staticmethod(lambda: list(entries)))
    monkeypatch.setattr(channels.Channels, "settings", lambda: {})
    Config.save(model="n")
    return ChatState(desk, "1")


@pytest.mark.spec("CNV-18")
def test_the_everyday_chat_state_holds_what_runs_and_the_plan_that_waits(desk, monkeypatch):
    desk, _, _ = desk
    state = quiet_chat_state(desk, monkeypatch)
    assert state.running() == state.waiting() == state.projects() == state.everyday() == ""
    state = quiet_chat_state(
        desk, monkeypatch, running=[{"text": "job 1"}, {"text": "job 2"}], plan="the plan"
    )
    assert state.everyday() == (
        "Running now:\njob 1\n\njob 2\n\n"
        "A spec waits for the person (confirm builds it, amend WHAT changes it):\nthe plan"
    )


@pytest.mark.spec("CNV-18")
def test_the_chat_state_for_commands_holds_only_the_pieces_they_use(desk, monkeypatch):
    desk, _, _ = desk
    entry = {"id": "3", "workdir": "/tmp/app", "task": "an app"}
    state = quiet_chat_state(desk, monkeypatch, running=[{"text": "job 1"}], plan="the plan", entries=[entry])
    assert state.for_commands(["model"]) == "Model in use: n"
    assert state.for_commands(["confirm"]) == state.waiting() + "\n\n" + state.projects()
    assert state.for_commands(["queue"]) == state.running() + "\n\n" + state.waiting()
    assert state.for_commands(["jobs", "model", "stop"]) == "\n\n".join(
        ["Model in use: n", state.running(), state.waiting()]
    )
    assert state.projects() == "Known projects:\n@3 /tmp/app: an app"
    assert state.for_commands(["status"]) == state.projects()
    assert state.for_commands(["help"]) == ""


@pytest.mark.spec("CNV-9")
def test_the_terminal_starts_listening_on_the_channel_named(terminal_desk, monkeypatch):
    desk, console = terminal_desk
    kept_telegram(monkeypatch, {})
    assert desk.answer(Message("1", "/channel start Telegram"), console) == "📡 Listening on Telegram."
    assert desk.answer(Message("1", "/channel start Slack"), console) == (
        "⚠️ tinker: no channel 'Slack' (tinker channel list shows them)"
    )


@pytest.mark.spec("CNV-9")
def test_the_terminal_says_when_no_channel_is_new_to_listen_on(terminal_desk, monkeypatch):
    desk, console = terminal_desk
    monkeypatch.setattr(channels.Channels, "enabled", lambda: [Recorder("rec")])
    assert desk.answer(Message("1", "/channel start"), console) == (
        "🤷 No enabled channel is new to listen on (tinker channel enable NAME, or start NAME)."
    )
    assert desk.renewed == [] and desk.checked == []


@pytest.mark.spec("CNV-9")
def test_the_terminal_skips_a_channel_that_fails_its_check_or_is_held(terminal_desk, monkeypatch):
    desk, console = terminal_desk
    broken, held = Recorder("broken"), Recorder("held")
    held.claim, held.holder = lambda holder: False, lambda: {"pid": 42}
    monkeypatch.setattr(channels.Channels, "enabled", lambda: [broken])

    def failing(channel):
        raise SystemExit(f"tinker: channel {channel.name} does not work: no")

    monkeypatch.setattr(channels.ChannelCommand, "check", failing)
    assert (
        desk.answer(Message("1", "/channel start"), console) == "⚠️ tinker: channel broken does not work: no"
    )
    monkeypatch.setattr(channels.ChannelCommand, "check", lambda channel: None)
    monkeypatch.setattr(channels.Channels, "enabled", lambda: [held])
    assert desk.answer(Message("1", "/channel start"), console) == (
        "⚠️ held is listened to by another Tinker (process 42): stop it first"
    )
    assert desk.channels == [console] and desk.renewed == []


@pytest.mark.spec("CNV-9")
def test_the_terminal_listens_on_a_channel_once_it_is_enabled(terminal_desk, monkeypatch):
    desk, console = terminal_desk
    telegram = kept_telegram(monkeypatch, {"enabled": True})
    assert desk.answer(Message("1", "/channel enable Telegram"), console) == (
        "⚙️ **channel enable Telegram**\n```\noutput of channel enable Telegram\n```\n📡 Listening on Telegram."
    )
    wait_until(lambda: desk.listened == [telegram])
    assert desk.ran == [["channel", "enable", "Telegram"]] and desk.channels == [console, telegram]


@pytest.mark.spec("CNV-9")
def test_the_terminal_adds_nothing_when_an_enable_fails_or_the_channel_is_listened_to(
    terminal_desk, monkeypatch
):
    desk, console = terminal_desk
    shown = "⚙️ **channel enable {0}**\n```\noutput of channel enable {0}\n```"
    monkeypatch.setattr(
        channels.Channels, "settings", lambda: {"Telegram": {"enabled": False}, "rec": {"enabled": True}}
    )
    assert desk.answer(Message("1", "/channel enable Telegram"), console) == shown.format("Telegram")
    assert desk.answer(Message("1", "/channel enable rec"), console) == shown.format("rec")
    assert desk.channels == [console] and desk.renewed == [] and desk.checked == []


@pytest.mark.spec("CNV-9")
def test_a_chat_does_not_listen_on_a_channel_it_enables(desk, monkeypatch):
    desk, channel, _ = desk
    monkeypatch.setattr(channels.Channels, "settings", lambda: {"Telegram": {"enabled": True}})
    assert desk.answer(Message("1", "/channel enable Telegram"), channel).endswith("```")
    assert desk.channels == [channel]


@pytest.mark.spec("CNV-9")
def test_a_deletion_preview_is_what_tinker_printed_without_its_errors(tmp_path, monkeypatch, home_store):
    script = tmp_path / "deletes.py"
    script.write_text(
        "import sys\nprint('Delete these runs:')\nprint('  • abc123')\n"
        "sys.exit('Nothing deleted: run tinker clear runs in a terminal to confirm, or add --yes.')\n"
    )
    tinker_runs(monkeypatch, script)
    channel = Recorder(chats=("1",))
    desk = Desk([channel], tmp_path)
    desk.answer(Message("1", "/clear runs"), channel)
    shown = channel.texts()[-1]
    assert "Delete these runs:" in shown and "abc123" in shown
    assert "Nothing deleted" not in shown and "👉 `/confirm` to delete it" in shown


@pytest.mark.spec("CNV-9")
def test_a_task_runs_as_its_own_tinker_and_its_plan_waits(desk, home_store):
    desk, channel, script = desk
    say(desk, channel, "/task a calculator")
    wait_until(lambda: bool(desk.waiting_plan))
    assert calls_of(script) == ["help", "task a calculator --confirm"]
    assert (
        desk.waiting_plan.run == "abc123"
        and not isinstance(desk.waiting_plan, WaitingName)
        and desk.waiting_plan.new
    )
    assert desk.waiting_plan.plan.startswith("📋 **Plan for calc** · run `abc123`")
    assert desk.status().startswith("🙋 **Tinker** · calc: a calculator waits for you")


@pytest.mark.spec("CNV-16")
def test_research_in_a_chat_is_the_research_job_ending_with_its_answer(desk):
    desk, channel, script = desk
    say(desk, channel, "/research the newest Python")
    wait_until(lambda: not desk.busy())
    assert calls_of(script) == ["help", "research the newest Python"]
    wait_until(lambda: "came out in October" in channel.texts()[-1])
    shown = unstamped(channel.texts())[-1]
    assert "✅ **Researched it.**" in shown and shown.endswith("**Python 3.14** came out in October [1].")


@pytest.mark.spec("JOB-10", "SKL-7")
def test_a_chat_job_another_tinker_runs_ends_in_the_chat_with_its_files(desk, monkeypatch):
    monkeypatch.setenv("FAKE_TINKER_FOLLOWS", "1")
    desk, channel, script = desk
    say(desk, channel, "/research the newest Python")
    picture = str(Path(script).parent / "chart.png")
    wait_until(lambda: ("photo", "1", picture, "chart.png") in channel.log)
    assert any("✅ **Researched it.**" in text for text in channel.texts())


@pytest.mark.spec("CNV-16")
def test_a_job_shows_its_progress_only_in_the_chat_that_asked(desk):
    desk, channel, script = desk
    channel.allowed = ["1", "2"]
    say(desk, channel, "/research the newest Python")
    wait_until(lambda: not desk.busy())
    wait_until(lambda: any("came out in October" in text for text in channel.texts(chat="1")))
    assert not any("research" in text or "October" in text for text in channel.texts(chat="2"))


@pytest.mark.spec("CNV-10")
def test_confirm_asks_a_new_projects_folder_once_then_builds(desk):
    desk, channel, script = desk
    say(desk, channel, "/task a calculator")
    wait_until(lambda: bool(desk.waiting_plan))
    say(desk, channel, "/confirm")
    assert isinstance(desk.waiting_plan, WaitingName) and any(
        "📁 **Its folder:** `calc`" in text for text in channel.texts()[-3:]
    )
    say(desk, channel, "/confirm")
    wait_until(lambda: "resume @abc123" in calls_of(script))
    wait_until(lambda: not desk.busy())
    assert not desk.waiting_plan


@pytest.mark.spec("CNV-10")
def test_the_plan_that_waits_and_its_build_show_only_in_the_chat_that_confirmed(desk):
    desk, channel, script = desk
    channel.allowed = ["1", "2"]
    say(desk, channel, "/task a calculator")
    wait_until(lambda: bool(desk.waiting_plan))
    say(desk, channel, "/confirm")
    say(desk, channel, "/confirm")
    wait_until(lambda: "resume @abc123" in calls_of(script))
    wait_until(lambda: not desk.busy())
    assert any("📁 **Its folder:**" in text for text in channel.texts(chat="1"))
    assert not any("📁 **Its folder:**" in text or "Confirmed" in text for text in channel.texts(chat="2"))


@pytest.mark.spec("CNV-9")
def test_a_confirmed_plan_is_kept_without_its_next_step_lines(desk):
    desk, channel, script = desk
    say(desk, channel, "/task a calculator")
    wait_until(lambda: bool(desk.waiting_plan))
    say(desk, channel, "/confirm")
    say(desk, channel, "/rename sums")
    wait_until(lambda: "resume @abc123" in calls_of(script))
    kept = desk.reporter.plan_on_top.splitlines()
    assert kept[0].startswith("📋 **Plan for calc** · run `abc123`") and kept[-1] == "📁 `sums`"
    assert not [line for line in kept if line.startswith(("👉", "⏱"))]


def a_waiting_plan(tmp_path, new=True):
    return WaitingPlan("abc123", tmp_path / "calc", "calc: history", "📋 plan\n📁 `calc`", "1 second", new)


@pytest.mark.spec("CNV-10")
def test_a_waiting_plan_owns_its_run_and_its_folder_name(tmp_path):
    plan = a_waiting_plan(tmp_path)
    assert plan.owns("abc123") and plan.owns("calc") and not plan.owns("other")
    assert not NoWaitingPlan().owns("abc123") and not NoWaitingPlan()


@pytest.mark.spec("CNV-10")
def test_only_a_new_projects_plain_confirm_asks_its_folder_name(tmp_path):
    plan = a_waiting_plan(tmp_path)
    assert plan.asks_name("confirm", "")
    assert not plan.asks_name("confirm", "calc") and not plan.asks_name("amend", "")
    assert not a_waiting_plan(tmp_path, new=False).asks_name("confirm", "")
    assert not plan.named().asks_name("confirm", "") and not NoWaitingPlan().asks_name("confirm", "")


@pytest.mark.spec("CNV-10")
def test_a_named_plan_keeps_the_plans_fields(tmp_path):
    plan = a_waiting_plan(tmp_path)
    named = plan.named()
    assert isinstance(named, WaitingName) and vars(named) == vars(plan)


@pytest.mark.spec("CNV-10")
def test_a_plan_is_shown_with_the_time_so_far(tmp_path):
    plan = a_waiting_plan(tmp_path)
    assert plan.shown() == Progress.waits(plan.plan, plan.so_far)
    assert NoWaitingPlan().shown() == ""


@pytest.mark.spec("CNV-10")
def test_a_named_plan_also_asks_for_its_folder(tmp_path):
    plan = a_waiting_plan(tmp_path)
    assert plan.asked() == plan.shown()
    assert plan.named().asked() == (
        f"{plan.shown()}\n\n📁 **Its folder:** `calc`\n👉 `/confirm` to build it "
        f"there · `/rename NAME` to name it otherwise (it builds then)"
    )


@pytest.mark.spec("CNV-10")
def test_the_next_steps_follow_what_the_plan_asks(tmp_path):
    plan = a_waiting_plan(tmp_path)
    assert plan.next_steps() == "`/confirm` · `/amend WHAT`"
    assert plan.named().next_steps() == "`/confirm` · `/rename NAME`"


@pytest.mark.spec("CNV-10")
def test_a_renamed_plan_moves_its_folder_title_and_plan(tmp_path):
    plan = a_waiting_plan(tmp_path)
    plan.renamed("sums")
    assert plan.folder == tmp_path / "sums" and plan.title == "sums: history"
    assert plan.plan == "📋 plan\n📁 `sums`"


@pytest.mark.spec("CNV-10")
def test_a_folder_name_runs_the_plans_run(tmp_path):
    plan = a_waiting_plan(tmp_path)
    assert plan.run_for("calc") == "abc123" and plan.run_for("other") == "other"
    assert plan.run_for("") is None
    assert NoWaitingPlan().run_for("calc") == "calc" and NoWaitingPlan().run_for("") is None


@pytest.mark.spec("CNV-10")
def test_a_plan_moves_on_when_its_folder_starts_a_task(tmp_path):
    plan = a_waiting_plan(tmp_path)
    assert plan.moves_on(tmp_path / "calc") and not plan.moves_on(tmp_path)
    assert not NoWaitingPlan().moves_on(tmp_path)


@pytest.mark.spec("CNV-10")
def test_a_plan_resumes_its_run(tmp_path):
    assert a_waiting_plan(tmp_path).resumed() == ["resume", "@abc123"]


class RenameDesk:
    def __init__(self):
        self.calls = []

    def renamed_in_place(self, audience, waiting, name):
        self.calls.append(("in place", waiting, name))

    def build_renamed(self, audience, waiting, name):
        self.calls.append(("build", waiting, name))
        return "building"


@pytest.mark.spec("CNV-10")
def test_a_renamed_spec_plan_stays_waiting(tmp_path):
    plan, desk = a_waiting_plan(tmp_path), RenameDesk()
    assert plan.after_rename(desk, [], "sums") is None
    assert desk.calls == [("in place", plan, "sums")]


@pytest.mark.spec("CNV-10")
def test_a_renamed_named_plan_builds(tmp_path):
    plan, desk = a_waiting_plan(tmp_path).named(), RenameDesk()
    assert plan.after_rename(desk, [], "sums") == "building"
    assert desk.calls == [("build", plan, "sums")]


@pytest.mark.spec("CNV-10")
def test_confirm_of_a_feature_builds_at_once_and_amend_changes_it(desk):
    desk, channel, script = desk
    desk.waiting_plan = a_waiting_plan(desk.root, new=False)
    say(desk, channel, "/amend also keep the date")
    wait_until(lambda: "amend @abc123 also keep the date" in calls_of(script))
    wait_until(lambda: not desk.busy())
    desk.waiting_plan = a_waiting_plan(desk.root, new=False)
    say(desk, channel, "/confirm @calc")
    wait_until(lambda: "resume @abc123" in calls_of(script))


@pytest.mark.spec("CNV-10")
def test_what_waits_for_confirm_is_cancelled_by_anything_else(desk, monkeypatch):
    desk, channel, _ = desk
    monkeypatch.setattr(desk.talk, "answer", lambda *args, **kwargs: None)
    desk.answer(Message("1", "/clear memory"), channel)
    say(desk, channel, "no thanks")
    assert "🚫 _Not done:_ `clear memory`" in channel.texts()[-1] and desk.ran == [["clear", "memory"]]
    desk.answer(Message("1", "/clear memory"), channel)
    say(desk, channel, "/confirm")
    wait_until(lambda: ["clear", "memory", "--yes"] in desk.ran)
    assert desk.decide([(channel, "1")], "confirm", ["confirm"]).startswith("🤷 Nothing waits")
    assert desk.rename([(channel, "1")], NoWaitingPlan(), ["rename", "x"]).startswith("🤷 No plan waits")


@pytest.mark.spec("CNV-10")
def test_a_question_with_nothing_to_say_on_a_cancel_is_dropped_quietly(desk):
    desk, channel, _ = desk
    desk.questions.ask(channel, "1", Question(wanted="model pick"))
    assert not desk.settle(channel, Message("1", "/status"), "status")
    assert not desk.questions.waiting(channel, "1") and channel.texts() == []
    assert desk.decide([(channel, "1")], "amend", ["amend"]).startswith("✍️ Write `/amend [@PROJECT] CHANGE`")


@pytest.mark.spec("CNV-10")
@pytest.mark.parametrize("then", ["hello", "/nope", "/clear runs", "/status", "/leave", "/fresh", "/start"])
def test_a_cancel_shows_at_once_before_the_message_that_cancels_is_answered(desk, monkeypatch, then):
    desk, _, _ = desk
    console, out = piped_console(monkeypatch)
    answer = lambda channel, message, *args, **kwargs: channel.send(message.chat, "THE ANSWER")
    monkeypatch.setattr(desk.talk, "answer", answer)
    desk.hear(console, Message("console", "/clear memory", "you"))
    asked = len(out.getvalue())
    desk.hear(console, Message("console", then, "you"))
    assert out.getvalue()[asked:].startswith("🚫 Not done: clear memory\n")


@pytest.mark.spec("CNV-10")
def test_a_chat_has_one_question_and_a_new_one_cancels_the_one_before(desk, monkeypatch):
    desk, channel, _ = desk
    monkeypatch.setattr(desk.talk, "answer", lambda *args, **kwargs: None)
    desk.answer(Message("1", "/clear memory"), channel)
    say(desk, channel, "/clear runs")
    assert any(text.startswith("🚫 _Not done:_ `clear memory`") for text in channel.texts())
    assert len(desk.questions.by_chat) == 1
    say(desk, channel, "/confirm")
    wait_until(lambda: ["clear", "runs", "--yes"] in desk.ran)
    assert ["clear", "memory", "--yes"] not in desk.ran and desk.questions.by_chat == {}


@pytest.mark.spec("CNV-11")
def test_a_command_sent_alone_asks_for_its_words(desk, monkeypatch):
    desk, channel, _ = desk
    answered = []
    monkeypatch.setattr(desk, "answer", lambda message, channel: answered.append(message.text))
    say(desk, channel, "/fix")
    assert answered == [] and channel.texts()[-1].startswith("✍️ **/fix** · fix a bug")
    say(desk, channel, "typing 2/0 crashes")
    say(desk, channel, "/ask")
    starts_with_a_command_word = "clear the chat and the history"
    say(desk, channel, starts_with_a_command_word)
    say(desk, channel, "/read")
    a_file_to_read = "/read /tmp/book.epub"
    say(desk, channel, a_file_to_read)
    say(desk, channel, "/teach")
    a_command_of_its_own = "/status"
    say(desk, channel, a_command_of_its_own)
    say(desk, channel, "/teach")
    say(desk, channel, "status codes in HTTP")
    assert answered == [
        "/fix typing 2/0 crashes",
        "/ask clear the chat and the history",
        "/read /tmp/book.epub",
        "/status",
        "/teach status codes in HTTP",
    ]
    assert desk.questions.by_chat == {}


@pytest.mark.spec("CNV-11", "CNV-3", "RTE-4")
def test_a_new_request_drops_a_command_asking_for_its_words(desk, monkeypatch):
    desk, channel, _ = desk
    heard = []
    monkeypatch.setattr(
        desk.talk, "answer", lambda channel, message, *rest, **kwargs: heard.append(message.text)
    )
    say(desk, channel, "/fix")
    asked = len(channel.texts())
    say(desk, channel, "jobs running")
    assert desk.ran == [["jobs", "running"]] and heard == []
    assert not any("Not done" in text for text in channel.texts()[asked:])
    say(desk, channel, "/fix")
    say(desk, channel, "the crash on start")
    assert desk.ran == [["jobs", "running"]]
    assert desk.questions.by_chat == {}


@pytest.mark.spec("CNV-3")
def test_a_said_phrase_runs_its_command_and_a_deleting_one_asks_first(desk, monkeypatch):
    desk, channel, _ = desk
    monkeypatch.setattr(desk.talk, "answer", lambda *args, **kwargs: None)
    say(desk, channel, "Clear the memory, please!")
    assert desk.ran == [["clear", "memory"]] and "👉 `/confirm` to delete it" in channel.texts()[-1]
    say(desk, channel, "confirm")
    wait_until(lambda: ["clear", "memory", "--yes"] in desk.ran)


@pytest.mark.spec("CNV-3", "RTE-4")
def test_a_retired_seed_route_no_longer_runs_its_command(desk, monkeypatch):
    desk, channel, _ = desk
    heard = []
    monkeypatch.setattr(
        desk.talk, "answer", lambda channel, message, *rest, **kwargs: heard.append(message.text)
    )
    Routes().apply([{"op": "retire", "id": Routes().find("clear memory")["id"], "why": "wrong"}])
    say(desk, channel, "Clear the memory, please!")
    assert desk.ran == [] and heard == ["Clear the memory, please!"]


@pytest.mark.spec("RTE-7")
def test_a_quiet_yes_after_a_glance_said_phrase_counts_a_use_and_adds_no_route(desk, monkeypatch):
    desk, channel, _ = desk
    monkeypatch.setattr(desk.talk, "answer", lambda *args, **kwargs: None)
    routes_before = len(Routes().all())
    say(desk, channel, "status")
    say(desk, channel, "thanks")
    route = Routes().find("status")
    assert route["status"] == "confirmed" and route["uses"] == 1
    assert [entry["event"] for entry in route["history"]] == ["add", "use"]
    assert len(Routes().all()) == routes_before


@pytest.mark.spec("RTE-7")
def test_a_command_soon_after_a_routed_message_retires_the_route_and_adds_a_correction(desk, monkeypatch):
    desk, channel, _ = desk
    monkeypatch.setattr(desk.talk, "answer", lambda *args, **kwargs: None)
    used = Routes().find("status")
    say(desk, channel, "status")
    say(desk, channel, "/runs")
    retired = stored_route(used["id"])
    added = Routes().find("status")
    assert retired["status"] == "retired" and retired["retired"] == "/runs"
    assert (added["line"], added["source"], added["status"]) == ("/runs", "correction", "candidate")


def stored_route(route_id):
    return next(route for route in Routes().all() if route["id"] == route_id)


def learned_route(pattern, line, **more):
    Routes().apply([{"op": "add", "pattern": pattern, "line": line, "source": "model"} | more])
    return Routes().find(pattern)


def routing_to(desk, monkeypatch, line, route=None, seen=lambda message: None):
    def answer(channel, message, *args, on_command=None, **options):
        seen(message)
        desk.feedback.routed(message.chat, message.text, line, route, datetime.datetime.now())
        on_command(line)

    monkeypatch.setattr(desk.talk, "answer", answer)


@pytest.fixture
def proposing(desk, monkeypatch):
    desk, channel, _ = desk
    routing_to(desk, monkeypatch, "/resume #4")
    say(desk, channel, "what went on in the fourth one #4")
    return desk, channel


def model_routes():
    return [route for route in Routes().all() if route["source"] == "model"]


@pytest.mark.spec("RTE-6")
def test_a_routed_model_line_is_proposed_in_plain_words_with_yes_and_no(proposing):
    desk, channel = proposing
    proposal = channel.texts()[-1]
    what = desk_module.BY_NAME["resume"].what
    assert proposal == f"I think you mean resume: {what} (#4). Shall I?" and "/" not in proposal
    assert channel.log[-1][0] == "yes_no" and desk.ran == []


def proposal_for(desk, monkeypatch, line):
    desk, channel, _ = desk
    routing_to(desk, monkeypatch, line)
    say(desk, channel, "do the thing")
    return channel.texts()[-1]


@pytest.mark.spec("RTE-6", "SKL-1")
@pytest.mark.parametrize(
    ("purpose", "line", "shown"),
    [
        (
            "make a thumbnail",
            "/skill mgen a.png 64x64",
            "I think you mean mgen: make a thumbnail (a.png 64x64). Shall I?",
        ),
        ("", "/skill mgen a.png", "I think you mean mgen (a.png). Shall I?"),
    ],
)
def test_a_routed_use_of_a_stored_skill_is_proposed_with_its_purpose_if_any(
    desk, monkeypatch, purpose, line, shown
):
    Skills.put(made_skill("mgen", purpose=purpose))
    assert proposal_for(desk, monkeypatch, line) == shown


@pytest.mark.spec("RTE-6", "SKL-1")
@pytest.mark.parametrize(
    ("line", "shown"),
    [
        ("/skill thumbs:2 a.txt", "I think you mean thumbs: count lines (a.txt). Shall I?"),
        ("/skill thumbs:1 a.png", "I think you mean thumbs: make a thumbnail (a.png). Shall I?"),
    ],
)
def test_a_routed_use_of_a_form_is_proposed_with_that_form_s_purpose(desk, monkeypatch, line, shown):
    Skills.put(two_form_skill())
    assert proposal_for(desk, monkeypatch, line) == shown


@pytest.mark.spec("RTE-6")
@pytest.mark.parametrize(
    ("line", "shown"),
    [
        ("/skill learn mgen make thumbs", "I think you mean to learn mgen: make thumbs. Shall I?"),
        ('/skill learn mgen "make thumbs"', "I think you mean to learn mgen: make thumbs. Shall I?"),
        ("/skill learn mgen", "I think you mean to learn mgen. Shall I?"),
    ],
)
def test_a_routed_skill_learn_is_proposed_as_learning_it(desk, monkeypatch, line, shown):
    assert proposal_for(desk, monkeypatch, line) == shown


@pytest.mark.spec("RTE-6", "CNV-18")
@pytest.mark.parametrize(
    ("line", "shown"),
    [
        (
            '/skill learn mgen "make thumbs"',
            "I think you mean to learn mgen: make thumbs, then use it: {use}. Shall I?",
        ),
        ("/skill learn mgen", "I think you mean to learn mgen, then use it: {use}. Shall I?"),
        ("/skill learn mgen '{use}'", "I think you mean to learn mgen, then use it: {use}. Shall I?"),
        (
            "/skill learn mgen '{use}' --files /tmp/bob.png",
            "I think you mean to learn mgen, then use it: {use}. Shall I?",
        ),
        (
            '/skill learn mgen "make thumbs" --files a.png b.png',
            "I think you mean to learn mgen: make thumbs, then use it: {use}. Shall I?",
        ),
    ],
)
def test_a_learn_and_use_plan_is_one_proposal_naming_its_use(desk, monkeypatch, line, shown):
    holding_use(desk[0], desk[1])
    shown = shown.format(use=HELD_USE)
    assert proposal_for(desk, monkeypatch, line.format(use=HELD_USE)) == shown
    assert [text for text in desk[1].texts() if "Shall I?" in text] == [shown]


@pytest.mark.spec("RTE-6", "RTE-7")
def test_a_yes_to_a_routed_proposal_runs_it_and_adds_a_model_candidate(proposing):
    desk, channel = proposing
    say(desk, channel, "/confirm")
    wait_until(lambda: len(model_routes()) == 1)
    [added] = model_routes()
    assert added["status"] == "candidate" and added["line"].startswith("/resume")
    assert proposal_taken_out(channel)


def proposal_taken_out(channel):
    [(chat, shown)] = [(chat, sent) for kind, chat, sent, _ in channel.log if kind == "yes_no"]
    return ("delete", chat, shown, "") in channel.log


@pytest.mark.spec("RTE-6", "RTE-7")
def test_a_no_to_a_routed_proposal_shows_not_run_and_keeps_nothing(proposing):
    desk, channel = proposing
    say(desk, channel, "/cancel")
    assert "🚫 _Not run_" in channel.texts()[-1] and not any("No command" in text for text in channel.texts())
    assert desk.ran == [] and model_routes() == [] and desk.questions.by_chat == {}


@pytest.mark.spec("CNV-10", "RTE-6", "RTE-7")
def test_a_yes_in_words_to_a_routed_proposal_runs_it_without_the_chat_model(desk, monkeypatch):
    desk, channel, _ = desk
    seen = []
    routing_to(desk, monkeypatch, "/resume #4", seen=lambda message: seen.append(message.text))
    say(desk, channel, FOURTH)
    say(desk, channel, "yes")
    wait_until(lambda: len(model_routes()) == 1)
    assert seen == [FOURTH] and desk.questions.by_chat == {} and proposal_taken_out(channel)


@pytest.mark.spec("CNV-10", "RTE-6", "RTE-7")
def test_a_no_in_words_to_a_routed_proposal_shows_not_run(proposing):
    desk, channel = proposing
    say(desk, channel, "Nope.")
    assert "🚫 _Not run_" in channel.texts()[-1]
    assert desk.ran == [] and model_routes() == [] and desk.questions.by_chat == {}


@pytest.mark.spec("CNV-10", "INS-2")
def test_a_yes_in_words_confirms_a_typed_instructions_proposal(instructed):
    desk, channel, proposed = instructed
    desk.handle(channel, Message("1", "Yes!"))
    wait_until(lambda: channel.texts()[-1].startswith("▶️ **Running** `echo 1` …"))
    assert len(proposed) == 1


@pytest.mark.spec("CNV-10", "CNV-18", "INS-2")
def test_a_no_in_words_cancels_a_typed_instructions_proposal(instructed):
    desk, channel, proposed = instructed
    desk.handle(channel, Message("1", "no"))
    assert any("🚫 _Not run" in text for text in channel.texts())
    assert len(proposed) == 1 and isinstance(desk.inside["1"], InsideInstruction)
    assert desk.questions.by_chat == {}


@pytest.mark.spec("CNV-10", "CNV-11")
def test_a_yes_to_a_command_asking_for_words_is_its_words(desk, monkeypatch):
    desk, channel, _ = desk
    answered = []
    monkeypatch.setattr(desk, "answer", lambda message, channel: answered.append(message.text))
    say(desk, channel, "/fix")
    say(desk, channel, "yes")
    assert answered == ["/fix yes"]


@pytest.mark.spec("CNV-11", "RTE-7")
def test_a_routed_command_asking_for_its_words_asks_at_once(desk, monkeypatch):
    desk, channel, _ = desk
    routing_to(desk, monkeypatch, "/fix")
    answered = []
    say(desk, channel, "fix it")
    asked = channel.texts()
    monkeypatch.setattr(desk, "answer", lambda message, channel: answered.append(message.text))
    say(desk, channel, "the crash on start")
    assert not any("Shall I?" in text for text in asked)
    assert answered == ["/fix the crash on start"]
    assert Routes().find("fix it") is None


@pytest.mark.spec("CNV-10")
def test_a_yes_with_no_question_waiting_is_a_plain_message(desk, monkeypatch):
    desk, channel, _ = desk
    seen = []
    monkeypatch.setattr(
        desk.talk, "answer", lambda channel, message, *args, **options: seen.append(message.text)
    )
    say(desk, channel, "yes")
    assert seen == ["yes"]


@pytest.mark.spec("RTE-6")
def test_a_plain_message_amends_a_routed_proposal_and_proposes_again(proposing, monkeypatch):
    desk, channel = proposing
    proposal = channel.texts()[-1]
    amends = []
    routing_to(
        desk,
        monkeypatch,
        "/resume #5",
        seen=lambda message: amends.append((message.text, desk.talk.amending.get(message.chat))),
    )
    say(desk, channel, "no, its log")
    assert any(text.startswith(f"{proposal}\n🚫 _Not run_") for text in channel.texts())
    assert amends == [("no, its log", ("what went on in the fourth one #4", proposal))]
    assert desk.ran == [] and channel.log[-1][0] == "yes_no"
    assert "#5" in channel.texts()[-1] and channel.texts()[-1] != proposal


@pytest.mark.spec("RTE-7")
def test_an_amend_retires_the_candidate_route_that_gave_the_proposal(desk, monkeypatch):
    desk, channel, _ = desk
    Routes().apply([{"op": "add", "pattern": "fourth one JOB", "line": "/resume JOB", "source": "model"}])
    candidate = Routes().find("fourth one JOB")
    routing_to(desk, monkeypatch, "/resume #4", candidate)
    say(desk, channel, "the fourth one #4")
    say(desk, channel, "no, its log")
    assert stored_route(candidate["id"])["status"] == "retired"


@pytest.mark.spec("RTE-6")
def test_an_amend_routes_again_past_learned_routes_with_the_original_and_the_proposal(
    measured_model, fake_ollama
):
    fake_ollama.reply("/runs")
    talk = routed_talk(("log JOB", "/log JOB"))
    talk.amend("1", "what went on #4", "I think you mean resume it (#4). Shall I?")
    assert talk.reply(Recorder(), Message("1", "no, show the log #4")) == "/runs"
    [call] = route_calls(fake_ollama.calls)
    said = [turn["content"] for turn in call["messages"][1:]]
    assert said == [
        "what went on #4",
        "I think you mean resume it (#4). Shall I?",
        "no, show the log #4",
    ]
    assert talk.reply(Recorder(), Message("1", "show the log #4")) == "/log #4"


def test_an_amend_while_answering_lets_the_next_message_match_learned_routes(measured_model, fake_ollama):
    fake_ollama.reply("/runs")
    talk = routed_talk(("log JOB", "/log JOB"))
    talk.amend("1", "what went on #4", "I think you mean resume it (#4). Shall I?")
    talk.answering_chats.add("1")
    assert talk.reply(Recorder(), Message("1", "no, show the log #4")) == "/runs"
    assert talk.reply(Recorder(), Message("1", "show the log #4")) == "/log #4"


def test_a_said_phrase_answering_a_waiting_question_is_not_a_command(desk, monkeypatch):
    desk, channel, _ = desk
    monkeypatch.setattr(desk.talk, "answer", lambda *args, **kwargs: None)
    desk.answer(Message("1", "/clear memory"), channel)
    say(desk, channel, "status")
    assert "🚫 _Not done:_ `clear memory`" in channel.texts()[-1] and desk.ran == [["clear", "memory"]]


def test_a_slash_word_that_names_no_command_is_only_answered(desk, monkeypatch):
    desk, channel, _ = desk
    heard = []
    monkeypatch.setattr(desk, "answer", lambda message, channel: heard.append(message.text))
    monkeypatch.setattr(
        desk.talk, "answer", lambda channel, message, *rest, **kwargs: heard.append(message.text)
    )
    say(desk, channel, "/frobnicate the build")
    assert heard == [] and channel.texts()[-1] == "❓ No command /frobnicate: /help lists them"
    say(desk, channel, "status of my build")
    say(desk, channel, "/status")
    assert heard == ["status of my build", "/status"]


@pytest.mark.spec("CNV-3")
def test_a_first_word_holding_another_slash_is_a_path_and_a_plain_message(desk, monkeypatch):
    desk, channel, _ = desk
    heard = []
    monkeypatch.setattr(
        desk.talk, "answer", lambda channel, message, *rest, **kwargs: heard.append(message.text)
    )
    say(desk, channel, "/tmp/b is a mess")
    assert heard == ["/tmp/b is a mess"]
    assert not any("No command" in text for text in channel.texts())


@pytest.mark.spec("CNV-11")
def test_a_model_pick_sent_alone_asks_with_buttons(desk, monkeypatch):
    desk, channel, _ = desk
    answered, chosen = [], []
    rows = [("General models", HEADING), "qwen3  in use · solved 2 of 3", ("big  not measured yet", DIMMED)]
    monkeypatch.setattr(desk, "answer", lambda message, channel: answered.append(message.text))
    monkeypatch.setattr(Models, "command_choices", lambda command: rows)
    monkeypatch.setattr(Models, "shown_recipe", lambda: ["🧠⚡ qwen3 is the smartest and the fastest"])
    Config.save(model="qwen3")
    say(desk, channel, "/model calibrate")
    assert answered == ["/model calibrate"]
    monkeypatch.setattr(
        channel, "choose", lambda chat, question, names: chosen.append((question, names)) or 7
    )
    say(desk, channel, "/model")
    assert answered == ["/model calibrate"] and chosen == [
        (
            "🧠 **/model** · choose a model (in use: qwen3)\n🧠⚡ qwen3 is the smartest and the fastest\n"
            "```\nGeneral models\nqwen3  in use · solved 2 of 3\nbig  not measured yet\n```",
            ["qwen3", "big"],
        )
    ]
    say(desk, channel, "big")
    assert answered[-1] == "/model big"
    say(desk, channel, "/model calibrate")
    assert chosen[-1][0].startswith("🧠 **/model calibrate** · choose a model (in use: qwen3)\n")
    say(desk, channel, "qwen3")
    assert answered[-1] == "/model calibrate qwen3"
    monkeypatch.setattr(Models, "command_choices", lambda command: [("General models", HEADING)])
    say(desk, channel, "/model")
    monkeypatch.setattr(
        Models, "command_choices", lambda command: (_ for _ in ()).throw(SystemExit("no Ollama"))
    )
    say(desk, channel, "/model")
    assert answered[-2:] == ["/model", "/model"] and len(chosen) == 2


@pytest.mark.spec("CNV-12")
def test_a_glance_goes_soon_and_history_shows_things_again(desk, monkeypatch):
    desk, channel, _ = desk
    glances = []
    monkeypatch.setattr(
        channel, "glance", lambda chat, asked, sent, keep=None: glances.append((chat, asked, sent, keep))
    )
    monkeypatch.setattr(channel, "clear", lambda: 3)
    desk.hear(channel, Message("1", "/jobs", "you", id=7))
    assert glances == [("1", 7, [101], None)]
    assert desk.answer(Message("1", "/history"), channel) == "📜 **History:** nothing shown in the chats yet"
    Ledger.shown("rec", "1", None, [5], "🔨 **calc**\n▸ build", "task a calculator")
    listed = desk.answer(Message("1", "/history"), channel)
    assert "`#1`" in listed and "🔨 calc" in listed and "_you: task a calculator_" in listed
    again = desk.answer(Message("1", "/history #1"), channel)
    assert again.startswith("📜 **#1**") and "💬 _you:_ task a calculator" in again
    assert again.endswith("🔨 **calc**\n▸ build") and "No #9" in desk.answer(
        Message("1", "/history #9"), channel
    )
    assert desk.answer(Message("1", "/clear chat"), channel) is None
    assert (
        channel.texts()[-1].startswith("🧹 **Chat cleared:** 3 messages taken out")
        and glances[-1][3] == DONE_NOTE_KEPT_SECONDS
    )
    desk.hear(channel, Message("1", "/clear"))
    assert channel.texts()[-1].startswith("🧹 **Chat cleared:** 3 messages taken out")
    assert desk.questions.by_chat == {}
    monkeypatch.setattr(desk, "tinker", lambda words: Home.clear(["history"], yes=True) or "Cleared history.")
    desk.answer(Message("1", "/clear history"), channel)
    shown = len(channel.texts())
    say(desk, channel, "/confirm")
    wait_until(lambda: len(channel.texts()) > shown)
    assert channel.texts()[-1].startswith("🧹 **clear history: done, and the chat:** 3 messages taken out")
    nothing_left = ([], 1)
    assert Ledger.page(1) == nothing_left


@pytest.mark.spec("CNV-13")
def test_follow_reads_the_tasks_tracker(tmp_path, home_store):
    desk = Desk.__new__(Desk)
    desk.echo_to_terminal, desk.messages_by_run, desk.seconds_by_run, desk.waiting_plan = (
        False,
        {},
        {},
        NoWaitingPlan(),
    )
    desk.say_status = lambda *args, **kwargs: None
    reporter = Reporter(everyone([Recorder()]), "a calculator", pid=4343)
    keep_job(home_store, 1, 4343, snapshot(folder="/tmp/projects/calc", waiting=PLAN))
    process = type(
        "P",
        (),
        {
            "stdout": io.StringIO("Plan: the spec\n📋 printed text is never read\n"),
            "pid": 4343,
            "wait": lambda self: 0,
        },
    )()
    task = {"run": None, "folder": tmp_path, "title": "a calculator", "arguments": ["task"]}
    desk.follow(process, reporter, task)
    assert task["run"] == "abc123" and task["folder"] == Path("/tmp/projects/calc")
    assert task["title"] == "calc: a calculator" == reporter.progress.title
    assert desk.waiting_plan.run == "abc123" and desk.messages_by_run["abc123"] is reporter.sent
    assert reporter.tracked()["waiting"] == PLAN


@pytest.mark.spec("CNV-2")
def test_helpers(tmp_path):
    assert first_lines("a\nb\nc", 2) == "a\nb\n… 1 more lines" and first_lines("a", 2) == "a"
    assert first_words("  a \n b  c ", 3) == "a b"
    assert text_of(b"caf\xc3\xa9") == "café" and text_of(None) == "" and text_of("x") == "x"
    assert after_word(Message("1", "research the python news", "me")).text == "the python news"


def built(tmp_path, name, run_id, run, status="done", updated="2026-10-01 10:00"):
    from tinkerkit.build.project import project_store

    folder = tmp_path / name
    folder.mkdir(parents=True)
    Runs.save(dict(Runs.new_record("t", folder, None), id=run_id, status=status), folder)
    store = project_store(folder)
    store.put("run", "record", dict(store.get("run", "record"), updated=updated))
    store.put("spec", "plan", {"toolchain": {"run": run, "activate": ""}})
    return folder


@pytest.mark.spec("CNV-2")
def test_built_project(tmp_path):
    built(tmp_path, "calc", "aaa111", "x", updated="2026-10-01 10:00")
    built(tmp_path, "notes", "bbb222", "x", updated="2026-10-02 10:00")
    built(tmp_path, "todo", "ccc333", "x", status="blocked", updated="2026-10-03 10:00")
    last_built = "bbb222"
    assert built_project("")["id"] == last_built
    assert built_project("calc")["id"] == "aaa111" and built_project("ccc333")["id"] == "ccc333"
    assert built_project("ccc") is None and built_project("nothing") is None


@pytest.mark.spec("CNV-19", "JOB-10")
def test_a_chat_pauses_the_job_that_runs_before_it_is_answered(desk, monkeypatch):
    desk, channel, _ = desk
    order = []
    monkeypatch.setattr(desk.talk, "pausing_jobs", pausing_into(order))
    monkeypatch.setattr(desk.talk, "reply", lambda *asked: order.append("answered") or "the answer")
    say(desk, channel, "hello there")
    wait_until(lambda: any("the answer" in text for text in channel.texts()))
    assert order == ["paused", "answered", "goes on"]
    assert Desk([channel], desk.root).talk.pausing_jobs is jobs.answering


@pytest.mark.spec("JOB-7", "CNV-19")
def test_a_stop_ends_a_running_chat_answer_and_the_conversation_lives(desk, monkeypatch):
    desk, channel, _ = desk
    asked, never = threading.Event(), threading.Event()
    monkeypatch.setattr(Models, "quick", staticmethod(lambda: QuickModel("m", {}, None)))
    monkeypatch.setattr(
        Models, "quick_reply", staticmethod(lambda *_, **__: asked.set() or never.wait(30) or "late")
    )
    say(desk, channel, "hello there")
    assert asked.wait(10)
    say(desk, channel, "/stop")
    wait_until(lambda: any("⏹ Stopped." in text for text in channel.texts()))
    assert Queue.ordered() == [] and signal.getsignal(desk_module.JOB_STOP_SIGNAL) is jobs.stop_answers


ECHO_APP = "import sys\nprint('args:', sys.argv[1:])\nprint('input:', sys.stdin.read().strip())\n"


@pytest.mark.spec("CNV-21")
def test_run_a_built_project(desk, tmp_path):
    desk, channel, _ = desk
    folder = built(tmp_path, "calc", "aaa111", f'"{sys.executable}" app.py')
    (folder / "app.py").write_text(ECHO_APP)
    desk.run_app(channel, "1", ['@calc add "two words" <<< hello there'])
    final = channel.texts()[-1]
    assert final.startswith("✅ **calc** `") and "add 'two words'` · _exit 0_" in final
    assert (
        "_input:_ `hello there`" in final
        and "args: ['add', 'two words']" in final
        and "input: hello there" in final
    )
    no_project_named = ["5 + 3"]
    desk.run_app(channel, "1", no_project_named)
    assert "args: ['5', '+', '3']" in channel.texts()[-1]


@pytest.mark.spec("CNV-21")
def test_run_with_nothing_to_run(desk, tmp_path):
    desk, channel, _ = desk
    desk.run_app(channel, "1", ["x"])
    assert channel.texts()[-1].startswith("🤷 **No project is built yet:**")
    built(tmp_path, "lib", "bbb222", "")
    desk.run_app(channel, "1", ["@lib"])
    assert channel.texts()[-1].startswith("🤷 **lib has no run command:**")
    desk.run_app(channel, "1", ["@nothing 1 2"])
    assert channel.texts()[-1].startswith("🤷 **No project @nothing:**")
    a_folders_name_as_an_argument = ["lib 1 2"]
    desk.run_app(channel, "1", a_folders_name_as_an_argument)
    assert "lib" in channel.texts()[-1] and "has no run command" in channel.texts()[-1]


class Listening(Recorder):
    def receive(self, timeout):
        time.sleep(0.05)
        return [self.inbox.pop(0)] if self.inbox else []


def goodbyes_handed(monkeypatch):
    handed = []
    monkeypatch.setattr(
        desk_module,
        "tinker_process",
        lambda arguments, output=None: handed.append((arguments[:2], json.loads(arguments[2]), output)),
    )
    return handed


@pytest.mark.spec("CNV-7", "CNV-9")
def test_the_status_is_sent_anew_as_tinker_starts_and_the_goodbye_is_handed_on(desk, home_store, monkeypatch):
    monkeypatch.setattr(desk_module, "ENDED_LOOK_SECONDS", 0.05)
    handed = goodbyes_handed(monkeypatch)
    status_before = 55
    home_store.put("listening", "bot", {"1": status_before})
    exit_said, confirm_said = Message("1", "/exit", id=1), Message("1", "/confirm", id=2)
    channel = Listening("bot", inbox=[exit_said, confirm_said])
    collected = []
    channel.collect = lambda: collected.append(True)
    Desk([channel], Path.cwd()).run()
    banner, first_status, the_question_to_stop = 101, 102, 103
    status = [(kind, sent, text) for kind, _, sent, text in channel.log if "**Tinker** ·" in text]
    assert [(kind, sent) for kind, sent, _ in status] == [("send", first_status)]
    assert status[0][2].startswith("🟢 **Tinker** · idle: send a task") and channel.closed
    deleted = {sent for kind, _, sent, _ in channel.log if kind == "delete"}
    assert deleted == {status_before, exit_said.id, confirm_said.id}
    assert not any("Stopping" in text for text in channel.texts())
    assert home_store.get("listening", "bot") == {"1": first_status} and collected
    assert home_store.get("banner", "bot") == {"1": banner}
    goodbye = {
        "status": "💤 **Tinker** · not listening",
        "channels": ["bot"],
        "question": {"channel": "bot", "chat": "1", "messages": [the_question_to_stop]},
    }
    assert handed == [(["channel", "goodbye"], goodbye, subprocess.DEVNULL)]
    channel.claimed.close()


@pytest.mark.spec("CNV-7")
def test_ctrl_c_closes_the_chats_and_posts_no_status_after_the_first(desk, home_store, monkeypatch):
    handed = goodbyes_handed(monkeypatch)
    channel = Listening("bot")

    def interrupted(self):
        self.start_chat(channel)
        raise KeyboardInterrupt

    monkeypatch.setattr(Desk, "listen_until_ended", interrupted)
    Desk([channel], Path.cwd()).run()
    status = [sent for kind, _, sent, text in channel.log if "**Tinker** ·" in text and kind != "delete"]
    assert channel.closed and len(status) == 1
    assert handed[0][1]["status"] == "💤 **Tinker** · not listening"
    channel.claimed.close()


@pytest.mark.spec("JOB-9", "JOB-10")
def test_the_conversation_hosts_the_runner_and_leaves_the_job_going_when_it_quits(
    desk, home_store, monkeypatch, runner_calls
):
    goodbyes_handed(monkeypatch)
    channel = Listening("bot")

    def interrupted(self):
        assert runner_calls == ["host"]
        raise KeyboardInterrupt

    monkeypatch.setattr(Desk, "listen_until_ended", interrupted)
    Desk([channel], Path.cwd()).run()
    assert runner_calls == ["host"]
    channel.claimed.close()


@pytest.mark.spec("CNV-7")
def test_no_status_is_posted_to_a_chat_once_a_channel_is_closed(monkeypatch):
    chat = Recorder()
    console, out = piped_console(monkeypatch)
    desk = desk_with_a_started_chat(chat, console)
    chat.closed = True
    desk.say_status("💤 **Tinker** · not listening")
    assert chat.log == [] and "not listening" in out.getvalue()


@pytest.mark.spec("CNV-7")
def test_a_terminal_alone_hands_no_goodbye_on(monkeypatch):
    handed = goodbyes_handed(monkeypatch)
    console, out = piped_console(monkeypatch)
    Desk([console], Path.cwd()).say_goodbye()
    assert handed == [] and "not listening" in out.getvalue()


@pytest.mark.spec("CLI-10")
def test_a_chat_unloads_the_model_in_use_and_the_embedding_model_when_it_ends(
    desk, home_store, monkeypatch, fake_ollama
):
    monkeypatch.setattr(desk_module, "ENDED_LOOK_SECONDS", 0.05)
    goodbyes_handed(monkeypatch)
    Config.save(model="m", embed_model="e")
    channel = Listening("bot", inbox=[Message("1", "/exit", id=1), Message("1", "/confirm", id=2)])
    chat = Desk([channel], Path.cwd())
    monkeypatch.setattr(chat.talk, "warm", lambda: None)
    chat.run()
    assert sorted(fake_ollama.unloaded) == ["e", "m"]
    channel.claimed.close()


@pytest.mark.spec("CNV-7")
@pytest.mark.parametrize("slow", ["collect", "status", "adopt_exercise"])
def test_the_terminal_reads_and_exits_at_once_while_periodic_work_waits(monkeypatch, slow):
    monkeypatch.setattr(desk_module, "STATUS_LOOK_SECONDS", 0)
    monkeypatch.setattr(desk_module, "EXPIRED_MESSAGES_SWEEP_SECONDS", 0)
    colour_terminal(monkeypatch, 80)
    console = ConsoleChannel()
    desk = Desk([console], Path.cwd())
    monkeypatch.setattr(desk.talk, "warm", lambda: None)
    status = desk.status
    waits, released = threading.Event(), threading.Event()

    def waiting(then=lambda: None, passing=0):
        calls = []

        def wait():
            calls.append(True)
            if len(calls) > passing:
                waits.set()
                released.wait()
            return then()

        return wait

    typed = iter([Text("/exit"), "enter", "eof"])

    def exit_once_it_waits():
        assert waits.wait(timeout=5)
        yield from typed

    monkeypatch.setattr(shared_say, "keys", exit_once_it_waits)
    patched = {"collect": (console, waiting()), "status": (desk, waiting(status, passing=1))}
    owner, stand_in = patched.get(slow, (desk, waiting()))
    monkeypatch.setattr(owner, slow, stand_in)
    running = threading.Thread(target=desk.run, daemon=True)
    running.start()
    assert waits.wait(timeout=5)
    started = time.monotonic()
    running.join(timeout=5)
    ended_in = time.monotonic() - started
    released.set()
    assert not running.is_alive() and ended_in < 1 and console.closed


def desk_with_a_started_chat(channel, *others):
    listening = Desk([channel, *others], Path.cwd())
    listening.chats_started.add(channel)
    return listening


@pytest.mark.spec("CNV-7")
def test_every_status_is_sent_anew_the_one_before_taken_out(desk):
    channel = Recorder("bot")
    listening = desk_with_a_started_chat(channel)
    listening.say_status("🔄 **Tinker** · working on calc")
    listening.say_status("🔄 **Tinker** · working on learn go")
    listening.say_status("🟢 **Tinker** · idle: send a task")
    log = [(kind, sent) for kind, _, sent, _ in channel.log]
    assert log[0] == ("send", 101) and "edit" not in {kind for kind, _ in log}
    assert sorted(log[1:3]) == [("delete", 101), ("send", 102)]
    assert sorted(log[3:]) == [("delete", 102), ("send", 103)]


def ended_idle_calibration(lines, state="finished", idle=True, code=0):
    job = jobs.Jobs.save(dict(jobs.Jobs.new(["model", "calibrate", "fresh"]), state=state, idle=idle))
    printed(job["number"], *lines)
    exited(job["number"], code)
    return job


def printed(number, *lines):
    with open(Home.job_folder(number) / "output.log", "a") as output:
        output.write("".join(f"{line}\n" for line in lines))


def exited(number, code):
    (Home.job_folder(number) / "ended").write_text(f"{code}\n")


def unstamped(texts):
    return [text.split("\n\n🕒")[0] for text in texts]


@pytest.mark.spec("MOD-31")
def test_an_idle_calibration_ending_is_said_once_in_started_chats_and_consoles(home_store):
    ready = [f"{Messages.ICONS['done']} fresh is ready", "🧠 fresh thinks at 40 tokens a second"]
    channel, other, console = Recorder("bot"), Recorder("quiet"), Recorder("console")
    console.show = lambda chat, reply_to, text, **options: console.log.append(("send", chat, None, text))
    listening = desk_with_a_started_chat(channel, other)
    listening.consoles = [console]
    ended_idle_calibration(ready)
    listening.say_idle_endings()
    listening.say_idle_endings()
    assert unstamped(channel.texts()) == ["\n".join(ready)]
    assert console.texts() == ["\n".join(ready)] and other.texts() == []


@pytest.mark.spec("MOD-31")
def test_a_failed_idle_calibration_says_its_lines_as_they_are(home_store):
    channel = Recorder("bot")
    listening = desk_with_a_started_chat(channel)
    ended_idle_calibration(["❌ fresh could not be measured"], code=1)
    listening.say_idle_endings()
    assert unstamped(channel.texts()) == ["❌ fresh could not be measured"]


@pytest.mark.spec("MOD-31")
def test_only_idle_calibrations_ended_after_the_desk_started_are_said(home_store):
    ended_idle_calibration(["✅ old is ready"])
    channel = Recorder("bot")
    listening = desk_with_a_started_chat(channel)
    ended_idle_calibration(["✅ asked for"], idle=False)
    ended_idle_calibration(["half way"], state="queued")
    listening.say_idle_endings()
    assert channel.texts() == []


@pytest.mark.spec("CNV-7")
def test_each_chat_starts_cleared_with_the_banner_before_the_status(desk, monkeypatch):
    channel, cleared, lasting = Recorder("bot"), [], []
    monkeypatch.setattr(channel, "clear", lambda: cleared.append(channel.name) or 0)
    monkeypatch.setattr(channel, "lasting", lambda chat, sent: lasting.append(list(sent)))
    listening = Desk([channel], Path.cwd())
    listening.said_status = "🟢 **Tinker** · idle"
    monkeypatch.setattr(
        listening, "banner_lines", lambda: ["🔧 Tinker", "model qwen3", "help lists commands"]
    )
    listening.start_chat(channel)
    listening.start_chat(channel)
    log = [(kind, sent, text) for kind, _, sent, text in channel.log]
    banner = "**🔧 Tinker**\nmodel qwen3\n_help lists commands_"
    assert cleared == ["bot", "bot"] and log[0] == ("send", 101, banner) and log[1][:2] == ("send", 102)
    assert {entry[1] for entry in log[2:] if entry[0] == "delete"} == {101, 102}
    assert [entry for entry in log[2:] if entry[0] == "send"][0] == ("send", 103, banner)
    assert [101] in lasting and [103] in lasting


def renewing_desk(monkeypatch, lines):
    channel, console, done = Recorder("bot"), ConsoleChannel(), []
    monkeypatch.setattr(channel, "clear", lambda: done.append("clear bot") or 0)
    monkeypatch.setattr(console, "clear", lambda: done.append("clear console") or 0)
    monkeypatch.setattr(console, "wipe", lambda shown: done.extend(["wipe", list(shown)]))
    monkeypatch.setattr(console, "banner", lambda shown: done.append(list(shown)))
    listening = Desk([console, channel], Path.cwd())
    monkeypatch.setattr(listening, "banner_lines", lambda: list(lines))
    listening.open_banner()
    listening.chats_started.add(channel)
    return listening, channel, done


@pytest.mark.spec("CNV-6")
def test_a_message_that_changes_the_banner_clears_the_chats_and_shows_the_banner_anew(desk, monkeypatch):
    lines = ["🔧 Tinker", "model qwen3", "help lists commands"]
    listening, channel, done = renewing_desk(monkeypatch, lines)
    lines[1] = "model gemma3"
    listening.hear(channel, Message("1", "/jobs", "you", id=7))
    banner = "**🔧 Tinker**\nmodel gemma3\n_help lists commands_"
    sent = channel.texts("send")
    assert done[0] == ["🔧 Tinker", "model qwen3", "help lists commands"]
    assert set(done[1:3]) == {"clear bot", "clear console"} and done[3:] == ["wipe", list(lines)]
    assert banner in sent and sent.index(banner) == len(sent) - 2


@pytest.mark.spec("CNV-12")
def test_clear_in_a_chat_clears_that_chat_alone(desk, monkeypatch):
    lines = ["🔧 Tinker", "model qwen3", "help lists commands"]
    listening, channel, done = renewing_desk(monkeypatch, lines)
    listening.hear(channel, Message("1", "/clear"))
    assert done[1:] == ["clear bot"]


@pytest.mark.spec("CNV-12")
def test_clear_in_the_terminal_wipes_it_down_to_the_banner_and_the_status_with_no_note(desk, monkeypatch):
    lines = ["🔧 Tinker", "model qwen3", "help lists commands"]
    listening, _, done = renewing_desk(monkeypatch, lines)
    console, shown = listening.consoles[0], []
    monkeypatch.setattr(console, "send", lambda chat, text: done.append(text) or 1)
    monkeypatch.setattr(console, "show", lambda chat, asked, text, done=False: shown.append(text))
    listening.answer(Message(ConsoleChannel.CHAT, "/clear"), console)
    assert done[1:] == ["clear console", "wipe", lines]
    assert shown == ["🟢 **Tinker** · idle: send a task"]


@pytest.mark.spec("CNV-12")
def test_clear_in_the_terminal_leaves_a_followed_job_to_its_live_line(desk, monkeypatch):
    listening, _, _ = renewing_desk(monkeypatch, ["🔧 Tinker"])
    console, shown = listening.consoles[0], []
    monkeypatch.setattr(console, "show", lambda chat, asked, text, done=False: shown.append(text))
    monkeypatch.setattr(listening, "terminal_follows_job", lambda: True)
    monkeypatch.setattr(listening, "keep_job_at_bottom", lambda: shown.append("job at bottom"))
    listening.answer(Message(ConsoleChannel.CHAT, "/clear"), console)
    assert shown == ["job at bottom"]


@pytest.mark.spec("CNV-6")
def test_a_message_that_leaves_the_banner_alone_clears_nothing(desk, monkeypatch):
    lines = ["🔧 Tinker", "model qwen3", "help lists commands"]
    listening, channel, done = renewing_desk(monkeypatch, lines)
    listening.hear(channel, Message("1", "/jobs", "you", id=7))
    assert done == [lines] and not any("🔧 Tinker" in text for text in channel.texts())


def status_said_while_busy(monkeypatch, asker):
    chat, console, shown = Recorder("bot"), ConsoleChannel(), []
    monkeypatch.setattr(
        console, "show", lambda chat, sent, text, done=False, *placed, **going: shown.append(text) or [1]
    )
    listening = desk_with_a_started_chat(chat)
    listening.channels.append(console)
    listening.consoles.append(console)
    monkeypatch.setattr(reports, "PROGRESS_EDIT_SECONDS", 3600)
    listening.reporter = Reporter(everyone([asker(chat, console)]), "calc")
    monkeypatch.setattr(listening, "keep_job_at_bottom", lambda: None)
    monkeypatch.setattr(listening, "busy", lambda: True)
    listening.say_status("🔄 **Tinker** · working on calc")
    monkeypatch.setattr(listening, "busy", lambda: False)
    listening.say_status("🟢 **Tinker** · idle: send a task")
    assert any("working on calc" in text for text in chat.texts("send"))
    return shown


@pytest.mark.spec("CNV-6")
def test_the_terminal_leaves_out_what_tinker_works_on_while_a_job_shows_its_progress(desk, monkeypatch):
    shown = status_said_while_busy(monkeypatch, lambda chat, console: console)
    assert shown == ["🟢 **Tinker** · idle: send a task"]


@pytest.mark.spec("CNV-6")
def test_the_terminal_prints_what_tinker_works_on_when_a_chat_asked(desk, monkeypatch):
    shown = status_said_while_busy(monkeypatch, lambda chat, console: chat)
    assert shown == ["🔄 **Tinker** · working on calc", "🟢 **Tinker** · idle: send a task"]


@pytest.mark.spec("CNV-7")
def test_a_job_says_its_status_as_it_starts_and_ends(desk, home_store, monkeypatch):
    channel = Recorder("bot")
    listening = desk_with_a_started_chat(channel)
    listening.say_status()

    class Running:
        pid, stdout, code = os.getpid(), [], None

        def poll(self):
            return self.code

        def wait(self, timeout=None):
            return 0

    job = Running()

    def spawn(arguments):
        keep_job(home_store, 1, os.getpid(), None, title="learn go")
        Queue.add_front(1)
        return job

    monkeypatch.setattr(listening, "spawn", spawn)
    monkeypatch.setattr(listening, "follow", lambda process, reporter, task: None)
    listening.start_task(everyone([channel]), ["learn", "go"], Path.cwd(), "learn go")
    sent = channel.texts("send")
    assert sent[0].startswith("🟢 **Tinker** · idle")
    assert sent[1].startswith("🔄 **Tinker** · working on learn go\n\n🕒") and "learn go" in sent[2]
    listening.reporter.progress.snapshot["doing"] = "building"
    listening.reporter.update()
    assert listening.status() == "🔄 **Tinker** · working on learn go"
    listening.say_status("🔄 **Tinker** · working on learn go; calc in a terminal")
    sent = channel.texts("send")
    assert "calc in a terminal" in sent[-2] and "building" in sent[-1]
    job.code = 0
    Queue.remove(1)
    listening.ended(job, listening.reporter, listening.task)
    assert listening.said_status.startswith("🟢 **Tinker** · idle")


@pytest.mark.spec("CNV-7")
def test_a_run_in_a_terminal_shows_its_title_and_never_how_far_it_got(home_store, tmp_path):
    desk = Desk([Recorder()], tmp_path)
    state = snapshot(title="calc", doing="🔨 Building", passing=[1, 2], pid_began=began_at(os.getppid()))
    keep_job(home_store, 1, os.getppid(), state, title="calc")
    add_back(1)
    assert desk.status() == "🔄 **Tinker** · working on calc"


@pytest.mark.spec("CNV-9")
def test_status_counts_the_jobs_queued_behind_the_one_that_runs(home_store, tmp_path):
    desk = Desk([Recorder()], tmp_path)
    for number, title in ((1, "calc"), (2, "learn go"), (3, "notes")):
        keep_job(home_store, number, os.getpid(), None, title=title, state="queued")
        add_back(number)
    assert desk.status() == "🔄 **Tinker** · working on calc · 2 queued"


@pytest.mark.spec("CNV-14")
def test_running_now_lists_the_queue_in_order_from_saved_progress(home_store, tmp_path):
    desk = Desk([Recorder()], tmp_path)
    for number, title in ((2, "learn go"), (1, "calc")):
        keep_job(home_store, number, os.getpid(), snapshot(title=title), title=title, state="queued")
        add_back(number)
    assert [job["title"] for job in desk.running_now()] == ["learn go", "calc"]
    assert [job["number"] for job in desk.running_now()] == [2, 1]
    assert all("holds" not in job for job in desk.running_now())


@pytest.mark.spec("CNV-19", "JOB-8")
def test_running_now_says_which_job_holds_the_memory(home_store, tmp_path):
    desk = Desk([Recorder()], tmp_path)
    keep_job(home_store, 1, os.getpid(), snapshot(title="mgen"), title="mgen", holds="mgen")
    add_back(1)
    assert desk.running_now()[0]["holds"] == "mgen"


@pytest.mark.spec("CNV-19")
def test_running_now_leaves_out_the_answering_chat(home_store, tmp_path):
    desk = Desk([Recorder()], tmp_path)
    keep_job(home_store, 1, os.getpid(), snapshot(title="calc"), title="calc", state="queued")
    add_back(1)
    keep_job(home_store, 2, os.getpid(), None, command="chat", title="chat")
    Queue.add_front(2)
    assert [job["title"] for job in desk.running_now()] == ["calc"]


@pytest.mark.spec("CNV-7")
def test_desk_refuses_a_chat_another_tinker_listens_to(desk):
    _, _, script = desk
    holder = Recorder("bot")
    assert holder.claim({"pid": 999})
    try:
        with pytest.raises(SystemExit, match="bot is listened to by another Tinker \\(process 999\\)"):
            Desk([Recorder("bot")], Path.cwd()).run()
    finally:
        holder.claimed.close()


@pytest.mark.spec("CNV-18")
def test_the_commands_brief_keeps_each_commands_arguments_description_and_options(monkeypatch):
    shown = "**Build**\n- `/task WHAT` build something new (--spec FILE)\n- `/channel add [--kind KIND]` add one\n"
    monkeypatch.setattr(desk_module, "help_text", lambda: shown)
    assert desk_module.commands_brief() == (
        "- `/task WHAT` build something new (--spec FILE)\n- `/channel add [--kind KIND]` add one"
    )


@pytest.mark.spec("CNV-18")
def test_the_chat_index_names_each_chat_command_once_grouped_as_in_help_with_what_it_is_for():
    index = desk_module.chat_index()
    named = re.findall(r"^/(\S+) — ", index, re.M)
    chat_names = [command.name for command in COMMANDS if command.name and command.chat]
    assert named == [
        command.name
        for group in GROUPS
        for command in COMMANDS
        if command.group == group and command.name in chat_names
    ]
    lines = index.splitlines()
    assert all(re.fullmatch(r"[A-Z][\w ]*:|/\S+ — .+", line) for line in lines[:-1])
    assert "/clear" in index and not set(named) - set(chat_names)
    assert (
        "/skill — learn a shell command, alias, script or program as a skill, and list or forget the skills"
        in lines
    )
    assert "/learn — learn a language or a domain" in lines
    assert lines[-1] == (
        "/skill learn NAME PURPOSE — learn a tool on this computer that is not a skill below, to use it"
    )


@pytest.mark.spec("CNV-18", "RVW-3")
def test_a_message_routed_to_none_is_answered_at_low_with_no_review_call_and_without_the_commands(
    measured_model, fake_ollama, monkeypatch
):
    monkeypatch.setattr(ThinkLevels, "values", staticmethod(lambda name: ["low", "medium", "high"]))
    fake_ollama.reply("none").reply("It is a bird.")
    assert Talk("task").reply(Recorder(), Message("1", "tell me about the robin")) == "It is a bird."
    route, answer = fake_ollama.calls
    assert answer["think"] == "low"
    assert system_of(route).startswith(
        desk_module.Prompts.CHAT_ROUTE_SYSTEM.format(index=desk_module.chat_index())
    )
    assert route["think"] is False and route["options"]["num_predict"] == desk_module.CHAT_ROUTE_TOKENS
    assert route["options"]["temperature"] == 0 and "temperature" not in answer["options"]
    assert "/skill" not in system_of(answer)
    assert system_of(answer).startswith(
        desk_module.Prompts.CHAT_SYSTEM.format(style=Recorder.STYLE, state="")
    )


def routed_talk(*seeds):
    Routes().seed(seeds)
    return Talk("task", routes=Routes())


def route_calls(calls):
    route_system = desk_module.Prompts.CHAT_ROUTE_SYSTEM.format(index=desk_module.chat_index())
    return [call for call in calls if system_of(call).startswith(route_system)]


@pytest.mark.spec("CNV-18", "RTE-4", "RTE-6")
@pytest.mark.parametrize("confirmed", [True, False])
def test_a_message_matching_a_confirmed_or_candidate_route_gives_its_line_with_no_model_call(
    measured_model, fake_ollama, confirmed
):
    Routes().apply(
        [{"op": "add", "pattern": "log JOB", "line": "/log JOB", "source": "model", "confirmed": confirmed}]
    )
    talk = Talk("task", routes=Routes())
    assert talk.reply(Recorder(), Message("1", "show the log #4")) == "/log #4"
    assert fake_ollama.calls == []


@pytest.mark.spec("CNV-18", "RTE-4")
def test_a_learned_route_to_instruct_runs_it_with_the_message(measured_model, fake_ollama):
    talk = routed_talk(("clean up downloads folder", "/instruct"))
    reply = talk.reply(Recorder(), Message("1", "clean up the downloads folder"))
    assert reply == "/instruct clean up the downloads folder"
    assert fake_ollama.calls == []


@pytest.mark.spec("CNV-18", "RTE-4")
def test_a_learned_route_to_none_answers_in_words_without_the_route_call(
    measured_model, fake_ollama, monkeypatch
):
    monkeypatch.setattr(ThinkLevels, "values", staticmethod(lambda name: ["low", "medium", "high"]))
    fake_ollama.reply("It is a bird.")
    talk = routed_talk(("tell about robin", "none"))
    assert talk.reply(Recorder(), Message("1", "tell me about the robin")) == "It is a bird."
    assert fake_ollama.calls and route_calls(fake_ollama.calls) == []


@pytest.mark.spec("CNV-18", "RTE-4")
def test_a_message_missing_the_learned_routes_still_asks_the_route_model(measured_model, fake_ollama):
    fake_ollama.reply("/runs")
    talk = routed_talk(("log JOB", "/log JOB"))
    assert talk.reply(Recorder(), Message("1", "which projects are there")) == "/runs"
    assert len(route_calls(fake_ollama.calls)) == 1


@pytest.mark.spec("RTE-7")
def test_a_reply_in_words_followed_by_a_plain_message_teaches_no_route(home_store):
    feedback = RouteFeedback(Routes(), lambda chat: {}, quiet_line)
    talk = Talk("task", feedback=feedback)
    talk.answering(
        Recorder(),
        Message("1", "tell me about the robin"),
        lambda: [],
        desk_module.NO_CHAT_STATE,
        lambda *asked: "It is a bird.",
        None,
        lambda line: None,
    )
    feedback.heard("1", "and the crow?", datetime.datetime.now())
    assert Routes().find("tell about robin") is None


@pytest.mark.spec("RTE-7", "REM-12")
def test_a_reply_from_memory_followed_by_a_plain_message_teaches_no_route(home_store):
    feedback = RouteFeedback(Routes(), lambda chat: {}, quiet_line)
    talk = Talk("task", feedback=feedback)
    talk.answering(
        Recorder(),
        Message("1", "tell me about the robin"),
        lambda: [],
        desk_module.NO_CHAT_STATE,
        lambda *asked: desk_module.Remembered("It is a bird."),
        None,
        lambda line: None,
    )
    feedback.heard("1", "and the crow?", datetime.datetime.now())
    assert Routes().find("tell about robin") is None


@pytest.mark.spec("REM-12", "REM-1")
def test_a_corrected_reply_from_memory_retires_its_answer_memory(measured_model):
    from tinkerkit.memory.routes import ChatEpisodes

    memory = remembered_answer("how tall is everest in km", "About 8.85 km.")
    episodes = ChatEpisodes(lambda chat: {})
    talk = Talk("task", episodes=episodes)
    talk.answering(
        Recorder(),
        Message("1", "how tall is everest in km"),
        lambda: [],
        desk_module.NO_CHAT_STATE,
        talk.reply,
        None,
        None,
    )
    episodes.heard("1", "no, that is wrong", datetime.datetime.now())
    assert Home.store().get("memories", memory["id"])["retired"] == "turned down"


def answered_on(talk, text):
    talk.answering(
        Recorder(), Message("1", text), lambda: [], desk_module.NO_CHAT_STATE, talk.reply, None, None
    )
    [episode] = Scratchpad.fresh()
    return episode


@pytest.mark.spec("REM-1", "RTE-4")
def test_a_chat_episode_keeps_the_learned_route_it_used(measured_model, fake_ollama):
    talk = routed_talk(("log JOB", "/log JOB"))
    route_id = Routes().find("log JOB")["id"]
    assert answered_on(talk, "show the log #4")["route"] == route_id


@pytest.mark.spec("REM-1", "RTE-4")
def test_a_chat_episode_with_no_learned_route_keeps_an_empty_route(measured_model, fake_ollama):
    fake_ollama.reply("/runs")
    assert answered_on(routed_talk(), "which projects are there")["route"] == ""


@pytest.mark.spec("CNV-18", "REM-6")
def test_the_route_call_with_nothing_recalled_keeps_its_prompt(measured_model, fake_ollama):
    fake_ollama.reply("/runs")
    Talk("task").reply(Recorder(), Message("1", "which projects are there"))
    system = system_of(fake_ollama.calls[0])
    assert system == desk_module.Prompts.CHAT_ROUTE_SYSTEM.format(index=desk_module.chat_index())


@pytest.mark.spec("CNV-18", "RVW-3")
def test_a_message_routed_to_a_command_that_takes_words_goes_to_the_fill_call_unreviewed(
    measured_model, fake_ollama, monkeypatch
):
    monkeypatch.setattr(ThinkLevels, "values", staticmethod(lambda name: ["low", "medium", "high"]))
    fake_ollama.reply("/skill").reply("/skill forget mgen")
    assert Talk("task").reply(Recorder(), Message("1", "forget the mgen skill")) == "/skill forget mgen"
    route, fill = fake_ollama.calls[-2:]
    assert fills_only(fill, ["skill"])
    assert fill["think"] is False and len(fake_ollama.calls) == 2
    assert route["options"]["temperature"] == 0 and fill["options"]["temperature"] == 0


@pytest.mark.spec("CNV-18")
def test_a_fill_line_naming_a_command_the_route_did_not_name_is_dropped(measured_model, fake_ollama):
    fake_ollama.reply("/skill").reply('/skill learn mgen "generate an image from text"\n/system ram')
    reply = Talk("task").reply(Recorder(), Message("1", "learn mgen and show the ram"))
    assert reply == '/skill learn mgen "generate an image from text"'
    assert len(fake_ollama.calls) == 2


@pytest.mark.spec("CNV-18")
@pytest.mark.parametrize(("routed", "run"), [("help skill", "/help skill"), ("/help", "/help")])
def test_a_fill_reply_left_with_no_line_runs_the_routed_lines(measured_model, fake_ollama, routed, run):
    fake_ollama.reply(routed).reply('/skill learn mgen "generate an image"')
    assert Talk("task").reply(Recorder(), Message("1", "how do I learn a skill")) == run
    assert len(fake_ollama.calls) == 2


@pytest.mark.spec("CNV-18")
def test_a_fill_line_naming_the_routed_command_is_kept(measured_model, fake_ollama):
    fake_ollama.reply("/system").reply("/system ram")
    assert Talk("task").reply(Recorder(), Message("1", "how much ram is free")) == "/system ram"
    assert len(fake_ollama.calls) == 2


@pytest.mark.spec("CNV-18")
@pytest.mark.parametrize("routed", ["/runs", "`/runs`", "runs"])
def test_a_message_routed_to_a_command_without_words_runs_it_at_once(measured_model, fake_ollama, routed):
    fake_ollama.reply(routed)
    assert Talk("task").reply(Recorder(), Message("1", "which projects are there")) == "/runs"
    assert len(fake_ollama.calls) == 1


@pytest.mark.spec("CNV-18")
def test_the_route_call_gets_no_thread_and_the_fill_call_does(measured_model, fake_ollama):
    Scratchpad.write(chatted_episode(0))
    fake_ollama.reply("/system").reply("/system ram")
    Talk("task").reply(Recorder(), Message("1", "how much ram is free"))
    route, fill = fake_ollama.calls
    assert "question 0" not in str(route["messages"])
    assert "question 0" in system_of(fill)


@pytest.mark.spec("CNV-18")
@pytest.mark.parametrize("routed", ["/instruct", "instruct clean up"])
def test_a_message_routed_to_instruct_runs_it_with_the_message_without_a_fill_call(
    measured_model, fake_ollama, routed
):
    fake_ollama.reply(routed)
    reply = Talk("task").reply(Recorder(), Message("1", "clean up the downloads folder"))
    assert reply == "/instruct clean up the downloads folder"
    assert len(fake_ollama.calls) == 1


@pytest.mark.spec("CNV-18")
def test_a_message_routed_to_skill_and_instruct_fills_only_skill_and_holds_the_use(
    measured_model, fake_ollama
):
    fake_ollama.reply("/skill\n/instruct").reply('/skill learn mgen "generate an image from text"')
    talk, channel, message = Talk("task"), Recorder(), Message("1", "learn mgen and draw a shark")
    reply = talk.reply(channel, message)
    assert reply == '/skill learn mgen "generate an image from text"'
    assert fills_only(fake_ollama.calls[-1], ["skill"])
    held = talk.held_use(channel, "1")
    assert (held.channel, held.message, held.name, held.with_learn) == (channel, message, "mgen", False)


@pytest.mark.spec("CNV-18")
def test_a_message_routed_to_a_learned_skill_by_name_and_instruct_fills_only_that_skill(
    measured_model, fake_ollama
):
    Skills.put(made_skill("mgen"))
    fake_ollama.reply("skill mgen\n/instruct").reply("/skill mgen shark.png 64x64")
    reply = Talk("task").reply(Recorder(), Message("1", "use mgen to draw a shark"))
    assert reply == "/skill mgen shark.png 64x64"
    assert fills_only(fake_ollama.calls[-1], ["skill mgen"])


def fills_only(call, names):
    fill_system = desk_module.Prompts.CHAT_FILL_SYSTEM.format(
        commands=desk_module.command_details(names), state=""
    )
    return system_of(call).startswith(fill_system)


@pytest.mark.spec("CNV-18")
def test_a_route_line_naming_skill_and_instruct_fills_only_skill_and_holds_the_use(
    measured_model, fake_ollama
):
    fake_ollama.reply("/skill mgen Create an image /instruct generate an image of a shark").reply(
        '/skill learn mgen "generate an image from text"'
    )
    talk, channel, message = Talk("task"), Recorder(), Message("1", "learn mgen and draw a shark")
    reply = talk.reply(channel, message)
    assert reply == '/skill learn mgen "generate an image from text"'
    held = talk.held_use(channel, "1")
    assert (held.channel, held.message, held.name, held.with_learn) == (channel, message, "mgen", False)


@pytest.mark.spec("CNV-18")
def test_a_second_plan_in_one_chat_replaces_the_first_held_use_saying_not_done(measured_model, fake_ollama):
    fake_ollama.reply("/skill\n/instruct").reply("/skill learn mgen").reply("/skill\n/instruct").reply(
        "/skill learn vgen"
    )
    talk, channel = Talk("task"), Recorder()
    talk.reply(channel, Message("1", "learn mgen and draw a shark"))
    second = Message("1", "learn vgen and film a shark")
    talk.reply(channel, second)
    assert channel.texts() == ["⚠️ **Not done:** learn mgen and draw a shark"]
    assert talk.held_use(channel, "1").message is second


@pytest.mark.spec("CNV-18")
def test_a_skill_and_instruct_route_whose_fill_has_no_skill_line_runs_instruct(measured_model, fake_ollama):
    fake_ollama.reply("/skill\n/instruct").reply("I cannot tell")
    talk = Talk("task")
    reply = talk.reply(Recorder(), Message("1", "draw a shark"))
    assert reply == "/instruct draw a shark"
    assert talk.held_uses == {}


@pytest.mark.spec("CNV-18")
def test_a_skill_and_instruct_route_filled_with_a_known_skill_holds_nothing(measured_model, fake_ollama):
    Skills.put(made_skill("mgen"))
    fake_ollama.reply("/skill\n/instruct").reply("/skill mgen a shark")
    talk = Talk("task")
    assert talk.reply(Recorder(), Message("1", "draw a shark with mgen")) == "/skill mgen a shark"
    assert talk.held_uses == {}


def findable_only(monkeypatch, *names):
    monkeypatch.setattr(desk_module.SkillLearner, "findable", staticmethod(lambda name: name in names))


@pytest.mark.spec("CNV-18")
def test_a_skill_fill_naming_a_findable_tool_not_stored_becomes_the_learn_plan_holding_the_use(
    measured_model, fake_ollama, monkeypatch
):
    findable_only(monkeypatch, "mgen")
    fake_ollama.reply("/skill").reply("/skill mgen a cat")
    talk, channel, message = (
        Talk("task"),
        Recorder(),
        Message("1", "use mgen tool to create the image of a cat"),
    )
    assert talk.reply(channel, message) == "/skill learn mgen 'use mgen tool to create the image of a cat'"
    held = talk.held_use(channel, "1")
    assert (held.message, held.name, held.with_learn) == (message, "mgen", False)
    assert channel.texts() == []


@pytest.mark.spec("CNV-18")
@pytest.mark.parametrize("stored", [True, False], ids=["stored skill", "nowhere to be found"])
def test_a_skill_fill_naming_a_stored_skill_or_a_tool_nowhere_keeps_its_line_and_holds_nothing(
    measured_model, fake_ollama, monkeypatch, stored
):
    findable_only(monkeypatch)
    if stored:
        Skills.put(made_skill("mgen"))
    fake_ollama.reply("/skill").reply("/skill mgen a cat")
    talk = Talk("task")
    assert (
        talk.reply(Recorder(), Message("1", "use mgen tool to create the image of a cat"))
        == "/skill mgen a cat"
    )
    assert talk.held_uses == {}


@pytest.mark.spec("CNV-18", "SKL-1")
def test_a_skill_fill_naming_a_form_of_a_stored_skill_keeps_its_line_and_holds_nothing(
    measured_model, fake_ollama, monkeypatch
):
    findable_only(monkeypatch, "mgen")
    Skills.put(two_form_skill())
    fake_ollama.reply("/skill thumbs").reply("/skill thumbs:2 notes.txt")
    talk = Talk("task")
    assert talk.reply(Recorder(), Message("1", "count the lines of notes.txt")) == "/skill thumbs:2 notes.txt"
    assert talk.held_uses == {}


@pytest.mark.spec("CNV-18", "SKL-2")
@pytest.mark.parametrize("route", ["/skill mgen", "/skill\n/instruct"], ids=["skill", "skill and instruct"])
def test_a_fill_learning_a_new_form_of_a_stored_skill_becomes_the_learn_plan_holding_the_use_once(
    measured_model, fake_ollama, route
):
    Skills.put(made_skill("mgen"))
    fake_ollama.reply(route).reply('/skill learn mgen "draw from images"')
    talk, channel, message = Talk("task"), Recorder(), Message("1", "draw a shark from bob.png with mgen")
    assert talk.reply(channel, message) == '/skill learn mgen "draw from images"'
    held = talk.held_use(channel, "1")
    assert (held.message, held.name, held.with_learn) == (message, "mgen", False)
    assert channel.texts() == []


@pytest.mark.spec("CNV-18", "CNV-11")
@pytest.mark.parametrize(
    "filled", ["/skill learn NAME [PURPOSE]", "/skill learn mgen PURPOSE", "/skill learn [mgen]"]
)
def test_a_fill_line_still_holding_a_placeholder_asks_for_the_command_words(
    measured_model, fake_ollama, filled
):
    fake_ollama.reply("/skill").reply(filled)
    talk = Talk("task")
    assert talk.reply(Recorder(), Message("1", "learn a tool")) == "/skill"
    assert talk.held_uses == {}


@pytest.mark.spec("CNV-18", "CNV-11")
@pytest.mark.parametrize(
    ("routed", "filled"),
    [("/fix", "/fix @PROJECT the crash"), ("/status", "/status @PROJECT"), ("/resume", "/resume #JOB")],
)
def test_a_fill_line_still_holding_a_sigil_placeholder_asks_for_the_command_words(
    measured_model, fake_ollama, routed, filled
):
    fake_ollama.reply(routed).reply(filled)
    assert Talk("task").reply(Recorder(), Message("1", "look at my project")) == routed


@pytest.mark.spec("CNV-18")
def test_a_skill_and_instruct_route_filled_with_a_findable_tool_holds_the_use_once(
    measured_model, fake_ollama, monkeypatch
):
    findable_only(monkeypatch, "mgen")
    fake_ollama.reply("/skill\n/instruct").reply("/skill mgen a shark")
    talk, channel = Talk("task"), Recorder()
    assert (
        talk.reply(channel, Message("1", "draw a shark with mgen"))
        == "/skill learn mgen 'draw a shark with mgen'"
    )
    assert talk.held_use(channel, "1").name == "mgen"
    assert channel.texts() == []


@pytest.mark.spec("CNV-18", "SKL-2")
def test_a_plan_learn_with_no_purpose_learns_for_the_held_use(measured_model, fake_ollama):
    fake_ollama.reply("/skill\n/instruct").reply("/skill learn mgen")
    talk, channel = Talk("task"), Recorder()
    reply = talk.reply(channel, Message("1", "learn mgen and draw Bob's shark"))
    assert reply == "/skill learn mgen 'learn mgen and draw Bob'\"'\"'s shark'"
    assert desk_module.command_words(reply)[2:] == ["mgen", "learn mgen and draw Bob's shark"]
    assert talk.held_use(channel, "1").name == "mgen"


def reading(*paths):
    return lambda chat: {"READING": list(paths)} if chat == "1" else {}


@pytest.mark.spec("CNV-18", "CNV-25", "SKL-2")
def test_a_plan_learn_with_no_purpose_carries_the_open_readings_as_files(measured_model, fake_ollama):
    fake_ollama.reply("/skill\n/instruct").reply("/skill learn mgen")
    talk, channel = Talk("task", known=reading("/r/bob.png", "https://example.com/d")), Recorder()
    reply = talk.reply(channel, Message("1", "learn mgen and draw it"))
    assert reply == "/skill learn mgen 'learn mgen and draw it' --files /r/bob.png https://example.com/d"
    assert desk_module.learning_skill(desk_module.command_words(reply)) == "mgen"
    assert talk.held_use(channel, "1").name == "mgen"


@pytest.mark.spec("CNV-18", "CNV-25", "SKL-2")
def test_a_plan_learn_with_a_purpose_carries_the_open_readings_as_files(measured_model, fake_ollama):
    fake_ollama.reply("/skill\n/instruct").reply("/skill learn mgen collage")
    talk, channel = Talk("task", known=reading("/r/bob.png")), Recorder()
    reply = talk.reply(channel, Message("1", "learn mgen and draw it"))
    assert reply == "/skill learn mgen collage --files /r/bob.png"
    assert talk.held_use(channel, "1").name == "mgen"


@pytest.mark.spec("CNV-18", "CNV-25", "SKL-2")
def test_a_plan_learn_already_holding_files_is_left_as_is(measured_model, fake_ollama):
    fake_ollama.reply("/skill\n/instruct").reply("/skill learn mgen collage --files /r/a.png")
    talk, channel = Talk("task", known=reading("/r/bob.png")), Recorder()
    reply = talk.reply(channel, Message("1", "learn mgen and draw it"))
    assert reply == "/skill learn mgen collage --files /r/a.png"


@pytest.mark.spec("CNV-18", "CNV-25", "SKL-2")
def test_a_skill_fill_learning_with_a_purpose_carries_the_open_readings_as_files(measured_model, fake_ollama):
    fake_ollama.reply("/skill").reply("/skill learn mgen combine images into a collage")
    talk, channel = Talk("task", known=reading("/r/a.png", "/r/b.png")), Recorder()
    reply = talk.reply(channel, Message("1", "use mgen to make an Instagram collage of these"))
    assert reply == "/skill learn mgen combine images into a collage --files /r/a.png /r/b.png"


@pytest.mark.spec("CNV-18", "SKL-2")
def test_a_word_command_fill_learning_a_stored_skill_keeps_that_learn_alone_holding_the_use(
    measured_model, fake_ollama
):
    Skills.put(made_skill("mgen"))
    fake_ollama.reply("/task").reply(
        '/skill learn mgen "combine images into a collage"\n/task make a collage of these --spec x'
    )
    talk, channel = Talk("task", known=reading("/r/a.png")), Recorder()
    message = Message("1", "make an Instagram collage of these with mgen")
    reply = talk.reply(channel, message)
    assert reply == '/skill learn mgen "combine images into a collage" --files /r/a.png'
    held = talk.held_use(channel, "1")
    assert (held.message, held.name, held.with_learn) == (message, "mgen", False)
    assert channel.texts() == []


@pytest.mark.spec("CNV-18")
def test_a_word_command_fill_learning_no_stored_skill_drops_that_learn(measured_model, fake_ollama):
    fake_ollama.reply("/task").reply(
        '/skill learn mgen "combine images into a collage"\n/task make a collage of these --spec x'
    )
    talk = Talk("task")
    reply = talk.reply(Recorder(), Message("1", "make an Instagram collage of these with mgen"))
    assert reply == "/task make a collage of these --spec x"
    assert talk.held_uses == {}


@pytest.mark.spec("CNV-18", "CNV-25", "SKL-2")
def test_a_skill_fill_naming_a_findable_tool_carries_the_open_readings_as_files(
    measured_model, fake_ollama, monkeypatch
):
    findable_only(monkeypatch, "mgen")
    fake_ollama.reply("/skill").reply("/skill mgen a cat")
    talk, channel = Talk("task", known=reading("/r/my cat.png")), Recorder()
    reply = talk.reply(channel, Message("1", "draw a cat with mgen"))
    assert reply == "/skill learn mgen 'draw a cat with mgen' --files '/r/my cat.png'"
    assert talk.held_use(channel, "1").name == "mgen"


@pytest.mark.spec("CNV-18")
def test_a_plan_leaves_out_the_use_line_of_the_skill_it_learns(measured_model, fake_ollama):
    fake_ollama.reply("/skill\n/instruct").reply('/skill learn mgen "draw images"\n/skill mgen "a dog"')
    talk, channel = Talk("task"), Recorder()
    reply = talk.reply(channel, Message("1", "use mgen to draw a dog"))
    assert reply == '/skill learn mgen "draw images"'
    assert talk.held_use(channel, "1").message.text == "use mgen to draw a dog"
    assert channel.texts() == []


class EndedJob:
    pid, stdout = os.getpid(), []

    def poll(self):
        return 0

    def wait(self, timeout=None):
        return 0


HELD_USE = "learn mgen and draw a shark"


def holding_use(desk, channel, text=HELD_USE, name="mgen"):
    desk.talk.hold_use(channel, Message("1", text, "you"), name)
    return desk.talk.held_use(channel, "1")


def learn_ended(desk, channel, monkeypatch, arguments, with_learn=True):
    holding_use(desk, channel).with_learn = with_learn
    job = EndedJob()
    monkeypatch.setattr(desk, "spawn", lambda arguments: job)
    monkeypatch.setattr(desk, "follow", lambda process, reporter, task: None)
    desk.start_task(everyone([channel]), arguments, Path.cwd(), " ".join(arguments))
    desk.ended(job, desk.reporter, desk.task)


@pytest.mark.spec("CNV-18")
def test_a_learn_that_stores_the_skill_fills_the_held_use_against_it(
    desk, measured_model, fake_ollama, monkeypatch
):
    desk, channel, _ = desk
    Skills.put(made_skill("mgen"))
    fake_ollama.reply('/skill learn mgen "again"\n/skill mgen a shark')
    ran, replied = [], []
    monkeypatch.setattr(desk, "run_routed", lambda channel, message, line: ran.append((message, line)))
    monkeypatch.setattr(desk, "replied", lambda channel, message, line: replied.append(line))
    learn_ended(desk, channel, monkeypatch, ["skill", "learn", "mgen", "generate an image"])
    wait_until(lambda: ran)
    [(message, line)] = ran
    assert (message.text, line) == (HELD_USE, "/skill mgen a shark")
    assert replied == [] and not any("Shall I?" in text for text in channel.texts())
    assert desk.talk.held_uses == {}


@pytest.mark.spec("CNV-18")
def test_the_fill_after_a_learn_names_the_stored_skill_with_its_template_and_slots(
    desk, measured_model, fake_ollama, monkeypatch
):
    desk, channel, _ = desk
    Skills.put(made_skill("mgen"))
    fake_ollama.reply("/skill mgen a shark")
    ran = []
    monkeypatch.setattr(desk, "run_routed", lambda channel, message, line: ran.append(line))
    learn_ended(desk, channel, monkeypatch, ["skill", "learn", "mgen", "generate an image"])
    wait_until(lambda: ran)
    fill = system_of(fake_ollama.calls[-1])
    assert "- `/skill mgen:1 a.png 64x64` make a thumbnail" in fill
    assert "  template: convert {source} -resize {size} {target}" in fill
    assert "  slots: source (e.g. a.png), size (e.g. 64x64)" in fill


@pytest.mark.spec("CNV-18")
def test_a_learn_whose_held_use_fills_no_skill_line_runs_instruct(
    desk, measured_model, fake_ollama, monkeypatch
):
    desk, channel, _ = desk
    Skills.put(made_skill("mgen"))
    fake_ollama.reply("I cannot tell")
    lines = []
    monkeypatch.setattr(desk, "replied", lambda channel, message, line: lines.append(line))
    learn_ended(desk, channel, monkeypatch, ["skill", "learn", "mgen", "generate an image"])
    wait_until(lambda: lines)
    assert lines == [f"/instruct {HELD_USE}"]


@pytest.mark.spec("CNV-18")
def test_a_learn_that_stores_no_skill_drops_the_held_use_saying_not_done(
    desk, measured_model, fake_ollama, monkeypatch
):
    desk, channel, _ = desk
    learn_ended(desk, channel, monkeypatch, ["skill", "learn", "mgen", "generate an image"])
    assert f"⚠️ **Not done:** {HELD_USE}" in channel.texts()
    assert desk.talk.held_uses == {} and fake_ollama.calls == []


@pytest.mark.spec("CNV-18")
def test_a_job_other_than_that_learn_leaves_the_held_use(desk, monkeypatch):
    desk, channel, _ = desk
    learn_ended(desk, channel, monkeypatch, ["skill", "learn", "other", "something"])
    assert desk.talk.held_use(channel, "1").name == "mgen"
    assert not any("Not done" in text for text in channel.texts())


@pytest.mark.spec("CNV-18")
def test_a_learn_ending_before_its_plan_is_answered_leaves_the_held_use(desk, monkeypatch):
    desk, channel, _ = desk
    learn_ended(desk, channel, monkeypatch, ["skill", "learn", "mgen"], with_learn=False)
    assert desk.talk.held_use(channel, "1").name == "mgen"
    assert not any("Not done" in text for text in channel.texts())


@pytest.mark.spec("CNV-18")
def test_yes_to_a_proposed_learn_hands_its_held_use_to_the_learn(desk, monkeypatch):
    desk, channel, _ = desk
    holding_use(desk, channel)
    routing_to(desk, monkeypatch, '/skill learn mgen "generate an image"')
    say(desk, channel, HELD_USE)
    monkeypatch.setattr(desk, "run_routed", lambda channel, message, line: None)
    say(desk, channel, "yes")
    wait_until(lambda: desk.talk.held_use(channel, "1").with_learn)


@pytest.mark.spec("CNV-18", "RTE-7")
def test_yes_to_a_proposed_learn_teaches_no_route(desk, monkeypatch):
    desk, channel, _ = desk
    holding_use(desk, channel)
    routing_to(desk, monkeypatch, '/skill learn mgen "generate an image"')
    say(desk, channel, HELD_USE)
    monkeypatch.setattr(desk, "run_routed", lambda channel, message, line: None)
    say(desk, channel, "yes")
    wait_until(lambda: desk.talk.held_use(channel, "1").with_learn)
    say(desk, channel, "thanks")
    assert model_routes() == []


def learn_filled(desk, channel, monkeypatch, run_routed):
    Skills.put(made_skill("mgen"))
    ran = []
    monkeypatch.setattr(desk, "run_routed", lambda channel, message, line: ran.append(run_routed(message)))
    routing_to(desk, monkeypatch, "/skill mgen a shark")
    learn_ended(desk, channel, monkeypatch, ["skill", "learn", "mgen", "generate an image"])
    wait_until(lambda: ran)


@pytest.mark.spec("CNV-18", "RTE-7")
def test_the_use_a_learn_fills_teaches_its_line_when_it_works(desk, monkeypatch):
    desk, channel, _ = desk
    learn_filled(desk, channel, monkeypatch, lambda message: None)
    wait_until(model_routes)
    [route] = model_routes()
    assert route["line"] == "/skill SKILL a shark"
    assert Routes().find(route["pattern"]) == route


@pytest.mark.spec("CNV-18", "RTE-7")
def test_the_use_a_learn_fills_teaches_nothing_when_it_fails(desk, monkeypatch):
    desk, channel, _ = desk
    learn_filled(desk, channel, monkeypatch, lambda message: desk.routed_line_failed(message.chat))
    say(desk, channel, "thanks")
    assert model_routes() == []


@pytest.mark.spec("CNV-18")
@pytest.mark.parametrize("ahead", [[6], []], ids=["queued", "queue head"])
def test_stopping_a_queued_learn_job_drops_its_held_use_saying_not_done(desk, home_store, ahead):
    desk, channel, _ = desk
    holding_use(desk, channel).with_learn = True
    put_job(
        home_store,
        7,
        command="skill",
        title="skill learn mgen",
        state="queued",
        pid=None,
        arguments=["skill", "learn", "mgen"],
    )
    for number in [*ahead, 7]:
        Queue.place(number, lambda others, number=number: others + [number])
    desk.stop_job(7)
    assert f"⚠️ **Not done:** {HELD_USE}" in channel.texts()
    assert desk.talk.held_uses == {}


@pytest.mark.spec("CNV-18", "CNV-10")
def test_a_proposed_learn_replaced_by_a_newer_question_drops_its_held_use_saying_not_done(desk, monkeypatch):
    desk, channel, _ = desk
    holding_use(desk, channel)
    routing_to(desk, monkeypatch, '/skill learn mgen "generate an image"')
    say(desk, channel, HELD_USE)
    desk.questions.ask(channel, "1", Question(wanted="model pick"))
    assert channel.texts().count(f"⚠️ **Not done:** {HELD_USE}") == 1
    assert desk.talk.held_uses == {} and desk.ran == []


@pytest.mark.spec("CNV-18", "CNV-10")
def test_a_second_proposed_plan_replacing_the_first_says_not_done_once_and_holds_its_own_use(
    desk, monkeypatch
):
    desk, channel, _ = desk
    holding_use(desk, channel)
    routing_to(desk, monkeypatch, '/skill learn mgen "generate an image"')
    say(desk, channel, HELD_USE)
    holding_use(desk, channel, "learn vgen and film a shark", "vgen")
    routing_to(desk, monkeypatch, '/skill learn vgen "make a video"')
    say(desk, channel, "learn vgen and film a shark")
    assert channel.texts().count(f"⚠️ **Not done:** {HELD_USE}") == 1
    assert desk.talk.held_use(channel, "1").name == "vgen"


@pytest.mark.spec("CNV-18")
def test_cancelling_a_proposed_learn_drops_its_held_use_saying_not_done(desk, monkeypatch):
    desk, channel, _ = desk
    holding_use(desk, channel)
    routing_to(desk, monkeypatch, '/skill learn mgen "generate an image"')
    say(desk, channel, HELD_USE)
    say(desk, channel, "/cancel")
    assert f"⚠️ **Not done:** {HELD_USE}" in channel.texts()
    assert desk.talk.held_uses == {} and desk.ran == []


@pytest.mark.spec("CNV-18")
def test_amending_a_proposed_learn_drops_its_held_use_quietly(desk, monkeypatch):
    desk, channel, _ = desk
    holding_use(desk, channel)
    routing_to(desk, monkeypatch, '/skill learn mgen "generate an image"')
    say(desk, channel, HELD_USE)
    desk.questions.waiting(channel, "1").amends("call it mgen2")
    assert desk.talk.held_uses == {}
    assert not any("Not done" in text for text in channel.texts())


@pytest.mark.spec("CNV-18")
@pytest.mark.parametrize("line", ["Here is the command:", "free -h", "ls ~/Downloads"])
def test_a_fill_line_that_is_no_routed_slash_line_is_dropped(measured_model, fake_ollama, line):
    fake_ollama.reply("/system").reply(f"{line}\n/system ram")
    assert Talk("task").reply(Recorder(), Message("1", "how much ram is free")) == "/system ram"


@pytest.mark.spec("CNV-18")
def test_a_route_line_names_the_command_its_leading_words_name():
    Skills.put(made_skill("mgen"))
    assert desk_module.named_commands("runs") == ["runs"]
    assert desk_module.named_commands("skill learn mgen") == ["skill"]
    assert desk_module.named_commands("/system ram") == ["system"]
    assert desk_module.named_commands("`skill mgen a cat`") == ["skill mgen"]
    assert desk_module.named_commands("runs\nsystem ram") == ["runs", "system"]
    assert desk_module.named_commands("runs\n/no such thing") == []
    assert desk_module.named_commands("none") == []
    assert desk_module.named_commands("/answer") == []


@pytest.mark.spec("CNV-18")
def test_a_route_line_naming_several_commands_names_each():
    assert desk_module.named_commands("/skill learn x /instruct draw a cat") == ["skill", "instruct"]
    assert desk_module.named_commands("`/runs /system ram`") == ["runs", "system"]
    assert desk_module.named_commands("/system ram /tmp/x") == ["system"]
    assert desk_module.named_commands("no such thing /runs") == []


@pytest.mark.spec("CNV-18")
def test_a_route_reply_that_reasons_first_is_read_by_its_last_command_line():
    reply = "The person wants free memory.\n/runs\nSo the command is:\n`/system ram`\nThat checks it."
    assert desk_module.named_commands(reply) == ["system"]
    assert desk_module.named_commands("It wants only words.\n/runs\n/answer") == []
    assert desk_module.named_commands("It wants only words, no command.") == []


@pytest.mark.spec("CNV-18")
def test_a_route_reply_whose_first_line_is_a_command_is_read_by_its_leading_command_lines():
    reply = "/runs\n\nsystem ram\nThese show the runs.\n/clear"
    assert desk_module.named_commands(reply) == ["runs", "system"]
    assert desk_module.named_commands("/answer\nIt is a question about the reading.\n/runs") == []


@pytest.mark.spec("CNV-18")
def test_a_route_reply_read_as_answer_is_answered(measured_model, fake_ollama):
    fake_ollama.reply("It wants words.\n/answer").reply("A black hole is collapsed matter.")
    reply = Talk("task").reply(Recorder(), Message("1", "what is a black hole?"))
    assert reply == "A black hole is collapsed matter."


@pytest.mark.spec("CNV-18")
def test_the_command_details_give_only_the_named_commands_rows():
    details = desk_module.command_details(["clear", "system"]).splitlines()
    rows = [row for name in ("clear", "system") for row in BY_NAME[name].rows]
    assert details == [f"- `/{synopsis}` {what}" for synopsis, what in rows]
    assert desk_module.command_details(["no-such-command"]) == ""


@pytest.mark.spec("CNV-18")
def test_the_chat_index_lists_each_learned_skill_only_when_there_are_some():
    assert not any(line.startswith("/skill thumbs") for line in desk_module.chat_index().splitlines())
    Skills.put(made_skill("thumbs"))
    Skills.put(made_skill("count", purpose="count lines"))
    index = desk_module.chat_index().splitlines()
    assert index[-3:] == [
        "/skill learn NAME PURPOSE — learn a tool on this computer that is not a skill below, to use it",
        "/skill thumbs — make a thumbnail",
        "/skill count — count lines",
    ]


@pytest.mark.spec("CNV-18")
def test_the_chat_index_gives_each_form_s_purpose_of_a_skill_of_several_forms():
    Skills.put(two_form_skill())
    assert desk_module.chat_index().splitlines()[-1] == "/skill thumbs — make a thumbnail; count lines"


@pytest.mark.spec("CNV-18")
def test_a_reply_naming_a_known_skill_goes_to_the_fill_call_with_its_template_and_slots():
    Skills.put(made_skill("thumbs"))
    assert desk_module.named_commands("/skill thumbs") == ["skill thumbs"]
    assert desk_module.named_commands("/skill ghost") == ["skill"]
    assert desk_module.takes_words("skill thumbs")
    assert desk_module.command_details(["skill thumbs"]).splitlines() == [
        "- `/skill thumbs:1 a.png 64x64` make a thumbnail",
        "  template: convert {source} -resize {size} {target}",
        "  slots: source (e.g. a.png), size (e.g. 64x64)",
    ]
    outside = types.SimpleNamespace(inside={}, shelf=None)
    assert desk_module.ChatState(outside, "1").for_commands(["skill thumbs"]) == ""


@pytest.mark.spec("CNV-18", "SKL-1")
def test_a_skill_of_several_forms_shows_the_fill_call_every_form_named_by_its_number():
    Skills.put(two_form_skill())
    assert desk_module.command_details(["skill thumbs"]).splitlines() == [
        "- `/skill thumbs:1 a.png 64x64` make a thumbnail",
        "  template: convert {source} -resize {size} {target}",
        "  slots: source (e.g. a.png), size (e.g. 64x64)",
        "- `/skill thumbs:2 a.txt` count lines",
        "  template: wc -l {file}",
        "  slots: file (e.g. a.txt)",
    ]


@pytest.mark.spec("CNV-18")
def test_a_skill_named_to_the_fill_shows_its_several_word_samples_shell_quoted():
    Skills.put(
        made_skill("mgen", slots=[{"name": "mode", "sample": "quick"}, {"name": "prompt", "sample": "a cat"}])
    )
    [use, *_] = desk_module.command_details(["skill mgen"]).splitlines()
    assert use == "- `/skill mgen:1 quick 'a cat'` make a thumbnail"


@pytest.mark.spec("CNV-22")
def test_one_shot_commands(monkeypatch, capsys):
    monkeypatch.setattr(desk_module, "commands_brief", lambda: "cmds")
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    assert desk_module.one_shot("chat", "") == "tinker chat needs words after it, e.g. tinker chat hello"
    assert desk_module.one_shot("history", "") is None
    assert "nothing shown in the chats yet" in capsys.readouterr().out
    desk_module.one_shot("chat", "hello")
    assert "No model is in use yet" in capsys.readouterr().out


@pytest.mark.spec("CNV-8")
def test_start_is_answered_with_a_welcome(desk):
    desk, channel, script = desk
    say(desk, channel, "/start")
    text = channel.texts()[-1]
    assert text.startswith("👋 **Hi, I'm Tinker!**")
    for section in (
        "🔨 **Build something**",
        "📂 **Your projects**",
        "💬 **Ask me anything**",
        "⏳ **While I work**",
    ):
        assert section in text
    assert "`/task a calculator in Python`" in text and "normal chat" in text and "`/help`" in text
    assert "`confirm`" not in text and "`/confirm`" in text
    assert calls_of(script) == ["help"] and desk.last_task is None
    a_start_link_with_a_payload = "/start abcdef"
    say(desk, channel, a_start_link_with_a_payload)
    assert channel.texts()[-1] == welcome()


@pytest.mark.spec("CNV-23")
def test_knowledge_graph_is_sent_as_a_file(desk, monkeypatch):
    desk, channel, _ = desk
    sent = []
    channel.send_file = lambda chat, path, caption: sent.append((chat, path, caption))
    page = desk_module.Home.graph_page()

    def make_page(words):
        desk.ran.append(words)
        page.write_text("<!doctype html>")
        return "Tinker's memory: 2 lessons; 3 links"

    monkeypatch.setattr(desk, "tinker", make_page)
    assert command_of("/knowledge graph") == "knowledge"
    assert desk.answer(Message("1", "knowledge graph"), channel) is None
    assert desk.ran == [["knowledge", "graph"]]
    assert sent == [("1", page, "🧠 **Tinker's memory**\nTinker's memory: 2 lessons; 3 links")]
    monkeypatch.setattr(desk, "tinker", lambda words: "Error: the home cannot be read")
    assert (
        desk.answer(Message("1", "knowledge graph"), channel)
        == "🧠 **knowledge graph**\n```\nError: the home cannot be read\n```"
        and len(sent) == 1
    )


@pytest.mark.spec("CNV-23", "DRM-9")
def test_memory_graph_and_dream_graph_send_the_memory_page(desk, monkeypatch):
    desk, channel, _ = desk
    sent = []
    channel.send_file = lambda chat, path, caption: sent.append((chat, path, caption))
    page = desk_module.Home.memory_page()

    def make_page(words):
        desk.ran.append(words)
        page.write_text(f"<!doctype html>{len(desk.ran)}")
        return "Tinker's episodes and memories: 2 episodes, 1 memory; 2 links"

    monkeypatch.setattr(desk, "tinker", make_page)
    assert desk.answer(Message("1", "memory graph"), channel) is None
    assert desk.answer(Message("1", "dream graph"), channel) is None
    assert desk.ran == [["memory", "graph"], ["dream", "graph"]]
    caption = (
        "💭 **Tinker's episodes and memories**\nTinker's episodes and memories: 2 episodes, 1 memory; 2 links"
    )
    assert sent == [("1", page, caption), ("1", page, caption)]


@pytest.mark.spec("GRF-6", "GRF-10", "CMD-1")
def test_knowledge_with_words_is_browsed_in_a_chat(desk, monkeypatch):
    desk, channel, _ = desk
    monkeypatch.setattr(desk, "tinker", lambda words: desk.ran.append(words) or "[2d35d6] ✅ lesson    Seed")
    assert command_of("/knowledge python lessons 2") == "knowledge"
    answer = desk.answer(Message("1", "knowledge python lessons 2"), channel)
    assert desk.ran == [["knowledge", "python", "lessons", "2"]]
    assert answer == "🧠 **knowledge python lessons 2**\n```\n[2d35d6] ✅ lesson    Seed\n```"
    desk.answer(Message("1", "knowledge show [2d35d6]"), channel)
    assert desk.ran[-1] == ["knowledge", "show", "[2d35d6]"]


@pytest.fixture
def inside(desk, monkeypatch):
    desk, channel, _ = desk
    asked = []
    monkeypatch.setattr(Shelf, "entered", lambda self, words: [(3, "Small Craft")])
    monkeypatch.setattr(Shelf, "exists", staticmethod(lambda number: True))
    monkeypatch.setattr(
        Shelf,
        "answered",
        staticmethod(lambda numbers, text: asked.append((numbers, text)) or "It is a boat."),
    )
    monkeypatch.setattr(desk.talk, "answer", lambda channel, message, *rest, **options: asked.append("talk"))
    desk.handle(channel, Message("1", "/read book.pdf"))
    return desk, channel, asked


@pytest.mark.spec("CNV-25")
def test_keeping_a_reading_with_chapters_enters_it_in_one_line_saying_how_to_leave(inside):
    desk, channel, _ = inside
    assert desk.inside == {"1": InsideReading(((3, "Small Craft"),))}
    assert channel.texts()[-1].endswith(
        "\n📕 **Inside #3 Small Craft**: ask me about it · `/leave` leaves it"
    )


@pytest.mark.spec("CNV-25")
def test_inside_a_reading_a_plain_message_takes_the_chats_route_with_the_reading_open(inside, monkeypatch):
    desk, channel, asked = inside
    monkeypatch.setattr(Shelf, "opened", staticmethod(lambda numbers: f"open: {numbers}"))
    desk.handle(channel, Message("1", "what is it"))
    assert asked == ["talk"] and desk.inside
    state = desk_module.ChatState(desk, "1")
    assert state.opened() == "open: (3,)" and state.for_commands([]) == "open: (3,)"
    assert state.answered_from_readings("what is it") == "It is a boat." and asked[-1] == ((3,), "what is it")
    assert desk_module.ChatState(desk, "2").opened() == ""


@pytest.mark.spec("CNV-25")
def test_inside_a_reading_a_command_still_runs(inside):
    desk, channel, asked = inside
    desk.handle(channel, Message("1", "/read list"))
    assert desk.ran[-1] == ["read", "list"] and asked == [] and desk.inside


def tinker_envs(desk, monkeypatch):
    envs = []
    monkeypatch.delenv("TINKER_INSIDE", raising=False)
    monkeypatch.delattr(desk, "tinker")
    monkeypatch.setattr(
        desk_module.subprocess,
        "run",
        lambda command, **options: (
            envs.append(options["env"]) or subprocess.CompletedProcess(command, 0, "", "")
        ),
    )
    return envs


@pytest.mark.spec("RDG-15")
def test_inside_a_reading_the_reading_list_is_told_which_one(inside, monkeypatch):
    desk, channel, _ = inside
    envs = tinker_envs(desk, monkeypatch)
    desk.handle(channel, Message("1", "/read list"))
    assert envs[-1]["TINKER_INSIDE"] == "3" and envs[-1]["NO_COLOR"] == "1"


@pytest.mark.spec("RDG-15")
def test_outside_a_reading_the_reading_list_is_told_none(desk, monkeypatch):
    desk, channel, _ = desk
    envs = tinker_envs(desk, monkeypatch)
    desk.handle(channel, Message("1", "/read list"))
    assert envs and "TINKER_INSIDE" not in envs[-1]


@pytest.mark.spec("CNV-25")
def test_leave_leaves_the_reading_and_plain_messages_go_back_to_the_chat(inside):
    desk, channel, asked = inside
    desk.handle(channel, Message("1", "/leave"))
    assert channel.texts()[-1] == "📕 **Left #3 Small Craft**" and desk.inside == {}
    desk.handle(channel, Message("1", "hello"))
    assert asked == ["talk"]
    desk.handle(channel, Message("1", "/leave"))
    assert channel.texts()[-1] == "📕 **Not inside a reading, the interview, a job or an instruction**"


@pytest.fixture
def instructed(instruction_desk):
    desk, channel, _ = instruction_desk
    desk.handle(channel, Message("1", "/instruct list the big files"))
    return instruction_desk


@pytest.fixture
def routed_instruction(instruction_desk):
    desk, channel, _ = instruction_desk
    desk.replied(channel, Message("1", "list the big files"), "/instruct list the big files")
    return instruction_desk


@pytest.mark.spec("CNV-18")
def test_a_cancel_of_a_routed_instructions_first_proposal_leaves_it_and_says_nothing_more(routed_instruction):
    desk, channel, _ = routed_instruction
    line = desk.questions.waiting(channel, "1").held["line"]
    desk.handle(channel, Message("1", "/cancel"))
    assert "1" not in desk.inside
    assert any(text.startswith(f"🚫 _Not run:_ `{line}`") for text in channel.texts())
    assert "🛠 **Left #1 list the big files**" in channel.texts()
    assert not [reply for reply in channel.texts() if reply.startswith("words:")]


@pytest.mark.spec("CNV-18")
@pytest.mark.parametrize("word", ["/cancel", "/leave"])
def test_a_cancel_of_a_routed_instructions_first_proposal_gets_no_other_reply(routed_instruction, word):
    desk, channel, _ = routed_instruction
    before = len(channel.texts())
    desk.handle(channel, Message("1", word))
    replies = channel.texts()[before:]
    assert [reply for reply in replies if "Left #1" in reply] == ["🛠 **Left #1 list the big files**"]
    assert not [reply for reply in replies if reply.startswith("words:")]
    assert not [reply for reply in replies if "No command" in reply or "Not inside" in reply]


@pytest.mark.spec("RTE-2")
def test_a_bare_file_name_in_the_instructions_folder_slots_as_a_path(instructed, tmp_path, monkeypatch):
    desk, _, _ = instructed
    folder = tmp_path / "work"
    folder.mkdir()
    (folder / "photo.jpg").write_bytes(b"")
    monkeypatch.setattr(Instructions, "working_folder", staticmethod(lambda number: str(folder)))
    monkeypatch.chdir(tmp_path)
    assert "PATH" in mask("resize photo.jpg", desk.route_state("1")).pattern
    assert "PATH" not in mask("resize photo.jpg", desk.route_state("2")).pattern


@pytest.mark.spec("RTE-2", "CNV-25")
def test_the_route_state_gives_each_open_readings_kept_path_in_order(instructed, monkeypatch):
    desk, _, _ = instructed
    entries = {3: {"number": 3, "file": "c.png"}, 4: {"number": 4, "source": "https://example.com/d"}}
    monkeypatch.setattr(Readings, "get", staticmethod(entries.get))
    desk.inside["9"] = InsideReading(((4, "D"), (3, "C")))
    assert desk.route_state("9")["READING"] == ["https://example.com/d", str(Home.reading_file("c.png"))]
    assert desk.route_state("1")["READING"] == []


@pytest.mark.spec("RTE-2")
def test_a_said_phrase_slots_a_bare_file_name_in_the_chats_instruction_folder(
    instructed, tmp_path, monkeypatch
):
    desk, _, _ = instructed
    folder = tmp_path / "work"
    folder.mkdir()
    (folder / "photo.jpg").write_bytes(b"")
    monkeypatch.setattr(Instructions, "working_folder", staticmethod(lambda number: str(folder)))
    monkeypatch.chdir(tmp_path)
    learned_route("resize PATH", "/resize PATH", confirmed=True)
    assert desk.said_match("resize photo.jpg", "1").line == "/resize photo.jpg"
    assert desk.said_match("resize photo.jpg", "2") is None


@pytest.mark.spec("CNV-18")
def test_a_cancel_of_a_typed_instructions_first_proposal_stays_inside(instructed):
    desk, channel, _ = instructed
    desk.handle(channel, Message("1", "/cancel"))
    assert isinstance(desk.inside["1"], InsideInstruction)
    assert "words" not in channel.texts()


@pytest.mark.spec("CNV-18")
def test_a_cancel_of_a_routed_instructions_later_proposal_stays_inside(routed_instruction):
    desk, channel, _ = routed_instruction
    desk.handle(channel, Message("1", "/confirm"))
    wait_until(lambda: Instructions.get(1)["runs"])
    desk.handle(channel, Message("1", "only the big ones"))
    desk.handle(channel, Message("1", "/cancel"))
    assert isinstance(desk.inside["1"], InsideInstruction)
    assert "words: list the big files" not in channel.texts()


@pytest.fixture
def chatted_at_desk(instruction_desk, monkeypatch):
    desk, _, _ = instruction_desk
    said = []
    proposes = desk.talk.answer

    def answer(channel, message, *args, write=None, **options):
        if write is None:
            said.append(message.text)
            return None
        return proposes(channel, message, *args, write=write, **options)

    monkeypatch.setattr(desk.talk, "answer", answer)
    return said


def follows_up_with(monkeypatch, word):
    read = []

    def follow_up(shell, channel, chat, proposed, text):
        read.append((proposed["line"], text))
        return word

    monkeypatch.setattr(Shell, "follow_up", follow_up)
    return read


@pytest.mark.spec("CNV-18", "INS-2")
def test_a_plain_message_at_a_routed_instructions_first_proposal_leaves_it_quietly(
    routed_instruction, chatted_at_desk, monkeypatch
):
    desk, channel, _ = routed_instruction
    follows_up_with(monkeypatch, "new")
    desk.handle(channel, Message("1", "what is the weather"))
    assert "1" not in desk.inside
    assert not [text for text in channel.texts() if "Not run" in text]
    assert "🛠 **Left #1 list the big files**" in channel.texts()


@pytest.mark.spec("CNV-18")
def test_a_plain_message_leaving_a_routed_instruction_is_answered_as_chat(
    routed_instruction, chatted_at_desk, monkeypatch
):
    desk, channel, _ = routed_instruction
    follows_up_with(monkeypatch, "new")
    desk.handle(channel, Message("1", "what is the weather"))
    assert chatted_at_desk == ["what is the weather"]
    assert not desk.questions.waiting(channel, "1")


@pytest.mark.spec("CNV-18", "INS-2")
@pytest.mark.parametrize(
    ("word", "text", "turn"),
    [("amend", "only the big ones", "amend"), ("new", "now count the logs", "request")],
)
def test_a_plain_message_at_a_typed_instructions_first_proposal_is_its_amend_or_next_request(
    instructed, chatted_at_desk, monkeypatch, word, text, turn
):
    desk, channel, proposed = instructed
    follows_up_with(monkeypatch, word)
    desk.handle(channel, Message("1", text))
    assert isinstance(desk.inside["1"], InsideInstruction)
    assert chatted_at_desk == []
    assert proposed[-1][1] == ["request", "proposal", turn]


@pytest.mark.spec("INS-2")
def test_a_plain_message_at_an_instructions_proposal_is_read_with_its_line(instructed, monkeypatch):
    desk, channel, _ = instructed
    read = follows_up_with(monkeypatch, "amend")
    line = desk.questions.waiting(channel, "1").held["line"]
    desk.handle(channel, Message("1", "only the big ones"))
    assert read == [(line, "only the big ones")]


@pytest.mark.spec("INS-2", "CNV-10")
@pytest.mark.parametrize("text", ["/cancel", "no"])
def test_a_command_or_a_word_answer_at_an_instructions_proposal_is_not_read_as_a_follow_up(
    instructed, monkeypatch, text
):
    desk, channel, _ = instructed
    read = follows_up_with(monkeypatch, "amend")
    desk.handle(channel, Message("1", text))
    assert read == []


@pytest.mark.spec("INS-2")
def test_a_message_read_as_yes_confirms_an_instructions_proposal(instructed, monkeypatch):
    desk, channel, proposed = instructed
    follows_up_with(monkeypatch, "yes")
    desk.handle(channel, Message("1", "sounds right, go on"))
    wait_until(lambda: channel.texts()[-1].startswith("▶️ **Running** `echo 1` …"))
    assert len(proposed) == 1


@pytest.mark.spec("INS-2")
def test_a_message_read_as_no_cancels_an_instructions_proposal(instructed, chatted_at_desk, monkeypatch):
    desk, channel, proposed = instructed
    follows_up_with(monkeypatch, "no")
    desk.handle(channel, Message("1", "hold on, not that"))
    assert any("🚫 _Not run" in text for text in channel.texts())
    assert len(proposed) == 1 and isinstance(desk.inside["1"], InsideInstruction)
    assert desk.questions.by_chat == {} and chatted_at_desk == []


@pytest.mark.spec("INS-2", "CNV-18")
def test_a_message_read_as_amend_at_a_routed_instructions_first_proposal_proposes_again_inside(
    routed_instruction, chatted_at_desk, monkeypatch
):
    desk, channel, proposed = routed_instruction
    follows_up_with(monkeypatch, "amend")
    desk.handle(channel, Message("1", "only the big ones"))
    assert isinstance(desk.inside["1"], InsideInstruction)
    assert chatted_at_desk == [] and "🛠 **Left #1 list the big files**" not in channel.texts()
    assert proposed[-1][1] == ["request", "proposal", "amend"]
    assert desk.questions.waiting(channel, "1").held["line"] == "echo 3"


def route_an_instruction(instruction_desk, route):
    desk, channel, _ = instruction_desk
    message = Message("1", "list the big files")
    desk.feedback.routed("1", message.text, "/instruct list the big files", route, datetime.datetime.now())
    desk.replied(channel, message, "/instruct list the big files")
    return desk, channel


@pytest.fixture
def candidate_instruction(home_store):
    return learned_route("list the big files", "/instruct list the big files")


@pytest.mark.spec("RTE-7")
def test_a_cancel_of_a_routed_instructions_first_proposal_retires_the_candidate_that_gave_it(
    instruction_desk, candidate_instruction
):
    desk, channel = route_an_instruction(instruction_desk, candidate_instruction)
    desk.handle(channel, Message("1", "/cancel"))
    (route,) = model_routes()
    assert (route["status"], route["retired"]) == ("retired", "no")


@pytest.mark.spec("RTE-7")
def test_a_cancel_of_a_model_routed_instructions_first_proposal_keeps_nothing(instruction_desk, home_store):
    desk, channel = route_an_instruction(instruction_desk, None)
    desk.handle(channel, Message("1", "/cancel"))
    assert model_routes() == [] and not [route for route in Routes().all() if route["source"] == "correction"]


def first_line_ended(desk, channel):
    desk.handle(channel, Message("1", "/confirm"))
    wait_until(lambda: Instructions.get(1)["runs"] and Run.ended(Instructions.get(1)["runs"][0]["folder"]))
    desk.say_run_endings()


@pytest.mark.spec("RTE-7")
def test_a_leave_after_a_model_routed_instructions_first_line_exited_0_keeps_a_model_route(
    instruction_desk, home_store
):
    desk, channel = route_an_instruction(instruction_desk, None)
    first_line_ended(desk, channel)
    desk.handle(channel, Message("1", "/leave"))
    (route,) = model_routes()
    assert (route["line"], route["status"]) == ("/instruct list the big files", "candidate")


@pytest.mark.spec("RTE-7")
def test_a_leave_after_a_routed_instructions_first_line_exited_0_confirms_its_route(
    instruction_desk, candidate_instruction
):
    desk, channel = route_an_instruction(instruction_desk, candidate_instruction)
    first_line_ended(desk, channel)
    desk.handle(channel, Message("1", "/leave"))
    assert Routes().find("list the big files")["status"] == "confirmed"


@pytest.mark.spec("RTE-7")
def test_a_confirm_of_a_routed_instructions_first_proposal_is_a_quiet_yes(
    instruction_desk, candidate_instruction
):
    desk, channel = route_an_instruction(instruction_desk, candidate_instruction)
    desk.handle(channel, Message("1", "/confirm"))
    wait_until(lambda: Instructions.get(1)["runs"] and Run.ended(Instructions.get(1)["runs"][0]["folder"]))
    desk.say_run_endings()
    desk.handle(channel, Message("1", "only the big ones"))
    assert Routes().find("list the big files")["status"] == "confirmed"


@pytest.mark.spec("RTE-7", "CNV-18", "INS-5")
def test_a_message_while_a_routed_instructions_first_line_runs_leaves_the_run_to_decide(
    instruction_desk, candidate_instruction, monkeypatch, tmp_path
):
    desk, channel = route_an_instruction(instruction_desk, candidate_instruction)
    (run_folder := tmp_path / "run").mkdir()
    (run_folder / "state").write_text(json.dumps({"pid": 0, "began": ""}))
    (run_folder / "output.log").write_text("")
    monkeypatch.setattr(Run, "start", staticmethod(lambda *args, **kwargs: run_folder))
    desk.handle(channel, Message("1", "/confirm"))
    wait_until(lambda: Instructions.get(1)["runs"])
    desk.handle(channel, Message("1", "only the big ones"))
    assert Routes().find("list the big files")["status"] == "candidate"
    (run_folder / "ended").write_text("1\n")
    desk.say_run_endings()
    (route,) = model_routes()
    assert (route["status"], route["retired"]) == ("retired", "exited nonzero")


@pytest.mark.spec("RTE-7", "CNV-18")
def test_a_plain_message_at_a_routed_instructions_first_proposal_retires_the_candidate(
    instruction_desk, candidate_instruction, chatted_at_desk, monkeypatch
):
    desk, channel = route_an_instruction(instruction_desk, candidate_instruction)
    follows_up_with(monkeypatch, "new")
    desk.handle(channel, Message("1", "what is the weather"))
    (route,) = model_routes()
    assert (route["status"], route["retired"]) == ("retired", "no")


@pytest.mark.spec("RTE-7", "CNV-18", "INS-2")
def test_an_amend_at_a_routed_instructions_first_proposal_retires_no_candidate(
    instruction_desk, candidate_instruction, chatted_at_desk, monkeypatch
):
    desk, channel = route_an_instruction(instruction_desk, candidate_instruction)
    follows_up_with(monkeypatch, "amend")
    desk.handle(channel, Message("1", "only the big ones"))
    (route,) = model_routes()
    assert route["status"] != "retired"


def routed_first_line_ended_with(desk, channel, monkeypatch, tmp_path, output):
    (run_folder := tmp_path / "run").mkdir()
    (run_folder / "state").write_text(json.dumps({"pid": 0, "began": ""}))
    (run_folder / "output.log").write_text(output)
    (run_folder / "ended").write_text("0\n")
    monkeypatch.setattr(Run, "start", staticmethod(lambda *args, **kwargs: run_folder))
    desk.handle(channel, Message("1", "/confirm"))
    wait_until(lambda: Instructions.get(1)["runs"])
    desk.say_run_endings()


@pytest.mark.spec("RTE-7", "INS-5")
@pytest.mark.parametrize("output", ["cat: big: No such file or directory\n", ""])
def test_a_routed_instructions_first_line_exiting_0_but_failing_retires_the_candidate(
    instruction_desk, candidate_instruction, monkeypatch, tmp_path, output
):
    desk, channel = route_an_instruction(instruction_desk, candidate_instruction)
    routed_first_line_ended_with(desk, channel, monkeypatch, tmp_path, output)
    (route,) = model_routes()
    assert (route["status"], route["retired"]) == ("retired", "exited nonzero")


@pytest.fixture
def instruction_desk(desk, monkeypatch):
    desk, channel, _ = desk
    proposed = []
    monkeypatch.setattr(Shell, "follow_up", lambda *args: "amend")

    def propose(shell, channel, message, opened, tokens, thread):
        line = f"echo {len(thread)}"
        proposed.append((shell.folder, [said["said"] for said in thread]))
        offered = {"line": line, "asked": message.text, "level": "low", "shown": None, "undo": CANT_BE_UNDONE}
        return PlainLine(line).offer(shell, channel, message.chat, offered | {"does": "says", "touches": []})

    def answer(channel, message, now, state=None, write=None, on_shown=None, **options):
        sent = channel.send(message.chat, write(channel, message, "", 300))
        if on_shown:
            on_shown([sent])

    monkeypatch.setattr(Shell, "propose", propose)
    monkeypatch.setattr(desk.talk, "answer", answer)
    return desk, channel, proposed


@pytest.mark.spec("CNV-10")
def test_a_line_still_being_worked_out_waits_through_a_confirm_and_a_message(instruction_desk, monkeypatch):
    desk, channel, _ = instruction_desk
    monkeypatch.setattr(Shell, "propose", lambda *args: "💭 Working out the command")
    desk.handle(channel, Message("1", "/instruct list files"))
    say(desk, channel, "/confirm")
    assert channel.texts()[-1].startswith("⏳ The command is still being worked out")
    say(desk, channel, "hello")
    assert desk.questions.waiting(channel, "1").naming


def opened_given_to_propose(instruction_desk, monkeypatch):
    desk, channel, _ = instruction_desk
    given = []
    monkeypatch.setattr(Shelf, "opened", staticmethod(lambda numbers: OPEN_LINE))
    monkeypatch.setattr(Shelf, "exists", staticmethod(lambda number: True))
    monkeypatch.setattr(
        Shell, "propose", lambda shell, channel, message, opened, *rest: given.append(opened) or "ok"
    )
    desk.handle(channel, Message("1", "/instruct collage these"))
    return given


@pytest.mark.spec("CNV-25")
def test_an_instruct_inside_a_reading_gives_its_command_call_the_open_line(instruction_desk, monkeypatch):
    desk, _, _ = instruction_desk
    desk.inside["1"] = InsideReading(((3, "Small Craft"),))
    assert opened_given_to_propose(instruction_desk, monkeypatch) == [OPEN_LINE]


@pytest.mark.spec("CNV-25")
def test_an_instruct_outside_a_reading_gives_its_command_call_no_open_line(instruction_desk, monkeypatch):
    assert opened_given_to_propose(instruction_desk, monkeypatch) == [""]


@pytest.fixture
def model_commands(desk, monkeypatch):
    desk, channel, _ = desk
    kept = []

    def propose(shell, channel, message, opened, tokens, thread):
        return PlainLine("echo").offer(shell, channel, message.chat, {})

    def answer(channel, message, *args, on_command=None, **options):
        if on_command:
            kept.append(on_command)

    monkeypatch.setattr(Shell, "propose", propose)
    monkeypatch.setattr(desk.talk, "answer", answer)
    editor_question()
    desk.interview = Interview()
    desk.handle(channel, Message("1", "what can you do?"))
    return desk, channel, kept


@pytest.mark.spec("CNV-25")
def test_a_model_reply_after_the_person_entered_an_instruction_does_not_change_the_mode(model_commands):
    desk, channel, kept = model_commands
    desk.handle(channel, Message("1", "/instruct note"))
    kept[0]("/interact")
    assert isinstance(desk.inside["1"], InsideInstruction)


@pytest.mark.spec("CNV-25")
def test_a_model_reply_with_the_mode_unchanged_runs_its_command(model_commands):
    desk, channel, kept = model_commands
    kept[0]("/interact")
    assert isinstance(desk.inside["1"], InsideInterview)


@pytest.mark.spec("CNV-25")
def test_each_proposal_inside_an_instruction_gets_run_and_leave_buttons(instructed):
    desk, channel, _ = instructed
    desk.handle(channel, Message("1", "only the big ones"))
    proposals = [
        sent
        for kind, _, sent, text in channel.log
        if kind == "send" and text.startswith("🖥 **I think you meant to do it like this:**")
    ]
    offered = [(chat, shown, label) for kind, chat, shown, label in channel.log if kind == "run"]
    assert offered == [("1", shown, "🚪 Leave #1") for shown in proposals] and len(proposals) == 2


@pytest.mark.spec("CNV-25")
def test_a_refused_line_inside_an_instruction_gets_no_buttons(instructed, monkeypatch):
    desk, channel, _ = instructed
    monkeypatch.setattr(
        Shell,
        "propose",
        lambda shell, channel, message, state, tokens, thread: RootLine("sudo ls").offer(
            shell, channel, message.chat, {}
        ),
    )
    desk.handle(channel, Message("1", "as root"))
    assert channel.texts()[-1].startswith("⛔ **sudo isn't supported yet:**")
    assert len([kind for kind, *_ in channel.log if kind == "run"]) == 1


@pytest.mark.spec("INS-1", "CNV-25")
def test_instruct_makes_the_instruction_enters_it_and_proposes_its_request(instructed):
    desk, channel, proposed = instructed
    assert Instructions.get(1)["request"] == "list the big files"
    assert desk.inside["1"].prompt() == "🛠 #1 list the big files › "
    assert "🛠 **Inside #1 list the big files** · `/leave` leaves it" in channel.texts()
    assert proposed == [(Path("~").expanduser(), ["request"])]
    assert channel.texts()[-1].startswith("🖥 **I think you meant to do it like this:**")


@pytest.mark.spec("INS-1", "CNV-11")
def test_instruct_alone_asks_for_what(desk):
    desk, channel, _ = desk
    desk.handle(channel, Message("1", "/instruct"))
    assert channel.texts()[-1].startswith("✍️ **/instruct**") and Instructions.get(1) is None


@pytest.mark.spec("INS-2", "CNV-10")
def test_inside_an_instruction_a_message_is_the_amend_cancelling_the_proposal_quietly(instructed):
    desk, channel, proposed = instructed
    desk.handle(channel, Message("1", "only the big ones"))
    assert [said["said"] for said in Instructions.get(1)["thread"]] == [
        "request",
        "proposal",
        "amend",
        "proposal",
    ]
    assert proposed[-1][1] == ["request", "proposal", "amend"]
    assert not any("Not run" in text for text in channel.texts())
    assert desk.questions.waiting(channel, "1").held["line"] == "echo 3"


@pytest.mark.spec("CNV-25")
def test_inside_an_instruction_a_said_command_is_the_amend_not_the_command(instructed):
    desk, channel, proposed = instructed
    assert said_line(desk, "run it") == "/dream run"
    desk.handle(channel, Message("1", "/confirm"))
    wait_until(lambda: channel.texts()[-1].startswith("▶️ **Running**"))
    assert not desk.questions.waiting(channel, "1")
    desk.handle(channel, Message("1", "run it"))
    assert {"said": "amend", "text": "run it"} in Instructions.get(1)["thread"]
    assert proposed[-1][1][-1] == "amend"
    assert desk.inside["1"].number == 1


@pytest.mark.spec("INS-4", "CNV-20")
def test_a_confirmed_proposal_starts_detached_and_is_recorded_as_running(instructed):
    desk, channel, proposed = instructed
    desk.handle(channel, Message("1", "/confirm"))
    wait_until(lambda: channel.texts()[-1].startswith("▶️ **Running** `echo 1` …"))
    run = Instructions.get(1)["runs"][-1]
    assert run["chat"] == "1" and Path(run["folder"]).parent.name == "1"
    wait_until(lambda: Run.ended(run["folder"]) is not None)
    assert Run.ended(run["folder"]).code == 0 and Run.ended(run["folder"]).output == "1"
    assert desk.inside["1"].number == 1


@pytest.mark.spec("INS-9", "INS-4")
def test_a_read_only_line_shaped_like_a_tool_memory_starts_at_once(instructed, monkeypatch):
    desk, channel, _ = instructed

    def propose(shell, channel, message, opened, tokens, thread):
        offered = {"line": "ls -S", "asked": message.text, "level": "low", "shown": None, "undo": ""}
        known = ["ls -S /tmp"]
        return Checked.of("ls -S", shell.folder, known).offer(
            shell, channel, message.chat, offered | {"does": "lists", "touches": []}
        )

    monkeypatch.setattr(Shell, "propose", propose)
    desk.handle(channel, Message("1", "by size"))
    wait_until(lambda: channel.texts()[-1].startswith("▶️ **Running** `ls -S` …"))
    assert "▶️ **Running:**\n```\nls -S\n```" in channel.texts()
    run = Instructions.get(1)["runs"][-1]
    assert run["line"] == "ls -S" and not desk.questions.waiting(channel, "1")
    assert Instructions.get(1)["thread"][-1] == {"said": "proposal", "text": "ls -S"}


@pytest.mark.spec("INS-9")
def test_a_line_run_at_once_backs_up_its_touches_and_keeps_its_undo(instructed, monkeypatch, tmp_path):
    desk, channel, _ = instructed
    (touched := tmp_path / "notes.txt").write_text("keep")
    copy = tmp_path / "copy.txt"
    line = f"cp -n {touched} {copy}"
    undo = f"rm {copy}"

    def propose(shell, channel, message, opened, tokens, thread):
        offered = {"line": line, "asked": message.text, "level": "low", "shown": None, "undo": undo}
        return Checked.of(line, shell.folder, ["cp -n ~/a.txt ~/b.txt"]).offer(
            shell, channel, message.chat, offered | {"does": "copies", "touches": [str(touched), str(copy)]}
        )

    monkeypatch.setattr(Shell, "propose", propose)
    desk.handle(channel, Message("1", "copy the notes"))
    wait_until(lambda: channel.texts()[-1].startswith(f"▶️ **Running** `{line}` …"))
    assert not desk.questions.waiting(channel, "1")
    run = Instructions.get(1)["runs"][-1]
    assert list(Run.backups(Path(run["folder"])).restores) == [str(touched)]
    assert run["undo"] == undo


@pytest.mark.spec("INS-4", "INS-9")
def test_a_confirmed_line_backs_up_its_touches(instructed, monkeypatch, tmp_path):
    desk, channel, _ = instructed
    (touched := tmp_path / "notes.txt").write_text("keep")

    def propose(shell, channel, message, opened, tokens, thread):
        offered = {"line": "echo 1", "asked": message.text, "level": "low", "shown": None, "undo": ""}
        return PlainLine("echo 1").offer(
            shell, channel, message.chat, offered | {"does": "says", "touches": [str(touched)]}
        )

    monkeypatch.setattr(Shell, "propose", propose)
    desk.handle(channel, Message("1", "say one"))
    desk.handle(channel, Message("1", "/confirm"))
    wait_until(lambda: channel.texts()[-1].startswith("▶️ **Running** `echo 1` …"))
    run_folder = Path(Instructions.get(1)["runs"][-1]["folder"])
    assert list(Run.backups(run_folder).restores) == [str(touched)]


def finished_run(tmp_path, ended=None, output="", pid=0):
    (run_folder := tmp_path / "run").mkdir()
    began = began_at(pid) if pid else ""
    (run_folder / "state").write_text(json.dumps({"pid": pid, "began": began}))
    (run_folder / "output.log").write_text(output)
    if ended is not None:
        (run_folder / "ended").write_text(f"{ended}\n")
    Instructions.ran(1, run_folder, "1", {"line": "du -sh .", "asked": "how big"})
    return run_folder


@pytest.mark.spec("INS-5", "REM-1")
def test_an_ended_run_is_posted_once_to_its_chat_said_onto_the_thread_and_kept(instructed, tmp_path):
    desk, channel, _ = instructed
    finished_run(tmp_path, ended=0, output="4.0K\t.")
    desk.say_run_endings()
    desk.say_run_endings()
    posted = [text for text in channel.texts() if "du -sh ." in text and "exit" in text]
    assert len(posted) == 1 and posted[0].startswith(f"✅ `du -sh .` · _exit 0_\n{Shell.folded('4.0K\t.')}")
    assert Instructions.get(1)["thread"][-1] == {"said": "output", "text": "4.0K\t."}
    assert Instructions.get(1)["runs"][-1]["posted"] is True
    [episode] = Scratchpad.fresh()
    assert (episode["request"], episode["line"], episode["code"]) == ("how big", "du -sh .", 0)


PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 32


@pytest.fixture
def sends(instructed, monkeypatch):
    desk, channel, _ = instructed
    sent = []
    monkeypatch.setattr(channel, "send_photo", lambda chat, path, caption: sent.append(("photo", chat, path)))
    monkeypatch.setattr(channel, "send_file", lambda chat, path, caption: sent.append(("file", chat, path)))
    return desk, sent


@pytest.mark.spec("INS-5", "SKL-7")
def test_a_run_printing_only_paths_it_made_sends_them_to_its_chat(sends, tmp_path):
    desk, sent = sends
    run_folder = finished_run(tmp_path, ended=0)
    image = made_file(tmp_path, "plot.png", PNG)
    notes = made_file(tmp_path, "notes.txt", b"hello")
    (run_folder / "output.log").write_text(f"{image}\n\n{notes}\n")
    desk.say_run_endings()
    assert sent == [("photo", "1", str(image)), ("file", "1", str(notes))]


@pytest.mark.spec("INS-5")
@pytest.mark.parametrize(
    ("ended", "age", "before"),
    [(0, 3600, ""), (1, 0, ""), (0, 0, "made it\n")],
    ids=["old file", "failed run", "other lines"],
)
def test_a_run_printing_an_old_file_failing_or_printing_other_lines_sends_nothing(
    sends, tmp_path, ended, age, before
):
    desk, sent = sends
    run_folder = finished_run(tmp_path, ended=ended)
    image = made_file(tmp_path, "plot.png", PNG, age)
    (run_folder / "output.log").write_text(f"{before}{image}\n")
    desk.say_run_endings()
    assert sent == []


@pytest.mark.spec("INS-5")
def test_a_run_folder_with_no_mark_of_its_start_has_made_nothing(tmp_path):
    image = made_file(tmp_path, "plot.png", PNG)
    (run_folder := tmp_path / "run").mkdir()
    assert desk_module.made_files(run_folder, RunEnd(0, f"{image}\n", None)) == []


def made_file(tmp_path, name, content, age=0):
    path = tmp_path / name
    path.write_bytes(content)
    if age:
        moment = path.stat().st_mtime - age
        os.utime(path, (moment, moment))
    return path


@pytest.mark.spec("INS-4")
def test_a_failed_run_that_needs_a_terminal_is_posted_with_why(instructed, tmp_path):
    desk, channel, _ = instructed
    finished_run(tmp_path, ended=1, output="\x1b[?1049h\x1b[>4;mVim: Error reading input")
    desk.say_run_endings()
    [posted] = [text for text in channel.texts() if "du -sh ." in text and "exit" in text]
    assert "Runs have no terminal, so this line can't run here." in posted and "\x1b" not in posted
    assert "Vim: Error reading input" not in posted
    assert Instructions.get(1)["thread"][-1] == {"said": "output", "text": "Vim: Error reading input"}


@pytest.mark.spec("INS-4")
def test_a_run_needing_no_terminal_is_posted_without_the_reason(instructed, tmp_path):
    desk, channel, _ = instructed
    finished_run(tmp_path, ended=1, output="\x1b[31mno\x1b[0m")
    desk.say_run_endings()
    assert not any("no terminal" in text for text in channel.texts())


def tool_memories():
    from tinkerkit.memory.memories import Memories
    from tinkerkit.ranking import Retriever

    return [memory for memory in Memories(Retriever(None)).living() if memory["kind"] == "tool"]


@pytest.mark.spec("INS-8")
def test_an_ended_run_confirmed_after_an_amend_is_kept_as_a_tool_memory(instructed, tmp_path):
    desk, channel, _ = instructed
    desk.handle(channel, Message("1", "only the big ones"))
    finished_run(tmp_path, ended=0, output="4.0K\t.")
    desk.say_run_endings()
    [episode] = Scratchpad.fresh()
    [memory] = tool_memories()
    assert (memory["gist"], memory["text"], memory["sources"]) == (
        "list the big files\nonly the big ones",
        "du -sh .",
        [episode["id"]],
    )


@pytest.mark.spec("INS-8")
def test_an_ended_run_confirmed_without_an_amend_is_kept_under_what_was_asked(instructed, tmp_path):
    desk, channel, _ = instructed
    finished_run(tmp_path, ended=0, output="4.0K\t.")
    desk.say_run_endings()
    [memory] = tool_memories()
    assert (memory["gist"], memory["text"]) == ("how big", "du -sh .")


@pytest.mark.spec("INS-8")
def test_a_run_ending_with_a_nonzero_exit_is_not_kept_as_a_tool_memory(instructed, tmp_path):
    desk, channel, _ = instructed
    finished_run(tmp_path, ended=1, output="du: no such file")
    desk.say_run_endings()
    assert tool_memories() == []


@pytest.mark.spec("INS-8", "INS-5")
@pytest.mark.parametrize("output", ["du: big: No such file or directory\n", "", "du: PERMISSION DENIED\n"])
def test_a_run_exiting_0_that_failed_is_not_kept_as_a_tool_memory(instructed, tmp_path, output):
    desk, channel, _ = instructed
    finished_run(tmp_path, ended=0, output=output)
    desk.say_run_endings()
    assert tool_memories() == []


@pytest.mark.spec("INS-8", "INS-9")
def test_a_run_started_at_once_is_not_kept_as_a_tool_memory(instructed, tmp_path):
    desk, channel, _ = instructed
    (run_folder := tmp_path / "run").mkdir()
    (run_folder / "state").write_text(json.dumps({"pid": 0, "began": ""}))
    (run_folder / "ended").write_text("0\n")
    Instructions.ran(1, run_folder, "1", {"line": "du -sh .", "asked": "how big", "at_once": True})
    desk.say_run_endings()
    assert Instructions.get(1)["runs"][-1]["at_once"] is True
    assert tool_memories() == []


@pytest.mark.spec("INS-8")
def test_an_ended_undo_run_is_not_kept_as_a_tool_memory(instructed, tmp_path):
    desk, channel, _ = instructed
    desk.handle(channel, Message("1", "only the big ones"))
    (run_folder := tmp_path / "run").mkdir()
    (run_folder / "state").write_text(json.dumps({"pid": 0, "began": ""}))
    (run_folder / "ended").write_text("0\n")
    Instructions.ran(1, run_folder, "1", {"line": "mv b a", "undoes": "elsewhere"})
    desk.say_run_endings()
    assert tool_memories() == []


def ended_run(tmp_path, name, line, asked):
    (run_folder := tmp_path / name).mkdir()
    (run_folder / "state").write_text(json.dumps({"pid": 0, "began": ""}))
    (run_folder / "ended").write_text("0\n")
    Instructions.ran(1, run_folder, "1", {"line": line, "asked": asked})


@pytest.mark.spec("INS-8")
def test_a_tool_memory_gist_holds_path_for_each_path_word(instructed, tmp_path):
    desk, channel, _ = instructed
    asked = "convert ~/Pictures/a.png to jpg\nin /tmp/out"
    ended_run(tmp_path, "run", "sips -s format jpeg ~/Pictures/a.png --out /tmp/out", asked)
    desk.say_run_endings()
    [memory] = tool_memories()
    assert memory["gist"] == "convert PATH to jpg\nin PATH"
    assert memory["text"] == "sips -s format jpeg ~/Pictures/a.png --out /tmp/out"


@pytest.mark.spec("INS-8", "INS-9")
def test_two_alike_runs_confirm_one_tool_memory(instructed, tmp_path):
    desk, channel, _ = instructed
    ended_run(tmp_path, "first", "sips -s format jpeg ~/a.png --out ~/a.jpg", "convert ~/a.png to jpg")
    desk.say_run_endings()
    ended_run(tmp_path, "second", "sips -s format jpeg ~/b.png --out ~/b.jpg", "convert ~/b.png to jpg")
    desk.say_run_endings()
    [memory] = tool_memories()
    assert (memory["gist"], memory["strength"], len(memory["sources"])) == ("convert PATH to jpg", 2, 2)
    assert memory["text"] == "sips -s format jpeg ~/a.png --out ~/a.jpg"


@pytest.mark.spec("INS-8", "INS-9")
def test_runs_of_one_shape_under_other_gists_confirm_one_tool_memory(instructed, tmp_path):
    desk, channel, _ = instructed
    ended_run(tmp_path, "first", "sips -s format jpeg ~/a.png --out ~/a.jpg", "convert ~/a.png to jpg")
    desk.say_run_endings()
    ended_run(tmp_path, "second", "sips -s format jpeg ~/b.png --out ~/b.jpg", "make ~/b.png a jpeg")
    desk.say_run_endings()
    [memory] = tool_memories()
    assert (memory["gist"], memory["strength"], len(memory["sources"])) == ("convert PATH to jpg", 2, 2)


@pytest.mark.spec("INS-8", "INS-9")
def test_runs_of_another_shape_under_one_gist_are_two_tool_memories(instructed, tmp_path):
    desk, channel, _ = instructed
    ended_run(tmp_path, "first", "sips -s format jpeg ~/a.png", "convert ~/a.png to jpg")
    desk.say_run_endings()
    ended_run(tmp_path, "second", "magick ~/b.png ~/b.jpg", "convert ~/b.png to jpg")
    desk.say_run_endings()
    assert len(tool_memories()) == 2


@pytest.mark.spec("INS-5")
def test_a_run_gone_without_an_exit_code_is_posted_as_unknown(instructed, tmp_path):
    desk, channel, _ = instructed
    finished_run(tmp_path)
    desk.say_run_endings()
    assert channel.texts()[-1].startswith("❌ `du -sh .` · _exit unknown_\n_(no output)_")


@pytest.mark.spec("INS-6")
def test_a_stopped_run_gone_without_an_exit_code_is_posted_as_stopped(instructed, tmp_path):
    desk, channel, _ = instructed
    (finished_run(tmp_path) / "stopped").write_text("")
    desk.say_run_endings()
    assert channel.texts()[-1].startswith("⏹ `du -sh .` · _stopped_\n_(no output)_")


@pytest.mark.spec("INS-5")
def test_a_still_live_run_is_not_posted(instructed, tmp_path):
    desk, channel, _ = instructed
    finished_run(tmp_path, pid=os.getpid())
    shown = list(channel.texts())
    desk.say_run_endings()
    assert channel.texts() == shown and Instructions.get(1)["runs"][-1]["posted"] is False


@pytest.mark.spec("INS-1", "INS-4")
def test_the_next_proposal_runs_in_the_folder_the_last_run_ended_in(instructed, tmp_path):
    desk, channel, proposed = instructed
    desk.handle(channel, Message("1", "/confirm"))
    wait_until(lambda: Instructions.get(1)["runs"])
    run_folder = Path(Instructions.get(1)["runs"][-1]["folder"])
    wait_until(lambda: Run.ended(run_folder) is not None)
    (run_folder / "folder").write_text(f"{tmp_path}\n")
    desk.handle(channel, Message("1", "and the small ones"))
    assert proposed[-1] == (tmp_path, ["request", "proposal", "amend"])


@pytest.mark.spec("INS-4")
def test_a_run_whose_folder_is_gone_says_so(instructed, tmp_path, monkeypatch):
    desk, channel, _ = instructed
    monkeypatch.setattr(Instructions, "working_folder", staticmethod(lambda number: str(tmp_path / "gone")))
    desk.handle(channel, Message("1", "more"))
    desk.handle(channel, Message("1", "/confirm"))
    wait_until(lambda: "Could not start" in channel.texts()[-1])
    assert Instructions.get(1)["runs"] == []


@pytest.mark.spec("INS-1")
def test_instructions_shows_each_last_runs_state(instructed, tmp_path):
    desk, channel, _ = instructed
    assert last_run_state(Instructions.get(1)) == "new"
    (run_folder := tmp_path / "run").mkdir()
    (run_folder / "state").write_text(json.dumps({"pid": os.getpid(), "began": began_at(os.getpid())}))
    Instructions.ran(1, run_folder, "1", {"line": "ls"})
    assert last_run_state(Instructions.get(1)) == "running"
    (run_folder / "state").write_text(json.dumps({"pid": 0, "began": ""}))
    assert last_run_state(Instructions.get(1)) == "unknown"
    (run_folder / "ended").write_text("2\n")
    assert last_run_state(Instructions.get(1)) == "exit 2"


@pytest.mark.spec("INS-6")
def test_a_live_run_with_the_paused_mark_is_paused(instructed, tmp_path):
    run_folder = finished_run(tmp_path, pid=os.getpid())
    (run_folder / "paused").write_text("")
    assert last_run_state(Instructions.get(1)) == "paused"
    (run_folder / "ended").write_text("0\n")
    assert last_run_state(Instructions.get(1)) == "exit 0"


@pytest.mark.spec("INS-6")
def test_jobs_without_live_runs_is_the_jobs_listing_alone(instructed, tmp_path):
    desk, channel, _ = instructed
    finished_run(tmp_path, ended=0)
    assert desk.answer(Message("1", "/jobs"), channel) == desk.by_table(channel, "1", ["jobs"])


@pytest.mark.spec("INS-6")
def test_jobs_lists_each_live_run_after_the_jobs(instructed, tmp_path):
    desk, channel, _ = instructed
    run_folder = finished_run(tmp_path, pid=os.getpid())
    listing = desk.by_table(channel, "1", ["jobs"])
    running = desk.answer(Message("1", "/jobs"), channel)
    (run_folder / "paused").write_text("")
    paused = desk.answer(Message("1", "/jobs"), channel)
    assert running.startswith(listing) and paused.startswith(listing)
    assert re.search(r"#1 list the big files running (\d+h )?(\d+m )?\d+s", running[len(listing) :])
    assert re.search(r"#1 list the big files paused (\d+h )?(\d+m )?\d+s", paused[len(listing) :])


@pytest.fixture
def signalled(monkeypatch):
    sent = []

    def signal_on(name, live):
        return staticmethod(lambda run_folder: sent.append((name, Path(run_folder).name)) or live)

    def live(answer):
        for name in ("stop", "pause", "go_on"):
            monkeypatch.setattr(Run, name, signal_on(name, answer))
        return sent

    return live


@pytest.mark.spec("INS-6")
@pytest.mark.parametrize(
    "command,signal,said",
    [
        ("/stop", "stop", "⏹ **Stopping** `du -sh .`"),
        ("/pause", "pause", "⏸ **Paused** `du -sh .` · `/resume` goes on"),
        ("/resume", "go_on", "▶️ **Going on** `du -sh .`"),
    ],
)
def test_inside_an_instruction_run_control_acts_on_its_last_run(
    instructed, tmp_path, signalled, command, signal, said
):
    desk, channel, _ = instructed
    finished_run(tmp_path, pid=os.getpid())
    sent = signalled(True)
    assert desk.answer(Message("1", command), channel) == said
    assert sent == [(signal, "run")]


@pytest.mark.spec("INS-6")
@pytest.mark.parametrize("command", ["/stop", "/pause"])
def test_stop_or_pause_of_a_run_not_live_says_it_has_ended(instructed, tmp_path, signalled, command):
    desk, channel, _ = instructed
    finished_run(tmp_path, ended=0)
    signalled(False)
    assert desk.answer(Message("1", command), channel) == "🤷 `du -sh .` has ended"


@pytest.mark.spec("INS-6")
@pytest.mark.parametrize("command", ["/stop", "/pause", "/resume"])
def test_run_control_inside_an_instruction_without_a_run_says_so(instructed, command):
    desk, channel, _ = instructed
    assert desk.answer(Message("1", command), channel) == f"🤷 **No run to {command[1:]}** in #1"


@pytest.mark.spec("INS-6")
def test_resume_of_a_run_not_live_offers_its_line_and_runs_it_on_confirm(
    instructed, tmp_path, signalled, monkeypatch
):
    desk, channel, _ = instructed
    finished_run(tmp_path, ended=1)
    signalled(False)
    started = []
    monkeypatch.setattr(
        Run,
        "start",
        staticmethod(lambda number, line, folder, touches: started.append(line) or tmp_path / "again"),
    )
    offered = desk.answer(Message("1", "/resume"), channel)
    assert (
        offered.startswith("🖥 **I think you meant to do it like this:**\n")
        and "du -sh ." in offered
        and not started
    )
    assert desk.questions.waiting(channel, "1").held["line"] == "du -sh ."
    desk.handle(channel, Message("1", "/confirm"))
    wait_until(lambda: started == ["du -sh ."])


@pytest.mark.spec("INS-6")
def test_pause_outside_an_instruction_says_it_works_inside_one(desk):
    desk, channel, _ = desk
    assert desk.answer(Message("1", "/pause"), channel) == PAUSE_OUTSIDE


def undoable_run(
    tmp_path, name, line, undo, restores=None, irreversible=False, lost_backups=False, pid=0, ended=0
):
    (run_folder := tmp_path / name).mkdir()
    began = began_at(pid) if pid else ""
    (run_folder / "state").write_text(json.dumps({"pid": pid, "began": began}))
    (run_folder / "output.log").write_text("")
    if ended is not None:
        (run_folder / "ended").write_text(f"{ended}\n")
    (run_folder / "backups").write_text(
        json.dumps({"restores": restores or {}, "irreversible": lost_backups})
    )
    proposed = {"line": line, "asked": "tidy", "undo": undo, "irreversible": irreversible}
    Instructions.ran(1, run_folder, "1", proposed)
    return run_folder


@pytest.fixture
def undoing(instructed, tmp_path, monkeypatch):
    restored, started = [], []
    monkeypatch.setattr(
        Run, "restore", staticmethod(lambda run_folder: restored.append(Path(run_folder).name))
    )
    monkeypatch.setattr(
        Run,
        "start",
        staticmethod(lambda number, line, folder, touches: started.append(line) or tmp_path / "undo-run"),
    )
    return instructed, restored, started


@pytest.mark.spec("INS-7")
def test_undo_outside_an_instruction_says_it_works_inside_one(desk):
    desk, channel, _ = desk
    assert desk.answer(Message("1", "/undo"), channel) == UNDO_OUTSIDE
    assert UNDO_OUTSIDE == "🛠 `/undo` works inside an instruction (`/instructions #N` enters one)"


@pytest.mark.spec("INS-7")
def test_undo_with_no_run_says_there_is_nothing_to_undo(instructed):
    desk, channel, _ = instructed
    assert desk.answer(Message("1", "/undo"), channel) == "🤷 **Nothing to undo** in #1"


@pytest.mark.spec("INS-7")
@pytest.mark.parametrize("irreversible,lost_backups", [(True, False), (False, True)])
def test_undo_of_an_irreversible_run_says_it_cant_be_undone(undoing, tmp_path, irreversible, lost_backups):
    (desk, channel, _), restored, started = undoing
    undo = CANT_BE_UNDONE if irreversible else "rm b"
    undoable_run(tmp_path, "run", "mv a b", undo, irreversible=irreversible, lost_backups=lost_backups)
    waiting = desk.questions.waiting(channel, "1")
    assert desk.answer(Message("1", "/undo"), channel) == "⚠️ `mv a b` can't be undone"
    assert desk.questions.waiting(channel, "1") is waiting and not restored


@pytest.mark.spec("INS-7")
def test_undo_of_a_run_the_model_cant_undo_previews_its_backups_with_no_undo_line(undoing, tmp_path):
    (desk, channel, _), restored, started = undoing
    undoable_run(tmp_path, "run", "mv a b", CANT_BE_UNDONE, {str(tmp_path / "a"): "backup/0"})
    preview = desk.answer(Message("1", "/undo"), channel)
    assert f"`{tmp_path / 'a'}`" in preview and "/confirm" in preview
    assert desk.questions.waiting(channel, "1").held["line"] == ""
    assert not restored and not started


@pytest.mark.spec("INS-7")
def test_undo_of_a_run_the_model_cant_undo_with_no_backups_has_nothing_to_undo(undoing, tmp_path):
    (desk, channel, _), restored, started = undoing
    undoable_run(tmp_path, "run", "mv a b", CANT_BE_UNDONE)
    waiting = desk.questions.waiting(channel, "1")
    assert desk.answer(Message("1", "/undo"), channel) == "🤷 **Nothing to undo** in #1"
    assert desk.questions.waiting(channel, "1") is waiting and not restored


@pytest.mark.spec("INS-7")
def test_undo_passes_a_newer_run_with_nothing_to_undo_and_previews_the_older_one(undoing, tmp_path):
    (desk, channel, _), restored, started = undoing
    undoable_run(tmp_path, "first", "touch a", "rm a")
    undoable_run(tmp_path, "second", "mv a b", CANT_BE_UNDONE)
    preview = desk.answer(Message("1", "/undo"), channel)
    assert "↩️ **Undo** `touch a`?" in preview
    assert desk.questions.waiting(channel, "1").held["line"] == "rm a"


@pytest.mark.spec("INS-7")
def test_undo_after_a_refused_irreversible_run_previews_the_older_one(undoing, tmp_path):
    (desk, channel, _), restored, started = undoing
    undoable_run(tmp_path, "first", "touch a", "rm a")
    undoable_run(tmp_path, "second", "mv a b", "rm b", lost_backups=True)
    assert desk.answer(Message("1", "/undo"), channel) == "⚠️ `mv a b` can't be undone"
    preview = desk.answer(Message("1", "/undo"), channel)
    assert "↩️ **Undo** `touch a`?" in preview
    assert desk.questions.waiting(channel, "1").held["line"] == "rm a"


@pytest.mark.spec("INS-7")
def test_undo_previews_the_backups_marking_overwritten_ones_and_the_undo_line_then_waits(undoing, tmp_path):
    (desk, channel, _), restored, started = undoing
    (kept := tmp_path / "kept.txt").write_text("same")
    (changed := tmp_path / "changed.txt").write_text("new")
    restores = {str(kept): "backup/0", str(changed): "backup/1"}
    run_folder = undoable_run(tmp_path, "run", "touch kept.txt changed.txt", "rm made", restores)
    since = (run_folder / "ended").stat().st_mtime
    os.utime(kept, (since - 100, since - 100))
    os.utime(changed, (since + 100, since + 100))
    preview = desk.answer(Message("1", "/undo"), channel)
    assert f"`{kept}`" in preview and f"`{kept}` (overwritten" not in preview
    assert f"`{changed}` (overwritten: changed since the run)" in preview
    assert "`rm made`" in preview and "/confirm" in preview
    assert not restored and not started
    assert desk.questions.waiting(channel, "1").held["line"] == "rm made"


@pytest.mark.spec("INS-7", "INS-2")
def test_a_plain_message_at_an_undo_preview_is_not_read_as_a_follow_up(undoing, tmp_path, monkeypatch):
    (desk, channel, _), restored, started = undoing
    read = follows_up_with(monkeypatch, "yes")
    undoable_run(tmp_path, "run", "touch made", "rm made")
    desk.answer(Message("1", "/undo"), channel)
    desk.handle(channel, Message("1", "sure, do that"))
    assert read == [] and not restored and not started


@pytest.mark.spec("INS-7")
def test_confirmed_undo_restores_marks_the_run_undone_and_starts_the_undo_line(undoing, tmp_path):
    (desk, channel, _), restored, started = undoing
    undoable_run(tmp_path, "run", "touch made", "rm made")
    desk.answer(Message("1", "/undo"), channel)
    desk.handle(channel, Message("1", "/confirm"))
    wait_until(lambda: Instructions.get(1)["runs"][-1]["line"] == "rm made")
    assert restored == ["run"] and started == ["rm made"]
    assert Instructions.get(1)["runs"][0]["undone"]


@pytest.mark.spec("INS-7")
def test_undo_is_a_stack_of_the_runs_not_undone_yet(undoing, tmp_path):
    (desk, channel, _), restored, started = undoing
    undoable_run(tmp_path, "first", "cp a b", "", {str(tmp_path / "b"): "backup/0"})
    undoable_run(tmp_path, "second", "cp c d", "", {str(tmp_path / "d"): "backup/0"})
    for line in ("cp c d", "cp a b"):
        desk.answer(Message("1", "/undo"), channel)
        desk.handle(channel, Message("1", "/confirm"))
        wait_until(lambda undone=f"↩️ **Undone** `{line}`": undone in "".join(channel.texts()[-1:]))
    assert restored == ["second", "first"] and not started
    assert desk.answer(Message("1", "/undo"), channel) == "🤷 **Nothing to undo** in #1"


@pytest.mark.spec("INS-7")
def test_a_further_undo_skips_the_undo_lines_run_and_reaches_the_older_run(undoing, tmp_path):
    (desk, channel, _), restored, started = undoing
    undoable_run(tmp_path, "first", "touch a", "rm a")
    undoable_run(tmp_path, "second", "touch b", "rm b")
    (undo_run := tmp_path / "undo-run").mkdir()
    (undo_run / "state").write_text(json.dumps({"pid": 0, "began": ""}))
    (undo_run / "ended").write_text("0\n")
    desk.answer(Message("1", "/undo"), channel)
    desk.handle(channel, Message("1", "/confirm"))
    wait_until(lambda: Instructions.get(1)["runs"][-1]["line"] == "rm b")
    preview = desk.answer(Message("1", "/undo"), channel)
    assert "↩️ **Undo** `touch a`?" in preview
    assert desk.questions.waiting(channel, "1").held["line"] == "rm a"


@pytest.mark.spec("INS-7")
def test_an_undo_with_no_undo_line_logs_no_empty_proposal(undoing, tmp_path):
    (desk, channel, _), restored, started = undoing
    undoable_run(tmp_path, "run", "cp a b", "", {str(tmp_path / "b"): "backup/0"})
    desk.answer(Message("1", "/undo"), channel)
    thread = Instructions.get(1)["thread"]
    assert {"said": "proposal", "text": ""} not in thread


@pytest.mark.spec("INS-7")
def test_an_undo_with_an_undo_line_logs_it_as_a_proposal(undoing, tmp_path):
    (desk, channel, _), restored, started = undoing
    undoable_run(tmp_path, "run", "touch made", "rm made")
    desk.answer(Message("1", "/undo"), channel)
    assert Instructions.get(1)["thread"][-1] == {"said": "proposal", "text": "rm made"}


@pytest.mark.spec("INS-7")
def test_undo_stops_a_live_run_first(undoing, tmp_path, signalled):
    (desk, channel, _), restored, started = undoing
    undoable_run(tmp_path, "run", "sleep 100", "rm made", pid=os.getpid(), ended=None)
    sent = signalled(True)
    preview = desk.answer(Message("1", "/undo"), channel)
    assert sent == [("stop", "run")] and "`rm made`" in preview


@pytest.mark.spec("INS-6")
def test_stop_and_resume_outside_an_instruction_act_on_jobs(instructed):
    desk, channel, _ = instructed
    desk.handle(channel, Message("1", "/leave"))
    assert desk.answer(Message("1", "/stop"), channel) == "💤 No job is running."
    assert desk.answer(Message("1", "/resume"), channel) == "🤷 No job is stopped (jobs lists them)."


@pytest.mark.spec("INS-1")
def test_instructions_lists_enters_by_number_and_an_unknown_one_is_an_error(instructed):
    desk, channel, _ = instructed
    desk.handle(channel, Message("1", "/leave"))
    assert channel.texts()[-1] == "🛠 **Left #1 list the big files**" and desk.inside == {}
    desk.handle(channel, Message("1", "/instructions"))
    assert "#1 list the big files" in channel.texts()[-1]
    desk.handle(channel, Message("1", "/instructions #1"))
    assert desk.inside["1"].number == 1
    desk.handle(channel, Message("1", "/instructions #7"))
    assert channel.texts()[-1] == "🛠 **No instruction #7** (`/instructions` lists them)"


@pytest.mark.spec("CNV-25")
def test_an_instruction_gone_is_left_instead_of_proposed(instructed, monkeypatch):
    desk, channel, proposed = instructed
    chatted = []
    monkeypatch.setattr(
        desk.talk, "answer", lambda channel, message, *rest, **options: chatted.append(message.text)
    )
    INSTRUCTIONS.delete(1)
    desk.handle(channel, Message("1", "only the big ones"))
    assert desk.inside == {} and len(proposed) == 1 and chatted == ["only the big ones"]


@pytest.mark.spec("CNV-25")
def test_the_channel_is_told_on_entering_and_leaving_a_reading(inside):
    desk, channel, _ = inside
    desk.handle(channel, Message("1", "/leave"))
    told = [(chat, reading) for kind, chat, _, reading in channel.log if kind == "inside"]
    assert told == [("1", InsideReading(((3, "Small Craft"),))), ("1", None)]


def answered_from_readings(channel, message, now, state, on_shown=None, **options):
    on_shown(channel.show(message.chat, None, state.answered_from_readings(message.text), done=True))


@pytest.mark.spec("CNV-25")
def test_each_answer_inside_offers_the_leave_button(inside, monkeypatch):
    desk, channel, _ = inside
    monkeypatch.setattr(desk.talk, "answer", answered_from_readings)
    desk.handle(channel, Message("1", "what is it"))
    assert channel.log[-1] == ("leave", "1", channel.newest["1"], "📕 Leave #3")


@pytest.mark.spec("CNV-25")
def test_a_reading_gone_is_left_and_the_channel_told(inside, monkeypatch):
    desk, channel, asked = inside
    monkeypatch.setattr(Shelf, "exists", staticmethod(lambda number: False))
    desk.handle(channel, Message("1", "hello"))
    assert asked == ["talk"] and desk.inside == {}
    assert ("inside", "1", None, None) in channel.log
    assert not [entry for entry in channel.log if entry[0] == "leave"]


@pytest.mark.spec("RDG-15")
def test_a_command_deleting_the_entered_reading_leaves_it_in_that_call(inside, monkeypatch):
    desk, channel, _ = inside
    gone = []
    monkeypatch.setattr(Shelf, "exists", staticmethod(lambda number: not gone))
    monkeypatch.setattr(desk, "answer", lambda message, channel: gone.append(3) or "Forgot #3")
    desk.handle(channel, Message("1", "/read forget #3"))
    assert channel.log[-1] == ("inside", "1", None, None) and desk.inside == {}


@pytest.mark.spec("RDG-15")
def test_confirming_the_forgetting_of_the_entered_reading_leaves_it(inside, monkeypatch):
    desk, channel, _ = inside
    confirmed = threading.Event()
    monkeypatch.setattr(
        desk, "tinker", lambda words: confirmed.wait(5) and desk.ran.append(words) or "✅ Forgot #3"
    )
    monkeypatch.setattr(
        Shelf, "exists", staticmethod(lambda number: ["read", "forget", "#3", "--yes"] not in desk.ran)
    )
    say(desk, channel, "/read forget #3")
    say(desk, channel, "/confirm")
    confirmed.set()
    wait_until(lambda: ("inside", "1", None, None) in channel.log and desk.inside == {})


@pytest.mark.spec("CNV-25")
def test_the_terminal_prompt_names_the_reading_while_inside(monkeypatch):
    monkeypatch.setattr("tinkerkit.chat.console.typed_here", lambda: True)
    channel = ConsoleChannel()
    plain = channel.prompt()
    channel.now_inside("console", InsideReading(((3, "Small Craft"),)))
    assert channel.prompt() == "📕 #3 Small Craft › "
    channel.now_inside("console", None)
    assert channel.prompt() == plain


@pytest.mark.spec("CNV-25")
def test_inside_several_readings_every_line_names_each_and_any_gone_leaves(monkeypatch):
    monkeypatch.setattr("tinkerkit.chat.console.typed_here", lambda: True)
    album = InsideReading(((1, "A"), (2, "B")))
    channel = ConsoleChannel()
    channel.now_inside("console", album)
    assert channel.prompt() == "📕 #1 A · #2 B › "
    assert "📕 **Inside #1 A · #2 B**: ask me about it" in album.entered_line("console")
    assert album.left_line() == "📕 **Left #1 A · #2 B**"
    assert album.env() == {"TINKER_INSIDE": "1 2"}
    assert album.leave_button() == "📕 Leave #1 #2"
    assert not album.gone(types.SimpleNamespace(exists=lambda number: True))
    assert album.gone(types.SimpleNamespace(exists=lambda number: number == 1))


@pytest.mark.spec("CNV-25")
def test_an_album_enters_every_reading_and_is_answered_from_all(inside, monkeypatch):
    desk, channel, asked = inside
    desk.handle(channel, Message("1", "/leave"))
    monkeypatch.setattr(Shelf, "entered", lambda self, words: [(3, "Small Craft"), (4, "Boats")])
    desk.handle(channel, Message("1", "/read a.png b.png"))
    assert desk.inside == {"1": InsideReading(((3, "Small Craft"), (4, "Boats")))}
    monkeypatch.setattr(desk.talk, "answer", answered_from_readings)
    desk.handle(channel, Message("1", "what is it"))
    assert asked[-1] == ((3, 4), "what is it")
    assert channel.log[-1] == ("leave", "1", channel.newest["1"], "📕 Leave #3 #4")


@pytest.mark.spec("CNV-25", "REM-12")
def test_an_answer_from_the_open_readings_keeps_no_episode_while_an_ordinary_answer_does(inside, monkeypatch):
    desk, channel, _ = inside
    monkeypatch.delattr(desk.talk, "answer")
    monkeypatch.setattr(Shelf, "opened", staticmethod(lambda numbers: f"open: {numbers}"))
    budgeted(monkeypatch, ["none"])
    say(desk, channel, "what is it")
    wait_until(lambda: "It is a boat." in "".join(channel.texts()[-1:]))
    assert Scratchpad.fresh() == []
    desk.handle(channel, Message("1", "/leave"))
    budgeted(monkeypatch, ["none", "plain answer"])
    say(desk, channel, "what is it")
    wait_until(lambda: "plain answer" in "".join(channel.texts()[-1:]))
    assert [episode["reply"] for episode in Scratchpad.fresh()] == ["plain answer"]


@pytest.mark.spec("CNV-25", "RDG-14")
def test_an_album_whose_downloaded_copies_are_removed_on_keeping_still_enters_every_reading(
    desk, tmp_path, monkeypatch
):
    desk, channel, _ = desk
    photos = [tmp_path / "photo-1.jpg", tmp_path / "photo-2.jpg"]
    for photo in photos:
        photo.write_bytes(b"jpg")
    kept = {
        number: {
            "number": number,
            "title": f"Photo {number}",
            "source": str(photo),
            "fingerprint": "",
            "chapters": [{}],
        }
        for number, photo in enumerate(photos, 1)
    }
    monkeypatch.setattr("tinkerkit.shelf.Readings", types.SimpleNamespace(all=lambda: kept, get=kept.get))
    keeping = lambda words, **options: [photo.unlink() for photo in photos] and "kept"
    monkeypatch.setattr(desk, "tinker", keeping)
    desk.handle(channel, Message("1", f"/read {photos[0]} {photos[1]}"))
    assert desk.inside == {"1": InsideReading(((1, "Photo 1"), (2, "Photo 2")))}


ENTERED = "💬 **Interview**: answer, /skip · /leave leaves it"


RUST_OPENING = "💭 I've been thinking: You mention Rust a lot. When do you write Rust? My guess: On weekdays."


EDITOR_OPENING = "💭 I've been thinking: You never named one. Which editor do you use? My guess: Helix."


def rust_question():
    return ask("When do you write Rust?", thought="You mention Rust a lot.", expected="On weekdays.")


def editor_question():
    return ask("Which editor do you use?", thought="You never named one.", expected="Helix.")


@pytest.fixture
def interviewing(desk):
    desk, channel, _ = desk
    rust_question()
    editor_question()
    desk.interview = Interview()
    asked = []
    desk.talk.answer = lambda channel, message, *rest, **options: asked.append("talk")
    desk.interviewed(channel, "1")
    return desk, channel, asked, channel.texts()[-1]


@pytest.mark.spec("CNV-25", "INT-1")
def test_entering_the_interview_says_how_to_leave_then_shows_the_next_question(interviewing):
    desk, channel, _, entered = interviewing
    assert entered == f"{ENTERED}\n\n{RUST_OPENING}"
    assert ("inside", "1", None, desk.inside["1"]) in channel.log
    assert desk.inside["1"].prompt() == "💬 interact › "


@pytest.mark.spec("INT-1")
def test_a_desk_opened_interviewing_shows_the_first_question_after_the_status(monkeypatch):
    terminal = colour_terminal(monkeypatch, 80)
    typing(monkeypatch)
    rust_question()
    desk = Desk([ConsoleChannel()], Path.cwd(), interview=Interview(), interviewing=True)
    monkeypatch.setattr(desk.talk, "warm", lambda: None)
    monkeypatch.setattr(desk, "apart", lambda work: work())
    desk.run()
    shown = terminal.getvalue()
    assert shown.index("idle") < shown.index("When do you write Rust?")
    assert desk.inside[ConsoleChannel.CHAT].prompt() == "💬 interact › "


@pytest.mark.spec("INT-1")
def test_a_desk_opened_interviewing_with_nothing_pending_says_so(monkeypatch):
    terminal = colour_terminal(monkeypatch, 80)
    typing(monkeypatch)
    desk = Desk([ConsoleChannel()], Path.cwd(), interview=Interview(), interviewing=True)
    monkeypatch.setattr(desk.talk, "warm", lambda: None)
    desk.run()
    assert "all I had on my mind" in terminal.getvalue() and desk.inside == {}


@pytest.mark.spec("INT-1", "CNV-3")
@pytest.mark.parametrize("text", ["/interact", "interact"])
def test_interact_enters_the_interview_and_shows_the_first_question(desk, text):
    desk, channel, _ = desk
    rust_question()
    desk.interview = Interview()
    desk.handle(channel, Message("1", text))
    assert channel.texts()[-1] == f"{ENTERED}\n\n{RUST_OPENING}"
    assert desk.inside["1"].prompt() == "💬 interact › "


@pytest.mark.spec("INT-1")
def test_the_first_interview_turn_offers_its_answer_buttons(desk):
    desk, channel, _ = desk
    rust_question()
    desk.interview = Interview()
    desk.handle(channel, Message("1", "/interact"))
    assert channel.log[-1] == ("answers", "1", channel.newest["1"], "")


@pytest.mark.spec("INT-1")
def test_each_later_interview_turn_offers_its_answer_buttons(interviewing):
    desk, channel, _, _ = interviewing
    desk.handle(channel, Message("1", "weekdays mostly"))
    assert channel.log[-1] == ("answers", "1", channel.newest["1"], "")
    desk.handle(channel, Message("1", "/skip"))
    assert channel.log[-1] == ("answers", "1", channel.newest["1"], "")


@pytest.mark.spec("INT-1")
def test_nothing_left_to_ask_offers_no_answer_buttons(interviewing):
    desk, channel, _, _ = interviewing
    for question in KeptQuestions().pending():
        KeptQuestions().answer(question["id"], "done")
    before = len(channel.log)
    desk.handle(channel, Message("1", "/skip"))
    assert not [entry for entry in channel.log[before:] if entry[0] == "answers"]


@pytest.mark.spec("CNV-25")
def test_entering_a_reading_offers_no_answer_buttons(inside):
    _, channel, _ = inside
    assert not [entry for entry in channel.log if entry[0] in ("answers", "leave")]


@pytest.mark.spec("CNV-25", "INT-1", "INT-2")
def test_interact_with_no_question_pending_and_no_quick_model_says_nothing_is_left(desk):
    desk, channel, _ = desk
    desk.interview = Interview()
    desk.handle(channel, Message("1", "/interact"))
    assert channel.texts()[-1] == ALL_FOR_NOW
    assert desk.inside == {}


@pytest.mark.spec("INT-3")
def test_inside_the_interview_a_plain_message_shows_the_same_question_again(interviewing):
    desk, channel, asked, _ = interviewing
    desk.handle(channel, Message("1", "weekdays mostly"))
    assert channel.texts()[-1] == f"{UNREADABLE}\n{RUST_OPENING}" and asked == []


@pytest.mark.spec("INT-3")
def test_inside_the_interview_an_answer_moves_to_the_next_question(interviewing, monkeypatch):
    desk, channel, asked, _ = interviewing
    reply = {
        "say": "Got it.",
        "confirm": [],
        "reject": [],
        "amend": [],
        "add": [],
        "question": None,
        "settled": True,
    }
    quick_model_replying(monkeypatch, lambda messages: json.dumps(reply))
    desk.handle(channel, Message("1", "weekdays mostly"))
    assert channel.texts()[-1] == f"Got it.\n\n{EDITOR_OPENING}" and asked == []
    assert KeptQuestions().all()[0]["answer"] == "weekdays mostly"


@pytest.mark.spec("INT-4")
def test_skip_inside_the_interview_shows_the_next_question(interviewing):
    desk, channel, _, _ = interviewing
    desk.handle(channel, Message("1", "/skip"))
    assert channel.texts()[-1] == EDITOR_OPENING
    assert KeptQuestions().next()["text"] == "Which editor do you use?"


@pytest.mark.spec("INT-1", "INT-4")
def test_skip_with_nothing_left_says_so_and_leaves_the_interview(interviewing):
    desk, channel, _, _ = interviewing
    for question in KeptQuestions().pending():
        KeptQuestions().answer(question["id"], "done")
    desk.handle(channel, Message("1", "/skip"))
    assert channel.texts()[-1] == ALL_FOR_NOW
    assert desk.inside == {} and channel.log[-1] == ("inside", "1", None, None)


@pytest.mark.spec("INT-4")
def test_skipping_every_question_leaves_the_interview_and_entering_again_opens_them(interviewing):
    desk, channel, _, _ = interviewing
    desk.handle(channel, Message("1", "/skip"))
    desk.handle(channel, Message("1", "/skip"))
    assert channel.texts()[-1] == ALL_FOR_NOW and desk.inside == {}
    desk.handle(channel, Message("1", "/interact"))
    assert channel.texts()[-1] == f"{ENTERED}\n\n{RUST_OPENING}"


@pytest.mark.spec("INT-4")
def test_inside_the_interview_another_command_still_runs(interviewing):
    desk, channel, _, _ = interviewing
    desk.handle(channel, Message("1", "/read list"))
    assert desk.ran[-1] == ["read", "list"] and desk.inside


@pytest.mark.spec("CNV-25")
def test_leave_leaves_the_interview(interviewing):
    desk, channel, asked, _ = interviewing
    desk.handle(channel, Message("1", "/leave"))
    assert channel.texts()[-1] == "💬 **Left the interview**" and desk.inside == {}
    desk.handle(channel, Message("1", "hello"))
    assert asked == ["talk"]


class SlowInterview(Interview):
    def __init__(self):
        super().__init__()
        self.turning, self.go_on = threading.Event(), threading.Event()

    def turn(self, chat, now=None, say=""):
        self.turning.set()
        self.go_on.wait(5)
        return super().turn(chat, now, say)


@pytest.mark.spec("CNV-25", "INT-1", "INT-2")
def test_leave_while_the_interview_works_out_its_first_question_leaves_at_once(desk):
    desk, channel, _ = desk
    rust_question()
    desk.interview = SlowInterview()
    entering = threading.Thread(target=desk.handle, args=(channel, Message("1", "/interact")))
    entering.start()
    assert desk.interview.turning.wait(5)
    desk.handle(channel, Message("1", "/leave"))
    assert channel.texts()[-1] == "💬 **Left the interview**" and desk.inside == {}
    desk.interview.go_on.set()
    entering.join(5)
    assert desk.inside == {} and channel.texts()[-1] == "💬 **Left the interview**"


def turns_apart(desk):
    threads = []

    def apart(work):
        threads.append(threading.Thread(target=work, daemon=True))
        threads[-1].start()

    desk.apart = apart
    return threads


def all_joined(threads):
    for thread in threads:
        thread.join(5)
    return not any(thread.is_alive() for thread in threads)


@pytest.mark.spec("INT-1")
def test_a_message_while_the_interview_works_out_a_turn_is_told_to_wait(interviewing):
    desk, channel, asked, _ = interviewing
    desk.interview = SlowInterview()
    desk.now_in(channel, "1", InsideInterview(desk.interview))
    threads = turns_apart(desk)
    desk.handle(channel, Message("1", "/skip"))
    assert desk.interview.turning.wait(5)
    desk.handle(channel, Message("1", "hello"))
    assert channel.texts()[-1] == STILL_THINKING and asked == []
    desk.interview.go_on.set()
    assert all_joined(threads)
    assert channel.texts().count(STILL_THINKING) == 1 and channel.texts()[-1] != STILL_THINKING


@pytest.mark.spec("INT-1")
def test_a_command_while_the_interview_works_out_a_turn_is_answered_at_once(interviewing):
    desk, channel, _, _ = interviewing
    desk.interview = SlowInterview()
    desk.now_in(channel, "1", InsideInterview(desk.interview))
    threads = turns_apart(desk)
    desk.handle(channel, Message("1", "/skip"))
    assert desk.interview.turning.wait(5)
    desk.handle(channel, Message("1", "/read list"))
    assert desk.ran[-1] == ["read", "list"]
    desk.interview.go_on.set()
    assert all_joined(threads)


@pytest.mark.spec("INT-1")
def test_a_turn_finished_after_leaving_the_interview_is_dropped(desk):
    desk, channel, _ = desk
    rust_question()
    desk.interview = SlowInterview()
    threads = turns_apart(desk)
    desk.handle(channel, Message("1", "/interact"))
    assert desk.interview.turning.wait(5)
    desk.handle(channel, Message("1", "/leave"))
    desk.interview.go_on.set()
    assert all_joined(threads)
    assert channel.texts()[-1] == "💬 **Left the interview**" and desk.inside == {}
    assert not any("When do you write Rust?" in text for text in channel.texts())


class FailingInterview(SlowInterview):
    def turn(self, chat, now=None, say=""):
        from tinkerkit.model.models import OllamaError

        self.turning.set()
        self.go_on.wait(5)
        raise OllamaError("runner failed\nwith details")


@pytest.mark.spec("INT-1")
def test_a_failed_interview_turn_says_so_and_leaves(desk):
    desk, channel, _ = desk
    rust_question()
    desk.interview = FailingInterview()
    desk.interview.go_on.set()
    threads = turns_apart(desk)
    desk.handle(channel, Message("1", "/interact"))
    assert all_joined(threads)
    assert channel.texts()[-1] == "⚠️ **The model did not answer:** runner failed with details"
    assert desk.inside == {} and desk.turning == {}


@pytest.mark.spec("INT-1")
def test_a_turn_failed_after_leaving_the_interview_says_nothing(desk):
    desk, channel, _ = desk
    rust_question()
    desk.interview = FailingInterview()
    threads = turns_apart(desk)
    desk.handle(channel, Message("1", "/interact"))
    assert desk.interview.turning.wait(5)
    desk.handle(channel, Message("1", "/leave"))
    desk.interview.go_on.set()
    assert all_joined(threads)
    assert channel.texts()[-1] == "💬 **Left the interview**" and desk.inside == {}
    assert not any("did not answer" in text for text in channel.texts())


@pytest.mark.spec("CNV-25")
def test_entering_the_interview_leaves_a_reading(inside):
    desk, channel, _ = inside
    editor_question()
    desk.interview = Interview()
    desk.interviewed(channel, "1")
    assert desk.inside["1"] == InsideInterview(desk.interview)


@pytest.mark.spec("CNV-25")
def test_entering_the_interview_takes_its_turn_once(inside, monkeypatch):
    desk, channel, _ = inside
    editor_question()
    desk.interview = Interview()
    turns = []
    taken = Interview.turn
    monkeypatch.setattr(Interview, "turn", lambda self, chat: turns.append(chat) or taken(self, chat))
    desk.interviewed(channel, "1")
    assert turns == ["1"] and "Which editor do you use?" in channel.texts()[-1]


@pytest.mark.spec("CNV-25")
def test_entering_a_reading_leaves_the_interview(interviewing, monkeypatch):
    desk, channel, _, _ = interviewing
    monkeypatch.setattr(Shelf, "entered", lambda self, words: [(3, "Small Craft")])
    monkeypatch.setattr(Shelf, "exists", staticmethod(lambda number: True))
    desk.handle(channel, Message("1", "/read book.pdf"))
    assert desk.inside == {"1": InsideReading(((3, "Small Craft"),))}


@pytest.mark.spec("INT-1")
def test_the_terminal_prompt_says_interact_inside_the_interview(monkeypatch):
    monkeypatch.setattr("tinkerkit.chat.console.typed_here", lambda: True)
    channel = ConsoleChannel()
    channel.now_inside("console", InsideInterview(NoInterview()))
    assert channel.prompt() == "💬 interact › "


def queued_job(home_store, number, title):
    put_job(home_store, number, title=title, state="running", pid=os.getpid(), arguments=title.split())
    Queue.place(number, lambda others: others + [number])


def dequeued(number):
    Queue.place(number, lambda others: [other for other in others if other != number])


@pytest.fixture
def in_job(desk, home_store, monkeypatch):
    desk, channel, _ = desk
    monkeypatch.setattr("tinkerkit.desk.PROGRESS_EDIT_SECONDS", 1000)
    queued_job(home_store, 4, "learn rust")
    asked = []
    desk.talk.answer = lambda channel, message, *rest, **options: asked.append("talk")
    desk.handle(channel, Message("1", "/jobs #4"))
    return desk, channel, asked


@pytest.mark.spec("CNV-25", "JOB-6")
def test_jobs_of_a_queued_job_enters_it_showing_its_view(in_job):
    desk, channel, _ = in_job
    assert desk.inside == {"1": InsideJob(4, "learn rust")}
    assert ("inside", "1", None, desk.inside["1"]) in channel.log
    shown = channel.texts()[-1]
    assert "#4 running learn rust" in shown and "`/leave` leaves it" in shown


@pytest.mark.spec("CNV-25")
def test_inside_a_job_plain_messages_and_commands_are_answered_as_outside(in_job):
    desk, channel, asked = in_job
    desk.handle(channel, Message("1", "hello"))
    desk.handle(channel, Message("1", "/read list"))
    assert asked == ["talk"] and desk.ran[-1] == ["read", "list"] and "1" in desk.inside


@pytest.mark.spec("CNV-25")
def test_leave_leaves_the_job(in_job):
    desk, channel, _ = in_job
    desk.handle(channel, Message("1", "/leave"))
    assert channel.texts()[-1] == "⚙️ **Left #4 learn rust**" and desk.inside == {}


@pytest.mark.spec("CNV-25", "JOB-6")
def test_jobs_of_a_job_not_in_the_queue_shows_its_view_once(desk, home_store):
    desk, channel, _ = desk
    put_job(home_store, 2, title="learn go", state="finished")
    desk.handle(channel, Message("1", "/jobs #2"))
    assert desk.inside == {} and "#2 finished learn go" in channel.texts()[-1]


@pytest.mark.spec("CNV-25")
def test_jobs_of_an_unknown_job_says_so(desk):
    desk, channel, _ = desk
    desk.handle(channel, Message("1", "/jobs #9"))
    assert desk.inside == {} and channel.texts()[-1].startswith("⚙️ **No job #9**")


@pytest.mark.spec("CNV-25")
def test_other_jobs_commands_run_as_before(desk):
    desk, channel, _ = desk
    desk.handle(channel, Message("1", "/jobs stopped"))
    assert desk.ran[-1] == ["jobs", "stopped"] and desk.inside == {}


@pytest.mark.spec("CNV-25")
def test_a_job_left_the_queue_is_left_on_the_next_message(in_job):
    desk, channel, asked = in_job
    dequeued(4)
    desk.handle(channel, Message("1", "hello"))
    assert desk.inside == {} and asked == ["talk"]


def following(desk, channel):
    return JobFollower(desk, channel, "1", desk.inside["1"], channel.newest["1"])


@pytest.mark.spec("CNV-25")
def test_entering_a_job_offers_its_leave_button(in_job):
    desk, channel, _ = in_job
    assert ("leave", "1", channel.newest["1"], "⚙️ Leave #4") in channel.log


@pytest.mark.spec("CNV-25", "JOB-6")
def test_a_followed_job_message_is_edited_when_its_view_changes(in_job, home_store):
    desk, channel, _ = in_job
    follower, entered = following(desk, channel), channel.newest["1"]
    before = len(channel.log)
    assert follower.step() and len(channel.log) == before
    printed(4, "reading the rust book")
    assert follower.step()
    edited = [entry for entry in channel.log[before:] if entry[0] == "edit"]
    assert [entry[2] for entry in edited] == [entered]
    assert "reading the rust book" in edited[0][3] and "`/leave` leaves it" in edited[0][3]
    assert channel.log[-1] == ("leave", "1", entered, "⚙️ Leave #4")


@pytest.mark.spec("CNV-25", "JOB-6")
def test_a_followed_job_leaving_the_queue_shows_how_it_ended_and_leaves(in_job, home_store):
    desk, channel, _ = in_job
    follower, sent = following(desk, channel), len([entry for entry in channel.log if entry[0] == "send"])
    put_job(home_store, 4, title="learn rust", state="finished")
    printed(4, "reading the rust book")
    exited(4, 0)
    dequeued(4)
    assert not follower.step()
    assert desk.inside == {} and ("inside", "1", None, None) in channel.log
    ended = channel.texts()[-1]
    assert "#4 finished learn rust" in ended and "reading the rust book" in ended
    assert "```\nIt ended with exit code 0." in ended
    assert len([entry for entry in channel.log if entry[0] == "send"]) == sent


@pytest.mark.spec("CNV-25", "JOB-6")
def test_a_followed_job_leaving_the_queue_without_an_exit_says_it_stopped(in_job, home_store):
    desk, channel, _ = in_job
    follower = following(desk, channel)
    put_job(home_store, 4, title="learn rust", state="stopped")
    dequeued(4)
    assert not follower.step()
    assert "```\nIt stopped before it ended." in channel.texts()[-1]


@pytest.mark.spec("CNV-25", "JOB-6")
def test_a_followed_job_leaving_the_queue_still_running_reads_ended(in_job, home_store):
    desk, channel, _ = in_job
    follower = following(desk, channel)
    exited(4, 1)
    dequeued(4)
    assert not follower.step()
    ended = channel.texts()[-1]
    assert "#4 ended learn rust" in ended and "running" not in ended
    assert "```\nIt ended with exit code 1." in ended


@pytest.mark.spec("CNV-25")
def test_a_followed_job_whose_record_is_gone_says_so(in_job, home_store):
    desk, channel, _ = in_job
    follower = following(desk, channel)
    jobs.JOBS.delete(4)
    assert follower.step()
    assert "#4 gone learn rust" in channel.texts()[-1]
    dequeued(4)
    assert not follower.step()
    assert "#4 gone learn rust" in channel.texts()[-1] and desk.inside == {}


@pytest.mark.spec("CNV-25")
def test_a_followed_job_stops_once_the_chat_left_it(in_job):
    desk, channel, _ = in_job
    follower = following(desk, channel)
    desk.handle(channel, Message("1", "/leave"))
    before = len(channel.log)
    assert not follower.step() and len(channel.log) == before


@pytest.mark.spec("CNV-25")
def test_a_followed_job_ending_after_the_chat_left_it_leaves_nothing_else(in_job, home_store):
    desk, channel, _ = in_job
    follower = following(desk, channel)
    dequeued(4)
    desk.handle(channel, Message("1", "/leave"))
    follower.end()
    assert desk.inside == {}
    assert [entry for entry in channel.log if entry[0] == "inside" and entry[3] is None] == [
        ("inside", "1", None, None)
    ]


@pytest.mark.spec("CNV-25")
def test_entering_a_job_leaves_a_reading(inside, home_store, monkeypatch):
    monkeypatch.setattr("tinkerkit.desk.PROGRESS_EDIT_SECONDS", 1000)
    desk, channel, _ = inside
    queued_job(home_store, 4, "learn rust")
    desk.handle(channel, Message("1", "/jobs #4"))
    assert desk.inside == {"1": InsideJob(4, "learn rust")}


@pytest.mark.spec("CNV-25")
def test_entering_the_interview_leaves_a_job(in_job):
    desk, channel, _ = in_job
    editor_question()
    desk.interview = Interview()
    desk.interviewed(channel, "1")
    assert desk.inside["1"] == InsideInterview(desk.interview)


@pytest.mark.spec("CNV-25")
def test_the_terminal_prompt_names_the_job_while_inside(monkeypatch):
    monkeypatch.setattr("tinkerkit.chat.console.typed_here", lambda: True)
    channel = ConsoleChannel()
    channel.now_inside("console", InsideJob(4, "learn rust"))
    assert channel.prompt() == "⚙️ #4 learn rust › "


@pytest.mark.spec("CNV-25")
def test_a_reading_kept_with_no_chapters_is_not_entered(desk, monkeypatch):
    desk, channel, _ = desk
    monkeypatch.setattr(Shelf, "entered", lambda self, words: [])
    desk.handle(channel, Message("1", "/read note.txt"))
    assert desk.inside == {} and "📕" not in channel.texts()[-1]


@pytest.mark.spec("RDG-15")
def test_the_reading_list_is_answered_at_once_in_a_chat(desk):
    desk, channel, _ = desk
    assert (
        desk.answer(Message("1", "read list"), channel) == "📚 **read list**\n```\noutput of read list\n```"
    )
    assert desk.answer(Message("1", "read show #2"), channel).startswith("📚 **read show #2**")
    assert desk.ran == [["read", "list"], ["read", "show", "#2"]]


@pytest.mark.spec("RDG-15")
def test_a_reading_is_renamed_at_once_and_forgotten_after_asking_in_a_chat(desk, monkeypatch):
    desk, channel, _ = desk
    monkeypatch.setattr(desk, "tinker", lambda words: desk.ran.append(words) or "✅ #1 Small Craft")
    assert desk.answer(Message("1", "/read rename #1 Small Craft"), channel).startswith(
        "⚙️ **read rename #1 Small Craft**"
    )
    assert desk.answer(Message("1", "/read forget #1"), channel) is None
    assert "👉 `/confirm` to delete it" in channel.texts()[-1]
    say(desk, channel, "/confirm")
    wait_until(lambda: ["read", "forget", "#1", "--yes"] in desk.ran)


@pytest.mark.spec("SET-11")
def test_a_reply_naming_the_next_page_offers_it(desk, monkeypatch):
    desk, channel, _ = desk
    monkeypatch.setattr(desk, "answer", lambda message, channel: "#3 a\nPage 1 of 2: tinker jobs 2 for more.")
    desk.handle(channel, Message("1", "/jobs"))
    assert channel.log[-1] == ("next", "1", channel.newest["1"], "jobs 2")
    monkeypatch.setattr(desk, "answer", lambda message, channel: "#1 a\nPage 2 of 2.")
    desk.handle(channel, Message("1", "/jobs 2"))
    assert all(kind != "next" or shown != channel.newest["1"] for kind, _, shown, _ in channel.log)


@pytest.mark.spec("SET-11")
def test_a_listed_page_of_tinker_output_offers_the_next_page_and_keeps_its_lines(desk, monkeypatch):
    desk, channel, _ = desk
    rows = "".join(f"📘 #{number:<3} Lighthouse Keeping    3 days ago\n" for number in range(12, 2, -1))
    output = rows + "👉 Page 1 of 2: tinker read list 2 for more.\n"
    monkeypatch.delattr(desk, "tinker")
    monkeypatch.setattr(
        desk, "run_tinker", lambda arguments, timeout, env: subprocess.CompletedProcess([], 0, output, "")
    )
    desk.handle(channel, Message("1", "/read list"))
    assert channel.log[-1] == ("next", "1", channel.newest["1"], "read list 2")
    assert " | " not in channel.log[-2][3]


@pytest.mark.spec("SET-11")
def test_a_reply_told_after_a_question_also_offers_the_next_page(desk, monkeypatch):
    desk, channel, _ = desk
    monkeypatch.setattr(desk, "answer", lambda message, channel: "#3 a\nPage 1 of 2: tinker jobs 2 for more.")
    monkeypatch.setattr(desk, "told", lambda channel, message, reply, asked: reply)
    desk.handle(channel, Message("1", "/jobs"), asked=[])
    assert channel.log[-1] == ("next", "1", channel.newest["1"], "jobs 2")


@pytest.mark.spec("SET-11")
def test_history_pages_end_with_the_shared_next_page_line(monkeypatch):
    monkeypatch.setattr(
        desk_module.Ledger,
        "page",
        lambda page: ([{"number": 1, "time": "2026-11-12 10:00", "text": "hi"}], 3),
    )
    assert next_page_words(desk_module.history_text(["2"])) == "history 3"
    assert next_page_words(desk_module.history_text(["3"])) is None


@pytest.mark.spec("SET-11")
def test_history_past_the_last_page_heads_the_last_page(monkeypatch):
    monkeypatch.setattr(
        desk_module.Ledger,
        "page",
        lambda page: ([{"number": 21, "time": "2026-11-12 10:00", "text": "hi"}], 3),
    )
    text = desk_module.history_text(["5"])
    assert "page 3 of 3" in text
    assert next_page_words(text) is None


@pytest.mark.spec("ARCH-2")
def test_the_enabled_chats_come_from_the_chat_channels_module(monkeypatch):
    enabled = object()
    monkeypatch.setattr(channels.Channels, "enabled", staticmethod(lambda: enabled))
    assert desk_module.chat_channels() is enabled


def timing_out(desk, monkeypatch):
    timeouts = []

    def run_tinker(arguments, timeout, env=None):
        timeouts.append(timeout)
        raise subprocess.TimeoutExpired(arguments, timeout)

    monkeypatch.delattr(desk, "tinker")
    monkeypatch.setattr(desk, "run_tinker", run_tinker)
    return timeouts


@pytest.mark.spec("CNV-9")
def test_a_timed_out_read_says_so_enters_nothing_and_the_chat_keeps_listening(desk, monkeypatch):
    desk, channel, _ = desk
    timeouts = timing_out(desk, monkeypatch)
    entered = []
    monkeypatch.setattr(Shelf, "entered", lambda self, words: entered.append(words) or [(3, "Boat")])
    desk.handle(channel, Message("1", "/read x.jpg"))
    assert "⏱ /read x.jpg took over 600 s and was stopped" in "".join(channel.texts())
    assert timeouts == [600]
    assert entered == []
    assert "1" not in desk.inside
    desk.handle(channel, Message("1", "/knowledge"))
    assert "⏱ /knowledge took over 120 s and was stopped" in "".join(channel.texts())
    assert timeouts == [600, 120]


@pytest.mark.spec("SET-1")
def test_a_direct_tinker_run_shares_the_home(tinker_home, monkeypatch):
    ran = []
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda command, **options: (
            ran.append(options["env"]) or subprocess.CompletedProcess(command, 0, "", "")
        ),
    )
    monkeypatch.delenv("TINKER_HOME")
    Desk.run_tinker(types.SimpleNamespace(root=tinker_home), ["status"], 5)
    desk_module.help_text()
    assert [env["TINKER_HOME"] for env in ran] == [str(tinker_home)] * 2
    assert all(env["NO_COLOR"] == "1" for env in ran)


def test_help_text_does_not_pass_on_the_runner_job(tinker_home, monkeypatch):
    ran = []
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda command, **options: (
            ran.append(options["env"]) or subprocess.CompletedProcess(command, 0, "", "")
        ),
    )
    monkeypatch.setenv("TINKER_RUNNER_JOB", "7")
    desk_module.help_text()
    assert "TINKER_RUNNER_JOB" not in ran[0]


@pytest.fixture
def talking(desk, measured_model, fake_ollama):
    desk, channel, _ = desk
    return desk, channel, fake_ollama


FOURTH = "what went on in the fourth one #4"


def pattern_of(text):
    return " ".join(mask(text, {}).words)


def proposed_by_the_model(desk, channel, fake_ollama, command, line):
    fake_ollama.reply(command).reply(line)
    shown = len(channel.texts())
    say(desk, channel, FOURTH)
    wait_until(lambda: len(channel.texts()) > shown and channel.texts()[-1].startswith("I think you mean"))


def amended_by_the_model(desk, channel, fake_ollama, text, command, line):
    fake_ollama.reply(command).reply(line)
    shown = len(channel.texts())
    say(desk, channel, text)
    wait_until(lambda: len(channel.texts()) > shown + 1 and channel.log[-1][0] == "yes_no")


def amended_into_a_glance(desk, channel, fake_ollama):
    proposed_by_the_model(desk, channel, fake_ollama, "/resume", "/resume #4")
    asked = sum(entry[0] == "yes_no" for entry in channel.log)
    fake_ollama.reply("/log").reply("/log #4").reply("told")
    say(desk, channel, "no, its log")
    wait_until(lambda: "told" in channel.texts())
    return asked


@pytest.mark.spec("RTE-6")
def test_an_amended_glance_runs_at_once_with_no_yes_or_no(talking):
    desk, channel, fake_ollama = talking
    assert desk_module.quiet_line("/log #4")
    asked = amended_into_a_glance(desk, channel, fake_ollama)
    assert desk.ran == [["log", "#4"]]
    assert sum(entry[0] == "yes_no" for entry in channel.log) == asked


@pytest.mark.spec("RTE-6", "RTE-7")
def test_a_later_message_is_the_quiet_yes_of_an_amended_glance_under_the_original_pattern(
    talking, monkeypatch
):
    desk, channel, fake_ollama = talking
    amended_into_a_glance(desk, channel, fake_ollama)
    monkeypatch.setattr(desk.talk, "answer", lambda *args, **kwargs: None)
    say(desk, channel, "thanks")
    [added] = model_routes()
    assert (added["line"], added["pattern"]) == ("/log JOB", pattern_of(FOURTH))


@pytest.mark.spec("RTE-6")
def test_a_yes_to_an_amended_proposal_learns_the_original_messages_pattern(talking):
    desk, channel, fake_ollama = talking
    proposed_by_the_model(desk, channel, fake_ollama, "/stop", "/stop #4")
    amended_by_the_model(desk, channel, fake_ollama, "no, resume it", "/resume", "/resume #4")
    say(desk, channel, "/confirm")
    wait_until(lambda: model_routes())
    [added] = model_routes()
    assert added["pattern"] == pattern_of(FOURTH)


@pytest.mark.spec("RTE-7")
def test_a_reply_the_model_failed_to_give_teaches_no_route(talking, monkeypatch):
    from tinkerkit.model.models import OllamaError

    desk, channel, fake_ollama = talking
    fake_ollama.reply(OllamaError("runner failed"))
    say(desk, channel, "how is the weather today")
    wait_until(lambda: any("did not answer" in text for text in channel.texts()))
    monkeypatch.setattr(desk.talk, "answer", lambda *args, **kwargs: None)
    say(desk, channel, "thanks")
    assert model_routes() == []


@pytest.mark.spec("RTE-7")
def test_a_confirmed_route_answered_in_words_counts_a_use(talking):
    desk, channel, fake_ollama = talking
    learned_route(pattern_of("how is the weather today"), "none", confirmed=True)
    fake_ollama.reply("Sunny.")
    say(desk, channel, "how is the weather today")
    wait_until(lambda: any("Sunny." in text for text in channel.texts()))
    [route] = model_routes()
    assert route["uses"] == 1


@pytest.mark.spec("REM-1", "RTE-7")
def test_a_confirmed_routes_line_keeps_one_chat_episode_with_the_persons_words(talking):
    desk, channel, fake_ollama = talking
    route = learned_route(pattern_of("which projects are there"), "/runs", confirmed=True)
    say(desk, channel, "which projects are there")
    [episode] = Home.store().items(Scratchpad.EPISODES).values()
    sent = channel.texts()[-1]
    assert fake_ollama.calls == []
    assert episode["message"] == "which projects are there" and episode["routed"] == ["/runs"]
    assert episode["route"] == route["id"] and episode["reply"] and episode["reply"] in sent
    assert episode["status"] == "answered"
    assert [kept.episode_id for kept in desk.episodes.since_heard["1"]] == [episode["id"]]
    [used] = model_routes()
    assert used["uses"] == 1


def exiting_nonzero(desk, monkeypatch):
    failed = subprocess.CompletedProcess([], 1, "", "boom")
    monkeypatch.setattr(desk, "run_tinker", lambda arguments, timeout, env=None: failed)
    monkeypatch.setattr(desk, "tinker", Desk.tinker.__get__(desk))


@pytest.mark.spec("RTE-7")
def test_a_candidate_routes_line_that_exits_nonzero_retires_it(talking, monkeypatch):
    desk, channel, _ = talking
    route = learned_route(pattern_of(FOURTH), "/log JOB")
    exiting_nonzero(desk, monkeypatch)
    routing_to(desk, monkeypatch, "/log #4", route)
    monkeypatch.setattr(desk.talk, "told", lambda channel, chat, asked, line, reply: reply)
    say(desk, channel, FOURTH)
    wait_until(lambda: any("boom" in text for text in channel.texts()))
    assert stored_route(route["id"])["status"] == "retired"
    assert "1" not in desk.feedback.last


@pytest.mark.spec("REM-1", "RTE-7")
def test_a_model_line_that_exits_nonzero_fails_its_episode_and_gives_no_quiet_yes(talking, monkeypatch):
    desk, channel, fake_ollama = talking
    exiting_nonzero(desk, monkeypatch)
    fake_ollama.reply("/log").reply("/log #4").reply("told")
    say(desk, channel, FOURTH)
    wait_until(lambda: "told" in channel.texts())
    [episode] = Home.store().items(Scratchpad.EPISODES).values()
    assert episode["status"] == "failed"
    monkeypatch.setattr(desk.talk, "answer", lambda *args, **kwargs: None)
    say(desk, channel, "thanks")
    assert model_routes() == []


@pytest.mark.spec("REM-1", "RTE-7")
def test_a_confirmed_routes_line_that_exits_nonzero_fails_its_episode_and_keeps_the_route(
    talking, monkeypatch
):
    desk, channel, _ = talking
    route = learned_route(pattern_of("which projects are there"), "/runs", confirmed=True)
    exiting_nonzero(desk, monkeypatch)
    say(desk, channel, "which projects are there")
    [episode] = Home.store().items(Scratchpad.EPISODES).values()
    assert episode["status"] == "failed"
    assert stored_route(route["id"])["status"] == "confirmed"


@pytest.mark.spec("REM-1")
def test_a_typed_command_keeps_no_chat_episode(talking):
    desk, channel, _ = talking
    say(desk, channel, "/runs")
    assert Home.store().items(Scratchpad.EPISODES) == {}


WEATHER = "how is the weather today"


def answered_then(desk, channel, fake_ollama, monkeypatch, then):
    learned_route(pattern_of(WEATHER), "none", confirmed=True)
    fake_ollama.reply("Sunny.")
    say(desk, channel, WEATHER)
    wait_until(lambda: any("Sunny." in text for text in channel.texts()))
    monkeypatch.setattr(desk.talk, "answer", lambda *args, **kwargs: None)
    say(desk, channel, then)
    return episode_statuses()


def episode_statuses():
    episodes = sorted(
        Home.store().items(Scratchpad.EPISODES).values(), key=lambda episode: int(episode["id"][1:])
    )
    return [episode.get("status") for episode in episodes]


@pytest.mark.spec("REM-1", "RTE-7")
def test_a_correction_soon_after_a_chat_answer_fails_its_episode(talking, monkeypatch):
    desk, channel, fake_ollama = talking
    assert answered_then(desk, channel, fake_ollama, monkeypatch, "no, I meant tomorrow") == ["failed"]


@pytest.mark.spec("REM-1", "RTE-4")
def test_a_repeat_soon_after_a_chat_answer_fails_its_episode(talking, monkeypatch):
    desk, channel, fake_ollama = talking
    assert answered_then(desk, channel, fake_ollama, monkeypatch, "How is the weather today?") == ["failed"]


@pytest.mark.spec("REM-1")
def test_a_correction_after_the_correction_time_leaves_the_chat_episode(talking, monkeypatch):
    desk, channel, fake_ollama = talking
    monkeypatch.setattr("tinkerkit.memory.routes.ROUTE_CORRECTION_SECONDS", -1)
    assert answered_then(desk, channel, fake_ollama, monkeypatch, "no, I meant tomorrow") == ["answered"]


@pytest.mark.spec("RTE-6", "RTE-7")
def test_a_glance_learned_from_a_correction_is_proposed_and_a_no_retires_it(talking):
    desk, channel, fake_ollama = talking
    learned_route(pattern_of("hi"), "none", confirmed=True)
    fake_ollama.reply("Hello!")
    say(desk, channel, "hi")
    wait_until(lambda: any("Hello!" in text for text in channel.texts()))
    say(desk, channel, "/memory")
    ran = list(desk.ran)
    say(desk, channel, "hi")
    wait_until(lambda: "Shall I?" in channel.texts()[-1])
    assert channel.texts()[-1].startswith("I think you mean memory") and desk.ran == ran
    say(desk, channel, "/cancel")
    assert Routes().find(pattern_of("hi")) is None


def answered_twice(desk, channel, fake_ollama, then):
    learned_route(pattern_of(WEATHER), "none", confirmed=True)
    learned_route(pattern_of(then), "none", confirmed=True)
    fake_ollama.reply("Sunny.")
    say(desk, channel, WEATHER)
    wait_until(lambda: any("Sunny." in text for text in channel.texts()))
    fake_ollama.reply("Rainy.", times=2)
    say(desk, channel, then)
    wait_until(lambda: any("Rainy." in text for text in channel.texts()))
    wait_until(lambda: newest_episode()["message"] == then)
    return newest_episode()


@pytest.mark.spec("REM-1", "RTE-7")
def test_a_chat_episode_that_corrects_the_last_keeps_its_message(talking):
    desk, channel, fake_ollama = talking
    assert answered_twice(desk, channel, fake_ollama, "no, I meant tomorrow")["corrects"] == WEATHER


@pytest.mark.spec("REM-1")
def test_a_chat_episode_that_corrects_nothing_keeps_it_empty(talking):
    desk, channel, fake_ollama = talking
    assert answered_twice(desk, channel, fake_ollama, "tell me a joke")["corrects"] == ""


@pytest.mark.spec("REM-1")
def test_an_unrelated_message_after_a_chat_answer_leaves_its_episode(talking, monkeypatch):
    desk, channel, fake_ollama = talking
    assert answered_then(desk, channel, fake_ollama, monkeypatch, "thanks") == ["answered"]


@pytest.mark.spec("REM-1", "RTE-6")
def test_a_yes_to_a_routed_proposal_leaves_its_chat_episode(talking):
    desk, channel, fake_ollama = talking
    proposed_by_the_model(desk, channel, fake_ollama, "/resume", "/resume #4")
    say(desk, channel, "/confirm")
    wait_until(lambda: len(model_routes()) == 1)
    assert episode_statuses() == ["answered"]


@pytest.mark.spec("REM-1", "RTE-6")
def test_a_no_to_a_routed_proposal_fails_its_chat_episode(talking):
    desk, channel, fake_ollama = talking
    proposed_by_the_model(desk, channel, fake_ollama, "/resume", "/resume #4")
    say(desk, channel, "/cancel")
    assert episode_statuses() == ["failed"]


@pytest.mark.spec("REM-1", "RTE-6")
def test_an_amend_to_a_routed_proposal_fails_its_chat_episode(talking):
    desk, channel, fake_ollama = talking
    proposed_by_the_model(desk, channel, fake_ollama, "/stop", "/stop #4")
    amended_by_the_model(desk, channel, fake_ollama, "no, resume it", "/resume", "/resume #4")
    assert episode_statuses()[0] == "failed"


def routed_instruction_proposed(desk, channel, fake_ollama, proposal):
    fake_ollama.reply("/instruct").reply(proposal)
    shown = len(channel.texts())
    say(desk, channel, "list the big files")
    wait_until(lambda: any("Am I right" in text for text in channel.texts()[shown:]))


@pytest.mark.spec("REM-1")
def test_a_routed_instruction_keeps_one_chat_episode(talking):
    desk, channel, fake_ollama = talking
    routed_instruction_proposed(desk, channel, fake_ollama, '{"line": "du -sh .", "does": "sizes"}')
    (episode,) = Home.store().items(Scratchpad.EPISODES).values()
    assert episode["message"] == "list the big files"
    assert [line.split()[0] for line in episode["routed"]] == ["/instruct"]


@pytest.mark.spec("REM-1", "CNV-18")
def test_a_routed_instruction_left_at_its_first_proposal_fails_its_chat_episode(talking):
    desk, channel, fake_ollama = talking
    routed_instruction_proposed(desk, channel, fake_ollama, '{"line": "du -sh .", "does": "sizes"}')
    say(desk, channel, "/cancel")
    assert "1" not in desk.inside
    assert episode_statuses() == ["failed"]


@pytest.mark.spec("REM-1", "INS-2")
def test_a_routed_instruction_whose_proposal_finds_no_command_fails_its_chat_episode(talking):
    desk, channel, fake_ollama = talking
    fake_ollama.reply("/instruct").reply('{"line": "", "does": ""}')
    say(desk, channel, "list the big files")
    wait_until(lambda: any("No command found" in text for text in channel.texts()))
    wait_until(lambda: episode_statuses() == ["failed"])


def routed_instruction_found_no_command(desk, channel, fake_ollama):
    fake_ollama.reply("/instruct").reply('{"line": "", "does": ""}')
    say(desk, channel, "list the big files")
    wait_until(lambda: "🛠 **Left #1 list the big files**" in channel.texts())


@pytest.mark.spec("CNV-18", "INS-2", "RTE-7")
def test_a_routed_instruction_whose_proposal_finds_no_command_leaves_it_with_a_no_for_the_route(talking):
    desk, channel, fake_ollama = talking
    routed_instruction_found_no_command(desk, channel, fake_ollama)
    assert "1" not in desk.inside
    assert "1" not in desk.feedback.last
    assert any("No command found" in text for text in channel.texts())


@pytest.mark.spec("CNV-18", "INS-2")
def test_a_message_after_a_routed_instruction_found_no_command_is_routed_again(talking):
    desk, channel, fake_ollama = talking
    routed_instruction_found_no_command(desk, channel, fake_ollama)
    routed_instruction_proposed(desk, channel, fake_ollama, '{"line": "du -sh .", "does": "sizes"}')
    assert desk.inside["1"].number == 2


@pytest.mark.spec("CNV-18", "INS-2")
def test_a_typed_instruction_whose_proposal_finds_no_command_stays_inside(talking):
    desk, channel, fake_ollama = talking
    fake_ollama.reply('{"line": "", "does": ""}')
    say(desk, channel, "/instruct list the big files")
    wait_until(lambda: episode_statuses() == ["failed"])
    assert isinstance(desk.inside["1"], InsideInstruction)
    assert "🛠 **Left #1 list the big files**" not in channel.texts()


@pytest.mark.spec("REM-1", "INS-4")
def test_a_routed_instruction_whose_line_could_not_start_fails_its_chat_episode(
    talking, tmp_path, monkeypatch
):
    desk, channel, fake_ollama = talking
    monkeypatch.setattr(Instructions, "working_folder", staticmethod(lambda number: str(tmp_path / "gone")))
    routed_instruction_proposed(desk, channel, fake_ollama, '{"line": "du -sh .", "does": "sizes"}')
    say(desk, channel, "/confirm")
    wait_until(lambda: any("Could not start" in text for text in channel.texts()))
    wait_until(lambda: episode_statuses() == ["failed"])


def typed_instruction_proposed(desk, channel, fake_ollama, proposal):
    fake_ollama.reply(proposal)
    say(desk, channel, "/instruct list the big files")
    wait_until(lambda: any("Am I right" in text for text in channel.texts()) and len(episode_statuses()) == 1)


@pytest.mark.spec("REM-1", "CNV-18")
def test_a_typed_instruction_cancelled_at_its_first_proposal_fails_its_chat_episode(talking):
    desk, channel, fake_ollama = talking
    typed_instruction_proposed(desk, channel, fake_ollama, '{"line": "du -sh .", "does": "sizes"}')
    say(desk, channel, "/cancel")
    wait_until(lambda: episode_statuses() == ["failed"])


@pytest.mark.spec("REM-1", "CNV-18")
def test_a_typed_instruction_left_at_its_first_proposal_fails_its_chat_episode(talking):
    desk, channel, fake_ollama = talking
    typed_instruction_proposed(desk, channel, fake_ollama, '{"line": "du -sh .", "does": "sizes"}')
    say(desk, channel, "/leave")
    wait_until(lambda: episode_statuses() == ["failed"])
    assert "1" not in desk.inside


@pytest.mark.spec("REM-1", "INS-2")
def test_a_typed_instruction_whose_proposal_finds_no_command_fails_its_chat_episode(talking):
    desk, channel, fake_ollama = talking
    fake_ollama.reply('{"line": "", "does": ""}')
    say(desk, channel, "/instruct list the big files")
    wait_until(lambda: any("No command found" in text for text in channel.texts()))
    wait_until(lambda: episode_statuses() == ["failed"])


@pytest.mark.spec("REM-1", "INS-4")
def test_a_typed_instruction_whose_line_could_not_start_fails_its_chat_episode(
    talking, tmp_path, monkeypatch
):
    desk, channel, fake_ollama = talking
    monkeypatch.setattr(Instructions, "working_folder", staticmethod(lambda number: str(tmp_path / "gone")))
    typed_instruction_proposed(desk, channel, fake_ollama, '{"line": "du -sh .", "does": "sizes"}')
    say(desk, channel, "/confirm")
    wait_until(lambda: any("Could not start" in text for text in channel.texts()))
    wait_until(lambda: episode_statuses() == ["failed"])


@pytest.mark.spec("REM-1", "INS-1")
def test_a_typed_instruction_whose_confirmed_line_starts_keeps_its_chat_episode(talking):
    desk, channel, fake_ollama = talking
    typed_instruction_proposed(desk, channel, fake_ollama, '{"line": "du -sh .", "does": "sizes"}')
    say(desk, channel, "/confirm")
    wait_until(lambda: Instructions.get(1)["runs"])
    assert episode_statuses() == ["answered"]


@pytest.mark.spec("DRM-3", "INS-4")
def test_a_typed_instruction_keeps_its_chat_episode_marked_as_an_instruction(talking):
    desk, channel, fake_ollama = talking
    typed_instruction_proposed(desk, channel, fake_ollama, '{"line": "du -sh .", "does": "sizes"}')
    (episode,) = Home.store().items(Scratchpad.EPISODES).values()
    assert episode["instruction"] is True


def confirmed_line_ended(desk, channel, monkeypatch, tmp_path, code, output=None):
    asked = len(episode_statuses())
    confirmed_line_ran(desk, channel, monkeypatch, tmp_path, code, output)
    desk.say_run_endings()
    return episode_statuses()[:asked]


def confirmed_line_ran(desk, channel, monkeypatch, tmp_path, code, output=None):
    (run_folder := tmp_path / "run").mkdir()
    (run_folder / "state").write_text(json.dumps({"pid": 0, "began": ""}))
    (run_folder / "output.log").write_text(
        output if output is not None else "du: no such file" if code else "4.0K\t."
    )
    (run_folder / "ended").write_text(f"{code}\n")
    monkeypatch.setattr(Run, "start", staticmethod(lambda *args, **kwargs: run_folder))
    say(desk, channel, "/confirm")
    wait_until(lambda: Instructions.get(1)["runs"])


@pytest.mark.spec("REM-1", "INS-5")
@pytest.mark.parametrize("output", ["du: big: No such file or directory\n", ""])
def test_a_typed_instruction_whose_line_exits_0_but_fails_fails_its_chat_episode(
    talking, tmp_path, monkeypatch, output
):
    desk, channel, fake_ollama = talking
    typed_instruction_proposed(desk, channel, fake_ollama, '{"line": "du -sh .", "does": "sizes"}')
    assert confirmed_line_ended(desk, channel, monkeypatch, tmp_path, 0, output) == ["failed"]


@pytest.mark.spec("REM-1", "INS-5")
def test_a_typed_instruction_whose_line_exits_nonzero_fails_its_chat_episode(talking, tmp_path, monkeypatch):
    desk, channel, fake_ollama = talking
    typed_instruction_proposed(desk, channel, fake_ollama, '{"line": "du -sh .", "does": "sizes"}')
    assert confirmed_line_ended(desk, channel, monkeypatch, tmp_path, 1) == ["failed"]


@pytest.mark.spec("REM-1", "INS-5")
def test_a_typed_instruction_whose_line_exits_zero_keeps_its_chat_episode(talking, tmp_path, monkeypatch):
    desk, channel, fake_ollama = talking
    typed_instruction_proposed(desk, channel, fake_ollama, '{"line": "du -sh .", "does": "sizes"}')
    assert confirmed_line_ended(desk, channel, monkeypatch, tmp_path, 0) == ["answered"]


@pytest.mark.spec("REM-1", "INS-5")
def test_a_routed_instruction_whose_line_exits_nonzero_fails_its_chat_episode(talking, tmp_path, monkeypatch):
    desk, channel, fake_ollama = talking
    routed_instruction_proposed(desk, channel, fake_ollama, '{"line": "du -sh .", "does": "sizes"}')
    assert confirmed_line_ended(desk, channel, monkeypatch, tmp_path, 1) == ["failed"]


@pytest.mark.spec("RTE-7", "INS-5")
@pytest.mark.parametrize(("pattern", "line"), [("show jobs", "/jobs"), ("tidy up", "/instruct tidy up")])
def test_a_routed_instruction_failing_after_a_newer_route_keeps_the_newer_candidate(
    talking, tmp_path, monkeypatch, pattern, line
):
    desk, channel, fake_ollama = talking
    routed_instruction_proposed(desk, channel, fake_ollama, '{"line": "du -sh .", "does": "sizes"}')
    confirmed_line_ran(desk, channel, monkeypatch, tmp_path, 1)
    route = learned_route(pattern, line)
    desk.feedback.routed("1", pattern, line, route, datetime.datetime.now())
    desk.say_run_endings()
    assert stored_route(route["id"])["status"] == "candidate"
    assert desk.feedback.last["1"].line == line


@pytest.mark.spec("REM-1", "INS-5")
def test_a_routed_instruction_whose_line_exits_zero_keeps_its_chat_episode(talking, tmp_path, monkeypatch):
    desk, channel, fake_ollama = talking
    routed_instruction_proposed(desk, channel, fake_ollama, '{"line": "du -sh .", "does": "sizes"}')
    assert confirmed_line_ended(desk, channel, monkeypatch, tmp_path, 0) == ["answered"]


@pytest.mark.spec("RTE-6")
def test_an_amend_answered_from_a_remembered_answer_leaves_no_amend_waiting(talking):
    desk, channel, fake_ollama = talking
    remembered_answer("how tall is everest in km", "About 8.85 km.")
    proposed_by_the_model(desk, channel, fake_ollama, "/resume", "/resume #4")
    say(desk, channel, "How tall is Everest in km?")
    wait_until(lambda: any("8.85" in text for text in channel.texts()))
    assert desk.talk.amending == {}


@pytest.mark.spec("RTE-4")
def test_a_message_answering_a_waiting_question_is_not_matched_by_the_learned_routes(talking):
    desk, channel, fake_ollama = talking
    fake_ollama.reply("told", times=3)
    say(desk, channel, "/clear memory")
    wait_until(lambda: desk.ran)
    say(desk, channel, "status")
    wait_until(lambda: any(text.startswith("told") for text in channel.texts()))
    events = [entry["event"] for entry in Routes().find("status")["history"]]
    shown = [call["messages"][-1]["content"] for call in fake_ollama.calls]
    assert events == ["add"] and not any("Command: /status" in text for text in shown)


@pytest.mark.spec("DRM-1", "CNV-10")
def test_a_waiting_question_is_marked_in_the_home_until_the_last_is_answered():
    channel = Recorder()
    questions = Questions()
    assert not Home.question_waiting().exists()
    questions.ask(channel, "1", "Build it?")
    questions.ask(channel, "2", "Keep it?")
    assert Home.question_waiting().exists()
    questions.answered(channel, "1")
    assert Home.question_waiting().exists()
    questions.answered(channel, "2")
    assert not Home.question_waiting().exists()


@pytest.mark.spec("CNV-10")
def test_a_new_question_cancels_the_one_still_waiting_as_replaced():
    channel = Recorder()
    questions = Questions()
    cancelled = []
    questions.ask(channel, "1", Question(cancels=cancelled.append))
    questions.ask(channel, "2", Question(wanted="other chat"))
    assert cancelled == []
    questions.ask(channel, "1", Question(wanted="newer"))
    assert cancelled == [Replaced] and questions.waiting(channel, "1").wanted == "newer"


@pytest.mark.spec("CNV-10")
def test_a_question_with_nothing_to_say_is_replaced_quietly(desk):
    desk, channel, _ = desk
    desk.questions.ask(channel, "1", Question(wanted="model pick"))
    desk.questions.ask(channel, "1", Question(naming=True))
    assert channel.texts() == [] and desk.questions.waiting(channel, "1").naming


@pytest.mark.spec("CNV-10", "RTE-6")
def test_a_routed_proposal_replaced_by_a_newer_question_says_so(proposing):
    desk, channel = proposing
    proposal = channel.texts()[-1]
    desk.questions.ask(channel, "1", Question(wanted="model pick"))
    assert channel.texts()[-1].startswith(f"{proposal}\n🚫 _Not run: a newer question replaced it_")
    assert desk.ran == [] and model_routes() == []


@pytest.mark.spec("CNV-10")
def test_a_deletion_replaced_by_a_newer_question_shows_not_done(desk):
    desk, channel, _ = desk
    desk.wait_for_confirm(channel, "1", {"words": ["exit"], "shown": None})
    desk.questions.ask(channel, "1", Question(wanted="model pick"))
    assert channel.texts()[-1].startswith("🚫 _Not done:_ `exit`")
