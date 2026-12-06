import datetime
import json

import pytest
from conftest import ask

from tinkerkit.chat.shell import Checked
from tinkerkit.memory.memories import (
    STARTER_TOOLS,
    Memories,
    Notes,
    Questions,
    Scratchpad,
    Traits,
    forget,
    show_memories,
    show_remembered,
    show_traits,
)
from tinkerkit.ranking import Retriever
from tinkerkit.settings import (
    EPISODE_FOUND_CHARS,
    EPISODE_GIST_CHARS,
    RECALL_MEANING,
    RECALL_SHOWN,
    Home,
)

NOW = datetime.datetime(2026, 11, 11, 12, 0, 0)
EPISODES_BUDGET = "tinkerkit.memory.memories.EPISODES_KEPT_BYTES"


def chat_episode(**changes):
    return {
        "chat": "telegram:1",
        "message": "list the files",
        "commands": [{"line": "ls", "output": "a.py\nb.py"}],
        "reply": "Two files.",
        "status": "answered",
        **changes,
    }


@pytest.mark.spec("REM-1")
def test_a_written_episode_gets_the_next_id_its_time_and_is_not_dreamt(home_store):
    first = Scratchpad.write(chat_episode(), NOW)
    second = Scratchpad.write({"chat": "cli", "task": "make a game", "status": "done"}, NOW)

    assert first["id"] == "e1" and second["id"] == "e2"
    assert first["time"] == "2026-11-11T12:00:00"
    assert first["dreamt"] is False
    assert home_store.get("episodes", "e1")["message"] == "list the files"


@pytest.mark.spec("REM-1")
def test_ids_keep_counting_after_episodes_are_pruned(home_store, monkeypatch):
    Scratchpad.write(chat_episode(), NOW)
    Scratchpad.dreamt(["e1"], NOW)
    monkeypatch.setattr(EPISODES_BUDGET, 0)
    Scratchpad.prune()

    assert Scratchpad.write(chat_episode(), NOW)["id"] == "e2"


@pytest.mark.spec("REM-1")
def test_a_written_episode_cuts_command_output_to_the_found_size(home_store):
    long = "x" * (EPISODE_FOUND_CHARS * 2)
    episode = Scratchpad.write(chat_episode(commands=[{"line": "cat big", "output": long}], output=long), NOW)

    assert len(episode["commands"][0]["output"]) == EPISODE_FOUND_CHARS
    assert len(episode["output"]) == EPISODE_FOUND_CHARS


@pytest.mark.spec("REM-1")
def test_fresh_episodes_are_the_ones_not_dreamt(home_store):
    Scratchpad.write(chat_episode(), NOW)
    Scratchpad.write(chat_episode(message="second"), NOW)
    Scratchpad.dreamt(["e1"], NOW)

    assert [episode["id"] for episode in Scratchpad.fresh()] == ["e2"]


@pytest.mark.spec("REM-1")
def test_fail_marks_a_fresh_episode_failed(home_store):
    Scratchpad.write(chat_episode(), NOW)

    Scratchpad.fail("e1")

    assert home_store.get("episodes", "e1")["status"] == "failed"
    assert home_store.get("episodes", "e1")["message"] == "list the files"


@pytest.mark.spec("REM-1")
def test_fail_leaves_a_dreamt_episode_as_it_is(home_store):
    Scratchpad.write(chat_episode(), NOW)
    Scratchpad.dreamt(["e1"], NOW)
    dreamt = home_store.get("episodes", "e1")

    Scratchpad.fail("e1")

    assert home_store.get("episodes", "e1") == dreamt


@pytest.mark.spec("REM-1")
def test_told_gives_a_fresh_episode_the_told_words_as_its_reply(home_store):
    Scratchpad.write(chat_episode(), NOW)

    Scratchpad.told("e1", "✅ jarvis added")

    assert home_store.get("episodes", "e1")["reply"] == "✅ jarvis added"
    assert home_store.get("episodes", "e1")["message"] == "list the files"


@pytest.mark.spec("REM-1")
def test_told_leaves_a_dreamt_episode_as_it_is(home_store):
    Scratchpad.write(chat_episode(), NOW)
    Scratchpad.dreamt(["e1"], NOW)
    dreamt = home_store.get("episodes", "e1")

    Scratchpad.told("e1", "✅ jarvis added")

    assert home_store.get("episodes", "e1") == dreamt


@pytest.mark.spec("REM-1")
def test_fail_of_a_missing_episode_writes_nothing(home_store):
    Scratchpad.fail("e9")

    assert home_store.items("episodes") == {}


@pytest.mark.spec("REM-2")
def test_a_dreamt_episode_keeps_only_its_gist(home_store):
    long = "y" * (EPISODE_GIST_CHARS * 3)
    Scratchpad.write(chat_episode(message=long, reply=long, commands=[{"line": long, "output": long}]), NOW)

    Scratchpad.dreamt(["e1"], NOW)

    episode = Home.store().get("episodes", "e1")
    assert episode["dreamt"] is True and episode["dreamt_time"] == "2026-11-11T12:00:00"
    assert len(episode["message"]) == len(episode["reply"]) == EPISODE_GIST_CHARS
    assert len(episode["commands"][0]["line"]) == len(episode["commands"][0]["output"]) == EPISODE_GIST_CHARS
    assert episode["id"] == "e1" and episode["chat"] == "telegram:1" and episode["status"] == "answered"
    assert "gist" not in episode


@pytest.mark.spec("REM-2")
def test_a_dreamt_episode_keeps_the_gist_the_dream_wrote_cut(home_store):
    Scratchpad.write(chat_episode(), NOW)
    Scratchpad.write(chat_episode(message="second"), NOW)

    Scratchpad.dreamt(["e1", "e2"], NOW, gists={"e1": "z" * (EPISODE_GIST_CHARS * 2)})

    assert Home.store().get("episodes", "e1")["gist"] == "z" * EPISODE_GIST_CHARS
    assert "gist" not in Home.store().get("episodes", "e2")


def episode_size(episode_id):
    return len(json.dumps(Home.store().get("episodes", episode_id)))


@pytest.mark.spec("REM-2")
def test_prune_deletes_the_oldest_dreamt_episodes_while_they_are_over_the_kept_space(home_store, monkeypatch):
    for _ in range(4):
        Scratchpad.write(chat_episode(), NOW)
    Scratchpad.dreamt(["e2"], NOW - datetime.timedelta(days=3))
    Scratchpad.dreamt(["e1"], NOW - datetime.timedelta(days=2))
    Scratchpad.dreamt(["e3"], NOW - datetime.timedelta(days=1))
    monkeypatch.setattr(EPISODES_BUDGET, episode_size("e1") + episode_size("e3"))

    Scratchpad.prune()

    assert sorted(home_store.items("episodes")) == ["e1", "e3", "e4"]


@pytest.mark.spec("REM-2")
def test_prune_keeps_dreamt_episodes_that_fit_however_old(home_store):
    Scratchpad.write(chat_episode(), NOW)
    Scratchpad.dreamt(["e1"], NOW - datetime.timedelta(days=3650))

    Scratchpad.prune()

    assert sorted(home_store.items("episodes")) == ["e1"]


@pytest.mark.spec("REM-2")
def test_prune_never_counts_or_deletes_fresh_episodes(home_store, monkeypatch):
    Scratchpad.write(chat_episode(), NOW)
    Scratchpad.write(chat_episode(message="m" * 5000), NOW)
    Scratchpad.dreamt(["e1"], NOW)
    monkeypatch.setattr(EPISODES_BUDGET, episode_size("e1"))

    Scratchpad.prune()

    assert sorted(home_store.items("episodes")) == ["e1", "e2"]


NOTES_BUDGET = "tinkerkit.memory.memories.NOTES_KEPT_BYTES"


@pytest.mark.spec("REF-6")
def test_a_kept_note_has_its_time_and_the_notes_list_newest_first(home_store):
    first = Notes.keep("I often miss the disk tools", NOW)
    Notes.keep("Weather questions go unanswered", NOW + datetime.timedelta(hours=1))

    assert first == {"at": "2026-11-11T12:00:00", "text": "I often miss the disk tools"}
    assert [note["text"] for note in Notes.listed()] == [
        "Weather questions go unanswered",
        "I often miss the disk tools",
    ]
    assert home_store.get("dream", "notes") == Notes.listed()


@pytest.mark.spec("REF-6")
def test_a_blank_note_keeps_nothing(home_store):
    assert Notes.keep("   ", NOW) is None
    assert Notes.listed() == []


@pytest.mark.spec("REF-6")
def test_a_note_alike_in_words_replaces_the_older_one_at_the_front(home_store):
    Notes.keep("I often miss the disk tools", NOW)
    Notes.keep("Weather questions go unanswered", NOW)
    alike = Notes.keep("I often miss the disk tool", NOW + datetime.timedelta(hours=1))

    assert alike is None
    assert [note["text"] for note in Notes.listed()] == [
        "I often miss the disk tool",
        "Weather questions go unanswered",
    ]


@pytest.mark.spec("REF-6")
def test_notes_over_the_kept_space_drop_the_oldest(home_store, monkeypatch):
    texts = ["alpha beta gamma", "weather is unknown", "files are listed by size"]
    for text in texts:
        Notes.keep(text, NOW)
    kept = Notes.listed()[:2]
    monkeypatch.setattr(NOTES_BUDGET, len(json.dumps(kept)))

    Notes.keep("files are listed by size", NOW)

    assert [note["text"] for note in Notes.listed()] == ["files are listed by size", "weather is unknown"]


@pytest.mark.spec("DRM-9")
def test_the_memory_page_lives_in_the_tinker_home(tinker_home):
    assert Home.memory_page() == tinker_home / "memory.html"
    assert tinker_home.is_dir()


class FakeEmbeddings:
    name = "fake"
    failed = "no reason"

    def __init__(self, meanings):
        self.meanings = meanings

    def vectors(self, texts, keep=True, prune=False):
        return [self.meanings.get(text, [0.0, 1.0]) for text in texts]


def memories(embeddings=None):
    return Memories(Retriever(embeddings))


@pytest.mark.spec("INS-8")
def test_a_confirmed_memory_gains_its_new_sources_strength_and_last_seen(home_store):
    added = memories().add("tool", "convert PATH", "sips a.png", ["e1"], NOW)
    later = NOW + datetime.timedelta(days=1)
    confirmed = memories().confirm(added, ["e1", "e2"], later)
    assert (confirmed["sources"], confirmed["strength"], confirmed["last_seen"]) == (
        ["e1", "e2"],
        2,
        "2026-11-12T12:00:00",
    )
    assert memories().living() == [confirmed]


@pytest.mark.spec("REM-3")
def test_an_added_memory_gets_the_next_id_and_starts_fresh(home_store):
    added = memories().add("person", "Likes Rust", "The person writes Rust daily.", ["e1"], NOW)
    second = memories().add("fact", "Repo", "The repo is codeforge.", ["e2"], NOW)

    assert added == {
        "id": "m1",
        "kind": "person",
        "gist": "Likes Rust",
        "text": "The person writes Rust daily.",
        "sources": ["e1"],
        "first_seen": "2026-11-11T12:00:00",
        "last_seen": "2026-11-11T12:00:00",
        "recalled": 0,
        "last_recalled": "",
        "strength": 1,
        "retired": "",
    }
    assert second["id"] == "m2"
    assert home_store.get("memories", "m1") == added


@pytest.mark.spec("REM-3")
def test_a_memory_without_sources_is_refused(home_store):
    with pytest.raises(ValueError):
        memories().add("fact", "Repo", "The repo is codeforge.", [], NOW)

    assert home_store.items("memories") == {}


def add_trait(do="Writes Rust daily", when="", sources=("e1",), **more):
    return {"op": "add", "about": "person", "when": when, "do": do, "sources": list(sources), **more}


@pytest.mark.spec("REM-5", "REM-14")
def test_an_added_trait_is_a_candidate_with_the_next_id_and_its_history(home_store):
    added, second = Traits().apply(
        [add_trait(), add_trait("Answer in short replies", "on Telegram", ["m2"], about="tinker")], NOW
    )

    assert added == {
        "id": "t1",
        "about": "person",
        "when": "",
        "do": "Writes Rust daily",
        "gist": "",
        "status": "candidate",
        "sources": ["e1"],
        "history": [{"event": "add", "at": "2026-11-11T12:00:00", "text": "Writes Rust daily"}],
    }
    assert second["id"] == "t2" and second["about"] == "tinker" and second["when"] == "on Telegram"
    assert home_store.get("traits", "t1") == added
    assert [trait["id"] for trait in Traits().candidates()] == ["t1", "t2"]


@pytest.mark.spec("REM-14")
def test_a_trait_the_person_said_is_added_confirmed(home_store):
    Traits().apply([add_trait(confirmed=True)], NOW)

    assert [trait["id"] for trait in Traits().confirmed()] == ["t1"]
    assert Traits().candidates() == []


@pytest.mark.spec("REM-5", "REM-14")
def test_an_add_resting_on_three_episodes_is_confirmed_and_other_ids_do_not_count(home_store):
    obvious, unclear = Traits().apply(
        [
            add_trait(sources=["e1", "e2", "e3"]),
            add_trait("Plays chess", sources=["e1", "e2", "m3", "q4", "t5"]),
        ],
        NOW,
    )

    assert obvious["status"] == "confirmed"
    assert obvious["history"] == [{"event": "add", "at": "2026-11-11T12:00:00", "text": "Writes Rust daily"}]
    assert unclear["status"] == "candidate"


@pytest.mark.spec("REM-5", "REM-14")
def test_a_support_bringing_a_candidate_to_three_episodes_confirms_it(home_store):
    Traits().apply([add_trait(sources=["e1"])], NOW)

    (short,) = Traits().apply([{"op": "support", "id": "t1", "sources": ["m2", "e2"]}], NOW)
    (obvious,) = Traits().apply([{"op": "support", "id": "t1", "sources": ["e3"]}], NOW)

    assert short["status"] == "candidate"
    assert obvious["status"] == "confirmed"
    assert obvious["history"][-1] == {"event": "support", "at": "2026-11-11T12:00:00", "text": "e3"}


@pytest.mark.spec("REM-14")
def test_support_adds_only_new_sources_to_the_history(home_store):
    Traits().apply([add_trait()], NOW)

    (supported,) = Traits().apply([{"op": "support", "id": "t1", "sources": ["e1", "e7"]}], NOW)

    assert supported["sources"] == ["e1", "e7"]
    assert supported["history"][-1] == {"event": "support", "at": "2026-11-11T12:00:00", "text": "e1 e7"}


@pytest.mark.spec("REM-14")
def test_a_trait_never_cites_itself(home_store):
    Traits().apply([add_trait(), add_trait("Plays chess")], NOW)

    (supported,) = Traits().apply([{"op": "support", "id": "t1", "sources": ["t1", "e7"]}], NOW)
    dropped = Traits().apply(
        [{"op": "support", "id": "t2", "sources": ["t2"]}, {"op": "confirm", "id": "t2", "sources": ["t2"]}],
        NOW,
    )
    (alike,) = Traits().apply(
        [add_trait("Writes Rust daily", sources=["t1"]), add_trait(sources=["t1", "e8"])], NOW
    )

    assert supported["sources"] == ["e1", "e7"]
    assert supported["history"][-1]["text"] == "e7"
    assert dropped == []
    assert home_store.get("traits", "t2")["history"][-1]["event"] == "add"
    assert alike["sources"] == ["e1", "e7", "e8"] and alike["history"][-1]["text"] == "e8"


@pytest.mark.spec("REM-14")
@pytest.mark.parametrize(
    "when",
    ["now", "Right now", "currently", "today", "at the moment", "when tired today", "Currently, at work"],
)
def test_an_add_whose_when_names_the_present_is_dropped(home_store, when):
    assert Traits().apply([add_trait(when=when)], NOW) == []
    assert Traits().all() == []


@pytest.mark.spec("REM-14")
@pytest.mark.parametrize("when", ["", "on weekends", "when nowhere to go", "knows the moment"])
def test_an_add_whose_when_only_resembles_the_present_is_kept(home_store, when):
    (added,) = Traits().apply([add_trait(when=when)], NOW)

    assert added["when"] == when


@pytest.mark.spec("REM-5", "REM-14")
def test_confirm_and_reject_set_the_status_and_a_retired_trait_takes_nothing_more(home_store):
    Traits().apply([add_trait(), add_trait("Plays chess")], NOW)

    Traits().apply(
        [{"op": "confirm", "id": "t1", "sources": ["e3"]}, {"op": "reject", "id": "t2", "why": "not true"}],
        NOW,
    )
    unchanged = Traits().apply(
        [
            {"op": "confirm", "id": "t2", "sources": ["e9"]},
            {"op": "support", "id": "t2", "sources": ["e9"]},
        ],
        NOW,
    )

    confirmed, rejected = home_store.get("traits", "t1"), home_store.get("traits", "t2")
    assert unchanged == []
    assert confirmed["sources"] == ["e1", "e3"]
    assert confirmed["history"][-1] == {"event": "confirm", "at": "2026-11-11T12:00:00", "text": "e3"}
    assert rejected["status"] == "retired" and rejected["why"] == "not true"
    assert rejected["history"][-1] == {"event": "reject", "at": "2026-11-11T12:00:00", "text": "not true"}
    assert [trait["id"] for trait in Traits().confirmed()] == ["t1"]
    assert [trait["id"] for trait in Traits().living()] == ["t1"]
    assert [trait["id"] for trait in Traits().all()] == ["t1", "t2"]


@pytest.mark.spec("REM-14")
def test_amend_rewrites_when_and_do_and_clears_the_gist(home_store):
    Traits().apply([add_trait()], NOW)
    home_store.update("traits", "t1", lambda trait: dict(trait, gist="Rust"))

    (amended,) = Traits().apply([{"op": "amend", "id": "t1", "when": "at work"}], NOW)

    assert amended["when"] == "at work" and amended["do"] == "Writes Rust daily" and amended["gist"] == ""
    assert amended["history"][-1] == {
        "event": "amend",
        "at": "2026-11-11T12:00:00",
        "text": "at work Writes Rust daily",
    }


@pytest.mark.spec("REM-5", "DRM-10")
def test_a_gist_is_written_without_a_history_entry(home_store):
    (added,) = Traits().apply([add_trait()], NOW)

    gisted = Traits().gisted("t1", "Rust daily")

    assert gisted == dict(added, gist="Rust daily")
    assert home_store.get("traits", "t1") == gisted


@pytest.mark.spec("REM-14")
def test_deltas_with_an_unknown_id_or_op_or_no_source_are_dropped(home_store):
    changed = Traits().apply(
        [
            add_trait(sources=[]),
            {"op": "support", "id": "t1", "sources": ["e1"]},
            {"op": "confirm", "id": "t9", "sources": ["e1"]},
            {"op": "forget", "id": "t1"},
        ],
        NOW,
    )
    Traits().apply(
        [add_trait(), {"op": "support", "id": "t1", "sources": []}, {"op": "confirm", "id": "t1"}], NOW
    )

    assert changed == []
    assert [trait["id"] for trait in Traits().all()] == ["t1"]
    assert home_store.get("traits", "t1")["history"][-1]["event"] == "add"


@pytest.mark.spec("REM-14")
def test_an_add_like_a_living_trait_supports_it_and_one_like_a_retired_trait_is_dropped(home_store):
    Traits().apply([add_trait("Writes Rust code every day"), add_trait("Plays chess on weekends")], NOW)
    Traits().apply([{"op": "reject", "id": "t2", "why": "stopped"}], NOW)

    (supported,) = Traits().apply(
        [add_trait("Writes Rust code every day", sources=["e5"]), add_trait("Plays chess on weekends")], NOW
    )

    assert supported["id"] == "t1" and supported["sources"] == ["e1", "e5"]
    assert [trait["id"] for trait in Traits().all()] == ["t1", "t2"]


@pytest.mark.spec("REM-14", "KNW-11")
def test_an_add_alike_in_meaning_supports_the_closest_living_trait(home_store):
    meanings = {"Writes Rust code every day": [1.0, 0.0], "Codes in Rust daily": [0.99, 0.1]}
    traits = Traits(Retriever(FakeEmbeddings(meanings)))
    traits.apply([add_trait("Writes Rust code every day"), add_trait("Plays chess on weekends")], NOW)

    (supported,) = traits.apply([add_trait("Codes in Rust daily", sources=["e5"])], NOW)

    assert supported["id"] == "t1" and supported["sources"] == ["e1", "e5"]
    assert [trait["id"] for trait in traits.all()] == ["t1", "t2"]


@pytest.mark.spec("REM-14", "KNW-11")
def test_an_add_alike_in_meaning_is_a_new_trait_with_no_embedding_model(home_store):
    Traits().apply([add_trait("Writes Rust code every day")], NOW)

    (added,) = Traits().apply([add_trait("Codes in Rust daily", sources=["e5"])], NOW)

    assert added["id"] == "t2"


@pytest.mark.spec("REM-14", "DRM-12")
def test_a_merge_makes_one_trait_with_all_sources_confirmed_when_any_was_and_retires_the_old_ones(home_store):
    Traits().apply(
        [
            add_trait("Writes Rust code every day", sources=["e1", "e2"]),
            add_trait("Plays chess on weekends", sources=["e2", "e3"], confirmed=True, about="tinker"),
        ],
        NOW,
    )

    (merged,) = Traits().apply(
        [{"op": "merge", "ids": ["t1", "t2"], "when": "on weekends", "do": "Codes Rust and plays chess"}], NOW
    )

    assert merged == {
        "id": "t3",
        "about": "tinker",
        "when": "on weekends",
        "do": "Codes Rust and plays chess",
        "gist": "",
        "status": "confirmed",
        "sources": ["e1", "e2", "e3"],
        "history": [{"event": "merge", "at": "2026-11-11T12:00:00", "text": "t1 t2"}],
    }
    assert home_store.get("traits", "t3") == merged
    for old in (home_store.get("traits", "t1"), home_store.get("traits", "t2")):
        assert old["status"] == "retired" and old["why"] == "merged into t3"
        assert old["history"][-1] == {"event": "merge", "at": "2026-11-11T12:00:00", "text": "merged into t3"}
    assert [trait["id"] for trait in Traits().living()] == ["t3"]


@pytest.mark.spec("REM-14", "DRM-12")
def test_a_merge_of_candidates_stays_a_candidate(home_store):
    Traits().apply([add_trait("Writes Rust code every day"), add_trait("Plays chess on weekends")], NOW)

    (merged,) = Traits().apply([{"op": "merge", "ids": ["t1", "t2"], "do": "Codes and plays chess"}], NOW)

    assert merged["status"] == "candidate" and merged["when"] == "" and merged["about"] == "person"


@pytest.mark.spec("REM-14", "DRM-12")
def test_a_merge_leaves_out_unknown_and_retired_ids_and_is_dropped_with_fewer_than_two_left(home_store):
    Traits().apply(
        [
            add_trait("Writes Rust code every day"),
            add_trait("Plays chess on weekends"),
            add_trait("Keeps bees in the garden"),
        ],
        NOW,
    )
    Traits().apply([{"op": "reject", "id": "t3", "why": "stopped"}], NOW)

    dropped = Traits().apply(
        [
            {"op": "merge", "ids": ["t1", "t3", "t9"], "do": "Codes"},
            {"op": "merge", "ids": ["t1", "t1"], "do": "Codes"},
            {"op": "merge", "ids": [], "do": "Nothing"},
            {"op": "merge", "do": "Nothing"},
        ],
        NOW,
    )
    (merged,) = Traits().apply(
        [{"op": "merge", "ids": ["t1", "t2", "t3", "t9"], "do": "Codes and plays"}], NOW
    )

    assert dropped == []
    assert merged["id"] == "t4" and merged["history"][0]["text"] == "t1 t2"
    assert home_store.get("traits", "t3")["why"] == "stopped"


@pytest.mark.spec("REM-14", "REM-15", "DRM-12")
def test_a_pending_confirm_about_a_merged_trait_asks_about_the_new_one(home_store):
    Traits().apply(
        [
            add_trait("Writes Rust code every day"),
            add_trait("Plays chess on weekends"),
            add_trait("Keeps bees in the garden"),
        ],
        NOW,
    )
    ask("Do you write Rust code every day?", "confirm", traits=["t1"], now=NOW)
    ask("Do you write Rust and play chess?", "confirm", traits=["t1", "t2", "t3"], now=NOW)
    ask("Do you play chess on weekends?", "confirm", traits=["t2"], now=NOW)
    ask("Which editor do you use at work?", now=NOW)
    Questions().answer("q3", "yes", NOW)

    Traits().apply([{"op": "merge", "ids": ["t1", "t2"], "do": "Codes Rust and plays chess"}], NOW)

    asked = {question["id"]: question["traits"] for question in Questions().all()}
    assert asked == {"q1": ["t4"], "q2": ["t4", "t3"], "q3": ["t2"], "q4": []}
    assert [question["id"] for question in Questions().pending()] == ["q1", "q2", "q4"]


@pytest.mark.spec("REM-14")
def test_a_confirmed_add_like_a_candidate_supports_and_confirms_it(home_store):
    Traits().apply([add_trait("Writes Rust code every day")], NOW)

    (confirmed,) = Traits().apply(
        [add_trait("Writes Rust code every day", sources=["e5"], confirmed=True)], NOW
    )

    assert confirmed["id"] == "t1" and confirmed["status"] == "confirmed"
    assert confirmed["sources"] == ["e1", "e5"]
    assert [entry["event"] for entry in confirmed["history"]] == ["add", "support", "confirm"]


@pytest.mark.spec("REM-14")
def test_a_confirmed_add_like_a_confirmed_trait_only_supports_it(home_store):
    Traits().apply([add_trait("Writes Rust code every day", confirmed=True)], NOW)

    (supported,) = Traits().apply(
        [add_trait("Writes Rust code every day", sources=["e5"], confirmed=True)], NOW
    )

    assert supported["sources"] == ["e1", "e5"]
    assert [entry["event"] for entry in supported["history"]] == ["add", "support"]


@pytest.mark.spec("REM-16")
def test_relevant_traits_put_always_ones_first_by_sources_then_the_conditional_ones_matching_the_text(
    home_store,
):
    Traits().apply(
        [
            add_trait("Writes Rust daily", confirmed=True),
            add_trait("Prefers metric units", sources=["e1", "e2", "e3"], confirmed=True),
            add_trait("Use short replies", "on Telegram", confirmed=True),
            add_trait("Explain each Python error", "when debugging Python", confirmed=True),
            add_trait("Likes jazz records", "music talk", confirmed=True),
            add_trait("Drinks green tea"),
            add_trait("Plays chess on weekends", confirmed=True),
        ],
        NOW,
    )
    home_store.update("traits", "t4", lambda trait: dict(trait, gist="explain errors"))
    Traits().apply([{"op": "reject", "id": "t7", "why": "stopped"}], NOW)

    relevant = Traits(Retriever(None)).relevant("Help me fix this Python error while debugging")

    assert relevant == "- Prefers metric units\n- Writes Rust daily\n- when debugging Python: explain errors"


@pytest.mark.spec("REM-16")
def test_relevant_traits_stop_at_the_first_line_past_the_room(home_store):
    Traits().apply(
        [
            add_trait("Writes Rust daily", sources=["e1", "e2"], confirmed=True),
            add_trait("Prefers metric units", confirmed=True),
            add_trait("Use short replies", confirmed=True),
        ],
        NOW,
    )

    traits = Traits(Retriever(None))
    first, two = "- Writes Rust daily", "- Writes Rust daily\n- Prefers metric units"

    assert traits.relevant("anything", room=len(two)) == two
    assert traits.relevant("anything", room=len(first)) == first
    assert traits.relevant("anything", room=5) == ""


@pytest.mark.spec("REM-16")
def test_relevant_traits_are_empty_without_confirmed_traits(home_store):
    Traits().apply([add_trait()], NOW)

    assert Traits(Retriever(None)).relevant("Writes Rust daily") == ""


@pytest.mark.spec("REM-15")
def test_an_added_question_is_pending_with_the_next_id(home_store):
    question = ask(
        "Do you write Rust daily?",
        "confirm",
        traits=["t1"],
        thought="Every snippet they shared was Rust.",
        expected="Yes, most days.",
        now=NOW,
    )

    assert question == {
        "id": "q1",
        "kind": "confirm",
        "about": "person",
        "text": "Do you write Rust daily?",
        "thought": "Every snippet they shared was Rust.",
        "expected": "Yes, most days.",
        "traits": ["t1"],
        "sources": ["e1"],
        "status": "pending",
        "answer": "",
        "at": "2026-11-11T12:00:00",
        "turn": 1,
        "skips": 0,
    }
    assert home_store.get("questions", "q1") == question


@pytest.mark.spec("REM-15")
@pytest.mark.parametrize(
    ("text", "kept"),
    [
        ("Do you write Rust daily (e12)?", "Do you write Rust daily?"),
        ("You write Rust (e1, m3) and Go [t4, q2].", "You write Rust and Go."),
        ("e1, m3 and t4 show it", "show it"),
        ("You like tea (see e1).", "You like tea."),
        ("Based on e12, you like Rust.", "you like Rust."),
        ("Based on e3, e5 and m2, what drives you (see t4)?", "what drives you?"),
        ("According to e1, you like tea.", "you like tea."),
        ("Is t4x part of item3?", "Is t4x part of item3?"),
        ("ran 'ruff format .' in e9", "ran 'ruff format .'"),
        ("used 'pytest -q' in e5 and e6, which is quiet", "used 'pytest -q', which is quiet"),
        ("As you said in e1, e2, and e3, you like tea?", "As you said, you like tea?"),
        ("Seen in e4.", "Seen."),
        ("Like it, as in m1, m2, or m3?", "Like it, as?"),
        ("You named m1 or m2 at work", "You named at work"),
        ("You live in Paris (from e2, e3)", "You live in Paris"),
        ("Taken from e7; it holds", "Taken; it holds"),
        ("You ran it (e4, e10)", "You ran it"),
        ("Episode e9 shows it", "Episode shows it"),
        ("You ran e1, e2 , then stopped", "You ran, then stopped"),
        ("Tea, e1, and coffee", "Tea, and coffee"),
        ("Run 'ruff format .'  ( fast ) , then rest ", "Run 'ruff format .'  ( fast ) , then rest "),
    ],
)
def test_an_added_question_keeps_no_ids(home_store, text, kept):
    question = ask(text, thought=f"Thought: {text}", expected=f"Expected: {text}")

    assert (question["text"], question["thought"], question["expected"]) == (
        kept,
        f"Thought: {kept}",
        f"Expected: {kept}",
    )
    assert home_store.get("questions", question["id"])["text"] == kept


@pytest.mark.spec("REM-15")
def test_a_question_alike_once_ids_are_gone_is_absorbed(home_store):
    ask("Do you write Rust daily?")

    assert ask("Do you write Rust daily (e12, m3)?", sources=["e2"]) is None


@pytest.mark.spec("REM-15")
@pytest.mark.parametrize("status", ["answered"])
def test_a_confirm_question_like_a_settled_one_is_kept_pending_with_its_own_traits_and_sources(
    home_store, status
):
    ask("Do you use Helix at work?", "confirm", traits=["t1"], now=NOW)
    home_store.put("questions", "q1", dict(home_store.get("questions", "q1"), status=status))
    settled = home_store.get("questions", "q1")

    kept = ask("Do you use Helix at work?", "confirm", traits=["t2"], sources=["e2"], now=NOW)

    assert kept["id"] == "q2" and kept["status"] == "pending"
    assert kept["traits"] == ["t2"] and kept["sources"] == ["e2"]
    assert home_store.get("questions", "q1") == settled


@pytest.mark.spec("REM-15")
def test_a_question_with_the_same_words_reordered_is_dropped_and_an_unrelated_one_kept(home_store):
    ask("Do you prefer detailed explanations with context, or concise summaries?", now=NOW)

    dropped = ask("Do you prefer concise summaries or detailed explanations?", sources=["e2"], now=NOW)
    kept = ask("Do you write Python or Rust?", sources=["e3"], now=NOW)

    assert dropped is None
    assert kept["id"] == "q2"
    assert list(home_store.items("questions")) == ["q1", "q2"]


@pytest.mark.spec("REM-15")
def test_a_dropped_like_question_gives_the_kept_pending_one_its_new_traits_and_sources_once(home_store):
    ask("Which editor do you use at work?", traits=["t1"], now=NOW)

    dropped = ask("Which editor do you use at work?", traits=["t2", "t1"], sources=["e2", "e1"], now=NOW)

    kept = home_store.get("questions", "q1")
    assert dropped is None
    assert kept["traits"] == ["t1", "t2"]
    assert kept["sources"] == ["e1", "e2"]


class FailingEmbeddings(FakeEmbeddings):
    def vectors(self, texts, keep=True, prune=False):
        return []


HELIX = "Which editor do you use at work?"
HELIX_AGAIN = "What tool do you write code in for your job?"
CHESS = "Do you play chess on weekends?"


def questions(embeddings):
    return Questions(Retriever(embeddings))


def meanings_of_helix_and_chess():
    return FakeEmbeddings({HELIX: [1.0, 0.0], HELIX_AGAIN: [1.0, 0.0], CHESS: [0.0, 1.0]})


def helix_answered(kind="open", traits=()):
    question = ask(HELIX, kind, traits=traits, now=NOW)
    Questions().answer(question["id"], "Helix", NOW)


@pytest.mark.spec("REM-15")
def test_an_open_question_meaning_an_answered_one_is_dropped(home_store):
    helix_answered()
    settled = home_store.get("questions", "q1")

    dropped = questions(meanings_of_helix_and_chess()).add(
        "open", "person", HELIX_AGAIN, "", "", [], ["e2"], NOW
    )
    kept = questions(meanings_of_helix_and_chess()).add("open", "person", CHESS, "", "", [], ["e3"], NOW)

    assert dropped is None
    assert kept["id"] == "q2"
    assert home_store.get("questions", "q1") == settled


@pytest.mark.spec("REM-15")
def test_a_confirm_question_meaning_an_answered_one_is_kept(home_store):
    helix_answered("confirm", ["t1"])

    kept = questions(meanings_of_helix_and_chess()).add(
        "confirm", "person", HELIX_AGAIN, "", "", ["t2"], [], NOW
    )

    assert kept["id"] == "q2" and kept["status"] == "pending"


@pytest.mark.spec("REM-15")
def test_a_question_meaning_a_pending_one_is_absorbed_into_it(home_store):
    ask(HELIX, traits=["t1"], now=NOW)

    dropped = questions(meanings_of_helix_and_chess()).add(
        "open", "person", HELIX_AGAIN, "", "", ["t2"], ["e2"], NOW
    )

    kept = home_store.get("questions", "q1")
    assert dropped is None
    assert kept["traits"] == ["t1", "t2"] and kept["sources"] == ["e1", "e2"]


@pytest.mark.spec("REM-15")
@pytest.mark.parametrize("embeddings", [None, FailingEmbeddings({})])
def test_without_meanings_only_like_words_drop_a_question(home_store, embeddings):
    helix_answered()

    kept = questions(embeddings).add("open", "person", HELIX_AGAIN, "", "", [], ["e2"], NOW)
    dropped = questions(embeddings).add("open", "person", HELIX, "", "", [], ["e3"], NOW)

    assert kept["id"] == "q2"
    assert dropped is None


@pytest.mark.spec("REM-15")
def test_pending_gives_confirms_first_the_best_supported_first_then_open_ones_in_order(home_store):
    Traits().apply(
        [add_trait("Writes Rust code every day"), add_trait("Plays chess on weekends", sources=["e1", "e2"])],
        NOW,
    )
    ask("Which editor do you use at work?", now=NOW)
    ask("Do you write Rust code every day?", "confirm", traits=["t1"], now=NOW)
    ask("What music helps you focus?", sources=["e2"], now=NOW)
    ask("Do you play chess on weekends?", "confirm", traits=["t2"], sources=["e2"], now=NOW)

    assert [question["id"] for question in Questions().pending()] == ["q4", "q2", "q1", "q3"]
    assert Questions().next()["id"] == "q4"


@pytest.mark.spec("REM-15")
def test_a_skipped_question_goes_behind_every_pending_one_still_pending(home_store):
    Traits().apply([add_trait("Writes Rust code every day")], NOW)
    ask("Do you write Rust code every day?", "confirm", traits=["t1"], now=NOW)
    ask("Which editor do you use at work?", now=NOW)

    skipped = Questions().skip("q1", NOW)

    assert skipped["status"] == "pending" and skipped["at"] == "2026-11-11T12:00:00"
    assert [question["id"] for question in Questions().pending()] == ["q2", "q1"]


@pytest.mark.spec("REM-15", "INT-4")
def test_skipped_questions_follow_the_order_they_were_skipped_whatever_their_kind_or_support(home_store):
    Traits().apply(
        [add_trait("Writes Rust code every day"), add_trait("Plays chess on weekends", sources=["e1", "e2"])],
        NOW,
    )
    ask("Do you write Rust code every day?", "confirm", traits=["t1"], now=NOW)
    ask("Do you play chess on weekends?", "confirm", traits=["t2"], sources=["e2"], now=NOW)
    ask("Which editor do you use at work?", now=NOW)

    Questions().skip("q2", NOW)
    assert [question["id"] for question in Questions().pending()] == ["q1", "q3", "q2"]

    Questions().skip("q3", NOW)
    Questions().skip("q1", NOW)
    assert [question["id"] for question in Questions().pending()] == ["q2", "q3", "q1"]


@pytest.mark.spec("REM-15")
def test_a_confirm_whose_traits_are_all_retired_no_longer_waits(home_store):
    Traits().apply([add_trait("Writes Rust code every day"), add_trait("Plays chess on weekends")], NOW)
    ask("Do you write Rust code every day?", "confirm", traits=["t1"], now=NOW)
    ask("Do you write Rust and play chess?", "confirm", traits=["t1", "t2"], now=NOW)

    Traits().apply([{"op": "reject", "id": "t1", "why": "not true"}], NOW)

    assert [question["id"] for question in Questions().pending()] == ["q2"]
    assert home_store.get("questions", "q1")["status"] == "pending"


@pytest.mark.spec("REM-15")
def test_a_confirm_about_a_candidate_merged_into_a_confirmed_trait_no_longer_waits(home_store):
    Traits().apply(
        [add_trait("Writes Rust code every day"), add_trait("Plays chess on weekends", confirmed=True)], NOW
    )
    ask("Do you write Rust code every day?", "confirm", traits=["t1"], now=NOW)
    ask("Do you play chess on weekends?", "confirm", traits=["t2"], now=NOW)

    Traits().apply([{"op": "merge", "ids": ["t1", "t2"], "do": "Codes Rust and plays chess"}], NOW)

    assert home_store.get("traits", "t3")["status"] == "confirmed"
    assert Questions().pending() == []


@pytest.mark.spec("REM-15")
def test_a_confirm_about_a_candidate_confirmed_by_a_teach_no_longer_waits(home_store):
    Traits().apply([add_trait("Writes Rust code every day"), add_trait("Plays chess on weekends")], NOW)
    ask("Do you write Rust code every day?", "confirm", traits=["t1"], now=NOW)
    ask("Do you write Rust and play chess?", "confirm", traits=["t1", "t2"], now=NOW)

    Traits().apply([add_trait("Writes Rust code every day", sources=["e2"], confirmed=True)], NOW)

    assert home_store.get("traits", "t1")["status"] == "confirmed"
    assert [question["id"] for question in Questions().pending()] == ["q2"]


@pytest.mark.spec("REM-15")
def test_a_confirm_whose_traits_are_each_confirmed_or_retired_no_longer_waits(home_store):
    Traits().apply([add_trait("Writes Rust code every day"), add_trait("Plays chess on weekends")], NOW)
    ask("Do you write Rust and play chess?", "confirm", traits=["t1", "t2"], now=NOW)

    Traits().apply(
        [{"op": "reject", "id": "t1", "why": "not true"}, {"op": "confirm", "id": "t2", "sources": ["e2"]}],
        NOW,
    )

    assert Questions().pending() == []


@pytest.mark.spec("REM-15")
def test_an_answered_question_leaves_the_pending_ones(home_store):
    ask("Which editor do you use at work?", now=NOW)

    answered = Questions().answer("q1", "Helix", NOW)

    assert answered["status"] == "answered" and answered["answer"] == "Helix"
    assert answered["at"] == "2026-11-11T12:00:00"
    assert Questions().pending() == [] and Questions().next() is None


@pytest.mark.spec("REM-15")
def test_answer_or_skip_of_an_unknown_or_answered_question_changes_nothing(home_store):
    ask("Which editor do you use at work?", now=NOW)
    Questions().answer("q1", "Helix", NOW)

    assert Questions().answer("q9", "Vim", NOW) is None
    assert Questions().skip("q9", NOW) is None
    assert Questions().answer("q1", "Vim", NOW) is None
    assert Questions().skip("q1", NOW) is None
    assert home_store.get("questions", "q1")["answer"] == "Helix"
    assert list(home_store.items("questions")) == ["q1"]


@pytest.mark.spec("REM-15")
def test_a_dropped_question_keeps_its_why_and_leaves_the_pending_ones(home_store):
    ask("Which editor do you use at work?", now=NOW)

    dropped = Questions().drop("q1", "asked already", NOW)

    assert dropped["status"] == "dropped" and dropped["answer"] == "asked already"
    assert dropped["at"] == "2026-11-11T12:00:00"
    assert Questions().pending() == [] and Questions().next() is None


@pytest.mark.spec("REM-15")
def test_drop_of_an_unknown_answered_or_dropped_question_changes_nothing(home_store):
    ask("Which editor do you use at work?", now=NOW)
    ask("Which language do you write?", now=NOW)
    Questions().answer("q1", "Helix", NOW)
    Questions().drop("q2", "asked already", NOW)

    assert Questions().drop("q9", "why", NOW) is None
    assert Questions().drop("q1", "why", NOW) is None
    assert Questions().drop("q2", "why", NOW) is None
    assert home_store.get("questions", "q1")["status"] == "answered"
    assert home_store.get("questions", "q2")["answer"] == "asked already"


@pytest.mark.spec("REM-3")
def test_update_changes_a_memory_and_retire_says_why(home_store):
    memories().add("fact", "Repo", "The repo is codeforge.", ["e1"], NOW)

    memories().update("m1", {"strength": 3, "last_seen": "2026-11-12T00:00:00"})
    memories().retire("m1", "the repo moved")

    kept = home_store.get("memories", "m1")
    assert kept["strength"] == 3 and kept["last_seen"] == "2026-11-12T00:00:00"
    assert kept["retired"] == "the repo moved"


@pytest.mark.spec("REM-4")
def test_recall_finds_memories_and_fresh_episodes_holding_a_word(home_store):
    memories().add("person", "Likes Rust", "The person writes Rust daily.", ["e1"], NOW)
    memories().add("fact", "Repo", "The repo is codeforge.", ["e1"], NOW)
    Scratchpad.write(chat_episode(message="build a rust game"), NOW)
    Scratchpad.write(chat_episode(message="rust again"), NOW)
    Scratchpad.dreamt(["e2"], NOW)

    found = memories().recall("rust please", NOW)

    assert sorted(item["id"] for item in found) == ["e1", "m1"]


@pytest.mark.spec("REM-4")
def test_recall_skips_failed_fresh_episodes(home_store):
    Scratchpad.write(chat_episode(message="build a rust game"), NOW)
    Scratchpad.write(chat_episode(message="rust again"), NOW)
    Scratchpad.fail("e1")

    found = memories().recall("rust please", NOW)

    assert [item["id"] for item in found] == ["e2"]


@pytest.mark.spec("REM-4")
def test_recall_matches_what_an_episode_says_not_its_bookkeeping(home_store):
    Scratchpad.write({"chat": "telegram:1", "status": "answered", "message": "hello"}, NOW)
    Scratchpad.write({"chat": "1", "steps": [{"line": "cargo build"}], "notes": ["about rust"]}, NOW)

    assert memories().recall("answered telegram", NOW) == []
    assert [item["id"] for item in memories().recall("cargo rust", NOW)] == ["e2"]


@pytest.mark.spec("REM-4")
def test_recall_of_some_kinds_leaves_out_episodes_and_counts_only_those_memories(home_store):
    memories().add("tool", "Rust via cargo", "cargo builds rust.", ["e1"], NOW)
    memories().add("fact", "Likes Rust", "The person writes Rust daily.", ["e1"], NOW)
    Scratchpad.write(chat_episode(message="build a rust game"), NOW)

    found = memories().recall("rust", NOW, ("tool",))

    assert [item["id"] for item in found] == ["m1"]
    assert home_store.get("memories", "m2")["recalled"] == 0


def starter_tools():
    return [memory for memory in memories().living() if memory["sources"] == ["starter"]]


@pytest.mark.spec("INS-9")
def test_a_start_adds_every_starter_tool_once(home_store):
    memories().add_starter_tools()
    memories().add_starter_tools()

    kept = starter_tools()
    assert [(memory["kind"], memory["gist"], memory["text"]) for memory in kept] == [
        ("tool", gist, line) for gist, line in STARTER_TOOLS
    ]


@pytest.mark.spec("INS-9")
def test_a_starter_tool_already_kept_by_its_line_is_not_added_again(home_store):
    gist, line = STARTER_TOOLS[0]
    memories().add("tool", "my own words", line, ["e1"], NOW)

    memories().add_starter_tools()

    assert [memory["text"] for memory in memories().living()].count(line) == 1
    assert len(starter_tools()) == len(STARTER_TOOLS) - 1


@pytest.mark.spec("INS-2")
def test_a_retired_starter_tool_stays_retired_on_the_next_start(home_store):
    memories().add_starter_tools()
    retired = starter_tools()[0]
    memories().retire(retired["id"], "not wanted")

    memories().add_starter_tools()

    assert retired["text"] not in [memory["text"] for memory in memories().living()]


@pytest.mark.spec("INS-9")
def test_every_starter_tool_line_is_read_only(home_store):
    assert STARTER_TOOLS
    assert all(Checked.read_only(line) for _, line in STARTER_TOOLS)


@pytest.mark.spec("REM-4")
def test_recall_skips_retired_memories(home_store):
    memories().add("person", "Likes Rust", "The person writes Rust daily.", ["e1"], NOW)
    memories().retire("m1", "wrong")

    assert memories().recall("rust", NOW) == []


@pytest.mark.spec("REM-4")
def test_a_recalled_memory_counts_the_recall(home_store):
    memories().add("person", "Likes Rust", "The person writes Rust daily.", ["e1"], NOW)
    memories().add("fact", "Repo", "The repo is codeforge.", ["e1"], NOW)

    memories().recall("rust", NOW + datetime.timedelta(hours=1))

    assert home_store.get("memories", "m1")["recalled"] == 1
    assert home_store.get("memories", "m1")["last_recalled"] == "2026-11-11T13:00:00"
    assert home_store.get("memories", "m2")["recalled"] == 0


@pytest.mark.spec("REM-4")
def test_recall_shows_at_most_the_shown_count_best_first(home_store):
    for number in range(RECALL_SHOWN + 2):
        memories().add("fact", f"Note {number}", "rust and many filler words here", ["e1"], NOW)
    memories().add("fact", "Best", "rust rust", ["e1"], NOW)

    found = memories().recall("rust", NOW)

    assert len(found) == RECALL_SHOWN
    assert found[0]["gist"] == "Best"


class FailingEmbeddings(FakeEmbeddings):
    def vectors(self, texts, keep=True, prune=False):
        return []


def add_pets_and_cars():
    memories().add("fact", "Pets", "A cat lives here.", ["e1"], NOW)
    memories().add("fact", "Cars", "A red car for the cat.", ["e1"], NOW)
    memories().add("fact", "Kitten", "Has a kitten.", ["e1"], NOW)


def recalled_ids(found):
    return [item["id"] for item in found]


@pytest.mark.spec("REM-4")
def test_recall_with_an_embedding_model_ranks_by_meaning_alone(home_store):
    add_pets_and_cars()
    embeddings = FakeEmbeddings(
        {
            "cat": [1.0, 0.0],
            "Pets A cat lives here.": [0.9, 0.1],
            "Cars A red car for the cat.": [0.0, 1.0],
            "Kitten Has a kitten.": [1.0, 0.0],
        }
    )

    found = memories(embeddings).recall("cat", NOW)

    assert recalled_ids(found) == ["m3", "m1"]


@pytest.mark.spec("REM-4")
def test_recall_leaves_out_what_is_below_the_meaning_cutoff(home_store):
    add_pets_and_cars()
    just_above, just_below = RECALL_MEANING + 0.01, RECALL_MEANING - 0.01
    embeddings = FakeEmbeddings(
        {
            "cat": [1.0, 0.0],
            "Pets A cat lives here.": [just_above, (1 - just_above**2) ** 0.5],
            "Kitten Has a kitten.": [just_below, (1 - just_below**2) ** 0.5],
        }
    )

    found = memories(embeddings).recall("cat", NOW)

    assert recalled_ids(found) == ["m1"]


@pytest.mark.spec("REM-4")
def test_recall_with_no_embedding_model_ranks_by_words(home_store):
    add_pets_and_cars()

    found = memories().recall("cat", NOW)

    assert sorted(recalled_ids(found)) == ["m1", "m2"]


@pytest.mark.spec("REM-4")
def test_recall_ranks_by_words_when_embedding_fails(home_store):
    add_pets_and_cars()

    found = memories(FailingEmbeddings({})).recall("cat", NOW)

    assert sorted(recalled_ids(found)) == ["m1", "m2"]


@pytest.mark.spec("REM-4")
def test_recall_by_words_skips_a_memory_sharing_only_common_words(home_store):
    add_pets_and_cars()

    found = memories().recall("what is in the garden", NOW)

    assert recalled_ids(found) == []


@pytest.mark.spec("REM-4")
def test_recall_by_words_keeps_a_memory_sharing_a_telling_word(home_store):
    add_pets_and_cars()

    found = memories(FailingEmbeddings({})).recall("the kitten in the garden", NOW)

    assert recalled_ids(found) == ["m3"]


@pytest.mark.spec("REM-7")
def test_memory_lists_living_memories_newest_first_with_the_state(home_store, capsys):
    older = memories().add("fact", "Uses uv", "The person uses uv for Python.", ["e1"], NOW)
    newer = memories().add("person", "Likes short answers", "Keep replies short.", ["e1"], NOW)
    memories().update(newer["id"], {"last_seen": "2026-11-12T08:00:00"})
    gone = memories().add("tool", "Uses pip", "Old habit.", ["e1"], NOW)
    memories().retire(gone["id"], "uv took its place")
    Scratchpad.write(chat_episode(), NOW)
    home_store.put("dream", "state", {"last": "2026-11-10T03:00:00"})

    show_memories()

    out = capsys.readouterr().out
    assert out.index("m2 person: Likes short answers") < out.index(f"{older['id']} fact: Uses uv")
    assert "Uses pip" not in out
    assert "1 fresh episode · 1 retired memory · last dream 2026-11-10T03:00:00" in out
    assert "memory show ID" in out and "memory forget ID" in out and "memory traits" in out and "dream" in out


@pytest.mark.spec("REM-7")
def test_memory_comes_a_page_at_a_time(home_store, capsys, monkeypatch):
    monkeypatch.setattr("tinkerkit.settings.PER_PAGE", 2)
    for number in range(3):
        memories().add("fact", f"Fact {number}", "text", ["e1"], NOW + datetime.timedelta(hours=number))

    show_memories(2)

    out = capsys.readouterr().out
    assert "Fact 0" in out and "Fact 2" not in out


@pytest.mark.spec("REM-7")
def test_memory_with_nothing_remembered_says_a_dream_makes_them(home_store, capsys):
    show_memories()

    out = capsys.readouterr().out
    assert "a dream makes them from what you do" in out and "no dream yet" in out


@pytest.mark.spec("REM-7")
def test_memory_with_all_retired_says_none_is_kept_now(home_store, capsys):
    memory = memories().add("fact", "Lists files", "The person lists files often.", ["e1"], NOW)
    memories().retire(memory["id"], "faded")

    show_memories()

    out = capsys.readouterr().out
    assert "No memory is kept now" in out and "1 retired memory" in out
    assert "Nothing remembered yet" not in out


@pytest.mark.spec("REM-8")
def test_show_gives_a_memory_whole_with_its_sources_and_gone_ones(home_store, capsys):
    Scratchpad.write(chat_episode(), NOW)
    memory = memories().add("fact", "Lists files", "The person lists files often.", ["e1", "e9"], NOW)

    show_remembered(memory["id"])

    out = capsys.readouterr().out
    assert "Lists files" in out and "The person lists files often." in out
    assert "e1 2026-11-11T12:00:00: list the files" in out and "e9: gone" in out


@pytest.mark.spec("REM-8")
def test_show_gives_an_episode_whole(home_store, capsys):
    Scratchpad.write(chat_episode(), NOW)

    show_remembered("e1")

    out = capsys.readouterr().out
    assert "list the files" in out and "Two files." in out and "a.py" in out


@pytest.mark.spec("REM-8")
def test_show_and_forget_refuse_an_unknown_id(home_store):
    for view in (show_remembered, lambda item_id: forget(item_id, yes=True)):
        with pytest.raises(SystemExit, match="no memory or episode m7"):
            view("m7")


@pytest.mark.spec("REM-9")
def test_forget_deletes_a_memory_or_an_episode_after_saying_what(home_store, capsys):
    Scratchpad.write(chat_episode(), NOW)
    memory = memories().add("fact", "Lists files", "text", ["e1"], NOW)

    forget(memory["id"], yes=True)
    forget("e1", yes=True)

    out = capsys.readouterr().out
    assert "memory m1: Lists files" in out and "episode e1" in out
    assert home_store.get("memories", "m1") is None and home_store.get("episodes", "e1") is None


@pytest.mark.spec("REM-9")
def test_forget_without_yes_off_a_terminal_deletes_nothing(home_store):
    memories().add("fact", "Lists files", "text", ["e1"], NOW)

    with pytest.raises(SystemExit, match="Nothing deleted"):
        forget("m1")

    assert home_store.get("memories", "m1") is not None


@pytest.mark.spec("REM-9")
def test_forget_retires_a_trait_as_forgotten_without_asking(home_store, capsys):
    Traits().apply([{"op": "add", "about": "person", "when": "", "do": "keeps bees", "sources": ["e1"]}], NOW)

    forget("t1")

    trait = home_store.get("traits", "t1")
    assert trait["status"] == "retired" and trait["why"] == "forgotten"
    assert "Forgot t1." in capsys.readouterr().out


@pytest.mark.spec("REM-9")
def test_forget_refuses_an_unknown_or_retired_trait(home_store):
    Traits().apply([{"op": "add", "about": "person", "when": "", "do": "keeps bees", "sources": ["e1"]}], NOW)
    forget("t1")

    for trait_id in ("t1", "t7"):
        with pytest.raises(SystemExit, match=f"no trait {trait_id}"):
            forget(trait_id, yes=True)


@pytest.mark.spec("REM-10")
def test_traits_shows_the_confirmed_by_about_then_candidates_then_questions(home_store, capsys):
    Traits().apply(
        [
            {
                "op": "add",
                "about": "tinker",
                "when": "",
                "do": "answer in short lines",
                "sources": ["e1"],
                "confirmed": True,
            },
            {
                "op": "add",
                "about": "person",
                "when": "writing Python",
                "do": "uses uv",
                "sources": ["e1"],
                "confirmed": True,
            },
            {
                "op": "add",
                "about": "person",
                "when": "",
                "do": "keeps bees in the garden",
                "sources": ["e1", "e2"],
            },
            {
                "op": "add",
                "about": "person",
                "when": "",
                "do": "dislikes long meetings",
                "sources": ["e3"],
                "confirmed": True,
            },
        ],
        NOW,
    )
    Traits().apply([{"op": "reject", "id": "t4", "why": "wrong"}], NOW)
    ask("Do you keep bees?", "confirm", traits=["t3"], now=NOW)

    show_traits()

    out = capsys.readouterr().out
    assert out.index("t2 writing Python: uses uv") < out.index("t1 answer in short lines")
    assert out.index("person") < out.index("tinker") < out.index("t1 answer in short lines")
    assert "t3 keeps bees in the garden · 2 sources" in out
    assert out.index("t1 answer in short lines") < out.index("t3 keeps bees")
    assert "dislikes long meetings" not in out
    assert "1 question waits: tinker interact asks it." in out


@pytest.mark.spec("REM-10")
@pytest.mark.spec("REM-15")
def test_traits_lists_each_waiting_question_with_its_thought_before_the_count(home_store, capsys):
    Traits().apply(
        [{"op": "add", "about": "person", "when": "", "do": "keeps bees", "sources": ["e1", "e2"]}],
        NOW,
    )
    ask(
        "Do you keep bees?",
        "confirm",
        traits=["t1"],
        thought="you spoke of hives twice",
        expected="yes",
        now=NOW,
    )
    ask("What do you grow?", sources=["e2"], now=NOW)

    show_traits()

    out = capsys.readouterr().out
    assert "Questions" in out
    assert "q1 Do you keep bees? · you spoke of hives twice" in out
    assert "q2 What do you grow?" in out
    assert "q2 What do you grow? ·" not in out
    assert out.index("t1 keeps bees") < out.index("q1 Do you keep bees?") < out.index("q2 What do you grow?")
    assert out.index("q2 What do you grow?") < out.index("2 questions wait: tinker interact asks them.")


@pytest.mark.spec("REM-10")
def test_traits_without_any_says_a_dream_learns_them(home_store, capsys):
    show_traits()

    out = capsys.readouterr().out
    assert "No traits yet" in out and "dream" in out and "interact" in out


@pytest.mark.spec("REM-12")
def test_same_answer_finds_the_answer_memory_without_counting_a_recall(home_store):
    kept = memories().add("answer", "what is the capital of France?", "Paris.", ["e1"], NOW, "always")

    found = memories().same_answer("what is the capital of France?")

    assert found["id"] == kept["id"] and found["recalled"] == 0
    assert memories().same_answer("what is the capital of Peru?") is None


@pytest.mark.spec("REM-12")
def test_same_answer_finds_a_shouted_punctuated_request(home_store):
    kept = memories().add("answer", "how tall is it?", "330 metres.", ["e1"], NOW, "always")

    assert memories().same_answer("HOW TALL is it!!")["id"] == kept["id"]


class RecordingEmbeddings(FakeEmbeddings):
    def __init__(self, closeness):
        super().__init__({})
        self.closeness, self.seen = closeness, []

    def vectors(self, texts, keep=True, prune=False):
        self.seen.append(texts)
        return [[1.0, 0.0]] + [[close, (1 - close**2) ** 0.5] for close in self.closeness[: len(texts) - 1]]


@pytest.mark.spec("REM-12")
def test_same_answer_embeds_plain_words(home_store):
    memories().add("answer", "How tall is it?", "330 metres.", ["e1"], NOW, "always")
    embeddings = RecordingEmbeddings([1.0])

    memories(embeddings).same_answer("HOW TALL is it!!")

    assert embeddings.seen == [["how tall is it", "how tall is it"]]


@pytest.mark.spec("REM-12")
def test_matching_questions_returns_every_match_by_index(home_store):
    lookup = memories(RecordingEmbeddings([0.95, 0.2, 0.92]))

    matches = lookup.matching_questions(
        "How tall is it?", ["how tall is the place", "how tall is the tower", "how tall is the spire"]
    )

    assert matches == {0: pytest.approx(0.95), 2: pytest.approx(0.92)}


@pytest.mark.spec("REM-12")
def test_matching_questions_leaves_out_a_question_missing_a_telling_word(home_store):
    embeddings = RecordingEmbeddings([1.0, 1.0])

    matches = memories(embeddings).matching_questions(
        "how many feet is it", ["how many km is it", "how many feet is it"]
    )

    assert matches == {1: pytest.approx(1.0)}
    assert embeddings.seen == [["how many feet is it", "how many feet is it"]]


@pytest.mark.spec("REM-12")
def test_matching_questions_leaves_out_a_close_question_below_both_thresholds(home_store):
    lookup = memories(RecordingEmbeddings([0.89]))

    assert lookup.matching_questions("how tall is it", ["how tall is it really"]) == {}


@pytest.mark.spec("REM-12")
def test_matching_questions_finds_by_words_when_meaning_is_far(home_store):
    matches = memories(RecordingEmbeddings([0.1, 0.1])).matching_questions(
        "HOW TALL is it!!", ["how tall is it?", "how tall is the tower in paris"]
    )

    assert list(matches) == [0] and matches[0] >= 0.9


@pytest.mark.spec("REM-12")
def test_matching_questions_falls_back_to_word_similarity(home_store):
    matches = memories().matching_questions(
        "HOW TALL is it!!", ["how tall is it?", "how tall is the tower in paris"]
    )

    assert list(matches) == [0] and matches[0] >= 0.9


@pytest.mark.spec("REM-12")
def test_matching_questions_of_no_questions_is_empty_without_embedding(home_store):
    embeddings = RecordingEmbeddings([])
    lookup = memories(embeddings)

    assert lookup.matching_questions("how tall is it", []) == {}
    assert lookup.matching_questions("how many feet", ["how many km"]) == {}
    assert embeddings.seen == []
