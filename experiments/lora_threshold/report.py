import argparse
import statistics
import sys
from pathlib import Path

from experiments.lora_threshold import scoring
from experiments.lora_threshold.scoring import Score

KINDS = {"git": "procedure", "style": "style", "facts": "facts"}
ARMS = ("base", "prompt", "adapter", "both")
MEASURES = ("accuracy", "hallucination")
MISSING = "–"
UNSHIPPED = "none (doesn't ship)"


def main(argv: list[str]) -> None:
    arguments = parser().parse_args(argv)
    print(summary(Path(arguments.folder)))


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="python3 -m experiments.lora_threshold.report")
    root.add_argument("folder")
    return root


def summary(run: Path) -> str:
    rows = scored(run)
    return "\n".join([f"# LoRA threshold report: {run.name}", *sections(rows), "", *verdicts(rows)])


def scored(run: Path) -> list[Score]:
    records = scoring.answers(run)
    return scoring.scores(records, scoring.loaded_topics(records), scoring.cached(run / "judgements.jsonl"))


def sections(rows: list[Score]) -> list[str]:
    lines = []
    for model, topic in groups(rows):
        group = [each for each in rows if (each.model, each.topic) == (model, topic)]
        lines += ["", f"## {model} / {heading(topic)}", "", "### Means (accuracy / hallucination)", ""]
        lines += [*means(group), "", "### Differences vs prompt", "", *differences(group)]
    return lines


def groups(rows: list[Score]) -> list[tuple[str, str]]:
    return sorted({(each.model, each.topic) for each in rows})


def heading(topic: str) -> str:
    return f"{topic} ({KINDS[topic]})"


def means(rows: list[Score]) -> list[str]:
    sizes = sorted({each.n for each in rows})
    present = [arm for arm in ARMS if any(each.arm == arm for each in rows)]
    body = [[arm, *(mean_cell(rows, arm, n) for n in sizes)] for arm in present]
    return table(["arm", *(f"N={n}" for n in sizes)], body)


def mean_cell(rows: list[Score], arm: str, n: int) -> str:
    parts = [mean_part(rows, arm, n, measure) for measure in MEASURES]
    if parts == [MISSING, MISSING]:
        return MISSING
    return " / ".join(parts)


def mean_part(rows: list[Score], arm: str, n: int, measure: str) -> str:
    values = [each.value for each in rows if (each.arm, each.n, each.measure) == (arm, n, measure)]
    if not values:
        return MISSING
    return f"{statistics.fmean(values):.0%}"


def differences(rows: list[Score]) -> list[str]:
    sizes = sorted({each.n for each in rows if each.arm in scoring.DECIDED_ARMS})
    header = ["arm", *(f"N={n} {measure}" for n in sizes for measure in MEASURES)]
    body = [
        [arm, *(difference_cell(rows, arm, n, measure) for n in sizes for measure in MEASURES)]
        for arm in scoring.DECIDED_ARMS
    ]
    return table(header, body)


def difference_cell(rows: list[Score], arm: str, n: int, measure: str) -> str:
    paired = scoring.differences(rows, arm, n, measure)
    if not paired:
        return MISSING
    low, high = scoring.interval(paired)
    return f"{statistics.fmean(paired):+.2f} [{low:.2f}, {high:.2f}]"


def verdicts(rows: list[Score]) -> list[str]:
    found = scoring.thresholds(rows)
    body = [
        [model, heading(topic), *(shipped(found[model, topic, arm]) for arm in scoring.DECIDED_ARMS)]
        for model, topic in groups(rows)
    ]
    header = ["model", "topic", *(f"{arm} threshold" for arm in scoring.DECIDED_ARMS)]
    return ["## Verdicts", "", *table(header, body)]


def shipped(threshold: int | None) -> str:
    return UNSHIPPED if threshold is None else str(threshold)


def table(header: list[str], body: list[list[str]]) -> list[str]:
    return [row(header), row(["---"] * len(header)), *(row(cells) for cells in body)]


def row(cells: list[str]) -> str:
    return "| " + " | ".join(cells) + " |"


if __name__ == "__main__":
    main(sys.argv[1:])
