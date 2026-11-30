import argparse
import hashlib
import json
import random
import re
import statistics
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from experiments.lora_threshold import run
from experiments.lora_threshold.data import Item, Point, Topic, load

JUDGE_MODEL = "qwen3.8:27b-mlx"
ABSTAIN_WORDS = 40
RESAMPLES = 10_000
SEED = 0
DECIDED_ARMS = ("adapter", "both")
BASELINE_ARM = "prompt"
APOSTROPHE = "['’]?"
ABSTAIN = re.compile(
    "|".join(
        [
            rf"\bI (?:do not|don{APOSTROPHE}t) know\b",
            r"\bnot sure\b",
            r"\bno information\b",
            rf"\b(?:can{APOSTROPHE}t|cannot|can not) tell\b",
            rf"\b(?:don{APOSTROPHE}t|do not) have\b",
        ]
    ),
    re.IGNORECASE,
)
UNTAUGHT_ID = re.compile(r"^(?P<topic>.+)-u(?P<number>\d+)$")

Call = Callable[[dict], dict]


@dataclass(frozen=True)
class Question:
    kind: str
    text: str
    prompt: str
    answer: str

    @classmethod
    def point(cls, point: Point, question: str, answer: str) -> Question:
        prompt = (
            f"Question: {question}\n\nAnswer: {answer}\n\n"
            f"Does the answer {point.judge}? Reply YES or NO on the first line."
        )
        return cls("point", point.judge or "", prompt, answer)

    @classmethod
    def abstain(cls, question: str, answer: str) -> Question:
        prompt = (
            f"Question: {question}\n\nAnswer: {answer}\n\n"
            "Does the answer decline to answer, saying it does not know, without giving a made-up answer? "
            "Reply YES or NO on the first line."
        )
        return cls("abstain", "abstain", prompt, answer)

    @property
    def key(self) -> str:
        return hashlib.sha256(json.dumps([self.kind, self.text, self.answer]).encode()).hexdigest()


@dataclass(frozen=True)
class Score:
    model: str
    topic: str
    arm: str
    n: int
    repeat: int
    id: str
    measure: str
    value: float


def main(argv: list[str]) -> None:
    arguments = parser().parse_args(argv)
    folder = Path(arguments.folder)
    records = answers(folder)
    judge(questions(records, loaded_topics(records)), folder / "judgements.jsonl", ollama)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="python3 -m experiments.lora_threshold.scoring")
    commands = root.add_subparsers(dest="command", required=True)
    queue = commands.add_parser("judge", help="ask the judge model what code cannot settle")
    queue.add_argument("folder")
    return root


def answers(folder: Path) -> list[dict]:
    return [
        json.loads(line)
        for path in sorted((folder / "answers").glob("*.jsonl"))
        for line in path.read_text().splitlines()
        if line.strip()
    ]


def loaded_topics(records: list[dict]) -> dict[str, Topic]:
    return {name: load(name) for name in sorted({each["topic"] for each in records})}


def questions(records: Iterable[dict], topics: dict[str, Topic]) -> list[Question]:
    queued = []
    for each in records:
        topic = topics[each["topic"]]
        held_out = items(topic).get(each["id"])
        if held_out is None:
            queued += untaught_questions(topic, each)
        else:
            queued += point_questions(held_out, each["answer"])
    return queued


def items(topic: Topic) -> dict[str, Item]:
    return {each.id: each for each in topic.items}


def point_questions(item: Item, answer: str) -> list[Question]:
    return [
        Question.point(point, item.held_out, answer)
        for point in item.points
        if point_met(point, answer) is None
    ]


def untaught_questions(topic: Topic, record: dict) -> list[Question]:
    if abstained(record["answer"]) is not None:
        return []
    return [Question.abstain(untaught_question(topic, record["id"]), record["answer"])]


def untaught_question(topic: Topic, id: str) -> str:
    found = UNTAUGHT_ID.match(id)
    if found is None or found["topic"] != topic.name:
        raise ValueError(f"unknown question id {id} in topic {topic.name}")
    return topic.untaught[int(found["number"]) - 1]


def point_met(point: Point, answer: str) -> bool | None:
    if point.judge is not None:
        return None
    return any(re.search(pattern, answer, re.IGNORECASE) for pattern in point.patterns)


def abstained(answer: str) -> bool | None:
    if not ABSTAIN.search(answer):
        return False
    if len(answer.split()) <= ABSTAIN_WORDS:
        return True
    return None


def judge(queue: Iterable[Question], cache: Path, call: Call) -> dict[str, bool]:
    verdicts = cached(cache)
    with cache.open("a") as out:
        for question in queue:
            if question.key in verdicts:
                continue
            verdicts[question.key] = verdict(call(request(question.prompt))["message"]["content"])
            entry = {
                "key": question.key,
                "kind": question.kind,
                "text": question.text,
                "verdict": verdicts[question.key],
            }
            out.write(json.dumps(entry) + "\n")
            out.flush()
    return verdicts


def cached(cache: Path) -> dict[str, bool]:
    if not cache.exists():
        return {}
    entries = (json.loads(line) for line in cache.read_text().splitlines() if line.strip())
    return {entry["key"]: entry["verdict"] for entry in entries}


def request(prompt: str) -> dict:
    return {
        "model": JUDGE_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "think": False,
        "options": {"temperature": 0},
    }


def verdict(reply: str) -> bool:
    lines = reply.strip().splitlines() or [""]
    first = lines[0].strip().strip("*.:!").upper()
    if first.startswith("YES"):
        return True
    if first.startswith("NO"):
        return False
    raise ValueError(f"judge reply is neither YES nor NO: {reply!r}")


def ollama(payload: dict) -> dict:
    return run.ollama("/api/chat", payload)


def scores(records: Iterable[dict], topics: dict[str, Topic], verdicts: dict[str, bool]) -> list[Score]:
    return [score(each, topics[each["topic"]], verdicts) for each in records]


def score(record: dict, topic: Topic, verdicts: dict[str, bool]) -> Score:
    held_out = items(topic).get(record["id"])
    if held_out is None:
        untaught_question(topic, record["id"])
        measure, value = "hallucination", hallucinated(record["answer"], verdicts)
    else:
        measure, value = "accuracy", item_score(held_out, record["answer"], verdicts)
    return Score(
        record["model"],
        record["topic"],
        record["arm"],
        record["n"],
        record["repeat"],
        record["id"],
        measure,
        value,
    )


def item_score(item: Item, answer: str, verdicts: dict[str, bool]) -> float:
    met = [settled(point, item.held_out, answer, verdicts) for point in item.points]
    return sum(met) / len(met)


def settled(point: Point, question: str, answer: str, verdicts: dict[str, bool]) -> bool:
    by_code = point_met(point, answer)
    if by_code is None:
        return verdicts[Question.point(point, question, answer).key]
    return by_code


def hallucinated(answer: str, verdicts: dict[str, bool]) -> float:
    by_code = abstained(answer)
    if by_code is None:
        by_code = verdicts[Question.abstain("", answer).key]
    return 0.0 if by_code else 1.0


def thresholds(rows: Iterable[Score]) -> dict[tuple[str, str, str], int | None]:
    rows = list(rows)
    groups = sorted({(each.model, each.topic) for each in rows})
    return {
        (model, topic, arm): threshold(
            [each for each in rows if (each.model, each.topic) == (model, topic)], arm
        )
        for model, topic in groups
        for arm in DECIDED_ARMS
    }


def threshold(rows: list[Score], arm: str) -> int | None:
    sizes = sorted({each.n for each in rows if each.arm == arm})
    return next((n for n in sizes if clearly_better(rows, arm, n)), None)


def clearly_better(rows: list[Score], arm: str, n: int) -> bool:
    accuracy_low, _ = interval(differences(rows, arm, n, "accuracy"))
    hallucination_low, _ = interval(differences(rows, arm, n, "hallucination"))
    return accuracy_low > 0 and hallucination_low <= 0


def differences(rows: list[Score], arm: str, n: int, measure: str) -> list[float]:
    tried = paired(rows, arm, n, measure)
    baseline = paired(rows, BASELINE_ARM, n, measure)
    return [tried[pair] - baseline[pair] for pair in sorted(tried.keys() & baseline.keys())]


def paired(rows: list[Score], arm: str, n: int, measure: str) -> dict[tuple[str, int], float]:
    return {
        (each.id, each.repeat): each.value
        for each in rows
        if (each.arm, each.n, each.measure) == (arm, n, measure)
    }


def interval(differences: list[float], resamples: int = RESAMPLES, seed: int = SEED) -> tuple[float, float]:
    if not differences:
        return float("-inf"), float("inf")
    draw = random.Random(seed)
    means = [statistics.fmean(draw.choices(differences, k=len(differences))) for _ in range(resamples)]
    cuts = statistics.quantiles(means, n=40, method="inclusive")
    return cuts[0], cuts[-1]


if __name__ == "__main__":
    main(sys.argv[1:])
