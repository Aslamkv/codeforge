import argparse
import json
import os
import sys
import tempfile
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from experiments.lasts.data import LABELS, LIVE_BATCH, LIVE_LASTS, Asked, items
from experiments.lasts.tested_prompt import TESTED_CONSOLIDATE_SYSTEM
from tinkerkit.memory.dream import answered_in_words, by_speaker, mapped
from tinkerkit.memory.reflection import asked
from tinkerkit.settings import HOME_ENV, Config, Home

MODEL = "qwen3.5:4b"
ORDERINGS = 2
UNREAD = "unread"
EPISODE_TIME = "2026-11-30T10:00:00"
CURRENT_LASTS = ' "lasts":{"e1":"always|month|day|never"}}\n'
EXPLAINED_LASTS = ' "lasts":{"e1":"how long the answer stays true: always|month|day|never"}}\n'
LASTS_SENTENCE_START = "For each episode id in questions"
LIVE_LIKE_ARMS = "AB"
EMOJIS = ("💙", "🌟", "✨", "🙂")

Ask = Callable[[str, str], dict | None]


def main(argv: Sequence[str]) -> None:
    args = parsed(argv)
    started = time.monotonic()
    by_label = items()
    orderings = [batches(by_label, ordering) for ordering in range(args.orderings)]
    with temp_home():
        clean = [run_arm(ARMS[name](), orderings, asked) for name in args.arms]
        live_like = [ARMS[name]() for name in args.arms if name in LIVE_LIKE_ARMS]
        live = [(arm, run_live(arm, asked)) for arm in live_like]
        noisy = [run_arm(arm, orderings, asked, Noisy()) for arm in live_like]
    print("\n\n".join([render(clean), live_section(live), noisy_section(noisy)]))
    print(f"Ran in {time.monotonic() - started:.0f}s", file=sys.stderr)


def parsed(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="How well the quick model judges how long an answer lasts")
    parser.add_argument("--orderings", type=int, default=ORDERINGS)
    parser.add_argument("--arms", default="ABC")
    return parser.parse_args(argv)


@contextmanager
def temp_home() -> Iterator[Path]:
    before_root, before_env = Home.root, os.environ.get(HOME_ENV)
    with tempfile.TemporaryDirectory() as folder:
        home = Path(folder) / ".tinker"
        Home.root = home
        os.environ[HOME_ENV] = str(home)
        try:
            Config.save(model=MODEL)
            yield home
        finally:
            Home.root = before_root
            restore_env(before_env)


def restore_env(value: str | None) -> None:
    if value is None:
        os.environ.pop(HOME_ENV, None)
    else:
        os.environ[HOME_ENV] = value


def batches(by_label: dict[str, tuple[Asked, ...]], ordering: int) -> list[list[Asked]]:
    count = len(by_label[LABELS[0]])
    step = 1 if ordering % 2 == 0 else -1
    return [
        [ordered(by_label[label], ordering)[number] for label in rotated(LABELS, number * step + ordering)]
        for number in range(count)
    ]


def ordered(each: tuple[Asked, ...], ordering: int) -> tuple[Asked, ...]:
    return each if ordering % 2 == 0 else each[::-1]


def rotated(labels: Sequence[str], by: int) -> list[str]:
    shift = by % len(labels)
    return [*labels[shift:], *labels[:shift]]


def episodes(batch: Sequence[Asked]) -> list[dict]:
    return [
        {
            "id": f"e{number}",
            "chat": "console",
            "time": EPISODE_TIME,
            "message": asked_item.question,
            "reply": asked_item.reply,
            "status": "answered",
        }
        for number, asked_item in enumerate(batch, start=1)
    ]


def live_like_episodes(batch: Sequence[Asked]) -> list[dict]:
    return [
        {
            "id": f"e{number}",
            "chat": "console",
            "time": EPISODE_TIME,
            "dreamt": False,
            "message": asked_item.question,
            "reply": dressed(asked_item.reply, number),
            "route": "",
            "corrects": "",
            "status": "answered",
        }
        for number, asked_item in enumerate(batch, start=1)
    ]


def dressed(reply: str, number: int) -> str:
    return f"**{reply}** {EMOJIS[number % len(EMOJIS)]}"


def noise_episodes(after: int) -> list[dict]:
    noise = [episode for episode in LIVE_BATCH["episodes"] if episode["id"] not in LIVE_BATCH["questions"]]
    return [{**flat(episode), "id": f"e{after + number}"} for number, episode in enumerate(noise, start=1)]


def flat(episode: dict) -> dict:
    place = {key: value for key, value in episode.items() if key not in ("person", "tinker")}
    return place | episode["person"] | episode["tinker"]


def batch_text(shown: list[dict], memories: Sequence[dict] = ()) -> str:
    return json.dumps(
        {
            "episodes": [by_speaker(episode) for episode in shown],
            "questions": [episode["id"] for episode in answered_in_words(shown)],
            "memories": list(memories),
        },
        ensure_ascii=False,
    )


class Setting:
    memories: Sequence[dict] = ()

    def shown(self, batch: Sequence[Asked]) -> list[dict]:
        return episodes(batch)


class Noisy(Setting):
    memories = LIVE_BATCH["memories"]

    def shown(self, batch: Sequence[Asked]) -> list[dict]:
        return [*live_like_episodes(batch), *noise_episodes(len(batch))]


def live_forms() -> dict[str, dict]:
    asked_only = [episode for episode in LIVE_BATCH["episodes"] if episode["id"] in LIVE_BATCH["questions"]]
    return {
        "as logged": LIVE_BATCH,
        "no memories": LIVE_BATCH | {"memories": []},
        "no e7, e8": LIVE_BATCH | {"episodes": asked_only},
        "only e5, e6": LIVE_BATCH | {"episodes": asked_only, "memories": []},
    }


class Arm:
    name = ""
    title = ""

    @property
    def system(self) -> str:
        raise NotImplementedError


class Current(Arm):
    name, title = "A", "current prompt"

    @property
    def system(self) -> str:
        return TESTED_CONSOLIDATE_SYSTEM


class LastsOnly(Arm):
    name, title = "B", "lasts-only call"

    @property
    def system(self) -> str:
        current = TESTED_CONSOLIDATE_SYSTEM
        sentence = current[current.index(LASTS_SENTENCE_START) :]
        return f'{sentence} Reply with only one JSON object:\n{{"lasts":{{"e1":"always|month|day|never"}}}}'


class Explained(Arm):
    name, title = "C", "current prompt, lasts schema line explained"

    @property
    def system(self) -> str:
        return TESTED_CONSOLIDATE_SYSTEM.replace(CURRENT_LASTS, EXPLAINED_LASTS)


ARMS = {arm.name: arm for arm in (Current, LastsOnly, Explained)}


def read_lasts(reply: dict | None, ids: Sequence[str]) -> dict[str, str]:
    given = mapped(reply.get("lasts")) if isinstance(reply, dict) else {}
    return {episode_id: lasts for episode_id, lasts in given.items() if episode_id in ids and lasts in LABELS}


@dataclass
class Tally:
    confusion: dict[str, dict[str, int]] = field(
        default_factory=lambda: {label: dict.fromkeys((*LABELS, UNREAD), 0) for label in LABELS}
    )

    def add(self, true: str, given: str | None) -> None:
        self.confusion[true][given or UNREAD] += 1

    @property
    def unread(self) -> int:
        return sum(row[UNREAD] for row in self.confusion.values())

    def accuracy(self) -> float:
        return share(sum(self.confusion[label][label] for label in LABELS), self.total(LABELS))

    def kept(self) -> float:
        lasting = [label for label in LABELS if label != "never"]
        return share(sum(self.kept_of(label) for label in lasting), self.total(lasting))

    def wrongly_kept(self) -> float:
        return share(self.kept_of("never"), self.total(["never"]))

    def kept_of(self, label: str) -> int:
        return sum(count for given, count in self.confusion[label].items() if given not in ("never", UNREAD))

    def total(self, labels: Sequence[str]) -> int:
        return sum(sum(self.confusion[label].values()) for label in labels)


def share(part: int, whole: int) -> float:
    return part / whole if whole else 0.0


@dataclass
class ArmResult:
    arm: Arm
    tally: Tally
    seconds: float


def run_arm(
    arm: Arm, orderings: Sequence[list[list[Asked]]], ask: Ask, setting: Setting | None = None
) -> ArmResult:
    setting = setting or Setting()
    tally, started = Tally(), time.monotonic()
    for batch in (batch for ordering in orderings for batch in ordering):
        shown = setting.shown(batch)
        reply = ask(arm.system, batch_text(shown, setting.memories))
        given = read_lasts(reply, [episode["id"] for episode in shown])
        for episode, asked_item in zip(shown, batch):
            tally.add(asked_item.lasts, given.get(episode["id"]))
    return ArmResult(arm, tally, time.monotonic() - started)


def run_live(arm: Arm, ask: Ask) -> dict[str, dict[str, str]]:
    return {
        name: read_lasts(ask(arm.system, json.dumps(form, ensure_ascii=False)), form["questions"])
        for name, form in live_forms().items()
    }


def render(results: Sequence[ArmResult]) -> str:
    return "\n\n".join(["## Summary", summary(results), *(arm_section(result) for result in results)])


def live_section(live: Sequence[tuple[Arm, dict[str, dict[str, str]]]]) -> str:
    ids = list(LIVE_LASTS)
    head = [
        f"| form | arm | {' | '.join(f'{episode_id} (true {LIVE_LASTS[episode_id]})' for episode_id in ids)} |",
        "|---" * (len(ids) + 2) + "|",
    ]
    rows = [
        f"| {form} | {arm.name} | {' | '.join(given.get(episode_id, UNREAD) for episode_id in ids)} |"
        for arm, by_form in live
        for form, given in by_form.items()
    ]
    return "\n".join(["## Live batch", "", *head, *rows])


def noisy_section(results: Sequence[ArmResult]) -> str:
    sections = [arm_section(result, "###") for result in results]
    return "\n\n".join(["## Noisy batches", summary(results), *sections])


def summary(results: Sequence[ArmResult]) -> str:
    rows = [
        f"| {result.arm.name} {result.arm.title} | {percent(result.tally.accuracy())} | "
        f"{percent(result.tally.kept())} | {percent(result.tally.wrongly_kept())} | "
        f"{result.tally.unread} | {result.seconds:.0f}s |"
        for result in results
    ]
    head = ["| arm | accuracy | kept | wrongly kept | unread | time |", "|---|---|---|---|---|---|"]
    return "\n".join([*head, *rows])


def arm_section(result: ArmResult, level: str = "##") -> str:
    tally = result.tally
    headline = (
        f"accuracy {percent(tally.accuracy())}, kept {percent(tally.kept())}, "
        f"wrongly kept {percent(tally.wrongly_kept())}, unread {tally.unread}, time {result.seconds:.0f}s"
    )
    head = [f"| true \\ given | {' | '.join((*LABELS, UNREAD))} |", "|---" * (len(LABELS) + 2) + "|"]
    rows = [
        f"| {label} | {' | '.join(str(count) for count in tally.confusion[label].values())} |"
        for label in LABELS
    ]
    return "\n".join([f"{level} Arm {result.arm.name}: {result.arm.title}", "", headline, "", *head, *rows])


def percent(value: float) -> str:
    return f"{value:.0%}"


if __name__ == "__main__":
    main(sys.argv[1:])
