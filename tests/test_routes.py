import datetime

import pytest

from tinkerkit.memory.memories import Memories, Scratchpad
from tinkerkit.memory.routes import (
    SAID_FILLER,
    ChatEpisodes,
    Masked,
    Matched,
    RouteFeedback,
    Routes,
    filled,
    forget_route,
    is_correction,
    mask,
    show_routes,
    slotted,
    with_readings,
)
from tinkerkit.ranking import Retriever
from tinkerkit.settings import EVENTS_KEPT_PER_ITEM, Home

NOW = datetime.datetime(2026, 11, 20, 12, 0, 0)
LATER = NOW + datetime.timedelta(seconds=60)
TOO_LATE = NOW + datetime.timedelta(seconds=121)
AT = "2026-11-20T12:00:00"
KNOWN = {"MODEL": ["qwen3:8b", "gemma"], "SKILL": ["summarize"], "CHANNEL": ["telegram"]}


def add_route(pattern="show jobs", line="/jobs", source="model", **more):
    return {"op": "add", "pattern": pattern, "line": line, "source": source, **more}


@pytest.mark.spec("RTE-2")
def test_mask_lowercases_and_drops_punctuation_and_filler():
    masked = mask("Please, show me the JOBS!", KNOWN)

    assert masked == Masked(("jobs",), {})
    assert "please" in SAID_FILLER


@pytest.mark.spec("RTE-2")
def test_mask_puts_a_slot_for_each_known_value_in_order(tmp_path):
    masked = mask(
        f"Stop #3 and #12 in @codeforge, read {tmp_path} and https://example.com/a?b=1 with Qwen3:8b",
        KNOWN,
    )

    assert masked.words == (
        "stop",
        "JOB",
        "and",
        "JOB",
        "in",
        "PROJECT",
        "read",
        "PATH",
        "and",
        "URL",
        "with",
        "MODEL",
    )
    assert masked.values == {
        "JOB": ["#3", "#12"],
        "PROJECT": ["@codeforge"],
        "PATH": [str(tmp_path)],
        "URL": ["https://example.com/a?b=1"],
        "MODEL": ["qwen3:8b"],
    }


@pytest.mark.spec("RTE-2")
def test_mask_slots_skills_and_channels_and_leaves_a_missing_path_as_words(tmp_path):
    masked = mask(f"run summarize on telegram from {tmp_path}/nothing", KNOWN)

    assert masked.words[:4] == ("run", "SKILL", "on", "CHANNEL")
    assert "PATH" not in masked.words
    assert masked.values == {"SKILL": ["summarize"], "CHANNEL": ["telegram"]}


@pytest.mark.spec("RTE-2")
def test_mask_slots_a_bare_file_name_that_exists_in_the_folder_and_leaves_a_missing_one_as_words(tmp_path):
    (tmp_path / "photo.jpg").write_bytes(b"")

    masked = mask("resize photo.jpg and other.jpg", {**KNOWN, "FOLDER": tmp_path})

    assert masked.words == ("resize", "PATH", "and", "other", "jpg")
    assert masked.values == {"PATH": ["photo.jpg"]}
    assert slotted("sips -Z 100 photo.jpg", masked.values) == "sips -Z 100 PATH"
    assert filled("sips -Z 100 PATH", masked.values) == "sips -Z 100 photo.jpg"


@pytest.mark.spec("RTE-2")
def test_mask_looks_for_a_bare_file_name_in_the_current_folder_without_one_known(tmp_path, monkeypatch):
    (tmp_path / "notes.txt").write_text("")
    monkeypatch.chdir(tmp_path)

    assert mask("open notes.txt", KNOWN).values == {"PATH": ["notes.txt"]}


@pytest.mark.spec("RTE-2")
def test_filled_puts_the_values_back_in_the_slots_in_order_and_misses_a_slot_with_no_value():
    values = {"JOB": ["#3", "#12"], "PROJECT": ["@codeforge"]}

    assert filled("/stop JOB JOB PROJECT", values) == "/stop #3 #12 @codeforge"
    assert filled("none", values) == "none"
    assert filled("/stop JOB JOB", {"JOB": ["#3"]}) is None
    assert filled("/read PATH", {}) is None


@pytest.mark.spec("RTE-1", "RTE-5")
def test_an_added_route_is_a_candidate_with_the_next_id_and_its_history(home_store):
    added, second = Routes().apply(
        [add_route(), add_route("stop JOB", "/stop JOB", "said", confirmed=True)], NOW
    )

    assert added == {
        "id": "r1",
        "pattern": "show jobs",
        "line": "/jobs",
        "status": "candidate",
        "source": "model",
        "uses": 0,
        "misses": 0,
        "history": [{"event": "add", "at": AT, "text": "/jobs"}],
        "retired": "",
    }
    assert second["id"] == "r2" and second["status"] == "confirmed" and second["source"] == "said"
    assert home_store.get("routes", "r1") == added
    assert [route["id"] for route in Routes().living()] == ["r1", "r2"]


@pytest.mark.spec("RTE-5")
def test_use_confirm_miss_and_retire_change_the_route_and_its_history(home_store):
    Routes().apply([add_route()], NOW)

    Routes().apply(
        [
            {"op": "use", "id": "r1", "text": "show the jobs"},
            {"op": "confirm", "id": "r1"},
            {"op": "miss", "id": "r1"},
        ],
        NOW,
    )
    (retired,) = Routes().apply([{"op": "retire", "id": "r1", "why": "wrong command"}], NOW)

    assert retired["uses"] == 1 and retired["misses"] == 1
    assert retired["status"] == "retired" and retired["retired"] == "wrong command"
    assert [entry["event"] for entry in retired["history"]] == ["add", "use", "confirm", "miss", "retire"]
    assert retired["history"][1]["text"] == "show the jobs"
    assert Routes().apply([{"op": "use", "id": "r1"}, {"op": "confirm", "id": "nope"}], NOW) == []
    assert Routes().living() == []


@pytest.mark.spec("RTE-5")
def test_a_living_route_keeps_only_its_newest_history_events(home_store):
    Routes().apply([add_route()], NOW)
    Routes().apply([{"op": "use", "id": "r1", "text": f"use {number}"} for number in range(25)], NOW)
    (route,) = Routes().living()
    assert len(route["history"]) == EVENTS_KEPT_PER_ITEM
    assert [entry["text"] for entry in route["history"]] == [f"use {number}" for number in range(5, 25)]


@pytest.mark.spec("RTE-5")
def test_an_add_with_a_living_pattern_and_the_same_line_confirms_that_route(home_store):
    Routes().apply([add_route()], NOW)

    (confirmed,) = Routes().apply([add_route(source="said")], NOW)

    assert confirmed["id"] == "r1" and confirmed["status"] == "confirmed"
    assert [route["id"] for route in Routes().all()] == ["r1"]


@pytest.mark.spec("RTE-5")
def test_an_add_with_a_living_pattern_and_another_line_retires_it_and_adds_the_new(home_store):
    Routes().apply([add_route()], NOW)

    (added,) = Routes().apply([add_route(line="/runs", source="correction", confirmed=True)], NOW)

    old = home_store.get("routes", "r1")
    assert old["status"] == "retired" and old["retired"] == "replaced by r2"
    assert added["id"] == "r2" and added["line"] == "/runs" and added["status"] == "confirmed"
    assert Routes().find("show jobs") == added


@pytest.mark.spec("RTE-5")
def test_an_add_only_a_retired_route_with_the_same_line_has_is_dropped(home_store):
    Routes().apply([add_route(), {"op": "retire", "id": "r1", "why": "no"}], NOW)

    assert Routes().apply([add_route()], NOW) == []
    assert Routes().find("show jobs") is None
    (other,) = Routes().apply([add_route(line="/runs")], NOW)
    assert other["id"] == "r2"


@pytest.mark.spec("RTE-5", "SET-8")
def test_a_line_that_deletes_is_never_added(home_store):
    routes = Routes(deletes=lambda line: line.startswith("/forget"))

    assert routes.apply([add_route("forget JOB", "/forget JOB")], NOW) == []
    assert routes.all() == []


@pytest.mark.spec("RTE-3")
def test_seeds_are_confirmed_seed_routes(home_store):
    Routes().seed([("model recipe", "/model recipe"), ("jobs", "/jobs")], NOW)

    first, second = Routes().all()
    assert (first["pattern"], first["line"], first["status"], first["source"]) == (
        "model recipe",
        "/model recipe",
        "confirmed",
        "seed",
    )
    assert (second["id"], second["pattern"]) == ("r2", "jobs")


@pytest.mark.spec("RTE-3")
def test_a_seed_is_added_only_when_no_route_has_its_pattern(home_store):
    Routes().apply([add_route("jobs", "/runs"), add_route("help"), {"op": "retire", "id": "r2"}], NOW)

    Routes().seed([("jobs", "/jobs"), ("help", "/help"), ("show runs", "/runs")], NOW)
    Routes().seed([("show runs", "/runs")], NOW)

    assert [(route["pattern"], route["line"], route["status"]) for route in Routes().all()] == [
        ("jobs", "/runs", "candidate"),
        ("help", "/jobs", "retired"),
        ("show runs", "/runs", "confirmed"),
    ]


@pytest.mark.spec("RTE-4")
def test_match_finds_the_masked_pattern_exactly_and_fills_its_line(home_store):
    Routes().seed([("stop JOB", "/stop JOB"), ("model", "/model")], NOW)

    matched = Routes().match("Please stop #4!", KNOWN)

    assert matched == Matched(Routes().find("stop JOB"), "/stop #4")


@pytest.mark.spec("RTE-4", "KNW-11")
def test_match_takes_the_living_route_most_alike_in_content_words(home_store):
    Routes().seed(
        [("jobs", "/jobs"), ("system battery", "/system battery"), ("system disk", "/system disk")], NOW
    )

    assert Routes().match("list my jobs please", KNOWN).line == "/jobs"
    assert Routes().match("list jobs", KNOWN).line == "/jobs"
    assert Routes().match("show me the system battery", KNOWN).line == "/system battery"
    assert Routes().match("delete jobs", KNOWN) is None
    assert Routes().match("battery", KNOWN) is None
    assert Routes().match("system batery", KNOWN) is None


@pytest.mark.spec("RTE-4")
def test_match_has_no_stemming_or_synonyms(home_store):
    Routes().seed([("skill list", "/skill list"), ("system ram", "/system ram")], NOW)

    assert Routes().match("which skills use", KNOWN) is None
    assert Routes().match("how much free memory do i have", KNOWN) is None


@pytest.mark.spec("RTE-4")
def test_no_content_words_on_either_side_never_match(home_store):
    Routes().seed([("show all", "/jobs"), ("status", "/status")], NOW)

    assert Routes().match("show me all please", KNOWN) is None
    assert Routes().match("list my", KNOWN) is None


@pytest.mark.spec("RTE-4")
def test_match_skips_retired_routes(home_store):
    Routes().seed([("system battery", "/system battery")], NOW)
    Routes().apply([{"op": "retire", "id": "r1"}], NOW)

    assert Routes().match("system battery", KNOWN) is None


@pytest.mark.spec("RTE-4")
def test_two_best_routes_with_different_lines_are_unsure(home_store):
    Routes().seed([("show runs today", "/runs"), ("list runs today", "/jobs")], NOW)

    assert Routes().match("runs today please", KNOWN) is None
    Routes().apply([{"op": "retire", "id": "r2"}], NOW)
    assert Routes().match("runs today please", KNOWN).line == "/runs"


@pytest.mark.spec("RTE-4")
def test_a_line_slot_with_no_value_or_no_words_is_a_miss(home_store):
    Routes().seed([("stop", "/stop JOB")], NOW)

    assert Routes().match("stop", KNOWN) is None
    assert Routes().match("please", KNOWN) is None


ALBUM = {**KNOWN, "READING": ["/reading/a.png", "/reading/b.png"]}
OTHER_ALBUM = {**KNOWN, "READING": ["/reading/c.png", "/reading/d.png"]}
COLLAGE = "/skill mgen:2 /reading/a.png /reading/b.png"


@pytest.mark.spec("RTE-2")
def test_with_readings_puts_one_reading_slot_after_the_words_for_each_open_reading():
    masked = with_readings(mask("make a collage of these", ALBUM), ALBUM)

    assert masked.pattern == "make collage of these READING READING"
    assert masked.values == {"READING": ["/reading/a.png", "/reading/b.png"]}
    assert slotted(COLLAGE, masked.values) == "/skill mgen:2 READING READING"
    assert with_readings(mask("show jobs", KNOWN), KNOWN) == mask("show jobs", KNOWN)


@pytest.mark.spec("RTE-2", "RTE-7")
def test_a_yes_to_a_line_with_the_readings_paths_learns_their_slots(home_store):
    heard = RouteFeedback(Routes(), lambda chat: ALBUM, lambda line: False)
    heard.routed("chat", "make a collage of these", COLLAGE, None, NOW)
    heard.answered("chat", True, NOW)

    added = Routes().find("make collage of these READING READING")
    assert added["line"] == "/skill mgen:2 READING READING"


@pytest.mark.spec("RTE-7")
def test_a_withdrawn_line_is_neither_taught_nor_retired(home_store):
    heard = RouteFeedback(Routes(), lambda chat: KNOWN, lambda line: False)
    heard.routed("chat", "learn mgen and draw it", "/skill learn mgen", None, NOW)
    heard.withdrawn("chat")
    heard.answered("chat", True, NOW)
    heard.used("chat", "/skill learn mgen", NOW)

    assert Routes().all() == []


@pytest.mark.spec("RTE-2", "RTE-7")
def test_a_used_line_with_the_readings_paths_learns_their_slots(home_store):
    heard = RouteFeedback(Routes(), lambda chat: ALBUM, lambda line: False)
    heard.routed("chat", "make a collage of these", COLLAGE, None, NOW)
    heard.used("chat", "/skill other", NOW)
    assert Routes().all() == []
    heard.used("chat", COLLAGE, NOW)

    added = Routes().find("make collage of these READING READING")
    assert (added["line"], added["source"]) == ("/skill mgen:2 READING READING", "model")


@pytest.mark.spec("RTE-2", "RTE-7")
def test_a_line_without_a_readings_path_learns_no_reading_slots(home_store):
    heard = RouteFeedback(Routes(), lambda chat: ALBUM, lambda line: False)
    heard.routed("chat", "stop #4", "/stop #4", None, NOW)
    heard.answered("chat", True, NOW)

    assert Routes().find("stop JOB")["line"] == "/stop JOB"


@pytest.mark.spec("RTE-4")
def test_a_reading_route_matches_with_the_open_readings_and_misses_without_them(home_store):
    Routes().seed([("make collage of these READING READING", "/skill mgen:2 READING READING")], NOW)

    matched = Routes().match("Make a collage of these", OTHER_ALBUM)
    assert matched.line == "/skill mgen:2 /reading/c.png /reading/d.png"
    assert Routes().match("make collage of these", KNOWN) is None
    assert Routes().match("make a collage of these please", OTHER_ALBUM).line == matched.line


@pytest.mark.spec("RTE-4")
def test_an_ordinary_route_matches_inside_readings(home_store):
    Routes().seed([("stop JOB", "/stop JOB")], NOW)

    assert Routes().match("stop #4", ALBUM).line == "/stop #4"


@pytest.mark.spec("RTE-7")
def test_slotted_turns_each_masked_value_in_a_line_back_into_its_slot():
    values = {"JOB": ["#4"], "MODEL": ["gemma"]}

    assert slotted("/stop #4 with Gemma now", values) == "/stop JOB with MODEL now"
    assert filled(slotted("/stop #4", values), values) == "/stop #4"


def feedback(quiet=lambda line: line.startswith("/jobs")):
    return RouteFeedback(Routes(), lambda chat: KNOWN, quiet)


def routed(line="/jobs", **quiet):
    Routes().apply([add_route(line=line)], NOW)
    heard = feedback(**quiet)
    heard.routed("chat", "show jobs", line, Routes().find("show jobs"), NOW)
    return heard


def routed_by_a_candidate_and_the_model(message="stop #4", line="/stop #4"):
    heard = routed("/stop")
    heard.routed("other", message, line, None, NOW)
    return heard


def instructed():
    Routes().apply([add_route(pattern="be brief", line="/instruct be brief")], NOW)
    heard = feedback()
    heard.routed("candidate", "be brief", "/instruct be brief", Routes().find("be brief"), NOW)
    heard.routed("model", "list big files", "/instruct list big files", None, NOW)
    return heard


@pytest.mark.spec("RTE-7")
def test_a_quiet_line_no_route_gave_is_added_as_a_model_candidate_on_the_next_message(home_store):
    heard = feedback()
    heard.routed("chat", "Show my jobs for @site", "/jobs @site", None, NOW)

    assert Routes().all() == []
    heard.heard("chat", "thanks", LATER)

    added = Routes().find("jobs for PROJECT")
    assert (added["line"], added["status"], added["source"]) == ("/jobs PROJECT", "candidate", "model")


@pytest.mark.spec("RTE-7")
def test_a_confirmed_route_counts_a_use_at_once(home_store):
    Routes().seed([("show jobs", "/jobs")], NOW)

    feedback().routed("chat", "show jobs", "/jobs", Routes().find("show jobs"), NOW)

    assert Routes().find("show jobs")["uses"] == 1


@pytest.mark.spec("RTE-6", "RTE-7")
def test_a_line_from_the_model_or_a_candidate_that_is_not_quiet_is_proposed_and_keeps_nothing(home_store):
    heard = routed_by_a_candidate_and_the_model("list runs", "/stop")

    assert heard.proposes("chat") and heard.proposes("other")
    heard.heard("chat", "ok", LATER)
    heard.heard("other", "ok", LATER)

    assert [route["status"] for route in Routes().all()] == ["candidate"]


@pytest.mark.spec("RTE-7")
@pytest.mark.parametrize("correction", ["No, the runs", "I meant the runs"])
def test_a_worded_correction_in_time_retires_the_route_used(home_store, correction):
    heard = routed()

    heard.heard("chat", correction, LATER)

    (retired,) = Routes().all()
    assert (retired["status"], retired["retired"]) == ("retired", correction)


@pytest.mark.spec("RTE-7")
def test_a_command_correction_retires_the_route_and_adds_its_line_for_the_pattern(home_store):
    Routes().seed([("stop JOB", "/jobs")], NOW)
    heard = feedback()
    heard.routed("chat", "stop #4", "/jobs", Routes().find("stop JOB"), NOW)

    heard.heard("chat", "/stop #4", LATER)

    old, new = Routes().all()
    assert (old["status"], old["retired"]) == ("retired", "/stop #4")
    assert (new["pattern"], new["line"], new["source"], new["status"]) == (
        "stop JOB",
        "/stop JOB",
        "correction",
        "candidate",
    )


@pytest.mark.spec("RTE-7")
def test_a_correction_after_the_window_is_a_quiet_yes(home_store):
    heard = routed()

    heard.heard("chat", "no thanks", TOO_LATE)

    assert Routes().find("show jobs")["status"] == "confirmed"


@pytest.mark.spec("RTE-7")
@pytest.mark.parametrize("bare", ["/confirm", "/cancel"])
def test_a_bare_confirm_or_cancel_with_nothing_waiting_teaches_nothing(home_store, bare):
    heard = routed()

    heard.heard("chat", bare, LATER)

    (kept,) = Routes().all()
    assert kept["status"] == "candidate"


@pytest.mark.spec("RTE-7")
def test_feedback_is_kept_per_chat_and_used_once(home_store):
    heard = routed()

    heard.heard("other", "no", LATER)
    heard.heard("chat", "thanks", LATER)
    heard.heard("chat", "no", LATER)

    assert Routes().find("show jobs")["status"] == "confirmed"


@pytest.mark.spec("RTE-6")
def test_a_quiet_instruct_deleting_or_confirmed_line_is_not_proposed(home_store):
    Routes().seed([("halt", "/stop")], NOW)
    heard = RouteFeedback(
        Routes(deletes=lambda line: line.startswith("/forget")),
        lambda chat: KNOWN,
        lambda line: line == "/jobs",
    )
    heard.routed("quiet", "show jobs", "/jobs", None, NOW)
    heard.routed("instruct", "always be brief", "/instruct always be brief", None, NOW)
    heard.routed("deletes", "forget it", "/forget it", None, NOW)
    heard.routed("confirmed", "halt", "/stop", Routes().find("halt"), NOW)

    assert not any(heard.proposes(chat) for chat in ["quiet", "instruct", "deletes", "confirmed", "none"])


@pytest.mark.spec("RTE-6", "RTE-7")
@pytest.mark.parametrize("yes", [True, False])
def test_a_glance_learned_from_a_correction_is_proposed_and_only_a_yes_confirms_it(home_store, yes):
    Routes().apply([{"op": "add", "pattern": "hi", "line": "/jobs", "source": "correction"}], NOW)
    heard = RouteFeedback(Routes(), lambda chat: KNOWN, lambda line: line == "/jobs")
    heard.routed("chat", "hi", "/jobs", Routes().find("hi"), NOW)

    proposed = heard.proposes("chat")
    heard.answered("chat", yes, LATER)

    (route,) = Routes().all()
    assert proposed and route["status"] == ("confirmed" if yes else "retired")


@pytest.mark.spec("RTE-7")
def test_an_instruct_whose_next_message_is_not_a_cancel_is_a_quiet_yes(home_store):
    heard = instructed()

    heard.heard("candidate", "only the big ones", LATER)
    heard.heard("model", "only the big ones", LATER)

    assert Routes().find("be brief")["status"] == "confirmed"
    added = Routes().find("list big files")
    assert (added["line"], added["status"], added["source"]) == (
        "/instruct list big files",
        "candidate",
        "model",
    )


@pytest.mark.spec("RTE-7")
def test_a_cancel_of_an_instructs_first_proposal_retires_the_candidate_and_adds_nothing(home_store):
    heard = instructed()

    for chat in ["candidate", "model"]:
        heard.heard(chat, "/cancel", LATER)
        heard.refused(chat, LATER)

    (route,) = Routes().all()
    assert (route["status"], route["retired"]) == ("retired", "no")
    assert "candidate" not in heard.last and "model" not in heard.last


@pytest.mark.spec("RTE-7")
def test_a_leave_after_an_instruct_line_retires_the_candidate_and_adds_nothing(home_store):
    heard = instructed()

    for chat in ["candidate", "model"]:
        heard.heard(chat, "/leave", LATER)
        heard.refused(chat, LATER)

    (route,) = Routes().all()
    assert (route["status"], route["retired"]) == ("retired", "no")
    assert "candidate" not in heard.last and "model" not in heard.last


@pytest.mark.spec("RTE-7", "INS-5")
def test_a_failed_instruct_run_retires_the_candidate_while_it_is_the_last_route(home_store):
    heard = instructed()

    heard.instruction_failed("candidate", "/instruct be brief", LATER)

    (route,) = Routes().all()
    assert (route["status"], route["retired"]) == ("retired", "exited nonzero")
    assert "candidate" not in heard.last


@pytest.mark.spec("RTE-7", "INS-5")
@pytest.mark.parametrize(("pattern", "line"), [("show jobs", "/jobs"), ("tidy up", "/instruct tidy up")])
def test_a_failed_instruct_run_keeps_a_newer_routes_candidate(home_store, pattern, line):
    heard = instructed()
    Routes().apply([add_route(pattern=pattern, line=line)], NOW)
    heard.routed("candidate", pattern, line, Routes().find(pattern), LATER)

    heard.instruction_failed("candidate", "/instruct be brief", LATER)

    assert Routes().find(pattern)["status"] == "candidate"
    assert Routes().find("be brief")["status"] == "candidate"
    assert heard.last["candidate"].line == line


@pytest.mark.spec("RTE-7")
def test_a_leave_after_an_instruct_line_that_exited_0_is_a_quiet_yes(home_store):
    heard = instructed()

    for chat, line in [("candidate", "/instruct be brief"), ("model", "/instruct list big files")]:
        heard.ran(chat, line, LATER)
        heard.heard(chat, "/leave", LATER)
        heard.refused(chat, LATER)

    assert Routes().find("be brief")["status"] == "confirmed"
    assert Routes().find("list big files")["source"] == "model"
    assert heard.last == {}


@pytest.mark.spec("RTE-7", "INS-5")
def test_a_worked_instruct_run_keeps_a_newer_instruct_routes_candidate(home_store):
    heard = instructed()
    Routes().apply([add_route(pattern="tidy up", line="/instruct tidy up")], NOW)
    heard.routed("candidate", "tidy up", "/instruct tidy up", Routes().find("tidy up"), LATER)

    heard.ran("candidate", "/instruct be brief", LATER)

    assert Routes().find("tidy up")["status"] == "candidate"
    assert Routes().find("be brief")["status"] == "candidate"
    assert heard.last["candidate"].line == "/instruct tidy up"


@pytest.mark.spec("RTE-7", "CNV-18")
def test_a_message_while_an_instruct_line_runs_is_no_quiet_yes(home_store):
    heard = instructed()

    heard.heard("candidate", "only the big ones", LATER, running=True)

    assert Routes().find("be brief")["status"] == "candidate"
    assert heard.last["candidate"].line == "/instruct be brief"


@pytest.mark.spec("RTE-7", "CNV-18")
def test_a_leave_while_an_instruct_line_runs_still_retires_the_candidate(home_store):
    heard = instructed()

    heard.heard("candidate", "/leave", LATER, running=True)

    (route,) = Routes().all()
    assert (route["status"], route["retired"]) == ("retired", "no")


@pytest.mark.spec("RTE-7", "CNV-18")
def test_a_correction_while_an_instruct_line_runs_still_retires_the_candidate(home_store):
    heard = instructed()

    heard.heard("candidate", "No, be thorough", LATER, running=True)

    (route,) = Routes().all()
    assert (route["status"], route["retired"]) == ("retired", "No, be thorough")
    assert "candidate" not in heard.last


@pytest.mark.spec("RTE-7")
def test_a_ran_line_that_is_no_instruct_is_left_to_the_next_message(home_store):
    heard = routed()

    heard.ran("chat", "/jobs", LATER)
    assert "chat" in heard.last and Routes().find("show jobs")["status"] == "candidate"


@pytest.mark.spec("RTE-7")
@pytest.mark.parametrize("answer", ["/confirm", "/cancel", "/leave"])
def test_a_proposal_answer_is_never_a_correction(answer):
    assert not is_correction(answer)


@pytest.mark.spec("RTE-7")
@pytest.mark.parametrize("question", ["/help", "/help jobs"])
def test_help_after_a_route_is_no_yes_and_the_next_message_may_still_correct(home_store, question):
    heard = routed()

    heard.heard("chat", question, LATER)
    assert Routes().find("show jobs")["status"] == "candidate"

    heard.heard("chat", "/runs", LATER)
    assert {route["line"]: route["status"] for route in Routes().all()} == {
        "/jobs": "retired",
        "/runs": "candidate",
    }


@pytest.mark.spec("RTE-7")
def test_a_leave_after_a_quiet_line_is_a_quiet_yes(home_store):
    heard = routed()

    heard.heard("chat", "/leave", LATER)

    assert Routes().find("show jobs")["status"] == "confirmed"


@pytest.mark.spec("RTE-7", "CNV-11")
@pytest.mark.parametrize("line", ["/fix", "/instruct"])
def test_a_command_line_asking_for_its_words_is_not_proposed_and_teaches_no_route(home_store, line):
    heard = RouteFeedback(
        Routes(), lambda chat: KNOWN, lambda line: False, lambda line: line in ("/fix", "/instruct")
    )
    heard.routed("chat", "fix it", line, None, NOW)

    proposed = heard.proposes("chat")
    heard.heard("chat", "/leave", LATER)

    assert not proposed and Routes().all() == []


@pytest.mark.spec("RTE-6")
def test_a_proposal_waits_through_the_next_message_and_is_never_a_quiet_yes(home_store):
    assert not routed("/stop", quiet=lambda line: True).proposes("chat")
    heard = feedback()
    heard.routed("chat", "show jobs", "/stop", Routes().find("show jobs"), NOW)
    heard.heard("chat", "/confirm", LATER)

    assert heard.proposes("chat")
    assert Routes().find("show jobs")["status"] == "candidate"


@pytest.mark.spec("RTE-7")
def test_a_yes_adds_a_model_line_as_a_candidate_and_confirms_the_candidate_that_gave_it(home_store):
    heard = routed_by_a_candidate_and_the_model()

    heard.answered("chat", True, LATER)
    heard.answered("other", True, LATER)

    assert Routes().find("show jobs")["status"] == "confirmed"
    added = Routes().find("stop JOB")
    assert (added["line"], added["status"], added["source"]) == ("/stop JOB", "candidate", "model")
    assert not heard.proposes("chat") and not heard.proposes("other")


@pytest.mark.spec("RTE-7")
def test_a_no_retires_the_candidate_that_gave_it_and_keeps_nothing_for_a_model_line(home_store):
    heard = routed_by_a_candidate_and_the_model()

    heard.answered("chat", False, LATER)
    heard.answered("other", False, LATER)

    assert [route["status"] for route in Routes().all()] == ["retired"]
    assert not heard.proposes("chat") and not heard.proposes("other")


@pytest.mark.spec("RTE-7")
def test_an_answer_with_no_proposal_waiting_changes_nothing(home_store):
    heard = routed()

    heard.answered("chat", False, LATER)
    heard.answered("none", True, LATER)

    assert Routes().find("show jobs")["status"] == "candidate"


@pytest.mark.spec("RTE-8")
def test_forget_retires_a_route_as_forgotten_without_asking(home_store, capsys):
    Routes().apply([add_route("show the weather", "weather")], NOW)

    forget_route("r1")

    route = home_store.get("routes", "r1")
    assert route["status"] == "retired" and route["retired"] == "forgotten"
    assert "Forgot r1." in capsys.readouterr().out


@pytest.mark.spec("RTE-8")
def test_forget_refuses_an_unknown_or_retired_route(home_store):
    Routes().apply([add_route("show the weather", "weather")], NOW)
    forget_route("r1")

    for route_id in ("r1", "r7"):
        with pytest.raises(SystemExit, match=f"no route {route_id}.*tinker memory routes"):
            forget_route(route_id)


@pytest.mark.spec("RTE-8", "RTE-1")
def test_routes_lists_the_living_routes_confirmed_first(home_store, capsys):
    Routes().apply(
        [
            add_route("show the weather", "weather"),
            add_route("list my files", "files list", confirmed=True),
            add_route("old habit", "status"),
        ],
        NOW,
    )
    Routes().apply([{"op": "use", "id": "r2"}, {"op": "retire", "id": "r3", "why": "forgotten"}], NOW)

    show_routes()

    out = capsys.readouterr().out
    assert out.index("r2 list my files → files list") < out.index("r1 show the weather → weather")
    assert "confirmed · 1 use" in out and "candidate · 0 uses" in out
    assert "r3" not in out


@pytest.mark.spec("RTE-8")
def test_routes_says_so_when_there_are_none(home_store, capsys):
    show_routes()

    assert "No routes yet" in capsys.readouterr().out


def kept_episode(chat="chat", text="show the weather in paris"):
    Scratchpad.write({"chat": chat, "message": text, "reply": "Sunny.", "status": "answered"}, NOW)
    episodes = ChatEpisodes(lambda chat: KNOWN)
    episodes.kept(chat, "e1", text, NOW)
    return episodes


def episode_status():
    return Home.store().get("episodes", "e1")["status"]


@pytest.mark.spec("REM-1")
def test_failing_a_chat_fails_its_last_kept_episode(home_store):
    episodes = kept_episode()

    episodes.fail("chat")

    assert episode_status() == "failed"


@pytest.mark.spec("REM-1")
def test_failing_a_chat_without_a_kept_episode_does_nothing(home_store):
    episodes = kept_episode()

    episodes.fail("other")

    assert episode_status() == "answered"


@pytest.mark.spec("RTE-7")
@pytest.mark.parametrize("correction", ["/weather paris", "no, in london", "I meant tomorrow"])
def test_a_correction_in_time_fails_the_last_episode(home_store, correction):
    episodes = kept_episode()

    episodes.heard("chat", correction, LATER)

    assert episode_status() == "failed"


@pytest.mark.spec("REM-1", "RTE-7")
@pytest.mark.parametrize("correction", ["no, in london", "I meant tomorrow"])
def test_a_correction_in_time_corrects_the_last_episodes_message(home_store, correction):
    episodes = kept_episode(text="Show the weather in Paris")

    episodes.heard("chat", correction, LATER)

    assert episodes.corrects("chat") == "Show the weather in Paris"


@pytest.mark.spec("REM-1", "RTE-7")
def test_a_command_in_time_fails_the_last_episode_but_corrects_nothing(home_store):
    episodes = kept_episode()

    episodes.heard("chat", "/weather paris", LATER)

    assert episode_status() == "failed"
    assert episodes.corrects("chat") == ""


@pytest.mark.spec("REM-1", "RTE-7")
def test_help_in_time_leaves_the_last_episode_unfailed_and_open_to_a_correction(home_store):
    episodes = kept_episode()

    episodes.heard("chat", "/help", LATER)
    assert episode_status() != "failed"

    episodes.heard("chat", "/weather paris", LATER)
    assert episode_status() == "failed"


@pytest.mark.spec("REM-1")
@pytest.mark.parametrize("text", ["thanks", "show the weather in paris!"])
def test_a_plain_message_or_a_repeat_corrects_nothing(home_store, text):
    episodes = kept_episode()

    episodes.heard("chat", text, LATER)

    assert episodes.corrects("chat") == ""


@pytest.mark.spec("REM-1")
def test_a_late_correction_corrects_nothing(home_store, monkeypatch):
    monkeypatch.setattr("tinkerkit.memory.routes.ROUTE_CORRECTION_SECONDS", -1)
    episodes = kept_episode()

    episodes.heard("chat", "no, in london", LATER)

    assert episodes.corrects("chat") == ""


@pytest.mark.spec("REM-1")
def test_a_message_after_a_correction_corrects_nothing(home_store):
    episodes = kept_episode()
    episodes.heard("chat", "no, in london", LATER)

    episodes.heard("chat", "thanks", LATER)

    assert episodes.corrects("chat") == ""


@pytest.mark.spec("REM-1")
def test_a_proposal_answer_after_a_correction_corrects_nothing(home_store):
    episodes = kept_episode()
    episodes.heard("chat", "no, in london", LATER)

    episodes.heard_answer("chat")

    assert episodes.corrects("chat") == ""


@pytest.mark.spec("REM-1")
def test_a_repeat_in_time_fails_the_last_episode(home_store):
    episodes = kept_episode()

    episodes.heard("chat", "show the weather in paris!", LATER)

    assert episode_status() == "failed"


@pytest.mark.spec("REM-1")
def test_a_repeat_with_another_known_value_in_its_slot_fails_the_last_episode(home_store):
    episodes = kept_episode(text="use qwen3:8b")

    episodes.heard("chat", "use gemma", LATER)

    assert episode_status() == "failed"


@pytest.mark.spec("REM-1")
@pytest.mark.spec("RTE-4")
def test_a_reworded_repeat_with_the_same_content_words_fails_the_last_episode(home_store):
    episodes = kept_episode(text="list jobs please")

    episodes.heard("chat", "show my jobs", LATER)

    assert episode_status() == "failed"


@pytest.mark.spec("REM-1")
@pytest.mark.spec("RTE-4")
@pytest.mark.parametrize("text", ["delete jobs", "show me all please"])
def test_a_message_with_other_content_words_keeps_the_last_episode(home_store, text):
    episodes = kept_episode(text="list jobs")

    episodes.heard("chat", text, LATER)

    assert episode_status() == "answered"


@pytest.mark.spec("REM-1")
@pytest.mark.parametrize("text", ["thanks", "what is the time"])
def test_another_message_keeps_the_last_episode(home_store, text):
    episodes = kept_episode()

    episodes.heard("chat", text, LATER)

    assert episode_status() == "answered"


@pytest.mark.spec("RTE-7")
@pytest.mark.parametrize("text", ["no, in london", "show the weather in paris"])
def test_a_correction_or_repeat_after_the_window_keeps_the_last_episode(home_store, text):
    episodes = kept_episode()

    episodes.heard("chat", text, TOO_LATE)

    assert episode_status() == "answered"


@pytest.mark.spec("RTE-7")
def test_only_the_next_message_of_the_same_chat_counts(home_store):
    episodes = kept_episode()

    episodes.heard("other", "no", LATER)
    episodes.heard("chat", "thanks", LATER)
    episodes.heard("chat", "no", LATER)
    episodes.fail("chat")

    assert episode_status() == "answered"


def two_kept_episodes(first="show the weather in paris", second="Sunny in Paris."):
    episodes = ChatEpisodes(lambda chat: KNOWN)
    ids = []
    for text, at in ((first, NOW), (second, LATER)):
        kept = Scratchpad.write(
            {"chat": "chat", "message": text, "reply": "Sunny.", "status": "answered"}, at
        )
        episodes.kept("chat", kept["id"], text, at)
        ids.append(kept["id"])
    return episodes, ids


def statuses(ids):
    return [Home.store().get("episodes", episode_id)["status"] for episode_id in ids]


@pytest.mark.spec("REM-1")
def test_failing_a_chat_fails_every_episode_kept_since_its_last_message(home_store):
    episodes, ids = two_kept_episodes()

    episodes.fail("chat")

    assert statuses(ids) == ["failed", "failed"]


@pytest.mark.spec("REM-1")
def test_a_repeat_of_the_first_kept_message_fails_every_episode_kept_since(home_store):
    episodes, ids = two_kept_episodes()

    episodes.heard("chat", "show the weather in paris!", LATER)

    assert statuses(ids) == ["failed", "failed"]


@pytest.mark.spec("REM-1")
def test_episodes_kept_before_the_last_heard_message_are_not_failed(home_store):
    episodes, ids = two_kept_episodes()

    episodes.heard("chat", "thanks", LATER)
    episodes.fail("chat")

    assert statuses(ids) == ["answered", "answered"]


def remembered_episode(chat="chat", text="how tall is everest in km"):
    memory = Memories(Retriever(None)).add("answer", text, "About 8.85 km.", ["e0"], NOW, "always")
    Scratchpad.write({"chat": chat, "message": text, "reply": "From memory", "status": "remembered"}, NOW)
    episodes = ChatEpisodes(lambda chat: KNOWN)
    episodes.kept(chat, "e1", text, NOW, memory["id"])
    return episodes, memory["id"]


def retired_why(memory_id):
    return Home.store().get("memories", memory_id).get("retired")


@pytest.mark.spec("REM-12", "REM-1")
@pytest.mark.parametrize("text", ["no, about 8.8", "how tall is everest in km?"])
def test_a_failed_remembered_reply_retires_its_answer_memory(home_store, text):
    episodes, memory_id = remembered_episode()

    episodes.heard("chat", text, LATER)

    assert episode_status() == "failed"
    assert retired_why(memory_id) == "turned down"


@pytest.mark.spec("REM-12")
def test_a_remembered_reply_that_stands_keeps_its_answer_memory(home_store):
    episodes, memory_id = remembered_episode()

    episodes.heard("chat", "thanks", LATER)

    assert retired_why(memory_id) == ""


@pytest.mark.spec("REM-12", "REM-1")
def test_failing_a_chat_retires_the_answer_memory_of_its_remembered_reply(home_store):
    episodes, memory_id = remembered_episode()

    episodes.fail("chat")

    assert retired_why(memory_id) == "turned down"
