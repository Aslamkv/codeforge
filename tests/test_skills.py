import itertools
import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from conftest import made_program, quick_model_replying

from tinkerkit import jobs, skills
from tinkerkit.build.project import TrackedWork
from tinkerkit.model.models import LoadedModel, Models
from tinkerkit.prompts import Prompts
from tinkerkit.settings import Home
from tinkerkit.skills import Form, Probe, Skill, SkillDraft, SkillDrafting, SkillLearner, SkillRun, Skills
from tinkerkit.workspace import TaughtCommands


def made_form(**changes):
    fields = dict(
        template="convert {source} -resize {size} {target}",
        slots=[{"name": "source", "sample": "a.png"}, {"name": "size", "sample": "64x64"}],
        purpose="make a thumbnail",
        output="files",
        peak_memory=120_000_000,
    )
    return Form(**(fields | changes))


def made_skill(name="thumbs", command="convert", **changes):
    return Skill(name, command, [made_form(**changes)])


def two_form_skill():
    counting = made_form(template="wc -l {file}", slots=[{"name": "file", "sample": "a.txt"}], output="text")
    return Skill("thumbs", "convert", [made_form(), replace(counting, purpose="count lines")])


@pytest.mark.spec("SKL-1")
def test_new_skill_is_a_candidate_with_no_uses():
    skill = made_skill()
    assert (skill.forms[0].state, skill.forms[0].uses) == ("candidate", [])


@pytest.mark.spec("SKL-1")
def test_a_skill_of_several_forms_round_trips_through_a_dict():
    skill = two_form_skill()
    assert Skill.from_dict(skill.to_dict()) == skill


@pytest.mark.spec("SKL-1")
def test_an_old_one_template_record_loads_as_a_skill_whose_form_1_is_that_template():
    record = {
        "name": "thumbs",
        "command": "convert",
        "template": "convert {a}",
        "slots": [{"name": "a", "sample": "a.png"}],
        "purpose": "make a thumbnail",
        "output": "files",
        "peak_memory": 7,
        "state": "proven",
        "uses": [{"when": "then", "values": {"a": "b.png"}, "ok": True}],
    }
    skill = Skill.from_dict(record)
    [form] = skill.forms
    assert (skill.name, skill.command) == ("thumbs", "convert")
    assert (form.template, form.slots, form.purpose, form.output) == (
        "convert {a}",
        [{"name": "a", "sample": "a.png"}],
        "make a thumbnail",
        "files",
    )
    assert (form.peak_memory, form.state, form.uses) == (7, "proven", record["uses"])


@pytest.mark.spec("SKL-1")
def test_skill_round_trips_through_a_dict():
    skill = made_skill(state="proven")
    skill.forms[0].used({"source": "b.png", "size": "32x32"}, ok=True)
    assert Skill.from_dict(skill.to_dict()) == skill


@pytest.mark.spec("SKL-1")
def test_used_records_time_values_and_outcome():
    skill = made_skill(output="text")
    skill.forms[0].used({"source": "c.png"}, ok=False)
    [use] = skill.forms[0].uses
    assert (use["values"], use["ok"]) == ({"source": "c.png"}, False)
    assert use["when"]


@pytest.mark.spec("SKL-1")
def test_skills_put_get_all_forget(home_store):
    Skills.put(made_skill("thumbs"))
    Skills.put(made_skill("count", output="text"))
    assert Skills.get("thumbs") == made_skill("thumbs")
    assert Skills.get("missing") is None
    assert [skill.name for skill in Skills.all()] == ["thumbs", "count"]
    assert set(home_store.items("skills")) == {"thumbs", "count"}
    Skills.forget("thumbs")
    assert [skill.name for skill in Skills.all()] == ["count"]


@pytest.mark.spec("SKL-1")
def test_put_replaces_a_skill_of_the_same_name():
    Skills.put(made_skill())
    proven = made_skill(state="proven")
    Skills.put(proven)
    assert Skills.all() == [proven]


@pytest.mark.spec("SKL-1")
def test_forget_unknown_skill_stops():
    with pytest.raises(SystemExit, match="no skill"):
        Skills.forget("ghost")


@pytest.mark.spec("SKL-4")
def test_skill_folder_is_new_and_empty_each_run(tinker_home):
    first = Home.skill_folder("make thumbs/")
    second = Home.skill_folder("make thumbs/")
    assert first != second
    assert first.is_dir() and second.is_dir()
    assert not any(first.iterdir())
    assert first.parent == second.parent == tinker_home / "skills"
    assert "/" not in first.name and " " not in first.name


@pytest.mark.spec("SKL-2")
def test_probe_finds_a_program_and_its_help(shell_world):
    program = made_program(shell_world, "shrink", 'echo "usage: shrink [-q] FILE"')
    probe = SkillLearner.probe("shrink")
    assert probe.taught == {"kind": "program", "path": str(program), "from": "PATH"}
    assert str(program) in probe.shell
    assert probe.program == str(program)
    assert probe.help == "usage: shrink [-q] FILE"


@pytest.mark.spec("SKL-2")
def test_probe_follows_an_alias_to_its_program(shell_world):
    program = made_program(shell_world, "shrink", 'echo "shrink help"')
    probe = SkillLearner.probe("thumbs")
    assert probe.taught["kind"] == "alias"
    assert probe.taught["definition"] == "shrink -q"
    assert "shrink -q" in probe.shell
    assert probe.program == str(program)
    assert probe.help == "shrink help"


@pytest.mark.spec("SKL-2")
def test_probe_prefers_the_command_taught_to_tinker(shell_world):
    made_program(shell_world, "shrink", "echo help")
    TaughtCommands.teach("tiny", "shrink -q")
    probe = SkillLearner.probe("tiny")
    assert probe.taught["definition"] == "shrink -q"
    assert probe.program == str(shell_world / "shrink")


@pytest.mark.spec("SKL-2")
def test_probe_falls_back_to_short_help(shell_world):
    made_program(shell_world, "shrink", '[ "$1" = "-h" ] && echo "short help" || exit 2')
    assert SkillLearner.probe("shrink").help == "short help"


@pytest.mark.spec("SKL-2")
def test_probe_gives_empty_help_when_the_program_hangs(shell_world, monkeypatch):
    monkeypatch.setattr(skills, "SKILL_PROBE_SECONDS", 0.5)
    made_program(shell_world, "shrink", "sleep 5")
    assert SkillLearner.probe("shrink").help == ""


SHELL_FUNCTION = """
mkthumb() {
  local size="${2:-64}"
  [ -z "$1" ] && return 1
  if [ -n "$size" ]; then
    echo making
  fi
  shrink -q "$1"
}
"""


@pytest.mark.spec("SKL-2")
def test_probe_of_a_shell_function_finds_the_program_it_calls_past_shell_words(shell_world, tmp_path):
    (tmp_path / ".zshrc").write_text(SHELL_FUNCTION)
    program = made_program(shell_world, "shrink", 'echo "shrink help"')
    probe = SkillLearner.probe("mkthumb")
    assert "mkthumb" in probe.shell
    assert probe.program == str(program)


@pytest.mark.spec("SKL-2")
def test_findable_tells_a_taught_shell_or_path_name_from_one_nowhere(shell_world):
    made_program(shell_world, "shrink", "sleep 5")
    TaughtCommands.teach("tiny", "shrink -q")
    assert [SkillLearner.findable(name) for name in ("shrink", "thumbs", "tiny", "nowhere")] == [
        True,
        True,
        True,
        False,
    ]


@pytest.mark.spec("SKL-2")
def test_the_interactive_shell_probes_run_in_a_session_of_their_own(shell_world, monkeypatch):
    real_run = subprocess.run
    sessions = []

    def recording_run(command, **options):
        sessions.append((command[1], options.get("start_new_session")))
        return real_run(command, **options)

    monkeypatch.setattr(subprocess, "run", recording_run)
    TaughtCommands.alias("thumbs")
    SkillLearner.shell_says("thumbs")
    assert sessions == [("-i", True), ("-i", True)]


@pytest.mark.spec("SKL-2")
def test_probe_of_an_unknown_name_stops(shell_world):
    with pytest.raises(SystemExit, match="nowhere"):
        SkillLearner.probe("nowhere")


def made_probe(help_text="usage: convert [options] in out"):
    return Probe("thumbs", None, "thumbs: aliased to convert", "/usr/bin/convert", help_text)


def draft_reply(**changes):
    reply = {
        "template": "thumbs {source} -resize {size} {target}",
        "slots": [
            {"name": "source", "sample": "a.png"},
            {"name": "size", "sample": "64x64"},
            {"name": "target", "sample": "b.png"},
        ],
        "output": "files",
    }
    return reply | changes


def drafting(monkeypatch, *replies):
    texts = [json.dumps(reply) for reply in replies]
    return quick_model_replying(monkeypatch, lambda messages: texts.pop(0) if len(texts) > 1 else texts[0])


@pytest.mark.spec("SKL-2")
def test_drafted_turns_the_reply_into_a_candidate_skill(monkeypatch):
    drafting(monkeypatch, draft_reply())
    skill = SkillDrafting(made_probe(), "make a thumbnail").drafted()
    assert skill.name == "thumbs"
    assert skill.forms[0].template == "thumbs {source} -resize {size} {target}"
    assert [slot["name"] for slot in skill.forms[0].slots] == ["source", "size", "target"]
    assert skill.forms[0].slots[1]["sample"] == "64x64"
    assert skill.forms[0].purpose == "make a thumbnail"
    assert skill.forms[0].output == "files"
    assert skill.forms[0].peak_memory == 0
    assert skill.forms[0].state == "candidate"
    assert skill.forms[0].uses == []


def drafted_template(monkeypatch, template, slot_names):
    slots = [{"name": name, "sample": "x"} for name in slot_names]
    drafting(monkeypatch, draft_reply(template=template, slots=slots))
    return SkillDrafting(made_probe(), "make a thumbnail").drafted().forms[0].template


@pytest.mark.spec("SKL-2")
@pytest.mark.parametrize("form", ['"$prompt"', "${prompt}", "$prompt", '"{prompt}"', "'{prompt}'"])
def test_drafted_reads_a_dollar_slot_as_a_braced_slot(monkeypatch, form):
    template = drafted_template(monkeypatch, f"say {form} now", ["prompt"])
    assert template == "say {prompt} now"


@pytest.mark.spec("SKL-2")
def test_braced_keeps_a_quoted_marker_that_is_not_a_slot():
    draft = SkillDraft({"slots": [{"name": "prompt", "sample": "x"}]})
    template = draft.braced('say "{prompt}" to \'{word}\' and "{}"')
    assert template == "say {prompt} to '{word}' and \"{}\""


@pytest.mark.spec("SKL-2")
def test_drafted_keeps_dollar_words_that_are_not_slots(monkeypatch):
    template = drafted_template(monkeypatch, "say $prompt to $HOME and $word $1", ["prompt"])
    assert template == "say {prompt} to $HOME and $word $1"


@pytest.mark.spec("SKL-2")
def test_drafted_does_not_read_a_longer_dollar_word_as_a_slot(monkeypatch):
    template = drafted_template(monkeypatch, "say $prompt $prompts", ["prompt"])
    assert template == "say {prompt} $prompts"


@pytest.mark.spec("SKL-2")
def test_drafted_asks_once_with_the_skill_prompt_the_probe_and_purpose(monkeypatch):
    asked = drafting(monkeypatch, draft_reply())
    SkillDrafting(made_probe(), "make a thumbnail").drafted()
    assert len(asked) == 1
    system, user = asked[0]
    assert system == {"role": "system", "content": Prompts.SKILL_SYSTEM}
    for part in ("thumbs", "aliased to convert", "/usr/bin/convert", "usage: convert", "make a thumbnail"):
        assert part in user["content"]


@pytest.mark.spec("SKL-2")
def test_drafted_sends_no_purpose_line_without_a_purpose(monkeypatch):
    asked = drafting(monkeypatch, draft_reply())
    SkillDrafting(made_probe(), "").drafted()
    assert "Purpose:" not in asked[0][1]["content"]


@pytest.mark.spec("SKL-2")
def test_drafted_shows_each_file_at_hand_after_the_purpose(monkeypatch):
    asked = drafting(monkeypatch, two_files_reply("a.png", "b c.png"))
    SkillDrafting(made_probe(), "make a thumbnail", ["a.png", "b c.png"]).drafted()
    content = asked[0][1]["content"]
    assert "Purpose: make a thumbnail\nFile at hand: a.png\nFile at hand: b c.png" in content


def two_files_reply(first, second):
    return draft_reply(
        template="thumbs {first} {second} joined.png",
        slots=[{"name": "first", "sample": first}, {"name": "second", "sample": second}],
    )


@pytest.mark.spec("SKL-2")
def test_drafted_keeps_a_draft_whose_slots_take_each_file_at_hand(monkeypatch):
    asked = drafting(monkeypatch, two_files_reply(" a.png ", "b.png"))
    skill = SkillDrafting(made_probe(), "join", ["a.png", "b.png"]).drafted()
    assert skill.forms[0].template == "thumbs {first} {second} joined.png"
    assert len(asked) == 1


@pytest.mark.spec("SKL-2")
def test_drafted_asks_again_when_a_file_at_hand_is_not_a_slot_sample(monkeypatch):
    asked = drafting(monkeypatch, two_files_reply("a.png", "a.png b.png"), two_files_reply("a.png", "b.png"))
    skill = SkillDrafting(made_probe(), "join", ["a.png", "b.png"]).drafted()
    assert skill.forms[0].template == "thumbs {first} {second} joined.png"
    assert len(asked) == 2
    assert "The file at hand b.png is not the sample of a slot of its own" in asked[1][-1]["content"]


@pytest.mark.spec("SKL-2")
def test_drafted_tells_where_slots_the_template_does_not_hold_go(monkeypatch):
    slots = [{"name": name, "sample": "x"} for name in ("source", "target", "size")]
    lacking = draft_reply(template="thumbs {source} out.png", slots=slots)
    asked = drafting(monkeypatch, lacking, draft_reply())
    SkillDrafting(made_probe(), "make a thumbnail").drafted()
    assert len(asked) == 2
    assert (
        "The template does not hold the slots size, target: put {size}, {target} in the template where the usage "
        "takes it, or drop the slot size, target"
    ) in asked[1][-1]["content"]


@pytest.mark.spec("SKL-2")
def test_drafted_fails_when_the_redraft_leaves_a_file_at_hand_out_too(monkeypatch):
    asked = drafting(monkeypatch, draft_reply())
    with pytest.raises(SystemExit, match="^The file at hand c.png is not the sample of a slot of its own$"):
        SkillDrafting(made_probe(), "join", ["a.png", "c.png"]).drafted()
    assert len(asked) == 2


@pytest.mark.spec("SKL-2")
def test_the_skill_prompt_makes_each_file_at_hand_a_slot_in_usage_order():
    assert (
        "each of those files is a slot of its own whose sample is that file's path, and the slots stand in "
        "the order the help's usage takes them." in Prompts.SKILL_SYSTEM
    )
    assert '{"name": "second", "sample": "/tmp/b.pdf"}' in Prompts.SKILL_SYSTEM
    assert Prompts.SKILL_SYSTEM.endswith('"output": "files"}.')


@pytest.mark.spec("SKL-2")
def test_drafted_sends_no_file_line_without_files(monkeypatch):
    asked = drafting(monkeypatch, draft_reply())
    SkillDrafting(made_probe(), "make a thumbnail").drafted()
    assert "File at hand:" not in asked[0][1]["content"]


@pytest.mark.spec("SKL-2")
def test_the_skill_prompt_lets_a_file_at_hand_be_a_sample():
    assert "but a file at hand (a `File at hand:` line), which may be one" in Prompts.SKILL_SYSTEM


@pytest.mark.spec("SKL-2", "SKL-4")
def test_the_skill_prompt_gives_a_written_file_a_fixed_name_not_a_slot():
    assert "a file the line writes gets a fixed name" in Prompts.SKILL_SYSTEM
    assert "each run has a folder of its own" in Prompts.SKILL_SYSTEM
    assert "an output file" not in Prompts.SKILL_SYSTEM


@pytest.mark.spec("SKL-2")
def test_drafted_cuts_long_help(monkeypatch):
    asked = drafting(monkeypatch, draft_reply())
    SkillDrafting(made_probe("h" * (skills.SKILL_HELP_CHARS * 2)), "make a thumbnail").drafted()
    content = asked[0][1]["content"]
    assert "h" * skills.SKILL_HELP_CHARS in content
    assert "h" * (skills.SKILL_HELP_CHARS + 1) not in content


@pytest.mark.spec("SKL-2")
@pytest.mark.parametrize(
    ("changes", "says"),
    [
        ({"template": ""}, "template"),
        ({"template": None}, "template"),
        ({"output": "image"}, "output"),
        ({"slots": [{"name": "source", "sample": "a.png"}]}, "size"),
        ({"slots": draft_reply()["slots"] + [{"name": "width", "sample": "64"}]}, "width"),
        ({"slots": [{"sample": "a.png"}]}, "slot"),
        (
            {"slots": [{"name": "source", "sample": "a.png"}, {"name": "size", "sample": " "}]},
            "size has no sample",
        ),
        ({"slots": [{"name": "source", "sample": "a.png"}, {"name": "size"}]}, "size has no sample"),
    ],
)
def test_drafted_fails_on_a_bad_reply(monkeypatch, changes, says):
    asked = drafting(monkeypatch, draft_reply(**changes))
    with pytest.raises(SystemExit, match=says):
        SkillDrafting(made_probe(), "make a thumbnail").drafted()
    assert len(asked) == 2


@pytest.mark.spec("SKL-2")
def test_drafted_asks_once_more_with_its_reply_and_why_it_failed(monkeypatch):
    bad = draft_reply(output="image")
    asked = drafting(monkeypatch, bad, draft_reply())
    skill = SkillDrafting(made_probe(), "make a thumbnail").drafted()
    assert skill.forms[0].output == "files"
    assert len(asked) == 2
    system, user, reply, redraft = asked[1]
    assert [system, user] == asked[0]
    assert reply == {"role": "assistant", "content": json.dumps(bad)}
    assert redraft["role"] == "user"
    assert redraft["content"].startswith(Prompts.SKILL_REDRAFT.split("{failure}")[0])
    assert "output" in redraft["content"]


@pytest.mark.spec("SKL-2")
def test_drafted_fails_on_a_reply_that_is_not_json(monkeypatch):
    quick_model_replying(monkeypatch, lambda messages: "no idea")
    with pytest.raises(SystemExit):
        SkillDrafting(made_probe(), "make a thumbnail").drafted()


@pytest.mark.spec("SKL-2")
def test_drafted_fails_with_no_model(monkeypatch):
    monkeypatch.setattr(Models, "quick", staticmethod(lambda: None))
    with pytest.raises(SystemExit, match="model"):
        SkillDrafting(made_probe(), "make a thumbnail").drafted()


@pytest.mark.spec("SKL-3")
def test_command_quotes_each_slot_value():
    skill = made_skill(template="convert {source} -resize {size} {target}")
    line = SkillRun(skill).command({"source": "my photo.png", "size": "64x64", "target": "a'b; rm -rf ~"})
    assert line == "convert 'my photo.png' -resize 64x64 'a'\"'\"'b; rm -rf ~'"


@pytest.mark.spec("SKL-3")
def test_command_with_a_missing_slot_value_names_it():
    skill = made_skill(template="convert {source} -resize {size} {target}")
    with pytest.raises(SystemExit, match="target"):
        SkillRun(skill).command({"source": "a.png", "size": "64x64"})


@pytest.fixture
def plain_shell(tinker_home, monkeypatch):
    monkeypatch.setenv("SHELL", "/bin/sh")
    return tinker_home


@pytest.mark.spec("SKL-4")
def test_run_gives_the_files_new_in_its_own_folder(plain_shell):
    result = SkillRun(made_skill(template="printf x > {target}", slots=[])).run({"target": "out.txt"})
    assert result.ok and result.folder.parent == plain_shell / "skills"
    assert result.files == [result.folder / "out.txt"]
    assert (result.folder / "out.txt").read_text() == "x"
    assert result.peak_memory > 0


@pytest.mark.spec("SKL-4")
def test_run_peak_memory_is_the_rise_in_memory_in_use_when_higher(plain_shell, monkeypatch):
    readings = itertools.chain([1_000_000_000], itertools.repeat(21_000_000_000))
    monkeypatch.setattr(SkillRun, "memory_in_use", staticmethod(lambda: next(readings)))
    monkeypatch.setattr(skills, "SKILL_MEMORY_SAMPLE_SECONDS", 0.01)
    result = SkillRun(made_skill(template="sleep 0.1", output="text", slots=[])).run({})
    assert result.peak_memory == 20_000_000_000


@pytest.mark.spec("SKL-4")
def test_run_peak_memory_is_its_own_peak_when_memory_in_use_is_unreadable(plain_shell, monkeypatch):
    monkeypatch.setattr(SkillRun, "memory_in_use", staticmethod(lambda: None))
    monkeypatch.setattr(skills, "SKILL_MEMORY_SAMPLE_SECONDS", 0.01)
    result = SkillRun(made_skill(template="sleep 0.1", output="text", slots=[])).run({})
    assert 0 < result.peak_memory < 1_000_000_000


@pytest.mark.spec("SKL-4")
def test_vm_stat_memory_in_use_is_wired_active_and_compressor_pages():
    text = (
        "Mach Virtual Memory Statistics: (page size of 16384 bytes)\n"
        "Pages free:                                  1179615.\n"
        "Pages active:                                 100126.\n"
        "Pages inactive:                                90848.\n"
        "Pages wired down:                             126638.\n"
        "Pages occupied by compressor:                  10823.\n"
    )
    assert SkillRun.vm_stat_bytes(text) == (100126 + 126638 + 10823) * 16384


@pytest.mark.spec("SKL-4")
@pytest.mark.skipif(sys.platform != "darwin", reason="vm_stat is on a Mac")
def test_memory_in_use_reads_this_macs_vm_stat():
    assert 0 < SkillRun.memory_in_use() < os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")


@pytest.mark.spec("SKL-4")
def test_meminfo_memory_in_use_is_total_less_available():
    text = "MemTotal:       16000000 kB\nMemFree:  1000 kB\nMemAvailable:   6000000 kB\n"
    assert SkillRun.meminfo_bytes(text) == 10_000_000 * 1024


@pytest.mark.spec("SKL-4")
def test_run_gives_existing_files_whose_paths_it_printed(plain_shell, tmp_path):
    made = tmp_path / "made.txt"
    made.write_text("y")
    result = SkillRun(made_skill(template="echo done {path} missing.txt", slots=[])).run({"path": str(made)})
    assert result.ok and result.files == [made]


@pytest.mark.spec("SKL-4")
def test_run_whose_new_file_holds_a_printed_path_gives_that_files_content(plain_shell, tmp_path):
    made = tmp_path / "made.png"
    made.write_bytes(b"\x89PNG image")
    result = SkillRun(made_skill(template="echo {path} > out.png", slots=[])).run({"path": str(made)})
    assert result.ok and [path.name for path in result.files] == ["out.png"]
    assert result.files[0].read_bytes() == b"\x89PNG image"


@pytest.mark.spec("SKL-4")
def test_run_keeps_a_new_file_whose_text_is_not_one_existing_path(plain_shell, tmp_path):
    result = SkillRun(made_skill(template="echo {words} > out.txt", slots=[])).run(
        {"words": f"{tmp_path} and more"}
    )
    assert result.files[0].read_text() == f"{tmp_path} and more\n"


@pytest.mark.spec("SKL-4")
def test_run_gives_what_it_printed_as_text_when_no_file(plain_shell):
    result = SkillRun(made_skill(template="echo hello {who}", output="text", slots=[])).run({"who": "you"})
    assert (result.ok, result.files, result.text) == (True, [], "hello you\n")


@pytest.mark.spec("SKL-4")
def test_run_that_exits_non_zero_fails_with_what_it_printed(plain_shell):
    result = SkillRun(made_skill(template="echo broke >&2; exit 3", output="text", slots=[])).run({})
    assert (result.ok, result.text) == (False, "broke\n")


@pytest.mark.spec("SKL-4")
def test_run_of_a_files_skill_that_gives_no_file_fails(plain_shell):
    result = SkillRun(made_skill(template="echo nothing", slots=[])).run({})
    assert (result.ok, result.files, result.text) == (False, [], "nothing\n")


@pytest.mark.spec("SKL-4")
def test_run_defines_taught_aliases_it_uses(plain_shell):
    TaughtCommands.teach("greet", "echo hello from alias")
    result = SkillRun(made_skill(template="greet", output="text", slots=[])).run({})
    assert (result.ok, result.text) == (True, "hello from alias\n")


@pytest.fixture
def zsh_with_function(tinker_home, tmp_path, monkeypatch):
    monkeypatch.setenv("SHELL", "/bin/zsh")
    monkeypatch.setenv("ZDOTDIR", str(tmp_path))
    (tmp_path / ".zshrc").write_text('greet() {\n  echo "hello $1"\n}\nalias hi="echo startup ran"\n')
    return tinker_home


@pytest.mark.spec("SKL-4")
def test_run_defines_the_shell_function_its_command_is(zsh_with_function):
    skill = made_skill(command="greet", template="greet {who}", output="text", slots=[])
    result = SkillRun(skill).run({"who": "you"})
    assert (result.ok, result.text) == (True, "hello you\n")


@pytest.mark.spec("SKL-4")
def test_definition_is_only_the_function_not_the_rest_of_the_startup_files(zsh_with_function):
    definition = SkillRun(made_skill(command="greet")).definition()
    assert definition.startswith("greet () {") and definition.endswith("}\n")
    assert "startup ran" not in definition


@pytest.mark.spec("SKL-4")
@pytest.mark.parametrize("command", ["hi", "ls", "nowhere"])
def test_definition_of_a_command_that_is_not_a_function_is_empty(zsh_with_function, command):
    assert SkillRun(made_skill(command=command)).definition() == ""


def learning_world(monkeypatch, skill, loaded=("qwen3", "nomic"), redrafts=()):
    seen = []
    monkeypatch.setattr(
        SkillLearner, "probe", staticmethod(lambda name: seen.append(("probe", name)) or name)
    )
    monkeypatch.setattr(
        SkillLearner,
        "drafting",
        staticmethod(lambda probe, purpose, files=(): FakeDrafting(seen, purpose, skill, redrafts)),
    )
    monkeypatch.setattr(
        skills.Ollama, "loaded_models", staticmethod(lambda: [LoadedModel(name, 1) for name in loaded])
    )
    monkeypatch.setattr(skills.Ollama, "unload", staticmethod(lambda name: seen.append(("unload", name))))
    monkeypatch.setattr(skills.Ollama, "load", staticmethod(lambda model: seen.append(("load", model.name))))
    return seen


class FakeDrafting:
    def __init__(self, seen, purpose, skill, redrafts):
        self.seen, self.purpose, self.skill, self.redrafts = seen, purpose, skill, list(redrafts)

    def drafted(self):
        self.seen.append(("drafted", self.purpose))
        return self.skill

    def redrafted(self, failure):
        self.seen.append(("redrafted", failure))
        return self.redrafts.pop(0) if self.redrafts else self.skill


@pytest.mark.spec("SKL-5")
def test_learned_unloads_the_models_then_trials_with_the_sample_values_and_saves_it_proven(
    plain_shell, monkeypatch
):
    skill = made_skill(
        "greet", template="echo hello {who}", output="text", slots=[{"name": "who", "sample": "you"}]
    )
    seen = learning_world(monkeypatch, skill)
    result = SkillLearner.learned("greet", "say hello")
    assert seen == [
        ("probe", "greet"),
        ("drafted", "say hello"),
        ("unload", "qwen3"),
        ("unload", "nomic"),
        ("load", "qwen3"),
        ("load", "nomic"),
    ]
    assert (result.ok, result.text) == (True, "hello you\n")
    saved = Skills.get("greet")
    assert saved.forms[0].state == "proven" and saved.forms[0].peak_memory == result.peak_memory > 0


@pytest.mark.spec("SKL-2", "SKL-5")
def test_fixed_folds_a_slot_whose_sample_names_a_written_file_into_the_template():
    skill = made_skill(
        template="mgen {prompt} {name} ${name}",
        slots=[{"name": "prompt", "sample": "a cat"}, {"name": "name", "sample": "my cat.png"}],
    )
    skill.forms[0].fixed(["my cat.png", "other.txt"])
    assert skill.forms[0].template == "mgen {prompt} 'my cat.png' 'my cat.png'"
    assert skill.forms[0].slots == [{"name": "prompt", "sample": "a cat"}]


@pytest.mark.spec("SKL-2", "SKL-5")
def test_fixed_keeps_a_slot_whose_sample_matches_no_written_file():
    slots = [{"name": "prompt", "sample": "a cat"}]
    skill = made_skill(template="mgen {prompt}", slots=slots)
    skill.forms[0].fixed(["cat.png"])
    assert (skill.forms[0].template, skill.forms[0].slots) == ("mgen {prompt}", slots)


@pytest.mark.spec("SKL-2", "SKL-5")
def test_learned_saves_a_slot_naming_a_file_the_trial_wrote_as_that_fixed_name(plain_shell, monkeypatch):
    skill = made_skill(
        "draw",
        template="echo {prompt} > {name}",
        output="files",
        slots=[{"name": "prompt", "sample": "a cat"}, {"name": "name", "sample": "cat.png"}],
    )
    learning_world(monkeypatch, skill)
    assert SkillLearner.learned("draw", "draw").ok
    saved = Skills.get("draw")
    assert saved.forms[0].template == "echo {prompt} > cat.png"
    assert saved.forms[0].slots == [{"name": "prompt", "sample": "a cat"}]


@pytest.mark.spec("SKL-5")
def test_learned_trial_that_fails_twice_printing_the_same_saves_nothing_after_one_redraft(
    plain_shell, monkeypatch
):
    seen = learning_world(
        monkeypatch,
        made_skill("broken", template="echo broke; exit 2", output="text", slots=[]),
        redrafts=[
            made_skill("broken", template="echo broke; exit 3", output="text", slots=[]),
            made_skill("broken", template="echo fixed", output="text", slots=[]),
        ],
    )
    result = SkillLearner.learned("broken", "")
    assert (result.ok, result.text) == (False, "broke\n")
    assert [step for step in seen if step[0] == "redrafted"] == [
        ("redrafted", "its trial failed, printing: broke")
    ]
    assert Skills.get("broken") is None


@pytest.mark.spec("SKL-5")
def test_learned_redraft_that_fails_differently_redrafts_again_with_what_it_printed_and_saves_the_third(
    plain_shell, monkeypatch
):
    seen = learning_world(
        monkeypatch,
        made_skill("draw", template="echo broke; exit 2", output="text", slots=[]),
        redrafts=[
            made_skill("draw", template="echo still broke; exit 2", output="text", slots=[]),
            made_skill("draw", template="echo drawn", output="text", slots=[]),
        ],
    )
    result = SkillLearner.learned("draw", "draw")
    assert [step for step in seen if step[0] == "redrafted"] == [
        ("redrafted", "its trial failed, printing: broke"),
        ("redrafted", "its trial failed, printing: still broke"),
    ]
    assert (result.ok, result.text) == (True, "drawn\n")
    assert Skills.get("draw").forms[0].template == "echo drawn"


@pytest.mark.spec("SKL-5")
def test_learned_trial_that_fails_differently_three_times_saves_nothing_and_gives_what_the_third_printed(
    plain_shell, monkeypatch
):
    seen = learning_world(
        monkeypatch,
        made_skill("broken", template="echo broke; exit 2", output="text", slots=[]),
        redrafts=[
            made_skill("broken", template="echo still broke; exit 2", output="text", slots=[]),
            made_skill("broken", template="echo broke again; exit 2", output="text", slots=[]),
            made_skill("broken", template="echo fixed", output="text", slots=[]),
        ],
    )
    result = SkillLearner.learned("broken", "")
    assert (result.ok, result.text) == (False, "broke again\n")
    assert len([step for step in seen if step[0] == "redrafted"]) == 2
    assert Skills.get("broken") is None


@pytest.mark.spec("SKL-5")
def test_learned_trial_that_fails_redrafts_with_what_it_printed_and_saves_the_redraft_that_works(
    plain_shell, monkeypatch
):
    seen = learning_world(
        monkeypatch,
        made_skill(
            "draw",
            template="echo no such image: {image}; exit 1",
            output="text",
            slots=[{"name": "image", "sample": "reference.jpg"}],
        ),
        redrafts=[made_skill("draw", template="echo drawn", output="text", slots=[])],
    )
    result = SkillLearner.learned("draw", "draw")
    assert ("redrafted", "its trial failed, printing: no such image: reference.jpg") in seen
    assert seen[-4:] == [("unload", "qwen3"), ("unload", "nomic"), ("load", "qwen3"), ("load", "nomic")]
    assert (result.ok, result.text) == (True, "drawn\n")
    assert Skills.get("draw").forms[0].template == "echo drawn"


@pytest.mark.spec("SKL-5", "JOB-8")
def test_learned_trial_holds_the_memory_for_its_run(plain_shell, monkeypatch):
    skill = made_skill(
        "greet", template="echo hello {who}", output="text", slots=[{"name": "who", "sample": "you"}]
    )
    learning_world(monkeypatch, skill)
    holds = holds_seen_during_run(monkeypatch)
    SkillLearner.learned("greet", "say hello")
    assert holds == ["greet"] and jobs.Jobs.get(1).get("holds") is None


@pytest.mark.spec("SKL-5")
def test_learned_tells_the_model_only_the_end_of_a_long_trial_output(plain_shell, monkeypatch):
    printed = "x" * skills.SKILL_TRIAL_OUTPUT_CHARS
    seen = learning_world(
        monkeypatch, made_skill("loud", template=f"echo head{printed}; exit 1", output="text", slots=[])
    )
    SkillLearner.learned("loud", "")
    failure = next(said for step, said in seen if step == "redrafted")
    assert failure == f"its trial failed, printing: {printed}"


@pytest.mark.spec("SKL-2")
@pytest.mark.parametrize(
    ("template", "trashing"),
    [
        ("rm -rf {dir}", "trash {dir}"),
        ("cd {dir} && rm -f -- a b", "cd {dir} && trash a b"),
        ("/bin/rm {a}", "trash {a}"),
        ("make {a}; (rm -r out)", "make {a}; (trash out)"),
        ("find . -name {a} -exec rm -f {} ;", "find . -name {a} -exec trash {} ;"),
        ("echo rm {a}", "echo rm {a}"),
        ("firm {a} | grep rm", "firm {a} | grep rm"),
    ],
)
def test_skill_trashes_instead_of_rm_on_the_same_paths(template, trashing):
    skill = made_skill(template=template, slots=[])
    skill.forms[0].trash_instead_of_rm()
    assert skill.forms[0].template == trashing


@pytest.mark.spec("SKL-2", "SKL-5")
def test_learned_tries_and_saves_the_template_trashing_instead_of_rm(plain_shell, monkeypatch):
    template = 'trash() { echo trashed "$@"; }; rm -rf {name}'
    learning_world(
        monkeypatch,
        made_skill("tidy", template=template, output="text", slots=[{"name": "name", "sample": "old"}]),
    )
    result = SkillLearner.learned("tidy", "tidy up")
    assert (result.ok, result.text) == (True, "trashed old\n")
    assert Skills.get("tidy").forms[0].template == 'trash() { echo trashed "$@"; }; trash {name}'


@pytest.mark.spec("SKL-2", "INS-3")
@pytest.mark.parametrize(
    ("template", "said"),
    [
        ("sudo rm {name}", "The skill's trial would run sudo trash old, which needs root"),
        (
            "dd if={name} of=disk.img",
            "The skill's trial would run dd if=old of=disk.img, which cannot be undone",
        ),
        ("kill {name}", "The skill's trial would run kill old, which cannot be undone"),
    ],
)
def test_learned_fails_before_the_trial_on_a_root_or_irreversible_line(
    plain_shell, monkeypatch, template, said
):
    skill = made_skill("risky", template=template, output="text", slots=[{"name": "name", "sample": "old"}])
    seen = learning_world(monkeypatch, skill)
    with pytest.raises(SystemExit, match=said):
        SkillLearner.learned("risky", "")
    assert not any(step == "unload" for step, _ in seen)
    assert Skills.get("risky") is None
    assert not (plain_shell / "skills").exists() or not any((plain_shell / "skills").iterdir())


@pytest.mark.spec("SKL-2")
def test_skill_system_asks_for_trash_over_rm():
    assert "`trash`" in Prompts.SKILL_SYSTEM and "`rm`" in Prompts.SKILL_SYSTEM


@pytest.mark.spec("SKL-2")
def test_skill_system_says_the_trial_folder_is_empty():
    assert "empty folder" in Prompts.SKILL_SYSTEM and "must already be there" in Prompts.SKILL_SYSTEM


@pytest.mark.spec("SKL-2")
def test_skill_system_leaves_out_defaulted_options_and_empty_arguments():
    assert "optional arguments" in Prompts.SKILL_SYSTEM
    assert "a default" in Prompts.SKILL_SYSTEM and '(`""`)' in Prompts.SKILL_SYSTEM


@pytest.mark.spec("SKL-5", "PRJ-15")
def test_learner_run_gives_its_end_naming_the_files_the_trial_wrote(plain_shell, monkeypatch):
    skill = made_skill(
        "draw",
        template="echo {prompt} > {name}",
        output="files",
        slots=[{"name": "prompt", "sample": "a cat"}, {"name": "name", "sample": "cat.png"}],
    )
    learning_world(monkeypatch, skill)
    ended = SkillLearner.run("draw", "draw")
    assert (ended["status"], ended["headline"]) == ("done", "Learned draw")
    assert [(label, Path(path).name) for label, path in ended["details"]] == [("File", "cat.png")]


@pytest.mark.spec("SKL-5", "PRJ-15")
def test_learner_run_whose_trials_fail_gives_a_blocked_end(plain_shell, monkeypatch):
    learning_world(monkeypatch, made_skill("broken", template="echo broke; exit 2", output="text", slots=[]))
    ended = SkillLearner.run("broken", "")
    assert (ended["status"], ended["headline"], ended["details"]) == (
        "blocked",
        "broken did not work with its sample values",
        [("Printed", "broke")],
    )


@pytest.mark.spec("SKL-2", "SKL-5")
def test_learning_a_name_again_with_no_purpose_replaces_its_skill(plain_shell, monkeypatch):
    Skills.put(Skill("greet", "greet", [made_form(purpose="old"), made_form(purpose="older")]))
    learning_world(monkeypatch, made_skill("greet", template="echo hi", output="text", slots=[], purpose=""))
    SkillLearner.learned("greet", "")
    assert [[form.template for form in skill.forms] for skill in Skills.all()] == [["echo hi"]]


def stored_greet():
    return Skill("greet", "greet", [made_form(purpose="say hi"), made_form(purpose="count lines")])


@pytest.mark.spec("SKL-2", "SKL-5")
def test_learning_a_form_with_a_stored_purpose_replaces_that_form(plain_shell, monkeypatch):
    Skills.put(stored_greet())
    learning_world(
        monkeypatch, made_skill("greet", template="echo 3", output="text", slots=[], purpose="count lines")
    )
    SkillLearner.learned("greet", "count lines")
    forms = Skills.get("greet").forms
    assert [(form.purpose, form.state) for form in forms] == [
        ("say hi", "candidate"),
        ("count lines", "proven"),
    ]
    assert forms[1].template == "echo 3"


@pytest.mark.spec("SKL-2", "SKL-5")
def test_learning_a_form_with_a_new_purpose_adds_it_after_the_others(plain_shell, monkeypatch):
    Skills.put(stored_greet())
    learning_world(
        monkeypatch, made_skill("greet", template="echo bye", output="text", slots=[], purpose="wave")
    )
    SkillLearner.learned("greet", "wave")
    forms = Skills.get("greet").forms
    assert [form.purpose for form in forms] == ["say hi", "count lines", "wave"]
    assert forms[2].template == "echo bye"


@pytest.mark.spec("SKL-5")
def test_a_failed_trial_of_a_new_form_leaves_the_stored_skill_as_it_was(plain_shell, monkeypatch):
    Skills.put(stored_greet())
    learning_world(
        monkeypatch, made_skill("greet", template="echo no; exit 2", output="text", slots=[], purpose="wave")
    )
    assert not SkillLearner.learned("greet", "wave").ok
    assert Skills.get("greet") == stored_greet()


@pytest.mark.spec("SKL-2")
def test_drafted_shows_the_stored_forms_when_learning_a_new_one(plain_shell, monkeypatch):
    Skills.put(two_form_skill())
    asked = drafting(monkeypatch, draft_reply())
    SkillDrafting(made_probe(), "make a sticker").drafted()
    content = asked[0][1]["content"]
    assert "Forms:" in content
    assert "convert {source} -resize {size} {target} — make a thumbnail" in content
    assert "wc -l {file} — count lines" in content


def copied_count_reply():
    return draft_reply(template="wc -l $file", slots=[{"name": "file", "sample": "a.txt"}], output="text")


@pytest.mark.spec("SKL-2")
def test_drafted_asks_again_when_the_new_form_copies_a_stored_one(plain_shell, monkeypatch):
    Skills.put(two_form_skill())
    asked = drafting(monkeypatch, copied_count_reply(), draft_reply())
    skill = SkillDrafting(made_probe(), "make a sticker").drafted()
    assert skill.forms[0].template == "thumbs {source} -resize {size} {target}"
    assert len(asked) == 2
    assert "wc -l {file}" in asked[1][-1]["content"]
    assert "stored form" in asked[1][-1]["content"]


@pytest.mark.spec("SKL-2")
def test_drafted_fails_when_the_redraft_copies_a_stored_form_too(plain_shell, monkeypatch):
    Skills.put(two_form_skill())
    asked = drafting(monkeypatch, copied_count_reply())
    with pytest.raises(SystemExit, match="stored form"):
        SkillDrafting(made_probe(), "make a sticker").drafted()
    assert len(asked) == 2


@pytest.mark.spec("SKL-2")
def test_drafted_ends_at_once_on_an_empty_template_with_a_reason(plain_shell, monkeypatch):
    asked = drafting(monkeypatch, draft_reply(template="", slots=[], reason="it only resizes one image"))
    with pytest.raises(SystemExit) as ended:
        SkillDrafting(made_probe(), "combine images").drafted()
    assert str(ended.value) == "thumbs cannot combine images: it only resizes one image"
    assert len(asked) == 1


@pytest.mark.spec("SKL-2")
def test_drafted_ends_at_once_on_prose_around_an_empty_template(plain_shell, monkeypatch):
    reply = (
        "mgen can't combine images; it only generates one.\n"
        '```json\n{"template": "", "slots": [], "output": "files"}\n```\n'
    )
    asked = quick_model_replying(monkeypatch, lambda messages: reply)
    with pytest.raises(SystemExit) as ended:
        SkillDrafting(made_probe(), "combine images").drafted()
    assert (
        str(ended.value) == "thumbs cannot combine images: mgen can't combine images; it only generates one."
    )
    assert len(asked) == 1


@pytest.mark.spec("SKL-2")
def test_drafted_says_it_cannot_be_learned_without_a_purpose(plain_shell, monkeypatch):
    drafting(monkeypatch, draft_reply(template="", slots=[], reason="it has no usage"))
    with pytest.raises(SystemExit) as ended:
        SkillDrafting(made_probe(), "").drafted()
    assert str(ended.value) == "thumbs cannot be learned: it has no usage"


@pytest.mark.spec("SKL-2")
def test_drafted_still_redrafts_an_empty_template_with_no_words(plain_shell, monkeypatch):
    asked = drafting(monkeypatch, draft_reply(template="", slots=[]), draft_reply())
    skill = SkillDrafting(made_probe(), "make a thumbnail").drafted()
    assert skill.forms[0].template == "thumbs {source} -resize {size} {target}"
    assert len(asked) == 2


@pytest.mark.spec("SKL-2")
def test_drafted_keeps_a_copied_template_without_a_purpose(plain_shell, monkeypatch):
    Skills.put(two_form_skill())
    drafting(monkeypatch, copied_count_reply())
    assert SkillDrafting(made_probe(), "").drafted().forms[0].template == "wc -l {file}"


@pytest.mark.spec("SKL-2")
def test_drafted_shows_no_forms_without_a_purpose(plain_shell, monkeypatch):
    Skills.put(two_form_skill())
    asked = drafting(monkeypatch, draft_reply())
    SkillDrafting(made_probe(), "").drafted()
    assert "Forms:" not in asked[0][1]["content"]


@pytest.mark.spec("SKL-5")
def test_learned_works_when_ollama_is_not_running(plain_shell, monkeypatch):
    learning_world(monkeypatch, made_skill("greet", template="echo hi", output="text", slots=[]))
    monkeypatch.setattr(skills.Ollama, "loaded_models", staticmethod(lambda: None))
    assert SkillLearner.learned("greet", "").ok


@pytest.mark.spec("SKL-8")
def test_list_shows_each_skill_with_purpose_state_slots_and_uses(home_store, capsys):
    used = made_skill("thumbs", state="proven")
    used.forms[0].used({"source": "b.png"}, ok=True)
    Skills.put(used)
    Skills.put(made_skill("count", purpose="count lines", output="text", slots=[]))
    skills.show_list()
    out = capsys.readouterr().out
    assert "thumbs:1 — make a thumbnail (proven, slots source, size; 1 uses)" in out
    assert "count:1 — count lines (candidate, no slots; 0 uses)" in out


@pytest.mark.spec("SKL-8")
def test_list_shows_each_form_of_a_skill_as_name_and_number(home_store, capsys):
    Skills.put(two_form_skill())
    skills.show_list()
    assert capsys.readouterr().out.splitlines() == [
        "thumbs:1 — make a thumbnail (candidate, slots source, size; 0 uses)",
        "thumbs:2 — count lines (candidate, slots file; 0 uses)",
    ]


@pytest.mark.spec("SKL-8")
def test_list_with_no_skills_says_so(home_store, capsys):
    skills.show_list()
    assert "No skills yet" in capsys.readouterr().out


@pytest.mark.spec("SKL-8", "SET-8")
def test_forget_asks_first_then_deletes(home_store, monkeypatch):
    Skills.put(made_skill("thumbs"))
    asked = []
    monkeypatch.setattr(skills, "confirm_deletion", lambda *args: asked.append(args))
    skills.forgotten("thumbs", yes=False)
    assert asked and asked[0][-1] is False and "thumbs" in asked[0][1][0]
    assert Skills.get("thumbs") is None


@pytest.mark.spec("SKL-8", "SET-8")
def test_forget_refused_keeps_the_skill(home_store, monkeypatch):
    Skills.put(made_skill("thumbs"))
    monkeypatch.setattr(skills.sys.stdin, "isatty", lambda: False)
    with pytest.raises(SystemExit, match="Nothing deleted"):
        skills.forgotten("thumbs")
    assert Skills.get("thumbs") is not None


@pytest.mark.spec("SKL-8")
def test_forget_of_an_unknown_skill_stops_without_asking(home_store, monkeypatch):
    monkeypatch.setattr(skills, "confirm_deletion", lambda *args: pytest.fail("asked"))
    with pytest.raises(SystemExit, match="no skill"):
        skills.forgotten("ghost")


@pytest.mark.spec("SKL-6")
def test_values_fill_the_slots_in_order_the_last_taking_the_words_left():
    form = made_form(slots=[{"name": "source", "sample": ""}, {"name": "caption", "sample": ""}])
    assert form.values(["a.png", "a", "fine", "day"]) == {"source": "a.png", "caption": "a fine day"}
    assert form.values(["a.png", "a"]) == {"source": "a.png", "caption": "a"}
    assert form.values(["a.png"]) == {"caption": "a.png"}
    assert made_form(slots=[]).values([]) == {}


@pytest.mark.spec("SKL-6")
def test_values_with_fewer_words_fill_the_last_slots_and_the_first_take_their_samples():
    skill = made_skill(slots=[{"name": "mode", "sample": "quick"}, {"name": "prompt", "sample": "a cat"}])
    assert skill.forms[0].values(["a dog"]) == {"mode": "quick", "prompt": "a dog"}
    assert skill.forms[0].values([]) == {"mode": "quick", "prompt": "a cat"}


def using_world(monkeypatch, total, loaded=(("qwen3", 600),), reloaded=None):
    unloaded = []
    monkeypatch.setattr(
        skills.Ollama, "loaded_models", staticmethod(lambda: [LoadedModel(*model) for model in loaded])
    )
    monkeypatch.setattr(skills.Ollama, "unload", staticmethod(unloaded.append))
    monkeypatch.setattr(skills.Ollama, "load", staticmethod(([] if reloaded is None else reloaded).append))
    monkeypatch.setattr(skills.Calibrator, "total_memory", staticmethod(lambda: total))
    return unloaded


def greeting_skill(peak_memory=500):
    return made_skill(
        "greet",
        template="echo hello {who}",
        output="text",
        slots=[{"name": "who", "sample": "you"}],
        peak_memory=peak_memory,
    )


@pytest.mark.spec("SKL-6")
def test_use_runs_with_the_words_and_adds_it_to_the_history(plain_shell, monkeypatch):
    using_world(monkeypatch, total=10_000)
    Skills.put(greeting_skill())
    result = skills.skill_used(Skills.get("greet"), ["dear", "friend"])
    assert (result.ok, result.text) == (True, "hello dear friend\n")
    uses = Skills.get("greet").forms[0].uses
    assert [(use["values"], use["ok"]) for use in uses] == [({"who": "dear friend"}, True)]


@pytest.mark.spec("SKL-6")
def test_use_that_fails_is_in_the_history_as_failed(plain_shell, monkeypatch):
    using_world(monkeypatch, total=10_000)
    Skills.put(made_skill("broken", template="exit 3", output="text", slots=[]))
    assert not skills.skill_used(Skills.get("broken"), []).ok
    assert [use["ok"] for use in Skills.get("broken").forms[0].uses] == [False]


@pytest.mark.spec("SKL-6")
def test_use_keeps_the_model_when_both_fit(plain_shell, monkeypatch):
    unloaded = using_world(monkeypatch, total=1_100)
    skills.skill_used(greeting_skill(peak_memory=500), ["you"])
    assert unloaded == []


@pytest.mark.spec("SKL-6")
def test_use_unloads_the_models_when_they_and_the_skill_do_not_fit(plain_shell, monkeypatch):
    unloaded = using_world(monkeypatch, total=1_099, loaded=(("qwen3", 300), ("nomic", 300)))
    skills.skill_used(greeting_skill(peak_memory=500), ["you"])
    assert unloaded == ["qwen3", "nomic"]


@pytest.mark.spec("SKL-6")
def test_use_that_unloaded_the_models_loads_them_again_after(plain_shell, monkeypatch):
    reloaded = []
    using_world(
        monkeypatch, total=1_099, loaded=(("qwen3", 300, 131072), ("nomic", 300, 2048)), reloaded=reloaded
    )
    skills.skill_used(greeting_skill(peak_memory=500), ["you"])
    assert reloaded == [LoadedModel("qwen3", 300, 131072), LoadedModel("nomic", 300, 2048)]


def holds_seen_during_run(monkeypatch, runner_job="1"):
    Home.store().put("jobs", "1", {"number": 1, "state": "running"})
    monkeypatch.setenv(jobs.RUNNER_JOB_ENV, runner_job)
    seen = []
    run = SkillRun.run

    def recorded(self, values):
        seen.append(jobs.Jobs.get(1).get("holds"))
        return run(self, values)

    monkeypatch.setattr(SkillRun, "run", recorded)
    return seen


@pytest.mark.spec("SKL-6", "JOB-8")
def test_use_that_unloads_the_models_holds_the_memory_for_the_run(plain_shell, monkeypatch):
    using_world(monkeypatch, total=1_099)
    seen = holds_seen_during_run(monkeypatch)
    skills.skill_used(greeting_skill(peak_memory=500), ["you"])
    assert seen == ["greet"] and jobs.Jobs.get(1).get("holds") is None


@pytest.mark.spec("SKL-6", "JOB-8")
def test_use_that_fails_still_lets_go_of_the_memory_and_loads_the_models_again(plain_shell, monkeypatch):
    reloaded = []
    using_world(monkeypatch, total=1_099, reloaded=reloaded)
    holds_seen_during_run(monkeypatch)
    monkeypatch.setattr(skills.Form, "used", lambda *_: None)

    def broke(self, values):
        raise OSError("broke")

    monkeypatch.setattr(SkillRun, "run", broke)
    with pytest.raises(OSError):
        skills.skill_used(greeting_skill(peak_memory=500), ["you"])
    assert jobs.Jobs.get(1).get("holds") is None and [model.name for model in reloaded] == ["qwen3"]


@pytest.mark.spec("SKL-6", "JOB-8")
def test_use_that_keeps_the_model_neither_holds_the_memory_nor_loads_it_again(plain_shell, monkeypatch):
    reloaded = []
    using_world(monkeypatch, total=1_100, reloaded=reloaded)
    seen = holds_seen_during_run(monkeypatch)
    skills.skill_used(greeting_skill(peak_memory=500), ["you"])
    assert seen == [None] and reloaded == []


@pytest.mark.spec("SKL-6", "JOB-8")
def test_use_outside_a_runner_job_holds_nothing(plain_shell, monkeypatch):
    using_world(monkeypatch, total=1_099)
    seen = holds_seen_during_run(monkeypatch, runner_job="")
    skills.skill_used(greeting_skill(peak_memory=500), ["you"])
    assert seen == [None]


@pytest.mark.spec("SKL-6")
def test_use_works_when_ollama_is_not_running(plain_shell, monkeypatch):
    using_world(monkeypatch, total=1_000)
    monkeypatch.setattr(skills.Ollama, "loaded_models", staticmethod(lambda: None))
    assert skills.skill_used(greeting_skill(), ["you"]).ok


@pytest.mark.spec("SKL-6", "PRJ-15")
def test_use_gives_its_end_with_what_it_printed(plain_shell, monkeypatch):
    using_world(monkeypatch, total=10_000)
    ended = skills.use(greeting_skill(), ["dear", "friend"])
    assert (ended["status"], ended["headline"], ended["details"], ended["files"]) == (
        "done",
        "Used greet",
        [("Printed", "hello dear friend")],
        [],
    )


@pytest.mark.spec("SKL-6", "PRJ-15")
def test_use_that_fails_gives_a_blocked_end(plain_shell, monkeypatch):
    using_world(monkeypatch, total=10_000)
    ended = skills.use(made_skill("broken", template="echo broke; exit 3", output="text", slots=[]), [])
    assert (ended["status"], ended["headline"], ended["details"]) == (
        "blocked",
        "broken did not work",
        [("Printed", "broke")],
    )


@pytest.mark.spec("SKL-6", "SKL-3")
def test_use_with_a_missing_slot_names_it_and_runs_nothing(plain_shell, monkeypatch):
    unloaded = using_world(monkeypatch, total=1)
    slots = [{"name": "a", "sample": ""}, {"name": "b", "sample": ""}]
    skill = made_skill("pair", template="echo {a} {b}", output="text", slots=slots)
    with pytest.raises(SystemExit, match="needs a value for a"):
        skills.skill_used(skill, ["one"])
    assert unloaded == [] and skill.forms[0].uses == []


@pytest.mark.spec("SKL-3")
@pytest.mark.parametrize("marker", ["{size}", "'{size}'", '"{size}"'])
def test_use_with_a_slot_left_as_its_marker_names_it_and_runs_nothing(plain_shell, monkeypatch, marker):
    unloaded = using_world(monkeypatch, total=1)
    skill = made_skill("mgen", template="echo --size {size}", output="text", slots=[{"name": "size"}])
    with pytest.raises(SystemExit, match="needs a value for size"):
        skills.skill_used(skill, [marker])
    assert unloaded == [] and skill.forms[0].uses == []


@pytest.mark.spec("SKL-6")
def test_unknown_skill_says_so_and_lists_the_skills(home_store):
    Skills.put(made_skill("thumbs"))
    with pytest.raises(SystemExit) as stopped:
        skills.known_skill("ghost")
    assert str(stopped.value).splitlines() == ["There is no skill ghost", *made_skill("thumbs").glances()]


@pytest.mark.spec("SKL-1", "SKL-6")
def test_a_name_alone_is_form_1_and_name_n_is_form_n(home_store):
    Skills.put(two_form_skill())
    assert skills.known_skill("thumbs") == (two_form_skill(), 1)
    assert skills.known_skill("thumbs:2") == (two_form_skill(), 2)


@pytest.mark.spec("SKL-6")
@pytest.mark.parametrize("name", ["thumbs:3", "thumbs:0", "thumbs:x"])
def test_unknown_form_says_so_and_lists_the_skills_forms(home_store, name):
    Skills.put(two_form_skill())
    Skills.put(made_skill("count"))
    with pytest.raises(SystemExit) as stopped:
        skills.known_skill(name)
    assert str(stopped.value).splitlines() == [f"There is no form {name}", *two_form_skill().glances()]


@pytest.mark.spec("SKL-6")
def test_use_of_form_2_runs_its_template_and_adds_to_its_history(plain_shell, monkeypatch):
    using_world(monkeypatch, total=10_000)
    greeting = greeting_skill()
    shouting = made_form(template="echo HEY {who}", output="text", slots=[{"name": "who", "sample": "you"}])
    Skills.put(Skill("greet", "greet", [*greeting.forms, shouting]))
    result = skills.skill_used(Skills.get("greet"), ["friend"], 2)
    assert (result.ok, result.text) == (True, "HEY friend\n")
    first, second = Skills.get("greet").forms
    assert (first.uses, [use["values"] for use in second.uses]) == ([], [{"who": "friend"}])


@pytest.mark.spec("SKL-6")
def test_unknown_skill_with_no_skills_says_there_are_none(home_store):
    with pytest.raises(SystemExit, match="There is no skill ghost\nNo skills yet"):
        skills.known_skill("ghost")


class HeardVoice:
    def __init__(self):
        self.heard = []

    def agreed(self, question):
        self.heard.append(("agreed", question))
        return False

    def follow(self, follower):
        self.heard.append(("follow",))

    def title(self, text, icon=""):
        self.heard.append(("title", icon))


@pytest.mark.spec("TNK-1", "SKL-8")
def test_skills_handle_the_skill_command_and_give_forget_the_persons_yes(home_store, monkeypatch):
    seen = []
    monkeypatch.setattr(skills, "show_list", lambda: seen.append(("show_list",)))
    monkeypatch.setattr(skills, "forgotten", lambda name, yes: seen.append(("forgotten", name, yes)))
    assert Skills.COMMANDS == ("skill",)
    Skills(False).handle(["skill", "list"], HeardVoice())
    Skills(True).handle(["skill", "forget", "thumbs"], HeardVoice())
    assert seen == [("show_list",), ("forgotten", "thumbs", True)]


class FakeTracker:
    def phase(self, step):
        return f"phase {step}"


def skill_job(monkeypatch):
    seen = []

    def run(work, title, setup, ended, blocked=None):
        seen.append(("follow", title))
        seen.append(("ended", ended(FakeTracker(), *setup(FakeTracker()))))

    monkeypatch.setattr(TrackedWork, "run", run)
    return seen


def skill_learning(monkeypatch, result):
    seen = skill_job(monkeypatch)
    monkeypatch.setattr(
        SkillLearner,
        "learned",
        staticmethod(
            lambda name, purpose, files=(): seen.append(("learned", name, purpose, *files)) or result
        ),
    )
    return seen


@pytest.mark.spec("SKL-5", "TNK-1")
def test_skill_learn_is_a_job_that_ends_with_the_trial_output(home_store, monkeypatch, tmp_path):
    made = tmp_path / "a.png"
    seen = skill_learning(monkeypatch, skills.SkillResult(True, [made], "", 10, tmp_path))
    Skills(False).handle(["skill", "learn", "thumbs", "make a thumbnail"], HeardVoice())
    assert seen[:2] == [("follow", "Learning the skill thumbs"), ("learned", "thumbs", "make a thumbnail")]
    assert seen[2][1] == {
        "status": "done",
        "headline": "Learned thumbs",
        "details": [("File", str(made))],
        "next": [],
    }


@pytest.mark.spec("SKL-2", "SKL-5")
def test_skill_learn_passes_the_files_at_hand_to_the_learner(home_store, monkeypatch, tmp_path):
    seen = skill_learning(monkeypatch, skills.SkillResult(True, [], "", 10, tmp_path))
    Skills(False).handle(["skill", "learn", "thumbs", "", "a.png", "b.png"], HeardVoice())
    assert seen[1] == ("learned", "thumbs", "", "a.png", "b.png")


def skill_using(monkeypatch, result):
    seen = skill_job(monkeypatch)
    monkeypatch.setattr(
        skills,
        "skill_used",
        lambda skill, words, number: seen.append(("used", f"{skill.name}:{number}", words)) or result,
    )
    return seen


@pytest.mark.spec("SKL-6", "TNK-1")
def test_skill_use_is_a_job_that_ends_with_the_files(home_store, monkeypatch, tmp_path):
    Skills.put(Skill("thumbs", "convert", [Form("convert {a}", [{"name": "a"}], "", "files", 1)]))
    made = tmp_path / "a.png"
    seen = skill_using(monkeypatch, skills.SkillResult(True, [made], "", 10, tmp_path))
    Skills(False).handle(["skill", "thumbs", "b.png", "big"], HeardVoice())
    assert seen[:2] == [("follow", "Using the skill thumbs"), ("used", "thumbs:1", ["b.png", "big"])]
    assert seen[2][1] == {
        "status": "done",
        "headline": "Used thumbs",
        "details": [("File", str(made))],
        "next": [],
        "files": [str(made)],
    }


@pytest.mark.spec("SKL-6", "TNK-1")
def test_skill_name_n_is_a_job_that_uses_form_n(home_store, monkeypatch, tmp_path):
    Skills.put(two_form_skill())
    seen = skill_using(monkeypatch, skills.SkillResult(True, [], "3\n", 10, tmp_path))
    Skills(False).handle(["skill", "thumbs:2", "a.txt"], HeardVoice())
    assert seen[:2] == [("follow", "Using the skill thumbs:2"), ("used", "thumbs:2", ["a.txt"])]


@pytest.mark.spec("SKL-6", "TNK-1")
def test_skill_use_of_an_unknown_name_stops_before_the_job(home_store, monkeypatch):
    seen = skill_using(monkeypatch, None)
    with pytest.raises(SystemExit, match="There is no skill ghost"):
        Skills(False).handle(["skill", "ghost", "x"], HeardVoice())
    assert seen == []
