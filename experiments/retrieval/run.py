import argparse
import os
import sys
import tempfile
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from experiments.lora_threshold.data import Pair, Topic, load
from experiments.lora_threshold.run import REPEATS, SIZES, TOPICS, Sampled, pool, sample
from tinkerkit.memory.memories import plain_words, recall_text, telling_words
from tinkerkit.ranking import Embeddings, Retriever
from tinkerkit.settings import ANSWER_SAME_MEANING, HOME_ENV, RECALL_MEANING, RECALL_SHOWN, Home

EMBEDDERS = ("nomic-embed-text", "qwen3-embedding:0.6b")
SHOWN = 3
LARGE = 40
PARTS = ("q+a", "q")
CUTOFFS = tuple(round(0.40 + 0.05 * step, 2) for step in range(11))
cosine = Embeddings.cosine
ANSWER_MATCHES = ("own", "own, every word", "wrong", "wrong, every word")


def main(argv: Sequence[str]) -> None:
    args = parsed(argv)
    started = time.monotonic()
    with temp_home():
        topics = [load(name) for name in args.topics]
        printed = [report(topics, args) for report in REPORTS[args.only]]
    print("\n\n".join(printed))
    print(f"Ran in {time.monotonic() - started:.0f}s", file=sys.stderr)


def methods_report(topics: Sequence[Topic], args: argparse.Namespace) -> str:
    chosen = methods(Embeddings, args.embedders)
    results = grid(topics, chosen, sizes=args.sizes, repeats=range(args.repeats))
    return render(results, [method.name for method in chosen], args.topics)


def cutoff_report(topics: Sequence[Topic], args: argparse.Namespace) -> str:
    vectors = [Vectors(Embeddings(model)) for model in args.embedders]
    results = sweep(topics, vectors, sizes=args.sizes, repeats=range(args.repeats))
    return render_sweep(results, args.embedders, args.topics)


REPORTS = {"all": (methods_report, cutoff_report), "methods": (methods_report,), "cutoff": (cutoff_report,)}


def parsed(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Top-3 recall hit rate per ranking method and store size.")
    parser.add_argument("--topics", nargs="+", default=list(TOPICS))
    parser.add_argument("--sizes", nargs="+", type=int, default=list(SIZES))
    parser.add_argument("--repeats", type=int, default=len(REPEATS))
    parser.add_argument("--embedders", nargs="+", default=list(EMBEDDERS))
    parser.add_argument("--only", choices=list(REPORTS), default="all")
    return parser.parse_args(argv)


@contextmanager
def temp_home() -> Iterator[Path]:
    before_root, before_env = Home.root, os.environ.get(HOME_ENV)
    with tempfile.TemporaryDirectory() as folder:
        home = Path(folder) / ".tinker"
        Home.root = home
        os.environ[HOME_ENV] = str(home)
        try:
            yield home
        finally:
            Home.root = before_root
            restore_env(before_env)


def restore_env(value: str | None) -> None:
    if value is None:
        os.environ.pop(HOME_ENV, None)
    else:
        os.environ[HOME_ENV] = value


def as_text(pair: Pair, part: str) -> str:
    return pair.question if part == "q" else f"{pair.question} {pair.answer}"


def recall_texts(drawn: list[Sampled]) -> list[str]:
    return [recall_text({"gist": pair.question, "text": pair.answer}) for _, pair in drawn]


def best_first(similarity_of: list[float]) -> list[int]:
    return sorted(range(len(similarity_of)), key=lambda index: (-similarity_of[index], index))


class Method:
    name = ""

    def ranked(self, question: str, drawn: list[Sampled]) -> list[int]:
        raise NotImplementedError

    def top(self, question: str, drawn: list[Sampled]) -> list[str]:
        return [drawn[index][0] for index in self.ranked(question, drawn)[:SHOWN]]


class Words(Method):
    def __init__(self, part: str):
        self.part = part
        self.name = f"words {part}"

    def ranked(self, question: str, drawn: list[Sampled]) -> list[int]:
        return Retriever(None).rank(question, [as_text(pair, self.part) for _, pair in drawn])


class WithMeaning(Method):
    def __init__(self, embeddings):
        self.retriever = Retriever(embeddings)
        self.model = embeddings.name

    def similarities(self, question: str, texts: list[str]) -> list[float]:
        embeddings = self.retriever.embeddings
        found = self.retriever.similarities(question, texts)
        if found is None:
            raise SystemExit(f"Meaning search failed: {embeddings.failed}")
        return found


class Meaning(WithMeaning):
    def __init__(self, part: str, embeddings):
        super().__init__(embeddings)
        self.part = part
        self.name = f"meaning {self.model} {part}"

    def ranked(self, question: str, drawn: list[Sampled]) -> list[int]:
        return best_first(self.similarities(question, [as_text(pair, self.part) for _, pair in drawn]))


class Fusion(WithMeaning):
    def __init__(self, part: str, embeddings):
        super().__init__(embeddings)
        self.part = part
        self.name = f"fusion {self.model} {part}"

    def ranked(self, question: str, drawn: list[Sampled]) -> list[int]:
        texts = [as_text(pair, self.part) for _, pair in drawn]
        self.similarities(question, texts)
        return self.retriever.rank(question, texts)


class Recall(WithMeaning):
    def __init__(self, embeddings):
        super().__init__(embeddings)
        self.name = f"recall {self.model}"

    def ranked(self, question: str, drawn: list[Sampled]) -> list[int]:
        texts = recall_texts(drawn)
        by_words = self.retriever.by_words(question, texts)
        similarity_of = self.similarities(question, texts)
        by_meaning = sorted(
            (index for index, similarity in enumerate(similarity_of) if similarity >= RECALL_MEANING),
            key=lambda index: -similarity_of[index],
        )
        return (by_words + [index for index in by_meaning if index not in by_words])[:RECALL_SHOWN]


class OnePerItem(Method):
    def __init__(self, method: Method):
        self.method = method
        self.name = f"{method.name}, one per item"

    def ranked(self, question: str, drawn: list[Sampled]) -> list[int]:
        return self.method.ranked(question, drawn)

    def top(self, question: str, drawn: list[Sampled]) -> list[str]:
        distinct = dict.fromkeys(drawn[index][0] for index in self.ranked(question, drawn))
        return list(distinct)[:SHOWN]


def methods(embedder: Callable[[str], object], models: Sequence[str]) -> list[Method]:
    shared = {model: embedder(model) for model in models}
    plain: list[Method] = [Words(part) for part in PARTS]
    plain += [Meaning(part, shared[model]) for model in models for part in PARTS]
    plain += [Fusion(part, shared[model]) for model in models for part in PARTS]
    plain += [Recall(shared[model]) for model in models]
    return plain + [OnePerItem(method) for method in plain]


@dataclass
class Tally:
    hits: int = 0
    asked: int = 0


Results = dict[tuple[str, str, int], Tally]


def grid(topics: Sequence[Topic], chosen: Sequence[Method], sizes=SIZES, repeats=REPEATS) -> Results:
    results: Results = {}
    for topic in topics:
        for n in capped(topic, sizes):
            for repeat in repeats:
                drawn = sample(topic, n, repeat)
                for item_id, question in held_out(topic, drawn):
                    for method in chosen:
                        tally = results.setdefault((method.name, topic.name, n), Tally())
                        tally.hits += item_id in method.top(question, drawn)
                        tally.asked += 1
    return results


def capped(topic: Topic, sizes: Sequence[int]) -> list[int]:
    size = len(pool(topic))
    return list(dict.fromkeys(min(n, size) for n in sizes))


def held_out(topic: Topic, drawn: list[Sampled]) -> list[tuple[str, str]]:
    sampled = {item_id for item_id, _ in drawn}
    return [(each.id, each.held_out) for each in topic.items if each.id in sampled]


def undrawn(topic: Topic, drawn: list[Sampled]) -> list[str]:
    sampled = {item_id for item_id, _ in drawn}
    return [each.held_out for each in topic.items if each.id not in sampled]


class Vectors:
    def __init__(self, embeddings):
        self.embeddings, self.model, self.known = embeddings, embeddings.name, {}

    def likeness(self, text: str, others: list[str]) -> list[float]:
        asked, *rest = self.of([text, *others])
        return [cosine(asked, vector) for vector in rest]

    def of(self, texts: list[str]) -> list[list[float]]:
        missing = [text for text in dict.fromkeys(texts) if text not in self.known]
        if missing:
            found = self.embeddings.vectors(missing, keep=False)
            if found is None:
                raise SystemExit(f"Meaning search failed: {self.embeddings.failed}")
            self.known.update(zip(missing, found))
        return [self.known[text] for text in texts]


def sweep(
    topics: Sequence[Topic], vectors: Sequence[Vectors], sizes=SIZES, repeats=REPEATS, cutoffs=CUTOFFS
) -> Results:
    results: Results = {}
    for topic in topics:
        for n in capped(topic, sizes):
            for repeat in repeats:
                drawn = sample(topic, n, repeat)
                for each in vectors:
                    Swept(results, topic, n, each, cutoffs).tally(drawn)
    return results


@dataclass
class Swept:
    results: Results
    topic: Topic
    n: int
    vectors: Vectors
    cutoffs: Sequence[float]

    def tally(self, drawn: list[Sampled]) -> None:
        texts = recall_texts(drawn)
        for item_id, question in held_out(self.topic, drawn):
            self.hits(item_id, question, drawn, texts)
            for kind, matched in answer_matches(self.vectors, question, item_id, drawn).items():
                self.count(f"{kind} {self.vectors.model}", matched)
        for question in undrawn(self.topic, drawn):
            best = max(self.vectors.likeness(question, texts))
            for cutoff in self.cutoffs:
                self.count(f"false {self.vectors.model} {cutoff:.2f}", best >= cutoff)

    def hits(self, item_id: str, question: str, drawn: list[Sampled], texts: list[str]) -> None:
        similarity_of = self.vectors.likeness(question, texts)
        top = best_first(similarity_of)[:SHOWN]
        for cutoff in self.cutoffs:
            found = any(drawn[index][0] == item_id and similarity_of[index] >= cutoff for index in top)
            self.count(f"hit {self.vectors.model} {cutoff:.2f}", found)

    def count(self, name: str, hit: bool) -> None:
        tally = self.results.setdefault((name, self.topic.name, self.n), Tally())
        tally.hits += hit
        tally.asked += 1


def answer_matches(vectors: Vectors, message: str, item_id: str, drawn: list[Sampled]) -> dict[str, bool]:
    needed = telling_words(message)
    questions = [plain_words(pair.question) for _, pair in drawn]
    same = [
        similarity >= ANSWER_SAME_MEANING for similarity in vectors.likeness(plain_words(message), questions)
    ]
    every_word = [needed <= set(question.split()) for question in questions]
    own = [drawn_id == item_id for drawn_id, _ in drawn]
    return {
        "own": any(alike and mine for alike, mine in zip(same, own)),
        "own, every word": any(alike and words and mine for alike, words, mine in zip(same, every_word, own)),
        "wrong": any(alike and not mine for alike, mine in zip(same, own)),
        "wrong, every word": any(
            alike and words and not mine for alike, words, mine in zip(same, every_word, own)
        ),
    }


def rate(results: Results, method: str, sizes: Sequence[int], topic: str | None = None) -> float | None:
    chosen = [
        tally
        for (name, topic_name, n), tally in results.items()
        if name == method and n in sizes and topic in (None, topic_name)
    ]
    asked = sum(tally.asked for tally in chosen)
    return sum(tally.hits for tally in chosen) / asked if asked else None


def large_sizes(results: Results) -> list[int]:
    sizes = sorted({n for _, _, n in results})
    return [n for n in sizes if n >= LARGE] or sizes[-1:]


def winner(results: Results, names: Sequence[str]) -> str:
    large = large_sizes(results)
    return max(names, key=lambda name: (rate(results, name, large) or 0.0, -names.index(name)))


def render(results: Results, names: Sequence[str], topics: Sequence[str]) -> str:
    shown = sorted({n for _, _, n in results})
    large = large_sizes(results)
    label = f"≥{LARGE}"
    header = ["method", *map(str, shown), label, *(f"{topic} {label}" for topic in topics)]
    lines = [row(header), row(["---"] * len(header))]
    for name in names:
        cells = [percent(rate(results, name, (n,))) for n in shown]
        cells.append(percent(rate(results, name, large)))
        cells += [percent(rate(results, name, large, topic)) for topic in topics]
        lines.append(row([name, *cells]))
    lines.append("")
    lines.append(
        f"Winner: **{winner(results, names)}** (best top-{SHOWN} hit rate at N {label}, ties to the simpler)"
    )
    return "\n".join(lines)


def render_sweep(results: Results, models: Sequence[str], topics: Sequence[str], cutoffs=CUTOFFS) -> str:
    large = large_sizes(results)
    label = f"≥{LARGE}"
    header = ["embedder", "cutoff", f"hit@{SHOWN} {label}", f"false {label}"]
    header += [f"{topic} hit / false {label}" for topic in topics]
    lines = [row(header), row(["---"] * len(header))]
    for model in models:
        for cutoff in cutoffs:
            hit, false = f"hit {model} {cutoff:.2f}", f"false {model} {cutoff:.2f}"
            cells = [percent(rate(results, hit, large)), percent(rate(results, false, large))]
            cells += [
                f"{percent(rate(results, hit, large, topic))} / {percent(rate(results, false, large, topic))}"
                for topic in topics
            ]
            lines.append(row([model, f"{cutoff:.2f}", *cells]))
    header = ["embedder", *(f"{kind} ≥{ANSWER_SAME_MEANING}" for kind in ANSWER_MATCHES)]
    lines += ["", row(header), row(["---"] * len(header))]
    for model in models:
        lines.append(
            row([model, *(percent(rate(results, f"{kind} {model}", large)) for kind in ANSWER_MATCHES)])
        )
    return "\n".join(lines)


def row(cells: Sequence[str]) -> str:
    return "| " + " | ".join(cells) + " |"


def percent(value: float | None) -> str:
    return "–" if value is None else f"{value:.0%}"


if __name__ == "__main__":
    main(sys.argv[1:])
