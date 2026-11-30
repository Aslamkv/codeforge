import json
import os

from experiments.lasts import run
from experiments.lasts.data import LABELS, LIVE_BATCH, LIVE_LASTS, Asked, items
from experiments.lasts.tested_prompt import TESTED_CONSOLIDATE_SYSTEM
from tinkerkit.memory.dream import answered_in_words, by_speaker
from tinkerkit.prompts import Prompts
from tinkerkit.settings import Config, Home


def test_data_has_ten_items_per_label():
    assert {label: len(each) for label, each in items().items()} == dict.fromkeys(LABELS, 10)


def test_each_batch_mixes_the_four_labels():
    for ordering in range(2):
        for batch in run.batches(items(), ordering):
            assert sorted(asked.lasts for asked in batch) == sorted(LABELS)


def test_each_ordering_asks_every_item_once():
    every = sorted(asked.question for each in items().values() for asked in each)
    for ordering in range(2):
        assert sorted(asked.question for batch in run.batches(items(), ordering) for asked in batch) == every


def test_orderings_differ():
    assert run.batches(items(), 0) != run.batches(items(), 1)


def test_batch_text_has_the_dream_shape_with_every_id_a_question():
    batch = [Asked(f"q{number}", f"a{number}", "day") for number in range(4)]
    shown = json.loads(run.batch_text(run.episodes(batch)))
    assert [episode["id"] for episode in shown["episodes"]] == ["e1", "e2", "e3", "e4"]
    assert shown["episodes"][0]["person"] == {"message": "q0"}
    assert shown["episodes"][0]["tinker"]["reply"] == "a0"
    assert shown["questions"] == ["e1", "e2", "e3", "e4"]
    assert shown["memories"] == []


def test_episodes_are_answered_in_words():
    batch = [Asked("q", "a", "day")]
    assert answered_in_words(run.episodes(batch)) == run.episodes(batch)


def test_current_arm_uses_the_tested_prompt_as_is():
    assert run.Current().system == TESTED_CONSOLIDATE_SYSTEM


def test_lasts_only_arm_is_the_dream_lasts_prompt():
    assert run.LastsOnly().system == Prompts.DREAM_LASTS_SYSTEM


def test_lasts_only_arm_asks_only_for_lasts():
    system = run.LastsOnly().system
    assert '{"lasts":{"e1":' in system
    assert '"add"' not in system
    assert "never for what is read off right now" in system


def test_explained_arm_changes_only_the_lasts_line():
    current, explained = TESTED_CONSOLIDATE_SYSTEM, run.Explained().system
    assert explained != current
    assert "how long the answer stays true" in explained
    assert explained.replace(run.EXPLAINED_LASTS, run.CURRENT_LASTS) == current


def test_read_lasts_drops_unknown_ids_and_values():
    reply = {"lasts": {"e1": "day", "e2": "forever", "e9": "always", "e3": 3}}
    assert run.read_lasts(reply, ["e1", "e2", "e3", "e4"]) == {"e1": "day"}


def test_read_lasts_of_an_unread_reply_is_empty():
    assert run.read_lasts(None, ["e1"]) == {}
    assert run.read_lasts({"lasts": ["day"]}, ["e1"]) == {}


def test_tally_counts_accuracy_kept_and_unread():
    tally = run.Tally()
    tally.add("always", "always")
    tally.add("month", "never")
    tally.add("never", "day")
    tally.add("day", None)
    assert tally.accuracy() == 0.25
    assert tally.kept() == 1 / 3
    assert tally.wrongly_kept() == 1.0
    assert tally.unread == 1
    assert tally.confusion["never"]["day"] == 1


def fake_ask(given):
    def ask(system, content):
        return {"lasts": {episode_id: given for episode_id in json.loads(content)["questions"]}}

    return ask


def test_run_arm_tallies_every_item_of_every_ordering():
    result = run.run_arm(run.Current(), [run.batches(items(), 0)], fake_ask("never"))
    assert result.tally.accuracy() == 0.25
    assert result.tally.kept() == 0.0
    assert result.tally.wrongly_kept() == 0.0
    assert sum(sum(row.values()) for row in result.tally.confusion.values()) == 40


def test_run_arm_counts_an_unread_reply_as_unread():
    result = run.run_arm(run.Current(), [run.batches(items(), 0)], lambda system, content: None)
    assert result.tally.unread == 40


def test_temp_home_keeps_the_real_home_untouched_and_picks_the_quick_model():
    before = Home.root
    with run.temp_home() as home:
        assert Home.root == home
        assert os.environ["TINKER_HOME"] == str(home)
        assert Config.get("model") == run.MODEL
    assert Home.root == before


def test_main_prints_a_report_per_arm(capsys, monkeypatch):
    monkeypatch.setattr(run, "asked", fake_ask("always"))
    run.main(["--orderings", "1"])
    printed = capsys.readouterr().out
    for arm in ("A", "B", "C"):
        assert f"\n## Arm {arm}" in printed
    assert "accuracy 25%" in printed
    assert "| never | 10 | 0 | 0 | 0 | 0 |" in printed
    assert "## Live batch" in printed
    assert "## Noisy batches" in printed
    assert "### Arm A" in printed
    assert "### Arm B" in printed
    assert "### Arm C" not in printed


def test_live_batch_asks_e5_and_e6_beside_a_failed_and_a_routed_episode_and_six_tool_memories():
    live = LIVE_BATCH
    assert live["questions"] == ["e5", "e6"]
    assert [episode["id"] for episode in live["episodes"]] == ["e5", "e6", "e7", "e8"]
    assert [episode["tinker"]["status"] for episode in live["episodes"]][2] == "failed"
    assert "routed" in live["episodes"][3]["tinker"]
    assert [memory["kind"] for memory in live["memories"]] == ["tool"] * 6
    assert LIVE_LASTS == {"e5": "always", "e6": "always"}


def test_live_forms_start_with_the_batch_as_logged_and_keep_its_questions():
    forms = run.live_forms()
    assert next(iter(forms.values())) == LIVE_BATCH
    assert len({json.dumps(form) for form in forms.values()}) == len(forms)
    for form in forms.values():
        assert form["questions"] == ["e5", "e6"]
        assert {"e5", "e6"} <= {episode["id"] for episode in form["episodes"]}


def test_run_live_reads_the_given_lasts_of_each_form():
    given = run.run_live(run.LastsOnly(), fake_ask("never"))
    assert list(given) == list(run.live_forms())
    assert all(lasts == {"e5": "never", "e6": "never"} for lasts in given.values())


def test_live_section_shows_given_lasts_and_unread():
    section = run.live_section([(run.Current(), {"as logged": {"e5": "never"}})])
    assert section.startswith("## Live batch")
    assert "| as logged | A | never | unread |" in section


def test_noise_episodes_are_the_live_failed_and_routed_ones_renumbered():
    noise = run.noise_episodes(4)
    assert [episode["id"] for episode in noise] == ["e5", "e6"]
    assert answered_in_words(noise) == []
    shown = [
        {**by_speaker(episode), "id": live["id"]} for episode, live in zip(noise, LIVE_BATCH["episodes"][2:])
    ]
    assert shown == LIVE_BATCH["episodes"][2:]


def test_noisy_batch_adds_the_noise_and_tool_memories_and_dresses_replies():
    batch = [Asked(f"q{number}", f"a{number}.", "day") for number in range(4)]
    setting = run.Noisy()
    shown = json.loads(run.batch_text(setting.shown(batch), setting.memories))
    assert [episode["id"] for episode in shown["episodes"]] == ["e1", "e2", "e3", "e4", "e5", "e6"]
    assert shown["questions"] == ["e1", "e2", "e3", "e4"]
    assert shown["memories"] == LIVE_BATCH["memories"]
    first = shown["episodes"][0]
    assert first["tinker"] == {
        "reply": first["tinker"]["reply"],
        "route": "",
        "corrects": "",
        "status": "answered",
    }
    assert first["tinker"]["reply"].startswith("**a0.** ")
    assert first["tinker"]["reply"][-1] in run.EMOJIS


def test_run_arm_on_noisy_batches_scores_only_the_items():
    result = run.run_arm(run.Current(), [run.batches(items(), 0)], fake_ask("never"), run.Noisy())
    assert sum(sum(row.values()) for row in result.tally.confusion.values()) == 40
    assert result.tally.accuracy() == 0.25
