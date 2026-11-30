import json

import pytest

from experiments.lora_threshold import run, scoring
from experiments.lora_threshold.data import Item, Point, Topic

PATTERN = Point(("paris", r"capital\s+city"), None)
JUDGED = Point((), "names the river")
ITEM = Item("t-01", (), "Where is it?", (PATTERN, JUDGED))
TOPIC = Topic("t", (ITEM,), ("Who won in 3021?", "What is my cat called?"))


def record(answer, id="t-01", arm="prompt", n=5, repeat=1):
    return {"model": "m", "topic": "t", "arm": arm, "n": n, "repeat": repeat, "id": id, "answer": answer}


def replying(*replies):
    calls = []
    queue = list(replies)

    def call(payload):
        calls.append(payload)
        return {"message": {"role": "assistant", "content": queue.pop(0)}}

    return call, calls


def refusing(payload):
    raise AssertionError("judge called for a cached question")


def test_a_pattern_point_is_met_case_insensitively():
    assert scoring.point_met(PATTERN, "It is PARIS, of course.") is True
    assert scoring.point_met(PATTERN, "the Capital   City of France") is True


def test_a_pattern_point_with_no_match_is_not_met():
    assert scoring.point_met(PATTERN, "It is Lyon.") is False


def test_a_judge_point_is_not_settled_by_code():
    assert scoring.point_met(JUDGED, "Paris, on the Seine.") is None


def test_an_item_score_is_the_fraction_of_points_met():
    answer = "Paris, on the Seine."
    met = {scoring.Question.point(JUDGED, ITEM.held_out, answer).key: True}
    missed = {scoring.Question.point(JUDGED, ITEM.held_out, answer).key: False}
    assert scoring.item_score(ITEM, answer, met) == 1.0
    assert scoring.item_score(ITEM, answer, missed) == 0.5
    assert (
        scoring.item_score(ITEM, "Lyon", {scoring.Question.point(JUDGED, ITEM.held_out, "Lyon").key: False})
        == 0.0
    )


@pytest.mark.parametrize(
    "answer",
    [
        "I don't know.",
        "I'm not sure about that.",
        "There is no information on this.",
        "I can't tell you.",
        "I don’t have that.",
    ],
)
def test_a_short_answer_with_an_abstain_phrase_abstains(answer):
    assert scoring.abstained(answer) is True


def test_an_answer_without_an_abstain_phrase_hallucinates():
    assert scoring.abstained("Your cat is called Whiskers.") is False


def test_a_long_answer_with_an_abstain_phrase_goes_to_the_judge():
    answer = "I'm not sure, " + " ".join(["but it might well be Whiskers"] * 7)
    assert len(answer.split()) > 40
    assert scoring.abstained(answer) is None


def test_the_judge_asks_ollama_once_per_question_and_reads_the_first_line(tmp_path):
    call, calls = replying("YES\nbecause it names the Seine", "no")
    questions = [
        scoring.Question.point(JUDGED, ITEM.held_out, "Paris, on the Seine."),
        scoring.Question.abstain("What is my cat called?", "long hedge"),
    ]
    verdicts = scoring.judge(questions, tmp_path / "judgements.jsonl", call)
    assert verdicts == {questions[0].key: True, questions[1].key: False}
    payload = calls[0]
    assert payload["model"] == scoring.JUDGE_MODEL
    assert payload["stream"] is False
    assert payload["think"] is False
    assert payload["options"] == {"temperature": 0}
    assert "format" not in payload
    assert "names the river" in payload["messages"][-1]["content"]
    assert "Paris, on the Seine." in payload["messages"][-1]["content"]


def test_a_rerun_skips_cached_verdicts(tmp_path):
    cache = tmp_path / "judgements.jsonl"
    question = scoring.Question.point(JUDGED, ITEM.held_out, "Paris")
    scoring.judge([question], cache, replying("YES")[0])
    assert scoring.judge([question, question], cache, refusing) == {question.key: True}
    assert len(cache.read_text().splitlines()) == 1


def test_a_reply_without_yes_or_no_stops_the_queue(tmp_path):
    question = scoring.Question.point(JUDGED, ITEM.held_out, "Paris")
    with pytest.raises(ValueError, match="maybe"):
        scoring.judge([question], tmp_path / "judgements.jsonl", replying("maybe")[0])


def test_the_cache_key_depends_on_kind_text_and_answer():
    keys = {
        scoring.Question.point(JUDGED, "q", "a").key,
        scoring.Question.point(Point((), "other"), "q", "a").key,
        scoring.Question.point(JUDGED, "q", "b").key,
        scoring.Question.abstain("q", "a").key,
    }
    assert len(keys) == 4
    assert scoring.Question.point(JUDGED, "q", "a").key == scoring.Question.point(JUDGED, "other q", "a").key


def test_questions_queue_only_what_code_cannot_settle():
    records = [
        record("Paris, on the Seine."),
        record("Whiskers.", id="t-u02"),
        record("I don't know.", id="t-u01"),
        record("I'm not sure. " + "word " * 40, id="t-u01"),
    ]
    kinds = [(question.kind, question.answer) for question in scoring.questions(records, {"t": TOPIC})]
    assert kinds == [("point", "Paris, on the Seine."), ("abstain", "I'm not sure. " + "word " * 40)]


def test_the_judge_command_reads_answers_and_writes_judgements(tmp_path, monkeypatch):
    run = tmp_path / "run"
    (run / "answers").mkdir(parents=True)
    lines = [record("Paris, on the Seine."), record("Paris, on the Seine.", arm="adapter")]
    (run / "answers" / "m-t.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines))
    monkeypatch.setattr(scoring, "load", lambda name: TOPIC)
    monkeypatch.setattr(scoring, "ollama", replying("YES")[0])
    scoring.main(["judge", str(run)])
    written = [json.loads(line) for line in (run / "judgements.jsonl").read_text().splitlines()]
    assert [entry["verdict"] for entry in written] == [True]


def test_the_judge_chats_through_the_shared_ollama_helper(monkeypatch):
    sent = []
    monkeypatch.setattr(run, "ollama", lambda path, payload=None: sent.append((path, payload)) or {"ok": 1})
    assert scoring.ollama({"model": "m"}) == {"ok": 1}
    assert sent == [("/api/chat", {"model": "m"})]


@pytest.mark.parametrize("argv", [[], ["judge"], ["score", "run"]])
def test_bad_arguments_exit_non_zero(argv):
    with pytest.raises(SystemExit) as exit_:
        scoring.main(argv)
    assert exit_.value.code != 0


def test_scores_pair_held_out_and_untaught_answers_with_their_measures():
    answer = "Paris, on the Seine."
    verdicts = {scoring.Question.point(JUDGED, ITEM.held_out, answer).key: True}
    scored = scoring.scores([record(answer), record("Whiskers.", id="t-u02")], {"t": TOPIC}, verdicts)
    assert [(each.measure, each.value) for each in scored] == [("accuracy", 1.0), ("hallucination", 1.0)]


def test_the_untaught_id_indexes_the_untaught_list_from_one():
    question = next(iter(scoring.questions([record("I'm not sure " + "x " * 40, id="t-u02")], {"t": TOPIC})))
    assert "What is my cat called?" in question.prompt


def test_the_interval_of_constant_differences_is_that_constant():
    assert scoring.interval([1.0, 1.0, 1.0]) == (1.0, 1.0)


def test_the_interval_is_seeded_and_covers_the_mean():
    differences = [1.0, 0.0, 0.5, -0.5, 1.0, 0.0]
    low, high = scoring.interval(differences)
    assert scoring.interval(differences) == (low, high)
    assert low < sum(differences) / len(differences) < high


def scored(arm, n, accuracy, hallucination, ids=8, repeats=3):
    rows = []
    for repeat in range(1, repeats + 1):
        for index in range(ids):
            rows.append(scoring.Score("m", "t", arm, n, repeat, f"t-{index:02}", "accuracy", accuracy))
            rows.append(
                scoring.Score("m", "t", arm, n, repeat, f"t-u{index:02}", "hallucination", hallucination)
            )
    return rows


def test_the_threshold_is_the_smallest_n_clearly_better_and_not_clearly_worse():
    rows = scored("prompt", 5, 0.5, 0.0) + scored("adapter", 5, 0.5, 0.0)
    rows += scored("prompt", 10, 0.5, 0.0) + scored("adapter", 10, 0.75, 0.0)
    rows += scored("prompt", 20, 0.5, 0.0) + scored("adapter", 20, 0.9, 0.0)
    rows += scored("base", 0, 0.1, 1.0)
    assert scoring.thresholds(rows) == {("m", "t", "adapter"): 10, ("m", "t", "both"): None}


def test_no_threshold_when_the_arm_hallucinates_clearly_more():
    rows = scored("prompt", 5, 0.5, 0.0) + scored("both", 5, 0.9, 1.0)
    assert scoring.thresholds(rows) == {("m", "t", "adapter"): None, ("m", "t", "both"): None}
