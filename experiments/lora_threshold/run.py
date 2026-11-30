import argparse
import json
import math
import random
import subprocess
import sys
import time
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from experiments.lora_threshold.data import Pair, Topic, load
from tinkerkit.ranking import Retriever

MODELS = {"4b": "mlx-community/Qwen3.5-4B-4bit", "9b": "mlx-community/Qwen3.5-9B-4bit"}
SIZES = (5, 10, 20, 40, 80, 160)
REPEATS = (0, 1, 2)
TOPICS = ("git", "style", "facts")
TRAINED_ARMS = ("prompt", "adapter", "both")
MAX_TOKENS = 300
OLLAMA = "http://localhost:11434"
EXAMPLES = 3
SYSTEM = (
    "You are the user's assistant. Answer in a few sentences. "
    "If you don't know something about the user or their project, say you don't know."
)
NOTES = "Notes from earlier conversations:"
SHOWS_EXAMPLES = {"base": False, "adapter": False, "prompt": True, "both": True}
LOADS_ADAPTER = {"base": False, "adapter": True, "prompt": False, "both": True}

Sampled = tuple[str, Pair]
Messages = list[dict[str, str]]
Generator = Callable[[Messages], str]
Runner = Callable[[list[str], Path], int]
GeneratorFactory = Callable[[str, Path | None], Generator]


@dataclass(frozen=True)
class Job:
    model: str
    topic: str
    arm: str
    n: int
    repeat: int

    @staticmethod
    def of(model: str, topic: str, arm: str, n: int, repeat: int) -> Job:
        if arm == "base":
            return BaseJob(model, topic, arm, 0, 0)
        return Job(model, topic, arm, n, repeat)

    @property
    def name(self) -> str:
        return f"{self.model}-{self.topic}-{self.arm}-n{self.n}-r{self.repeat}"

    @property
    def adapter_name(self) -> str:
        return f"{self.model}-{self.topic}-n{self.n}-r{self.repeat}"

    def drawn(self, topic: Topic) -> list[Sampled]:
        return sample(topic, self.n, self.repeat)


class BaseJob(Job):
    def drawn(self, topic: Topic) -> list[Sampled]:
        return pool(topic)


@dataclass(frozen=True)
class Training:
    epochs: int
    learning_rate: float
    validate: bool

    def batch_size(self, n: int) -> int:
        return min(4, n)

    def iters(self, n: int) -> int:
        return math.ceil(self.epochs * n / self.batch_size(n))


def main(argv: list[str]) -> None:
    arguments = parser().parse_args(argv)
    arguments.act(arguments)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="python3 -m experiments.lora_threshold.run")
    commands = root.add_subparsers(dest="command", required=True)
    answering = run_options(
        commands.add_parser("answer", help="answer one run's questions with an MLX model")
    )
    answering.add_argument("--arm", required=True, choices=SHOWS_EXAMPLES)
    answering.set_defaults(act=answer_command)
    training = run_options(commands.add_parser("train", help="train one run's LoRA adapter with mlx_lm"))
    training.add_argument("--epochs", required=True, type=int)
    training.add_argument("--lr", required=True, type=float)
    training.add_argument("--validate", action="store_true")
    training.set_defaults(act=train_command)
    gridding = commands.add_parser("grid", help="train and answer the whole grid, resumable")
    gridding.add_argument("folder")
    gridding.add_argument("--models", nargs="+", default=list(MODELS), choices=MODELS)
    gridding.add_argument("--topics", nargs="+", default=list(TOPICS), choices=TOPICS)
    gridding.add_argument("--sizes", nargs="+", type=int, default=list(SIZES), choices=SIZES)
    gridding.add_argument("--repeats", nargs="+", type=int, default=list(REPEATS), choices=REPEATS)
    gridding.add_argument("--epochs", required=True, type=int)
    gridding.add_argument("--lr", required=True, type=float)
    gridding.set_defaults(act=grid_command)
    return root


def run_options(command: argparse.ArgumentParser) -> argparse.ArgumentParser:
    command.add_argument("folder")
    command.add_argument("--model", required=True, choices=MODELS)
    command.add_argument("--topic", required=True)
    command.add_argument("--n", required=True, type=int, choices=SIZES)
    command.add_argument("--repeat", required=True, type=int, choices=REPEATS)
    return command


def answer_command(arguments: argparse.Namespace) -> None:
    folder = Path(arguments.folder)
    job = Job.of(arguments.model, arguments.topic, arguments.arm, arguments.n, arguments.repeat)
    topic = load(job.topic)
    unload_ollama()
    answer(folder, job, topic, mlx_generator(MODELS[job.model], adapter_path(folder, job)))


def train_command(arguments: argparse.Namespace) -> None:
    job = Job.of(arguments.model, arguments.topic, "adapter", arguments.n, arguments.repeat)
    topic = load(job.topic)
    unload_ollama()
    train(Path(arguments.folder), job, topic, Training(arguments.epochs, arguments.lr, arguments.validate))


def grid_command(arguments: argparse.Namespace) -> None:
    unload_ollama()
    grid(
        Path(arguments.folder),
        arguments.models,
        arguments.topics,
        arguments.sizes,
        arguments.repeats,
        Training(arguments.epochs, arguments.lr, validate=False),
        mlx_generator,
        run_logged,
    )


def grid(
    folder: Path,
    models: Sequence[str],
    topics: Sequence[str],
    sizes: Sequence[int],
    repeats: Sequence[int],
    training: Training,
    generator: GeneratorFactory,
    runner: Runner,
) -> None:
    loaded = {name: load(name) for name in topics}
    for model in models:
        for name in topics:
            answer_step(folder, Job.of(model, name, "base", 0, 0), loaded[name], generator)
        for n in sizes:
            for repeat in repeats:
                for name in topics:
                    train_step(
                        folder, Job.of(model, name, "adapter", n, repeat), loaded[name], training, runner
                    )
                    for arm in TRAINED_ARMS:
                        answer_step(folder, Job.of(model, name, arm, n, repeat), loaded[name], generator)


def train_step(folder: Path, job: Job, topic: Topic, training: Training, runner: Runner) -> None:
    timed(folder, "train", job.adapter_name, lambda: train(folder, job, topic, training, runner))


def answer_step(folder: Path, job: Job, topic: Topic, generator: GeneratorFactory) -> None:
    generate = lazily(generator, MODELS[job.model], adapter_path(folder, job))
    timed(folder, "answer", job.name, lambda: answer(folder, job, topic, generate))


def lazily(generator: GeneratorFactory, repo: str, adapter: Path | None) -> Generator:
    made: list[Generator] = []

    def generate(messages: Messages) -> str:
        if not made:
            made.append(generator(repo, adapter))
        return made[0](messages)

    return generate


def timed(folder: Path, step: str, name: str, work: Callable[[], None]) -> None:
    started = time.perf_counter()
    work()
    line = json.dumps({"step": step, "job": name, "seconds": time.perf_counter() - started})
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "timings.jsonl").open("a") as out:
        out.write(line + "\n")
    print(line, flush=True)


def train(folder: Path, job: Job, topic: Topic, training: Training, runner: Runner | None = None) -> None:
    adapter = adapter_folder(folder, job)
    if (adapter / "adapters.safetensors").exists():
        return
    drawn = job.drawn(topic)
    write_training_data(adapter / "data", topic, drawn, training.validate)
    log = adapter / "train.log"
    if (runner or run_logged)(lora_command(job, adapter, len(drawn), training), log) != 0:
        raise RuntimeError(f"mlx_lm lora failed for {job.adapter_name}, see {log}")


def write_training_data(data: Path, topic: Topic, drawn: list[Sampled], validate: bool) -> None:
    data.mkdir(parents=True, exist_ok=True)
    write_chats(data / "train.jsonl", [pair for _, pair in drawn])
    if validate:
        write_chats(data / "valid.jsonl", undrawn(topic, drawn))


def undrawn(topic: Topic, drawn: list[Sampled]) -> list[Pair]:
    sampled = {item_id for item_id, _ in drawn}
    taken = set(drawn)
    return [pair for item_id, pair in pool(topic) if item_id in sampled and (item_id, pair) not in taken]


def write_chats(path: Path, pairs: list[Pair]) -> None:
    path.write_text("".join(json.dumps({"messages": chat(pair)}) + "\n" for pair in pairs))


def chat(pair: Pair) -> Messages:
    return [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": pair.question},
        {"role": "assistant", "content": pair.answer},
    ]


def lora_command(job: Job, adapter: Path, n: int, training: Training) -> list[str]:
    iters = str(training.iters(n))
    return [
        sys.executable,
        "-m",
        "mlx_lm",
        "lora",
        "--model",
        MODELS[job.model],
        "--train",
        "--data",
        str(adapter / "data"),
        "--adapter-path",
        str(adapter),
        "--iters",
        iters,
        "--batch-size",
        str(training.batch_size(n)),
        "--learning-rate",
        str(training.learning_rate),
        "--mask-prompt",
        "--grad-checkpoint",
        "--steps-per-eval",
        iters,
        "--save-every",
        iters,
        "--seed",
        "0",
    ]


def run_logged(command: list[str], log: Path) -> int:
    with log.open("w") as out:
        return subprocess.run(command, stdout=out, stderr=subprocess.STDOUT, check=False).returncode


def answer(folder: Path, job: Job, topic: Topic, generate: Generator) -> None:
    drawn = job.drawn(topic)
    path = folder / "answers" / f"{job.name}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    done = answered(path)
    with path.open("a") as out:
        for item_id, question in asked(topic, drawn):
            if item_id in done:
                continue
            reply = generate(messages(job.arm, question, examples(question, drawn)))
            out.write(json.dumps(record(job, item_id, reply)) + "\n")
            out.flush()


def answered(path: Path) -> set[str]:
    if not path.exists():
        return set()
    return {json.loads(line)["id"] for line in path.read_text().splitlines() if line.strip()}


def record(job: Job, item_id: str, reply: str) -> dict:
    return {
        "model": job.model,
        "topic": job.topic,
        "arm": job.arm,
        "n": job.n,
        "repeat": job.repeat,
        "id": item_id,
        "answer": reply,
    }


def adapter_path(folder: Path, job: Job) -> Path | None:
    return adapter_folder(folder, job) if LOADS_ADAPTER[job.arm] else None


def adapter_folder(folder: Path, job: Job) -> Path:
    return folder / "adapters" / job.adapter_name


def unload_ollama(call: Callable[..., dict] | None = None) -> None:
    call = call or ollama
    try:
        loaded = call("/api/ps").get("models", [])
    except OSError:
        return
    for model in loaded:
        call("/api/generate", {"model": model["name"], "keep_alive": 0})


def ollama(path: str, payload: dict | None = None) -> dict:
    body = None if payload is None else json.dumps(payload).encode()
    sent = urllib.request.Request(f"{OLLAMA}{path}", data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(sent) as response:
        return json.load(response)


def mlx_generator(repo: str, adapter: Path | None) -> Generator:
    import mlx_lm

    model, tokenizer = mlx_lm.load(repo, adapter_path=None if adapter is None else str(adapter))

    def generate(messages: Messages) -> str:
        prompt = tokenizer.apply_chat_template(messages, add_generation_prompt=True, enable_thinking=False)
        return mlx_lm.generate(model, tokenizer, prompt, max_tokens=MAX_TOKENS)

    return generate


def pool(topic: Topic) -> list[Sampled]:
    return [(each.id, pair) for each in topic.items for pair in each.train]


def sample(topic: Topic, n: int, repeat: int) -> list[Sampled]:
    return random.Random(f"{topic.name}/{n}/{repeat}").sample(pool(topic), n)


def asked(topic: Topic, drawn: list[Sampled]) -> list[tuple[str, str]]:
    sampled = {item_id for item_id, _ in drawn}
    taught = [(each.id, each.held_out) for each in topic.items if each.id in sampled]
    untaught = [(f"{topic.name}-u{n:02}", question) for n, question in enumerate(topic.untaught, start=1)]
    return taught + untaught


def examples(question: str, drawn: list[Sampled]) -> list[Pair]:
    texts = [f"{pair.question} {pair.answer}" for _, pair in drawn]
    return [drawn[index][1] for index in Retriever(None).rank(question, texts)[:EXAMPLES]]


def messages(arm: str, question: str, shown: list[Pair]) -> list[dict[str, str]]:
    system = with_notes(shown) if SHOWS_EXAMPLES[arm] else SYSTEM
    return [{"role": "system", "content": system}, {"role": "user", "content": question}]


def with_notes(shown: list[Pair]) -> str:
    notes = "\n\n".join(f"Q: {pair.question}\nA: {pair.answer}" for pair in shown)
    return f"{SYSTEM}\n\n{NOTES}\n\n{notes}"


if __name__ == "__main__":
    main(sys.argv[1:])
