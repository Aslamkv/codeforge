import json

import pytest

from experiments.lora_threshold import data


def taught(n):
    return {
        "id": f"t-{n:02}",
        "train": [{"q": f"question {n} asked way {k}", "a": f"answer {n} said way {k}"} for k in range(4)],
        "held_out": {
            "q": f"question {n} asked a new way",
            "points": [{"any": ["fact", r"f\w+"]}, {"judge": "states the fact"}],
        },
    }


def untaught(n):
    return {"id": f"t-u{n:02}", "untaught": f"unknown question {n}"}


def records():
    return [taught(n) for n in range(1, 41)] + [untaught(n) for n in range(1, 21)]


def write(folder, lines):
    (folder / "t.jsonl").write_text("".join(f"{line}\n" for line in lines))


def check(folder, recs):
    write(folder, [json.dumps(rec) for rec in recs])
    topic = data.load("t", folder)
    data.validate(topic)
    return topic


def test_a_valid_file_loads(tmp_path):
    topic = check(tmp_path, records())
    assert topic.name == "t"
    assert len(topic.items) == 40
    assert topic.untaught[0] == "unknown question 1"
    first = topic.items[0]
    assert first.id == "t-01"
    assert first.train[2] == data.Pair("question 1 asked way 2", "answer 1 said way 2")
    assert first.held_out == "question 1 asked a new way"
    assert first.points == (data.Point(("fact", r"f\w+"), None), data.Point((), "states the fact"))


def duplicate_id(recs):
    recs[1]["id"] = "t-01"


def three_train_pairs(recs):
    del recs[0]["train"][3]


def five_train_pairs(recs):
    recs[0]["train"].append({"q": "extra q", "a": "extra a"})


def empty_train_question(recs):
    recs[0]["train"][2]["q"] = "  "


def empty_train_answer(recs):
    recs[0]["train"][2]["a"] = ""


def held_out_repeats_a_train_question(recs):
    recs[0]["held_out"]["q"] = "Question 1 asked way 1 "


def no_points(recs):
    recs[0]["held_out"]["points"] = []


def pattern_does_not_compile(recs):
    recs[0]["held_out"]["points"] = [{"any": ["(unclosed"]}]


def empty_pattern(recs):
    recs[0]["held_out"]["points"] = [{"any": ["fact", ""]}]


def empty_pattern_list(recs):
    recs[0]["held_out"]["points"] = [{"any": []}]


def empty_judge(recs):
    recs[0]["held_out"]["points"] = [{"judge": " "}]


def point_of_unknown_kind(recs):
    recs[0]["held_out"]["points"] = [{"maybe": "fact"}]


def missing_held_out(recs):
    del recs[0]["held_out"]


def thirty_nine_taught(recs):
    recs.pop(0)


def nineteen_untaught(recs):
    recs.pop()


def empty_untaught(recs):
    recs[-1]["untaught"] = ""


@pytest.mark.parametrize(
    ("breakage", "named"),
    [
        (duplicate_id, "line 2.*t-01"),
        (three_train_pairs, "t-01"),
        (five_train_pairs, "t-01"),
        (empty_train_question, "t-01"),
        (empty_train_answer, "t-01"),
        (held_out_repeats_a_train_question, "t-01"),
        (no_points, "t-01"),
        (pattern_does_not_compile, "t-01"),
        (empty_pattern, "t-01"),
        (empty_pattern_list, "t-01"),
        (empty_judge, "t-01"),
        (point_of_unknown_kind, "line 1"),
        (missing_held_out, "line 1"),
        (thirty_nine_taught, "39 taught"),
        (nineteen_untaught, "19 untaught"),
        (empty_untaught, "t-u20"),
    ],
)
def test_each_rule_rejects_a_broken_record(tmp_path, breakage, named):
    recs = records()
    breakage(recs)
    with pytest.raises(ValueError, match=named):
        check(tmp_path, recs)


def test_a_line_that_is_not_json_is_named(tmp_path):
    lines = [json.dumps(rec) for rec in records()]
    lines[2] = "{not json"
    write(tmp_path, lines)
    with pytest.raises(ValueError, match="line 3"):
        data.load("t", tmp_path)


def test_blank_lines_are_skipped(tmp_path):
    write(tmp_path, ["", *(json.dumps(rec) for rec in records()), ""])
    assert len(data.load("t", tmp_path).items) == 40


def test_the_git_topic_loads_and_validates():
    topic = data.load("git")
    data.validate(topic)
    assert topic.name == "git"
    assert len(topic.items) == 40
    assert len(topic.untaught) == 20


def test_the_style_topic_loads_and_validates():
    topic = data.load("style")
    data.validate(topic)
    assert topic.name == "style"
    assert len(topic.items) == 40
    assert len(topic.untaught) == 20


def test_the_facts_topic_loads_and_validates():
    topic = data.load("facts")
    data.validate(topic)
    assert topic.name == "facts"
    assert len(topic.items) == 40
    assert len(topic.untaught) == 20
