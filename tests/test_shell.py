import contextlib
import json
import os
from pathlib import Path

import pytest
from conftest import made_program
from test_console import Recorder

from tinkerkit.chat import shell as shell_module
from tinkerkit.chat.markup import Message
from tinkerkit.chat.shell import (
    AtOnceLine,
    Checked,
    PlainLine,
    Question,
    ReadOnlyLine,
    RootLine,
    Shell,
    UndoneLine,
    recalled_line,
    system_name,
)
from tinkerkit.desk import Questions, Talk
from tinkerkit.memory.memories import Scratchpad
from tinkerkit.model.models import Models, OllamaError, QuickModel, ThinkLevels
from tinkerkit.prompts import Prompts
from tinkerkit.settings import EPISODE_FOUND_CHARS, Home
from tinkerkit.skills import SKILL_HELP_CHARS


def asked(text):
    return [{"said": "request", "text": text}]


@pytest.mark.spec("INS-2")
def test_a_proposal_sends_the_whole_thread_each_turn_cut(measured_model, fake_ollama):
    shell = Shell(Talk("cmds"), Path.cwd(), Questions())
    thread = [
        {"said": "request", "text": "list the logs"},
        {"said": "proposal", "text": "ls *.log"},
        {"said": "output", "text": "x" * (EPISODE_FOUND_CHARS + 50)},
        {"said": "amend", "text": "only the big ones"},
    ]
    fake_ollama.reply('{"line": "ls -S *.log", "does": "sorts by size"}')
    shell.propose(Recorder(), Message("1", "only the big ones"), "", 300, thread)
    sent = fake_ollama.calls[-1]["messages"][-1]["content"]
    assert "request: list the logs" in sent and "proposal: ls *.log" in sent
    assert "output: x" in sent and "amend: only the big ones" in sent
    assert "x" * EPISODE_FOUND_CHARS in sent and "x" * (EPISODE_FOUND_CHARS + 1) not in sent


WAITING = {"line": "ls *.pdf", "does": "lists the pdfs"}


@pytest.mark.spec("INS-2")
@pytest.mark.parametrize(
    ("reply", "word"),
    [
        ("amend", "amend"),
        ("new", "new"),
        ("yes", "yes"),
        ("no", "no"),
        ("Amend.", "amend"),
        ("`yes`", "yes"),
        (" NO!\n", "no"),
        ("It sounds like they want to amend it", "new"),
        ("", "new"),
        ("maybe", "new"),
        (OllamaError("connection refused"), "new"),
    ],
)
def test_a_follow_up_reads_its_word_and_anything_else_as_new(measured_model, fake_ollama, reply, word):
    fake_ollama.reply(reply)
    assert Shell(Talk("cmds"), Path.cwd(), Questions()).follow_up(Recorder(), "1", WAITING, "hm") == word


@pytest.mark.spec("INS-2")
def test_a_follow_up_sends_the_line_and_the_message_with_think_off_at_temperature_0(
    measured_model, fake_ollama, monkeypatch
):
    monkeypatch.setattr(ThinkLevels, "values", staticmethod(lambda name: ["low", "medium", "high"]))
    fake_ollama.reply("amend")
    Shell(Talk("cmds"), Path.cwd(), Questions()).follow_up(Recorder(), "1", WAITING, "only the big ones")
    call = fake_ollama.calls[-1]
    system, user = call["messages"]
    assert "ls *.pdf" in system["content"] and "lists the pdfs" in system["content"]
    assert user == {"role": "user", "content": "only the big ones"}
    assert call["think"] is False and call["options"]["temperature"] == 0


@pytest.mark.spec("INS-2")
def test_a_proposal_shows_its_line_does_touches_and_undo(measured_model, fake_ollama, tmp_path):
    shell, channel = Shell(Talk("cmds"), tmp_path, Questions()), Recorder()
    fake_ollama.reply(
        '{"line": "mv -n a.txt b.txt", "does": "renames a to b", "touches": ["a.txt", "b.txt"], '
        '"undo": "mv -n b.txt a.txt"}'
    )
    shown = shell.propose(channel, Message("1", "rename a"), "", 300, asked("rename a"))
    assert "```\nmv -n a.txt b.txt\n```" in shown and "renames a to b" in shown
    assert "a.txt" in shown.split("```")[-1] and "b.txt" in shown.split("```")[-1]
    assert "**Undo:** `mv -n b.txt a.txt`" in shown and "can't be undone" not in shown
    held = shell.take(channel, "1")
    assert held["touches"] == ["a.txt", "b.txt"] and held["undo"] == "mv -n b.txt a.txt"


@pytest.mark.spec("INS-2")
def test_a_missing_undo_puts_back_the_backups_of_what_it_touches(measured_model, fake_ollama, tmp_path):
    shell, channel = Shell(Talk("cmds"), tmp_path, Questions()), Recorder()
    fake_ollama.reply('{"line": "echo hi >> notes.txt", "does": "appends hi", "touches": ["notes.txt"]}')
    shown = shell.propose(channel, Message("1", "append hi"), "", 300, asked("append hi"))
    assert "puts back" in shown and "notes.txt" in shown.split("**Undo:**")[-1]
    assert "can't be undone" not in shown
    assert shell.take(channel, "1")["undo"] == ""


@pytest.mark.spec("INS-2")
def test_a_missing_undo_touching_nothing_has_nothing_to_undo(measured_model, fake_ollama, tmp_path):
    shell, channel = Shell(Talk("cmds"), tmp_path, Questions()), Recorder()
    fake_ollama.reply('{"line": "say hi", "does": "says hi"}')
    shown = shell.propose(channel, Message("1", "say hi"), "", 300, asked("say hi"))
    assert "nothing to undo" in shown and "can't be undone" not in shown
    assert shell.take(channel, "1")["undo"] == ""


@pytest.mark.spec("INS-2")
def test_a_prose_undo_is_no_undo_line(measured_model, fake_ollama, tmp_path):
    shell, channel = Shell(Talk("cmds"), tmp_path, Questions()), Recorder()
    fake_ollama.reply(
        '{"line": "echo hi >> notes.txt", "does": "appends hi", "touches": ["notes.txt"], "undo": "none needed"}'
    )
    shown = shell.propose(channel, Message("1", "append hi"), "", 300, asked("append hi"))
    assert "puts back" in shown and "none needed" not in shown and "can't be undone" not in shown
    assert shell.take(channel, "1")["undo"] == ""


@pytest.mark.spec("INS-2", "INS-3")
@pytest.mark.parametrize(
    ("undo", "kept"),
    [
        ("rm -f $(mktemp) /*", False),
        ("sudo rm out/a.png", False),
        ("rm out/a.png", True),
        ("mv out/b.png out/a.png", True),
    ],
)
def test_a_root_undo_or_one_irreversible_beyond_what_it_touches_is_no_undo_line(
    undo, kept, measured_model, fake_ollama, tmp_path
):
    shell, channel = Shell(Talk("cmds"), tmp_path, Questions()), Recorder()
    fake_ollama.reply(
        '{"line": "cp a.png out/a.png", "does": "copies a", "touches": ["out/a.png"], "undo": "' + undo + '"}'
    )
    shown = shell.propose(channel, Message("1", "copy a"), "", 300, asked("copy a"))
    assert (undo in shown) is kept
    assert shell.take(channel, "1")["undo"] == (undo if kept else "")


@pytest.mark.spec("INS-2")
def test_an_irreversible_line_cant_be_undone_whatever_the_model_says(measured_model, fake_ollama, tmp_path):
    shell, channel = Shell(Talk("cmds"), tmp_path, Questions()), Recorder()
    fake_ollama.reply(
        '{"line": "rm notes.txt", "does": "deletes notes", "touches": "notes.txt", "undo": "git checkout notes.txt"}'
    )
    shown = shell.propose(channel, Message("1", "delete notes"), "", 300, asked("delete notes"))
    assert "can't be undone" in shown and "git checkout" not in shown
    held = shell.take(channel, "1")
    assert held["undo"] == "can't be undone" and held["touches"] == []
    assert held["irreversible"] is True


@pytest.mark.spec("CNV-18")
def test_an_unreadable_json_answer_is_taken_as_empty(measured_model, fake_ollama):
    shell, channel = Shell(Talk("cmds"), Path.cwd(), Questions()), Recorder()
    for unreadable in ("{bad}", "[1]", "none"):
        fake_ollama.reply(unreadable, times=2)
        assert "describe it another way" in shell.propose(channel, Message("1", "x"), "", 300, asked("x"))
    fake_ollama.reply('Sure: {"line": "ls", "does": "lists", "flags": [}')
    assert "```\nls\n```" in shell.propose(channel, Message("1", "x"), "", 300, asked("x"))


@pytest.mark.spec("REM-1")
def test_each_command_line_run_writes_one_episode(tmp_path):

    shell, channel = Shell(Talk("cmds"), tmp_path, Questions()), Recorder()
    shell.run(channel, "1", {"line": "echo hi; exit 3", "asked": "say hi", "shown": None})
    [episode] = Scratchpad.fresh()
    assert episode["chat"] == "1" and episode["request"] == "say hi" and episode["line"] == "echo hi; exit 3"
    assert episode["output"].strip() == "hi" and episode["code"] == 3


def remembering(kind, gist, text):
    from tinkerkit.memory.memories import Memories
    from tinkerkit.ranking import Retriever

    return Memories(Retriever(None)).add(kind, gist, text, ["e1"])


@pytest.mark.spec("REM-6")
def test_a_proposed_command_sees_tool_memories_only(measured_model, fake_ollama, tmp_path):

    remembering("tool", "disk usage goes through dust", "dust shows disk usage")
    remembering("fact", "the disk is named Bees", "the disk name")
    Scratchpad.write({"chat": "1", "request": "show disk usage", "line": "du -sh .", "output": "", "code": 0})
    shell = Shell(Talk("cmds"), tmp_path, Questions())
    fake_ollama.reply('{"line": "dust", "does": "shows disk usage"}')
    shell.propose(Recorder(), Message("1", "disk usage"), "", 300, asked("disk usage"))
    system = fake_ollama.calls[-1]["messages"][0]["content"]
    assert "disk usage goes through dust" in system
    assert "named Bees" not in system and "du -sh ." not in system


@pytest.mark.spec("INS-2")
def test_a_proposal_is_shown_as_a_guess_that_waits(measured_model, fake_ollama, tmp_path):
    shell, channel = Shell(Talk("cmds"), tmp_path, Questions()), Recorder()
    fake_ollama.reply('{"line": "ls -S", "does": "sorts by size"}')
    shown = shell.propose(channel, Message("1", "by size"), "", 300, asked("by size"))
    assert shown.startswith("🖥 **I think you meant to do it like this:**\n```\nls -S\n```\n**Am I right?**\n")
    assert shell.take(channel, "1")["line"] == "ls -S"


@pytest.mark.spec("INS-2")
def test_a_read_only_proposal_shows_no_undo(measured_model, fake_ollama, tmp_path):
    shell, channel = Shell(Talk("cmds"), tmp_path, Questions()), Recorder()
    fake_ollama.reply('{"line": "ls -S", "does": "sorts by size", "undo": "nothing"}')
    shown = shell.propose(channel, Message("1", "by size"), "", 300, asked("by size"))
    assert "Undo:" not in shown and "nothing to undo" not in shown
    assert "**Touches:** nothing\n👉 `/confirm`" in shown


@pytest.mark.spec("INS-9")
def test_a_read_only_line_shaped_like_a_recalled_tool_line_runs_at_once(
    measured_model, fake_ollama, tmp_path
):
    (tmp_path / "logs").mkdir()
    remembering("tool", "the logs by size", "ls -S /var/log")
    shell, channel = Shell(Talk("cmds"), tmp_path, Questions()), Recorder()
    fake_ollama.reply('{"line": "ls -S logs", "does": "lists by size"}')
    shown = shell.propose(channel, Message("1", "the logs by size"), "", 300, asked("the logs by size"))
    assert shown == "▶️ **Running:**\n```\nls -S logs\n```"
    assert not shell.take(channel, "1")
    shell.proposal_shown(channel, "1", None)
    [episode] = Scratchpad.fresh()
    assert episode["line"] == "ls -S logs" and episode["code"] == 0


@pytest.mark.spec("INS-9")
@pytest.mark.parametrize(
    ("line", "known"),
    [
        ("ls -S", ["ls -l"]),
        ("ls -S", []),
        ("echo hi > out.txt", ["echo hi > other.txt"]),
        ("ls -S $(pwd)", ["ls -S $(pwd)"]),
    ],
)
def test_any_other_line_is_a_guess_that_waits(line, known, tmp_path):
    checked = Checked.of(line, tmp_path, known)
    assert isinstance(checked, PlainLine) and not isinstance(checked, AtOnceLine)


@pytest.mark.spec("INS-9")
def test_a_line_that_changes_files_shaped_like_a_recalled_tool_line_runs_at_once_keeping_its_undo(tmp_path):
    checked = Checked.of("echo hi > out.txt", tmp_path, ["echo hi > out.txt"])
    assert isinstance(checked, AtOnceLine) and not isinstance(checked, ReadOnlyLine)
    assert checked.undo("rm out.txt", ["out.txt"], tmp_path) == "rm out.txt"


@pytest.mark.spec("INS-9", "INS-3")
@pytest.mark.parametrize("line", ["sudo ls /root", "rm -rf build"])
def test_a_root_or_irreversible_line_shaped_like_a_recalled_tool_line_still_is_not_run_at_once(
    line, tmp_path
):
    assert not isinstance(Checked.of(line, tmp_path, [line]), AtOnceLine)


@pytest.mark.spec("INS-9")
def test_a_shaped_line_the_model_says_cant_be_undone_waits_for_confirm(measured_model, fake_ollama, tmp_path):
    remembering("tool", "say hi into a file", "echo hi >> out.txt")
    shell, channel = Shell(Talk("cmds"), tmp_path, Questions()), Recorder()
    fake_ollama.reply(
        '{"line": "echo hi >> out.txt", "does": "says hi", "touches": ["out.txt"], "undo": "can\'t be undone"}'
    )
    shown = shell.propose(channel, Message("1", "say hi into a file"), "", 300, asked("say hi into a file"))
    assert "can't be undone" in shown and "Running:" not in shown
    assert shell.take(channel, "1")["line"] == "echo hi >> out.txt"
    assert not (tmp_path / "out.txt").exists()


@pytest.mark.spec("INS-9")
def test_a_shaped_line_that_touches_nothing_runs_at_once_though_the_model_says_cant_be_undone(
    measured_model, fake_ollama, tmp_path
):
    (tmp_path / "c.png").write_bytes(b"")
    remembering("tool", "show an image width", "sips -g pixelWidth ~/a.png")
    shell, channel = Shell(Talk("cmds"), tmp_path, Questions()), Recorder()
    fake_ollama.reply(
        '{"line": "sips -g pixelWidth c.png", "does": "shows width", "touches": [], "undo": "can\'t be undone"}'
    )
    shown = shell.propose(channel, Message("1", "show an image width"), "", 300, asked("show an image width"))
    assert "Running:" in shown


@pytest.mark.spec("INS-9")
def test_path_arguments_are_left_out_of_a_lines_shape(tmp_path):
    (tmp_path / "notes.txt").write_text("")
    assert isinstance(Checked.of("wc -l notes.txt", tmp_path, ["wc -l ~/a.txt"]), AtOnceLine)
    assert isinstance(Checked.of("du -sh .", tmp_path, ["du -sh /var"]), AtOnceLine)
    assert type(Checked.of("wc -l missing", tmp_path, ["wc -l"])) is ReadOnlyLine


@pytest.mark.spec("REM-6")
def test_a_proposed_command_counts_only_the_tool_memories_it_shows(measured_model, fake_ollama, tmp_path):
    from tinkerkit.memory.memories import Memories

    remembering("tool", "disk usage goes through dust", "dust shows disk usage")
    remembering("fact", "the disk usage is high", "disk usage grows")
    shell = Shell(Talk("cmds"), tmp_path, Questions())
    fake_ollama.reply('{"line": "dust", "does": "shows disk usage"}')
    shell.propose(Recorder(), Message("1", "disk usage"), "", 300, asked("disk usage"))
    recalled = {
        memory["gist"]: memory["recalled"] for memory in Home.store().items(Memories.MEMORIES).values()
    }
    assert recalled == {"disk usage goes through dust": 1, "the disk usage is high": 0}


@pytest.mark.spec("REM-6")
def test_a_proposed_command_with_nothing_recalled_keeps_its_prompt(measured_model, fake_ollama, tmp_path):
    shell = Shell(Talk("cmds"), tmp_path, Questions())
    fake_ollama.reply('{"line": "ls", "does": "lists"}')
    shell.propose(Recorder(), Message("1", "list files"), "", 300, asked("list files"))
    assert "What you remember" not in fake_ollama.calls[-1]["messages"][0]["content"]


@pytest.mark.spec("INS-9")
def test_a_recalled_tool_line_is_asked_to_be_kept_but_paths(measured_model, fake_ollama, tmp_path):
    shell = Shell(Talk("cmds"), tmp_path, Questions())
    remembering("tool", "disk usage goes through dust", "dust shows disk usage")
    fake_ollama.reply('{"line": "dust", "does": "shows disk usage"}')
    shell.propose(Recorder(), Message("1", "disk usage"), "", 300, asked("disk usage"))
    assert Prompts.COMMAND_RECALLED in fake_ollama.calls[-1]["messages"][0]["content"]


@pytest.mark.spec("INS-9")
def test_a_proposed_command_names_the_system_and_its_tools(measured_model, fake_ollama, tmp_path):
    shell = Shell(Talk("cmds"), tmp_path, Questions())
    fake_ollama.reply('{"line": "ls", "does": "lists"}')
    shell.propose(Recorder(), Message("1", "list files"), "", 300, asked("list files"))
    expected = system_name(os.uname().sysname)
    assert f"({expected}, shell" in fake_ollama.calls[-1]["messages"][0]["content"]
    assert system_name("Darwin") == Prompts.MACOS and system_name("Linux") == "Linux"


OPEN_LINE = "open: #3 Small Craft (book, /reading/craft.md)"


@pytest.mark.spec("CNV-25", "INS-2")
def test_a_proposed_command_inside_a_reading_ends_its_prompt_with_the_open_line(
    measured_model, fake_ollama, tmp_path
):
    shell = Shell(Talk("cmds"), tmp_path, Questions())
    fake_ollama.reply('{"line": "ls", "does": "lists"}')
    shell.propose(Recorder(), Message("1", "collage these"), OPEN_LINE, 300, asked("collage these"))
    labelled = Prompts.COMMAND_OPEN_READINGS.format(opened=OPEN_LINE)
    assert fake_ollama.calls[-1]["messages"][0]["content"].endswith(labelled)


@pytest.mark.spec("INS-2")
def test_a_proposed_command_names_every_open_reading_under_the_rule_in_order(
    measured_model, fake_ollama, tmp_path
):
    shell = Shell(Talk("cmds"), tmp_path, Questions())
    fake_ollama.reply('{"line": "ls", "does": "lists"}')
    paths = ["/photos/a.jpg", "/photos/b.jpg", "/photos/c.jpg"]
    opened = "\n".join(f"open: #{n} Shot (image, {path})" for n, path in enumerate(paths, 1))
    shell.propose(Recorder(), Message("1", "collage these"), opened, 300, asked("collage these"))
    system = fake_ollama.calls[-1]["messages"][0]["content"]
    rule = Prompts.COMMAND_OPEN_READINGS.format(opened="")
    places = [system.index(path) for path in paths]
    assert rule in system and system.index(rule) < places[0] and places == sorted(places)


@pytest.mark.spec("CNV-25")
def test_a_proposed_command_outside_a_reading_names_no_open_reading(measured_model, fake_ollama, tmp_path):
    shell = Shell(Talk("cmds"), tmp_path, Questions())
    fake_ollama.reply('{"line": "ls", "does": "lists"}')
    shell.propose(Recorder(), Message("1", "list files"), "", 300, asked("list files"))
    assert "open:" not in fake_ollama.calls[-1]["messages"][0]["content"]


REMEMBERED_REPLY = (
    '💭 From memory (you asked "x" on 2026-01-01):\nThe answer.\nMore of it.\n_`/fresh` asks again._'
)


def chatted_episode(number, chat="1", **changes):
    return {"chat": chat, "message": f"question {number}", "reply": f"Answer {number}. More.", **changes}


@pytest.mark.spec("REM-11")
def test_a_recalled_remembered_episode_gives_only_the_answer():
    line = recalled_line({"id": "e1", **chatted_episode(0, reply=REMEMBERED_REPLY, status="remembered")})
    assert "reply: The answer.\nMore of it." in line
    assert "From memory" not in line and "/fresh" not in line


@pytest.mark.spec("INS-9")
def test_a_recalled_tool_memory_shows_the_request_and_its_line():
    item = {"id": "m1", "kind": "tool", "gist": "show disk space", "text": "df -h"}
    assert recalled_line(item) == "show disk space → df -h"


@pytest.mark.spec("REM-6")
def test_a_recalled_answer_memory_shows_the_question_and_its_answer():
    item = {"id": "m2", "kind": "answer", "gist": "capital of France", "text": "Paris."}
    assert recalled_line(item) == "capital of France → Paris."


@pytest.mark.spec("CNV-20")
def test_shell_proposes_one_command(measured_model, fake_ollama):
    shell, channel = Shell(Talk("cmds"), Path.cwd(), Questions()), Recorder()
    fake_ollama.reply('{"line": "rm -rf build", "does": "deletes the build folder"}')
    shown = shell.propose(channel, Message("1", "clean up"), "", 300, asked("clean up"))
    assert "```\nrm -rf build\n```" in shown and "can't be undone" in shown
    proposed = shell.take(channel, "1")
    assert (
        proposed
        == {
            "line": "rm -rf build",
            "asked": "clean up",
            "level": "low",
            "shown": None,
            "does": "deletes the build folder",
            "touches": [],
            "undo": "can't be undone",
            "irreversible": True,
        }
        and shell.take(channel, "1") is None
    )
    fake_ollama.reply('{"line": "ls\\nrm x", "does": "two"}', times=2)
    assert shell.propose(channel, Message("1", "x"), "", 300, asked("x")).startswith(
        "🤷 **No command found:**"
    )
    fake_ollama.reply("{}")
    assert "describe it another way" in shell.propose(channel, Message("1", "x"), "", 300, asked("x"))
    fake_ollama.reply('{"line": "df -h", "does": "shows the free space", "undo": "true"}')
    assert "can't be undone" not in shell.propose(channel, Message("1", "disk"), "", 300, asked("disk"))


def proposal_sent(fake_ollama, tmp_path, thread):
    shell = Shell(Talk("cmds"), tmp_path, Questions())
    fake_ollama.reply('{"line": "ls", "does": "lists"}')
    shell.propose(Recorder(), Message("1", thread[-1]["text"]), "", 300, thread)
    return fake_ollama.calls[-1]["messages"][-1]["content"]


@pytest.mark.spec("INS-2")
def test_a_program_the_request_names_is_probed_before_the_first_proposal(
    measured_model, fake_ollama, shell_world, tmp_path
):
    program = made_program(shell_world, "shrink", 'echo "usage: shrink [-q] FILE"')
    sent = proposal_sent(fake_ollama, tmp_path, asked("shrink the photos"))
    probe, request = sent.split("\n\nrequest: ")
    assert probe.startswith("probe: Program: shrink\n") and request == "shrink the photos"
    assert str(program) not in probe and "usage: shrink [-q] FILE" in probe


@pytest.mark.spec("INS-2")
def test_a_probed_help_is_cut_at_a_line_start_within_the_skill_help_limit(
    measured_model, fake_ollama, shell_world, tmp_path
):
    lines = [f"{number:03d} " + "y" * 65 for number in range(SKILL_HELP_CHARS // 70 + 5)]
    made_program(shell_world, "shrink", "cat <<'EOF'\n" + "\n".join(lines) + "\nEOF")
    probe = proposal_sent(fake_ollama, tmp_path, asked("shrink the photos")).split("\n\nrequest: ")[0]
    kept = SKILL_HELP_CHARS // 70
    assert probe.endswith(lines[kept - 1]) and lines[kept] not in probe
    assert len(probe) > EPISODE_FOUND_CHARS


def system_program(shell_world, monkeypatch, name, script):
    monkeypatch.setattr(shell_module, "SYSTEM_FOLDERS", frozenset([str(shell_world)]))
    return made_program(shell_world, name, script)


def known_words(shell_world, *words):
    Path(shell_module.WORDS_FILE).write_text("".join(f"{word}\n" for word in words))


def tldr_page(shell_world, name, page):
    made_program(shell_world, "tldr", f'[ "$1" = {name} ] && {{ echo "{page}"; exit 0; }}; exit 1')


@pytest.mark.spec("INS-2")
def test_an_english_word_system_program_is_not_probed(
    measured_model, fake_ollama, shell_world, tmp_path, monkeypatch
):
    system_program(shell_world, monkeypatch, "shrink", 'echo "usage: shrink [-q] FILE"')
    known_words(shell_world, "Shrink", "photos")
    assert proposal_sent(fake_ollama, tmp_path, asked("shrink the photos")) == "request: shrink the photos"


@pytest.mark.spec("INS-2")
def test_a_system_program_that_is_no_english_word_is_probed(
    measured_model, fake_ollama, shell_world, tmp_path, monkeypatch
):
    system_program(shell_world, monkeypatch, "sipsy", 'echo "usage: sipsy [-Z] FILE"')
    known_words(shell_world, "photos")
    probe = proposal_sent(fake_ollama, tmp_path, asked("sipsy the photos")).split("\n\nrequest: ")[0]
    assert probe.startswith("probe: Program: sipsy\n") and "usage: sipsy [-Z] FILE" in probe


@pytest.mark.spec("INS-2")
def test_a_probe_takes_the_tldr_page_first(measured_model, fake_ollama, shell_world, tmp_path):
    made_program(shell_world, "shrink", 'echo "usage: shrink [-q] FILE"')
    tldr_page(shell_world, "shrink", "Shrink photos: shrink -q FILE")
    probe = proposal_sent(fake_ollama, tmp_path, asked("shrink the photos")).split("\n\nrequest: ")[0]
    assert "Shrink photos: shrink -q FILE" in probe and "usage: shrink" not in probe


@pytest.mark.spec("INS-2")
def test_a_probe_without_a_tldr_page_takes_the_help(measured_model, fake_ollama, shell_world, tmp_path):
    made_program(shell_world, "shrink", 'echo "usage: shrink [-q] FILE"')
    tldr_page(shell_world, "other", "Other page")
    probe = proposal_sent(fake_ollama, tmp_path, asked("shrink the photos")).split("\n\nrequest: ")[0]
    assert "usage: shrink [-q] FILE" in probe and "Other page" not in probe


@pytest.mark.spec("INS-2")
def test_a_program_a_recalled_tool_line_uses_is_not_probed(
    measured_model, fake_ollama, shell_world, tmp_path
):
    made_program(shell_world, "shrink", 'echo "usage: shrink [-q] FILE"')
    remembering("tool", "photos go through shrink", "shrink -q photos")
    sent = proposal_sent(fake_ollama, tmp_path, asked("shrink the photos"))
    assert sent == "request: shrink the photos"


@pytest.mark.spec("INS-2")
def test_a_later_proposal_probes_nothing(measured_model, fake_ollama, shell_world, tmp_path):
    made_program(shell_world, "shrink", 'echo "usage: shrink [-q] FILE"')
    thread = [
        *asked("shrink the photos"),
        {"said": "proposal", "text": "ls"},
        {"said": "amend", "text": "less"},
    ]
    sent = proposal_sent(fake_ollama, tmp_path, thread)
    assert "probe:" not in sent and sent.startswith("request: shrink the photos")


@pytest.mark.spec("INS-2")
def test_shell_refuses_a_line_that_is_no_command(measured_model, fake_ollama):
    shell, channel = Shell(Talk("cmds"), Path.cwd(), Questions()), Recorder()

    def proposed(line, times=1):
        fake_ollama.reply(json.dumps({"line": line, "does": "something"}), times=times)
        shown = shell.propose(channel, Message("1", "x"), "", 300, asked("x"))
        shell.take(channel, "1")
        return shown

    fake_ollama.reply('{"line": "ls" "does": }', times=2)
    unreadable = shell.propose(channel, Message("1", "x"), "", 300, asked("x"))
    assert unreadable.startswith("🤷 **Couldn't read the model's answer:**")
    assert "No command found" not in unreadable and shell.take(channel, "1") is None
    for prose in ("No single line can satisfy this request.", "I can't do that", "./no-such-script.sh"):
        assert proposed(prose, times=2).startswith("🤷 **No command found:**")
        assert shell.take(channel, "1") is None
    for command in ("cd /tmp && ls", "for f in *; do echo $f; done", "LANG=C ls -l", "/bin/ls"):
        assert f"```\n{command}\n```" in proposed(command)


@pytest.mark.spec("INS-2")
def test_an_unreadable_proposal_is_asked_once_more_for_only_the_json(measured_model, fake_ollama, tmp_path):
    shell, channel = Shell(Talk("cmds"), tmp_path, Questions()), Recorder()
    fake_ollama.reply("Sure, you could list the files.").reply('{"line": "ls", "does": "lists"}')
    shown = shell.propose(channel, Message("1", "list"), "", 300, asked("list"))
    assert "```\nls\n```" in shown and len(fake_ollama.calls) == 2
    first, second = (call["messages"] for call in fake_ollama.calls)
    assert second[0] == first[0] and second[-1]["content"].startswith(first[-1]["content"])
    retry = second[-1]["content"].removeprefix(first[-1]["content"])
    assert all(f'"{key}"' in retry for key in ("line", "does", "touches", "undo"))


@pytest.mark.spec("INS-2")
def test_two_unreadable_proposals_give_no_line_after_two_calls(measured_model, fake_ollama, tmp_path):
    shell, channel = Shell(Talk("cmds"), tmp_path, Questions()), Recorder()
    fake_ollama.reply("Sure, you could list the files.", times=2)
    shown = shell.propose(channel, Message("1", "list"), "", 300, asked("list"))
    assert shown.startswith("🤷 **Couldn't read the model's answer:**") and "No command found" not in shown
    assert len(fake_ollama.calls) == 2 and shell.take(channel, "1") is None


def retried_text(fake_ollama):
    first, second = (call["messages"] for call in fake_ollama.calls)
    assert second[0] == first[0] and second[-1]["content"].startswith(first[-1]["content"])
    return second[-1]["content"].removeprefix(first[-1]["content"])


@pytest.mark.spec("INS-2", "CNV-25")
def test_a_placeholder_path_line_is_asked_once_more_naming_the_word_and_the_open_paths(
    measured_model, fake_ollama, shell_world, tmp_path
):
    made_program(shell_world, "mgen", "true")
    shell, channel = Shell(Talk("cmds"), tmp_path, Questions()), Recorder()
    fake_ollama.reply('{"line": "mgen \'path/to/photo.jpg\' -o out.png", "does": "combines"}')
    fake_ollama.reply('{"line": "mgen /reading/craft.md -o out.png", "does": "combines"}')
    shown = shell.propose(channel, Message("1", "collage these"), OPEN_LINE, 300, asked("collage these"))
    assert "```\nmgen /reading/craft.md -o out.png\n```" in shown and len(fake_ollama.calls) == 2
    retry = retried_text(fake_ollama)
    assert "path/to/photo.jpg" in retry and "/reading/craft.md" in retry and "'" not in retry


@pytest.mark.spec("INS-2")
def test_a_second_placeholder_path_line_is_shown_as_it_is(measured_model, fake_ollama, tmp_path):
    shell, channel = Shell(Talk("cmds"), tmp_path, Questions()), Recorder()
    fake_ollama.reply('{"line": "cat path/to/a.txt", "does": "shows"}', times=2)
    shown = shell.propose(channel, Message("1", "show it"), "", 300, asked("show it"))
    assert "```\ncat path/to/a.txt\n```" in shown and len(fake_ollama.calls) == 2
    retry = retried_text(fake_ollama)
    assert "path/to/a.txt" in retry and "open" not in retry.lower()


@pytest.mark.spec("INS-2")
def test_a_line_without_a_placeholder_path_is_asked_once(measured_model, fake_ollama, tmp_path):
    shell, channel = Shell(Talk("cmds"), tmp_path, Questions()), Recorder()
    fake_ollama.reply('{"line": "cat docs/path/to/a.txt", "does": "shows"}')
    shell.propose(channel, Message("1", "show it"), "", 300, asked("show it"))
    assert len(fake_ollama.calls) == 1


@pytest.mark.spec("INS-2")
def test_a_line_whose_command_is_not_installed_is_asked_once_more_naming_it(
    measured_model, fake_ollama, tmp_path
):
    shell, channel = Shell(Talk("cmds"), tmp_path, Questions()), Recorder()
    fake_ollama.reply('{"line": "zzmontage a.jpg b.jpg out.png", "does": "combines"}')
    fake_ollama.reply('{"line": "ls a.jpg b.jpg", "does": "lists"}')
    shown = shell.propose(channel, Message("1", "collage these"), "", 300, asked("collage these"))
    assert "```\nls a.jpg b.jpg\n```" in shown and len(fake_ollama.calls) == 2
    retry = retried_text(fake_ollama)
    assert "zzmontage" in retry and "not installed" in retry


@pytest.mark.spec("INS-2")
def test_a_second_not_installed_line_gives_no_command_found(measured_model, fake_ollama, tmp_path):
    shell, channel = Shell(Talk("cmds"), tmp_path, Questions()), Recorder()
    fake_ollama.reply('{"line": "zzmontage a.jpg out.png", "does": "combines"}', times=2)
    shown = shell.propose(channel, Message("1", "collage these"), "", 300, asked("collage these"))
    assert shown.startswith("🤷 **No command found:**") and len(fake_ollama.calls) == 2


@pytest.mark.spec("CNV-25")
def test_a_multi_line_line_is_asked_once_more_for_one_line(measured_model, fake_ollama, tmp_path):
    shell, channel = Shell(Talk("cmds"), tmp_path, Questions()), Recorder()
    fake_ollama.reply('{"line": "ls a.jpg\\nls b.jpg", "does": "lists"}')
    fake_ollama.reply('{"line": "ls a.jpg b.jpg", "does": "lists"}')
    shown = shell.propose(channel, Message("1", "list these"), "", 300, asked("list these"))
    assert "```\nls a.jpg b.jpg\n```" in shown and len(fake_ollama.calls) == 2
    assert Prompts.COMMAND_ONE_LINE in retried_text(fake_ollama)


@pytest.mark.spec("CNV-25")
def test_a_second_multi_line_line_gives_no_command_found(measured_model, fake_ollama, tmp_path):
    shell, channel = Shell(Talk("cmds"), tmp_path, Questions()), Recorder()
    fake_ollama.reply('{"line": "ls a.jpg\\nls b.jpg", "does": "lists"}', times=2)
    shown = shell.propose(channel, Message("1", "list these"), "", 300, asked("list these"))
    assert shown.startswith("🤷 **No command found:**") and len(fake_ollama.calls) == 2


@pytest.mark.spec("CNV-25")
@pytest.mark.parametrize("blank", ["  ", "\\n"])
def test_a_blank_line_gives_no_command_found_without_asking_again(
    measured_model, fake_ollama, tmp_path, blank
):
    shell, channel = Shell(Talk("cmds"), tmp_path, Questions()), Recorder()
    fake_ollama.reply(f'{{"line": "{blank}", "does": "nothing"}}', times=2)
    shown = shell.propose(channel, Message("1", "list these"), "", 300, asked("list these"))
    assert shown.startswith("🤷 **No command found:**") and len(fake_ollama.calls) == 1


@pytest.mark.spec("INS-2")
def test_a_placeholder_line_is_asked_again_only_once_even_when_then_not_installed(
    measured_model, fake_ollama, tmp_path
):
    shell, channel = Shell(Talk("cmds"), tmp_path, Questions()), Recorder()
    fake_ollama.reply('{"line": "cat path/to/a.txt", "does": "shows"}')
    fake_ollama.reply('{"line": "zzmontage a.txt", "does": "shows"}')
    shown = shell.propose(channel, Message("1", "show it"), "", 300, asked("show it"))
    assert shown.startswith("🤷 **No command found:**") and len(fake_ollama.calls) == 2


@pytest.mark.spec("INS-2")
def test_a_line_naming_a_missing_file_is_asked_once_more_naming_it_and_the_open_paths(
    measured_model, fake_ollama, shell_world, tmp_path
):
    made_program(shell_world, "mgen", "true")
    shell, channel = Shell(Talk("cmds"), tmp_path, Questions()), Recorder()
    fake_ollama.reply('{"line": "mgen -q photo.jpg", "does": "combines"}')
    fake_ollama.reply('{"line": "mgen -q /reading/other.jpg", "does": "combines"}')
    shown = shell.propose(channel, Message("1", "collage these"), OPEN_LINE, 300, asked("collage these"))
    assert "```\nmgen -q /reading/other.jpg\n```" in shown and len(fake_ollama.calls) == 2
    retry = retried_text(fake_ollama)
    assert "photo.jpg" in retry and "does not exist" in retry and "/reading/craft.md" in retry


@pytest.mark.spec("INS-2")
@pytest.mark.parametrize(
    "answer",
    [
        '{"line": "mgen photo.jpg", "does": "combines"}',
        '{"line": "mgen -o made.png", "does": "makes", "touches": ["made.png"]}',
        '{"line": "mgen https://example.com/a.jpg", "does": "fetches"}',
    ],
)
def test_a_line_naming_only_real_created_or_web_files_is_asked_once(
    measured_model, fake_ollama, shell_world, tmp_path, answer
):
    made_program(shell_world, "mgen", "true")
    (tmp_path / "photo.jpg").write_text("")
    shell, channel = Shell(Talk("cmds"), tmp_path, Questions()), Recorder()
    fake_ollama.reply(answer)
    shell.propose(channel, Message("1", "collage these"), OPEN_LINE, 300, asked("collage these"))
    assert len(fake_ollama.calls) == 1


@pytest.mark.spec("INS-2")
def test_a_missing_file_line_without_open_readings_is_asked_once(
    measured_model, fake_ollama, shell_world, tmp_path
):
    made_program(shell_world, "mgen", "true")
    shell, channel = Shell(Talk("cmds"), tmp_path, Questions()), Recorder()
    fake_ollama.reply('{"line": "mgen photo.jpg", "does": "combines"}')
    shell.propose(channel, Message("1", "collage these"), "", 300, asked("collage these"))
    assert len(fake_ollama.calls) == 1


@pytest.mark.spec("INS-3")
def test_shell_refuses_a_root_line_without_waiting(measured_model, fake_ollama):
    shell, channel = Shell(Talk("cmds"), Path.cwd(), Questions()), Recorder()
    fake_ollama.reply('{"line": "sudo rm -rf /tmp/x", "does": "deletes x"}')
    shown = shell.propose(channel, Message("1", "delete x"), "", 300, asked("delete x"))
    assert "sudo isn't supported yet" in shown and "/confirm" not in shown
    assert shell.take(channel, "1") is None


@pytest.mark.spec("INS-3")
@pytest.mark.parametrize(
    ("line", "kind"),
    [
        ("sudo ls", RootLine),
        ("rm -rf build", UndoneLine),
        ("echo 'unclosed", UndoneLine),
        ("echo hi > kept.txt", UndoneLine),
        ("echo hi > new.txt", PlainLine),
        ("ls -la", PlainLine),
    ],
)
def test_checked_takes_its_kind_from_the_line_risk(tmp_path, line, kind):
    (tmp_path / "kept.txt").write_text("")
    assert isinstance(Checked.of(line, tmp_path), kind)


@pytest.mark.spec("INS-3")
@pytest.mark.parametrize(
    "line",
    [
        "ls -la",
        "du -sh .",
        "df -h",
        "stat x",
        "wc -l x",
        "cat x | sort | uniq -c",
        "head -n 5 x && tail -n 5 x",
        "file x; pwd",
        "grep -rn 'a > b' .",
        "find . -name '*.py'",
        "/bin/ls",
        "echo hi",
        "which python || whoami",
        "date; uname -a",
        "tree -L 2",
        "uniq x",
        "sort -r x",
        "ls 2>/dev/null",
        "ls >/dev/null",
        "ls 2> /dev/null",
        "ls &>/dev/null",
        "ls 2>&1 | sort",
        "ls >&2",
        "command -v jq",
        "command -V jq",
        "true",
        "command -v jq || true",
        "sips -g pixelWidth a.png",
        "sips --getProperty pixelHeight a.png",
        "sips -g pixelWidth -g pixelHeight a.png",
        "sips -g pixelWidth --oneLine a.png | sort",
    ],
)
def test_checked_reads_read_only_lines(line):
    assert Checked.read_only(line)


@pytest.mark.spec("INS-3")
@pytest.mark.parametrize(
    "line",
    [
        "",
        "rm x",
        "ls | xargs rm",
        "env ls",
        "FOO=1 ls",
        "ls && touch x",
        "vim x",
        "less x",
        "echo hi > x",
        "echo hi >> x",
        "cat < x",
        "ls 2> err",
        "ls 2>&1 > out",
        "ls &> out",
        "echo $(rm x)",
        "echo `rm x`",
        "find . -delete",
        "find . -exec rm {} ;",
        "find . -execdir rm {} +",
        "find . -ok rm {} ;",
        "find . -fprint out",
        "sort -o out x",
        "sort --output=out x",
        "uniq x out",
        "tree -o out",
        "echo 'unclosed",
        "command jq",
        "command",
        "command rm x",
        "jq --help",
        "sips a.png",
        "sips -Z 100 a.png",
        "sips -g pixelWidth -s format png a.png",
        "sips -g pixelWidth -r 90 a.png",
        "sips -g pixelWidth -z 10 10 a.png",
        "sips -g all a.png -o b.png",
        "sips -g all a.png --out b.png",
        "sips -g all -d profile a.png",
        "sips -s format jpeg a.png",
    ],
)
def test_checked_refuses_lines_that_do_more_than_read(line):
    assert not Checked.read_only(line)


@pytest.mark.spec("CNV-20")
def test_shell_runs_the_confirmed_command(tmp_path):
    shell, channel = Shell(Talk("cmds"), tmp_path, Questions()), Recorder()
    shell.shell = "/bin/sh"
    shell.run(
        channel, "1", {"line": "pwd; echo oops >&2; exit 3", "asked": "where", "level": "low", "shown": None}
    )
    final = channel.texts()[-1]
    assert (
        final.startswith("❌ `pwd; echo oops >&2; exit 3` · _exit 3_")
        and str(tmp_path) in final
        and "oops" in final
    )
    assert "```output" in final
    shell.drop(channel, "1", {"line": "ls", "shown": None})
    assert "🚫 _Not run:_ `ls`" in channel.texts()[-1]


@pytest.mark.spec("CNV-10", "CNV-20")
def test_a_shell_proposal_replaced_by_a_newer_question_says_so(tmp_path):
    questions = Questions()
    shell, channel = Shell(Talk("cmds"), tmp_path, questions), Recorder()
    shell.wait_for_confirm(channel, "1", {"line": "ls", "does": "lists", "shown": None})
    questions.ask(channel, "1", Question(naming=True))
    assert channel.texts()[-1].startswith("🚫 _Not run:_ `ls` _(a newer question replaced it)_")


def pausing_into(order):
    @contextlib.contextmanager
    def pausing():
        order.append("paused")
        yield
        order.append("goes on")

    return pausing


@pytest.mark.spec("JOB-10")
def test_a_command_line_run_once_confirmed_pauses_the_job_while_its_output_is_read(tmp_path, monkeypatch):
    order = []
    talk = Talk("cmds", pausing_jobs=pausing_into(order))
    monkeypatch.setattr(Models, "quick", staticmethod(lambda: QuickModel("m", {}, None)))
    monkeypatch.setattr(
        Models, "quick_reply", staticmethod(lambda *asked, **options: order.append("read") or "it says hi")
    )
    channel = Recorder()
    Shell(talk, tmp_path, Questions()).run(
        channel, "1", {"line": "echo hi", "asked": "say hi", "level": "low", "shown": None}
    )
    assert order == ["paused", "read", "goes on"] and "it says hi" in channel.texts()[-1]
