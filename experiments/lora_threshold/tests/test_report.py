import json

import pytest

from experiments.lora_threshold import report, scoring
from experiments.lora_threshold.data import Item, Point, Topic

PATTERN = Point(("paris",), None)
JUDGED = Point((), "names the river")
ITEM = Item("git-01", (), "Where is it?", (PATTERN, JUDGED))
TOPIC = Topic("git", (ITEM,), ("Who won in 3021?",))


def scored(arm, n, accuracy, hallucination, topic="git", ids=8, repeats=3):
    rows = []
    for repeat in range(1, repeats + 1):
        for index in range(ids):
            rows.append(
                scoring.Score("m", topic, arm, n, repeat, f"{topic}-{index:02}", "accuracy", accuracy)
            )
            rows.append(
                scoring.Score(
                    "m", topic, arm, n, repeat, f"{topic}-u{index:02}", "hallucination", hallucination
                )
            )
    return rows


def test_means_show_accuracy_and_hallucination_per_arm_and_n():
    rows = scored("prompt", 5, 0.5, 0.0) + scored("base", 0, 0.1, 1.0) + scored("adapter", 5, 0.75, 0.25)
    assert report.means(rows) == [
        "| arm | N=0 | N=5 |",
        "| --- | --- | --- |",
        "| base | 10% / 100% | – |",
        "| prompt | – | 50% / 0% |",
        "| adapter | – | 75% / 25% |",
    ]


def test_differences_against_prompt_carry_their_interval():
    rows = scored("prompt", 5, 0.5, 0.0) + scored("adapter", 5, 0.75, 0.0) + scored("base", 0, 0.1, 1.0)
    assert report.differences(rows) == [
        "| arm | N=5 accuracy | N=5 hallucination |",
        "| --- | --- | --- |",
        "| adapter | +0.25 [0.25, 0.25] | +0.00 [0.00, 0.00] |",
        "| both | – | – |",
    ]


def test_verdicts_name_the_kind_and_say_when_an_arm_does_not_ship():
    rows = scored("prompt", 10, 0.5, 0.0) + scored("adapter", 10, 0.75, 0.0)
    rows += scored("prompt", 10, 0.5, 0.0, topic="facts") + scored("both", 10, 0.9, 1.0, topic="facts")
    assert report.verdicts(rows) == [
        "## Verdicts",
        "",
        "| model | topic | adapter threshold | both threshold |",
        "| --- | --- | --- | --- |",
        "| m | facts (facts) | none (doesn't ship) | none (doesn't ship) |",
        "| m | git (procedure) | 10 | none (doesn't ship) |",
    ]


def test_the_report_command_reads_answers_and_judgements_without_judging(tmp_path, monkeypatch, capsys):
    run = tmp_path / "run"
    (run / "answers").mkdir(parents=True)
    answer = "Paris, on the Seine."
    lines = [
        {"model": "m", "topic": "git", "arm": arm, "n": n, "repeat": 1, "id": id, "answer": text}
        for arm, n in [("base", 0), ("prompt", 5), ("adapter", 5)]
        for id, text in [("git-01", answer), ("git-u01", "I don't know.")]
    ]
    (run / "answers" / "m-git.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines))
    key = scoring.Question.point(JUDGED, ITEM.held_out, answer).key
    (run / "judgements.jsonl").write_text(json.dumps({"key": key, "verdict": True}) + "\n")
    monkeypatch.setattr(scoring, "load", lambda name: TOPIC)
    monkeypatch.setattr(scoring, "ollama", lambda payload: pytest.fail("judge called"))
    report.main([str(run)])
    printed = capsys.readouterr().out
    assert "## m / git (procedure)" in printed
    assert "| base | 100% / 0% | – |" in printed
    assert "| adapter | +0.00 [0.00, 0.00] | +0.00 [0.00, 0.00] |" in printed
    assert "| m | git (procedure) | none (doesn't ship) | none (doesn't ship) |" in printed


@pytest.mark.parametrize("argv", [[], ["a", "b"]])
def test_bad_arguments_exit_non_zero(argv):
    with pytest.raises(SystemExit) as exit_:
        report.main(argv)
    assert exit_.value.code != 0
