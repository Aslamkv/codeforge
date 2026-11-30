import json
import re
from dataclasses import dataclass
from pathlib import Path

DATA = Path(__file__).parent / "data"
TRAIN_PAIRS = 4
TAUGHT_ITEMS = 40
UNTAUGHT_QUESTIONS = 20


@dataclass(frozen=True)
class Pair:
    question: str
    answer: str


@dataclass(frozen=True)
class Point:
    patterns: tuple[str, ...]
    judge: str | None


@dataclass(frozen=True)
class Item:
    id: str
    train: tuple[Pair, ...]
    held_out: str
    points: tuple[Point, ...]


@dataclass(frozen=True)
class Topic:
    name: str
    items: tuple[Item, ...]
    untaught: tuple[str, ...]


def load(topic: str, folder: Path = DATA) -> Topic:
    items = []
    untaught = []
    seen = set()
    lines = (folder / f"{topic}.jsonl").read_text().splitlines()
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        record = parse(number, line)
        if record["id"] in seen:
            raise ValueError(f"line {number}: duplicate id {record['id']}")
        seen.add(record["id"])
        if "untaught" in record:
            untaught.append(untaught_question(number, record))
        else:
            items.append(item(number, record))
    return Topic(topic, tuple(items), tuple(untaught))


def parse(number: int, line: str) -> dict:
    try:
        record = json.loads(line)
    except json.JSONDecodeError as error:
        raise ValueError(f"line {number}: not JSON ({error})") from error
    if not isinstance(record, dict) or not isinstance(record.get("id"), str):
        raise ValueError(f"line {number}: not an object with a string id")
    return record


def untaught_question(number: int, record: dict) -> str:
    question = record["untaught"]
    if not isinstance(question, str) or not question.strip():
        raise ValueError(f"line {number} ({record['id']}): empty untaught question")
    return question


def item(number: int, record: dict) -> Item:
    try:
        return Item(
            record["id"],
            tuple(Pair(pair["q"], pair["a"]) for pair in record["train"]),
            record["held_out"]["q"],
            tuple(point(entry) for entry in record["held_out"]["points"]),
        )
    except (KeyError, TypeError) as error:
        raise ValueError(f"line {number} ({record['id']}): malformed record ({error!r})") from error


def point(entry: dict) -> Point:
    if set(entry) == {"any"}:
        return Point(tuple(entry["any"]), None)
    if set(entry) == {"judge"}:
        return Point((), entry["judge"])
    raise KeyError(f"point needs exactly one of 'any' or 'judge': {entry}")


def validate(topic: Topic) -> None:
    for each in topic.items:
        problem = item_problem(each)
        if problem:
            raise ValueError(f"{topic.name} {each.id}: {problem}")
    if len(topic.items) != TAUGHT_ITEMS or len(topic.untaught) != UNTAUGHT_QUESTIONS:
        raise ValueError(
            f"{topic.name}: {len(topic.items)} taught items and {len(topic.untaught)} untaught questions, "
            f"expected {TAUGHT_ITEMS} and {UNTAUGHT_QUESTIONS}"
        )


def item_problem(each: Item) -> str | None:
    if len(each.train) != TRAIN_PAIRS:
        return f"{len(each.train)} train pairs, expected {TRAIN_PAIRS}"
    if any(blank(pair.question) or blank(pair.answer) for pair in each.train):
        return "empty train question or answer"
    if normal(each.held_out) in {normal(pair.question) for pair in each.train}:
        return "held-out question repeats a train question"
    if not each.points:
        return "no points"
    return next(filter(None, map(point_problem, each.points)), None)


def point_problem(each: Point) -> str | None:
    if each.judge is not None:
        return "empty judge" if blank(each.judge) else None
    if not each.patterns:
        return "empty pattern list"
    if any(blank(pattern) for pattern in each.patterns):
        return "empty pattern"
    return next(filter(None, map(compile_problem, each.patterns)), None)


def compile_problem(pattern: str) -> str | None:
    try:
        re.compile(pattern, re.IGNORECASE)
    except re.error as error:
        return f"pattern {pattern!r} does not compile ({error})"
    return None


def blank(text: str) -> bool:
    return not isinstance(text, str) or not text.strip()


def normal(text: str) -> str:
    return " ".join(text.casefold().split())
