import re

import pytest
from conftest import MEASURED

from tinkerkit import cli, desk
from tinkerkit.commands import (
    BY_NAME,
    COMMANDS,
    GROUPS,
    CommandMenu,
    MenuAnswer,
    alternative_words,
    deletes,
    kind_of,
    offered_words,
    ref,
    refs,
    slash_matches,
    taught_command,
    word_matches,
)
from tinkerkit.messages import Text
from tinkerkit.settings import Config, Home
from tinkerkit.system import SYSTEM_WORDS


@pytest.mark.spec("CMD-1")
def test_every_command_is_defined_once_with_all_it_needs():
    names = [command.name for command in COMMANDS if command.name]
    assert len(names) == len(set(names))
    for command in COMMANDS:
        assert command.group in GROUPS and command.synopsis and command.what and command.rows
        assert command.words in (True, False) and command.kind in ("job", "glance", "pauses", "own")


@pytest.mark.spec("CMD-1")
def test_clear_and_reset_name_what_they_delete_as_tinkers_own_records():
    whats = {command.name: command.what for command in COMMANDS if command.name in ("clear", "reset")}
    assert all("Tinker's own records" in what for what in whats.values()) and len(whats) == 2


@pytest.mark.spec("SET-9")
def test_help_clear_names_exactly_the_parts_clear_deletes():
    clear = BY_NAME["clear"]
    parts = set(Home.parts()) | {"jobs", "read"}
    listed = set(re.findall(r"[a-z]+", clear.arguments[0].help)) - {"or"}
    row_words = {word for row, _ in clear.rows for word in re.findall(r"[a-z]+", row.removeprefix("clear"))}
    assert listed == parts and parts <= row_words
    assert all(re.search(rf"\b{part} [(\[]", clear.about) for part in parts)


@pytest.mark.spec("CMD-1")
def test_the_kind_of_a_command_and_of_its_actions_comes_from_the_table():
    assert [command.name for command in COMMANDS if command.kind == "job"] == [
        "task",
        "restart",
        "confirm",
        "amend",
        "add",
        "fix",
        "learn",
        "research",
        "ask",
        "teach",
        "exercise",
        "resume",
        "skill",
    ]
    assert [command.name for command in COMMANDS if command.kind == "pauses"] == [
        "chat",
        "instruct",
    ]


@pytest.mark.spec("CMD-1")
@pytest.mark.parametrize(
    "argv,kind",
    [
        (["read", "craft.md"], "glance"),
        (["read", "#1"], "glance"),
        (["read", "#1", "learn"], "job"),
        (["read", "#1", "learn", "retries"], "job"),
        (["read", "list", "2"], "glance"),
        (["read", "show", "#1"], "glance"),
        (["exercise", "status"], "glance"),
        (["learn", "rust"], "job"),
        (["learn", "ll", "ls -l"], "glance"),
        (["learn", "Python", "3.14"], "job"),
        (["learn", "gs", "=", "git", "status"], "glance"),
        (["help"], "glance"),
        (["history", "2"], "glance"),
        (["stop"], "own"),
        (["pause"], "own"),
        (["undo"], "own"),
        (["channel", "add"], "terminal"),
        (["channel", "remove"], "terminal"),
        (["channel", "start"], "terminal"),
        (["channel", "list"], "glance"),
        (["model"], "glance"),
        (["model", "calibrate"], "glance"),
        (["model", "calibrate", "qwen3"], "job"),
        (["model", "recipe"], "glance"),
        (["model", "recipe", "all"], "job"),
        (["dream"], "glance"),
        (["dream", "status"], "glance"),
        (["dream", "self"], "glance"),
        (["dream", "run"], "job"),
        (["skill", "learn", "thumbs"], "job"),
        (["skill", "list"], "glance"),
        (["skill", "forget", "thumbs"], "glance"),
        (["fly"], None),
        ([], None),
    ],
)
def test_the_kind_of_an_action_comes_from_its_command(argv, kind):
    assert kind_of(argv) == kind


@pytest.mark.spec("CMD-1")
def test_model_name_is_a_glance_even_for_a_model_never_measured(home_store):
    home_store.put("models", "measured", MEASURED)
    Config.save(embed_model="nomic")
    assert kind_of(["model", "measured"]) == "glance"
    assert kind_of(["model", "nomic"]) == "glance"
    assert kind_of(["model", "fresh"]) == "glance"


@pytest.mark.spec("JOB-1")
def test_model_of_an_embedding_model_not_yet_in_use_is_a_glance(home_store):
    Config.save(embed_model="nomic")
    assert kind_of(["model", "mxbai-embed"]) == "glance"


@pytest.mark.spec("CMD-1")
def test_the_command_line_and_the_conversation_read_the_table():
    on_the_command_line = set(cli.Cli.COMMANDS) | set(cli.Cli.TALK_COMMANDS) | {"help", "channel", "confirm"}
    assert on_the_command_line == {command.name for command in COMMANDS if command.cli}
    assert set(desk.Desk.COMMANDS) == {command.name for command in COMMANDS if command.chat}
    assert desk.USAGE["task"] == "✍️ Write `/task WHAT TO BUILD`, e.g. `/task a calculator in Python`"
    for command in cli.Cli.COMMANDS:
        parser = cli.Cli.parser(command)
        assert parser.description == BY_NAME[command].about
        assert {option.flag for option in BY_NAME[command].options} <= {
            flag for action in parser._actions for flag in action.option_strings
        }


@pytest.mark.spec("CMD-2")
def test_runs_and_what_deletes():
    assert [command.name for command in COMMANDS if command.run] == [
        "task",
        "restart",
        "confirm",
        "amend",
        "add",
        "fix",
        "resume",
    ]
    for command in [command for command in COMMANDS if command.run]:
        assert "--web" in {option.flag for option in command.options}, command.name
    assert [
        command.name for command in COMMANDS if "--confirm" in {option.flag for option in command.options}
    ] == ["task", "restart", "add", "fix"]
    assert [command.name for command in COMMANDS if command.deletes] == ["restart", "clear", "reset"]
    assert deletes(["clear", "memory"]) and deletes(["channel", "remove", "bot"])
    assert deletes(["memory", "forget", "a1b2c3"]) and not deletes(["memory", "traits"])
    assert not deletes(["memory", "forget", "t12"]) and kind_of(["memory", "forget", "t12"]) == "glance"
    assert not deletes(["memory", "forget", "r3"]) and not deletes(["memory", "routes"])
    assert kind_of(["memory"]) == "glance" and kind_of(["memory", "forget", "a1b2c3"]) == "glance"
    assert not deletes(["channel", "list"]) and not deletes(["status"]) and not deletes([])
    assert deletes(["skill", "forget", "thumbs"]) and not deletes(["skill", "list"])
    assert not deletes(["skill", "learn", "thumbs"])


@pytest.mark.spec("CMD-3")
def test_project_references():
    assert ref("@calc-py") == "calc-py" and ref("@a1b2c3") == "a1b2c3"
    assert ref("calc") is None and ref("@") is None and ref("") is None and ref("100") is None
    assert refs(["@calc", "add", "2"]) == ("calc", ["add", "2"])
    a_project_after_the_first_word = ["add", "@calc"]
    assert refs(a_project_after_the_first_word) == ("", a_project_after_the_first_word)
    assert refs([]) == ("", [])


@pytest.mark.spec("CLI-1")
@pytest.mark.parametrize(
    "words,taught",
    [
        (["gs", "=", "git", "status"], ("gs", "git status")),
        (["gs=git", "status"], ("gs", "git status")),
        (["serve", "python3 -m http.server"], ("serve", "python3 -m http.server")),
        (["ll", "none"], ("ll", "none")),
        (["Python", "3.14"], None),
        (["food", "bank", "inventory"], None),
        (["rust"], None),
    ],
)
def test_a_learn_is_a_command_only_when_its_words_say_so(words, taught):
    assert taught_command(words) == taught


def names(commands):
    return [command.name for command in commands]


def menu_on(text):
    menu = CommandMenu()
    menu.follow(text)
    return menu


def matched_names(menu):
    return names(match.command for match in menu.matches)


@pytest.mark.spec("MSG-10")
def test_slash_matches_name_starts_first_then_name_holds_in_table_order():
    chat = [command.name for command in COMMANDS if command.chat]
    assert names(slash_matches("/")) == chat
    assert names(slash_matches("/st")) == [
        "status",
        "stop",
        "restart",
        "system",
        "instruct",
        "instructions",
        "history",
    ]
    assert names(slash_matches("/mod")) == ["model"]
    assert names(slash_matches("/xyz")) == []


@pytest.mark.spec("SYS-3")
def test_system_is_a_chat_glance_whose_synopsis_words_are_the_system_checks():
    system = BY_NAME["system"]
    assert system.chat and kind_of(["system"]) == "glance"
    assert offered_words(system) == list(SYSTEM_WORDS)


@pytest.mark.spec("MSG-10")
def test_slash_matches_only_chat_commands_and_only_a_slash_word():
    not_chat = [command.name for command in COMMANDS if not command.chat and command.name]
    assert not set(names(slash_matches("/"))) & set(not_chat)
    assert slash_matches("task") == [] and slash_matches("") == [] and slash_matches("/task a") == []


@pytest.mark.spec("MSG-10")
def test_offered_words_are_action_words_then_synopsis_alternatives_once():
    assert offered_words(BY_NAME["model"]) == ["calibrate", "recipe"]
    assert offered_words(BY_NAME["jobs"]) == ["running", "queued", "stopped", "finished", "archived"]
    assert offered_words(BY_NAME["knowledge"]) == ["show", "find", "recent", "graph"]
    assert offered_words(BY_NAME["exercise"]) == ["status"]
    assert offered_words(BY_NAME["read"]) == ["list", "show", "rename", "forget"]
    assert offered_words(BY_NAME["skill"])[:2] == ["list", "forget"]
    assert offered_words(BY_NAME["channel"]) == ["add", "remove", "start"]
    assert offered_words(BY_NAME["task"]) == [] and offered_words(BY_NAME["restart"]) == []


@pytest.mark.spec("MSG-10")
def test_alternative_words_are_lowercase_words_opening_an_alternative_one_bracket_deep():
    assert alternative_words("open [a [b [deep]] | Cap | two words] x") == ["open", "a", "two"]


@pytest.mark.spec("MSG-10")
def test_word_matches_word_starts_first_then_word_holds():
    assert word_matches("/jobs r") == [(BY_NAME["jobs"], "running"), (BY_NAME["jobs"], "archived")]
    assert word_matches("/model re") == [(BY_NAME["model"], "recipe")]
    assert word_matches("/knowledge xyz") == []


@pytest.mark.spec("MSG-10")
def test_word_matches_only_a_second_word_of_a_chat_command():
    assert (
        word_matches("/jobs") == [] and word_matches("/jobs ") == [] and word_matches("/jobs running p") == []
    )
    assert (
        word_matches("jobs r") == [] and word_matches("/nosuch r") == [] and word_matches("/model all") == []
    )
    not_chat = [command.name for command in COMMANDS if not command.chat and command.name]
    assert all(word_matches(f"/{name} a") == [] for name in not_chat)


@pytest.mark.spec("MSG-10")
def test_the_menu_rows_show_the_name_its_synopsis_words_and_what_it_does():
    rows = menu_on("/tas").rows()
    task = BY_NAME["task"]
    assert rows == [(True, "/task", "WHAT TO BUILD", task.what)]
    assert menu_on("/runs").rows()[0][2] == ""


@pytest.mark.spec("MSG-10")
def test_up_and_down_move_the_current_row_scroll_eight_and_stop_at_the_ends():
    menu = menu_on("/")
    count = len(menu.matches)
    assert count > 9
    assert [row[1] for row in menu.rows()] == ["/" + name for name in matched_names(menu)[:8]]
    assert menu.press("up") == MenuAnswer(None, False) and menu.current == 0
    for _ in range(8):
        menu.press("down")
    rows = menu.rows()
    assert len(rows) == 8 and rows[-1] == (True, "/" + matched_names(menu)[8], *rows[-1][2:])
    assert rows[0][1] == "/" + matched_names(menu)[1]
    for _ in range(count + 3):
        menu.press("down")
    assert menu.current == count - 1 and menu.rows()[-1][0]
    for _ in range(count + 3):
        menu.press("up")
    assert menu.current == 0 and menu.rows()[0] == (True, "/" + matched_names(menu)[0], *menu.rows()[0][2:])


@pytest.mark.spec("MSG-10")
def test_tab_fills_the_line_and_closes_the_menu():
    menu = menu_on("/ru")
    assert menu.press("tab") == MenuAnswer("/runs ", False) and not menu.open
    menu = menu_on("/ta")
    assert menu.press("tab") == MenuAnswer("/task ", False) and not menu.open


@pytest.mark.spec("MSG-10")
def test_enter_sends_a_command_without_words_and_fills_one_that_takes_words():
    menu = menu_on("/ru")
    assert menu.press("enter") == MenuAnswer("/runs", True) and not menu.open
    menu = menu_on("/ta")
    assert menu.press("enter") == MenuAnswer("/task ", False) and not menu.open
    menu.follow("/task ")
    assert not menu.open


@pytest.mark.spec("MSG-10")
def test_enter_sends_a_fully_typed_command_that_takes_words():
    menu = menu_on("/task")
    assert menu.press("enter") == MenuAnswer("/task", True) and not menu.open


@pytest.mark.spec("MSG-10")
def test_esc_closes_the_menu_until_typing_narrows_it_again():
    menu = menu_on("/r")
    assert menu.press("esc") == MenuAnswer(None, False) and not menu.open
    menu.follow("/r")
    assert not menu.open
    menu.follow("/ru")
    assert menu.open and matched_names(menu) == ["runs", "run", "instruct", "instructions"]


@pytest.mark.spec("MSG-10")
def test_the_menu_offers_a_command_s_words_once_a_letter_is_typed():
    model = BY_NAME["model"]
    assert menu_on("/model r").rows() == [
        (True, "/model recipe", "", model.what),
        (False, "/model calibrate", "", model.what),
    ]
    assert not menu_on("/model ").open


@pytest.mark.spec("MSG-10")
def test_tab_fills_the_picked_word_and_enter_sends_it():
    menu = menu_on("/model r")
    assert menu.press("tab") == MenuAnswer("/model recipe ", False) and not menu.open
    menu = menu_on("/model r")
    assert menu.press("enter") == MenuAnswer("/model recipe", True) and not menu.open


@pytest.mark.spec("MSG-10")
def test_the_menu_is_closed_without_a_match_and_leaves_other_keys():
    menu = menu_on("/xyz")
    assert not menu.open and menu.press("down") is None and menu.press("enter") is None
    menu = menu_on("/r")
    assert menu.open and menu.press("left") is None and menu.press(Text("u")) is None
    assert menu.press("backspace") is None


def test_confirm_help_names_an_instructions_line():
    confirm = BY_NAME["confirm"]
    assert "an instruction's line" in confirm.what and "an instruction's command line" in confirm.about


def test_instruct_says_it_does_something_on_this_computer():
    assert (
        BY_NAME["instruct"].what
        == "do something on this computer with shell commands, each run once you confirm"
    )
