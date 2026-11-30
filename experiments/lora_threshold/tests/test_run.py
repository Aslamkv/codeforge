import json
import sys
import urllib.error

import pytest

from experiments.lora_threshold import data, run
from experiments.lora_threshold.data import Pair

SIZES = (5, 10, 20, 40, 80, 160)


@pytest.fixture(scope="module")
def git():
    return data.load("git")


def pool(topic):
    return [(each.id, pair) for each in topic.items for pair in each.train]


@pytest.mark.parametrize("n", SIZES)
def test_a_sample_draws_n_distinct_pairs_from_the_pool(git, n):
    drawn = run.sample(git, n, 0)
    assert len(drawn) == n
    assert len(set(drawn)) == n
    assert set(drawn) <= set(pool(git))


def test_a_sample_is_the_same_on_every_call(git):
    assert run.sample(git, 20, 1) == run.sample(git, 20, 1)


def test_repeats_and_topics_draw_different_samples(git):
    assert run.sample(git, 20, 0) != run.sample(git, 20, 1)
    assert {pair for _, pair in run.sample(git, 20, 0)} != {
        pair for _, pair in run.sample(data.load("style"), 20, 0)
    }


def test_the_largest_size_takes_the_whole_pool(git):
    assert set(run.sample(git, 160, 0)) == set(pool(git))


def test_asked_holds_held_out_questions_of_sampled_items_then_every_untaught_one(git):
    drawn = run.sample(git, 5, 0)
    sampled = {item_id for item_id, _ in drawn}
    taught = [(each.id, each.held_out) for each in git.items if each.id in sampled]
    untaught = [(f"git-u{n:02}", question) for n, question in enumerate(git.untaught, start=1)]
    assert run.asked(git, drawn) == taught + untaught


def test_asked_covers_every_item_when_the_whole_pool_is_drawn(git):
    asked = run.asked(git, run.sample(git, 160, 0))
    assert len(asked) == len(git.items) + len(git.untaught)
    assert asked[-1] == ("git-u20", git.untaught[-1])


def test_examples_are_the_three_closest_pairs():
    near = Pair("how do I rebase a branch", "use git rebase main")
    others = [Pair(f"what colour is item {n}", f"item {n} is blue") for n in range(6)]
    drawn = [("x", pair) for pair in [*others[:3], near, *others[3:]]]
    found = run.examples("how should I rebase my branch", drawn)
    assert len(found) == 3
    assert found[0] == near


def test_examples_are_fewer_when_the_sample_is_smaller():
    drawn = [("x", Pair("a question", "an answer")), ("y", Pair("another", "reply"))]
    assert len(run.examples("a question", drawn)) == 2


@pytest.mark.parametrize("arm", ["base", "adapter"])
def test_arms_without_examples_send_system_then_question(arm):
    shown = [Pair("q1", "a1")]
    assert run.messages(arm, "what now", shown) == [
        {"role": "system", "content": run.SYSTEM},
        {"role": "user", "content": "what now"},
    ]


@pytest.mark.parametrize("arm", ["prompt", "both"])
def test_arms_with_examples_add_notes_to_the_system_message(arm):
    shown = [Pair("q1", "a1"), Pair("q2", "a2")]
    system, user = run.messages(arm, "what now", shown)
    assert system["role"] == "system"
    assert system["content"].startswith(run.SYSTEM)
    assert "Q: q1\nA: a1" in system["content"]
    assert "Q: q2\nA: a2" in system["content"]
    assert system["content"].index("q1") < system["content"].index("q2")
    assert user == {"role": "user", "content": "what now"}


def test_an_unknown_arm_is_refused():
    with pytest.raises(KeyError):
        run.messages("other", "what now", [])


def test_the_system_prompt_says_to_admit_not_knowing():
    assert "don't know" in run.SYSTEM


class Recorder:
    def __init__(self, fail_after=None):
        self.sent = []
        self.fail_after = fail_after

    def __call__(self, messages):
        if self.fail_after is not None and len(self.sent) == self.fail_after:
            raise RuntimeError("stopped")
        self.sent.append(messages)
        return f"answer {len(self.sent)}"


def job(arm="prompt", n=5, repeat=0, model="4b", topic="git"):
    return run.Job.of(model, topic, arm, n, repeat)


def lines(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def answers_file(folder, name):
    return folder / "answers" / f"{name}.jsonl"


def test_a_job_names_its_answers_and_adapter():
    assert job("adapter", 40, 1).name == "4b-git-adapter-n40-r1"
    assert job("adapter", 40, 1).adapter_name == "4b-git-n40-r1"


def test_a_base_job_is_always_n0_repeat0():
    base = job("base", 40, 2)
    assert (base.n, base.repeat) == (0, 0)
    assert base.name == "4b-git-base-n0-r0"


def test_answering_writes_one_record_per_asked_question(git, tmp_path):
    run.answer(tmp_path, job(), git, Recorder())
    records = lines(answers_file(tmp_path, "4b-git-prompt-n5-r0"))
    expected = run.asked(git, run.sample(git, 5, 0))
    assert [each["id"] for each in records] == [item_id for item_id, _ in expected]
    assert records[0] == {
        "model": "4b",
        "topic": "git",
        "arm": "prompt",
        "n": 5,
        "repeat": 0,
        "id": expected[0][0],
        "answer": "answer 1",
    }


def test_the_prompt_arm_shows_the_closest_examples_from_the_sample(git, tmp_path):
    generate = Recorder()
    run.answer(tmp_path, job("prompt", 10, 1), git, generate)
    drawn = run.sample(git, 10, 1)
    item_id, question = run.asked(git, drawn)[0]
    assert generate.sent[0] == run.messages("prompt", question, run.examples(question, drawn))


def test_the_adapter_arm_shows_no_examples(git, tmp_path):
    generate = Recorder()
    run.answer(tmp_path, job("adapter"), git, generate)
    assert all(sent[0]["content"] == run.SYSTEM for sent in generate.sent)


def test_base_asks_every_held_out_question_and_every_untaught_one(git, tmp_path):
    generate = Recorder()
    run.answer(tmp_path, job("base", 40, 1), git, generate)
    records = lines(answers_file(tmp_path, "4b-git-base-n0-r0"))
    assert len(records) == len(git.items) + len(git.untaught)
    assert {(each["n"], each["repeat"]) for each in records} == {(0, 0)}
    assert all(sent[0]["content"] == run.SYSTEM for sent in generate.sent)


def test_answers_already_written_are_kept_and_skipped(git, tmp_path):
    with pytest.raises(RuntimeError):
        run.answer(tmp_path, job(), git, Recorder(fail_after=2))
    assert len(lines(answers_file(tmp_path, "4b-git-prompt-n5-r0"))) == 2
    generate = Recorder()
    run.answer(tmp_path, job(), git, generate)
    records = lines(answers_file(tmp_path, "4b-git-prompt-n5-r0"))
    ids = [each["id"] for each in records]
    assert ids == [item_id for item_id, _ in run.asked(git, run.sample(git, 5, 0))]
    assert len(generate.sent) == len(ids) - 2


@pytest.mark.parametrize(
    ("arm", "loads"), [("base", False), ("prompt", False), ("adapter", True), ("both", True)]
)
def test_only_adapter_arms_load_the_adapter(tmp_path, arm, loads):
    expected = tmp_path / "adapters" / "9b-git-n20-r2" if loads else None
    assert run.adapter_path(tmp_path, job(arm, 20, 2, model="9b")) == expected


class FakeOllama:
    def __init__(self, loaded):
        self.loaded = loaded
        self.calls = []

    def __call__(self, path, payload=None):
        self.calls.append((path, payload))
        return {"models": [{"name": name} for name in self.loaded]} if path == "/api/ps" else {}


def test_loaded_ollama_models_are_unloaded():
    ollama = FakeOllama(["qwen3:8b", "gemma3:4b"])
    run.unload_ollama(ollama)
    assert ollama.calls == [
        ("/api/ps", None),
        ("/api/generate", {"model": "qwen3:8b", "keep_alive": 0}),
        ("/api/generate", {"model": "gemma3:4b", "keep_alive": 0}),
    ]


def test_ollama_not_running_is_skipped_quietly(capsys):
    def refused(path, payload=None):
        raise urllib.error.URLError(ConnectionRefusedError())

    run.unload_ollama(refused)
    assert capsys.readouterr() == ("", "")


def test_the_answer_command_unloads_ollama_then_answers_with_the_model(git, tmp_path, monkeypatch):
    events = []
    built = {}

    def generator(repo, adapter):
        events.append("load")
        built.update(repo=repo, adapter=adapter)
        return Recorder()

    monkeypatch.setattr(run, "unload_ollama", lambda: events.append("unload"))
    monkeypatch.setattr(run, "mlx_generator", generator)
    run.main(
        [
            "answer",
            str(tmp_path),
            "--model",
            "9b",
            "--topic",
            "git",
            "--arm",
            "both",
            "--n",
            "5",
            "--repeat",
            "1",
        ]
    )
    assert events == ["unload", "load"]
    assert built == {"repo": run.MODELS["9b"], "adapter": tmp_path / "adapters" / "9b-git-n5-r1"}
    assert answers_file(tmp_path, "9b-git-both-n5-r1").exists()


def test_the_answer_command_forces_base_to_n0_repeat0(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "unload_ollama", lambda: None)
    monkeypatch.setattr(run, "mlx_generator", lambda repo, adapter: Recorder())
    run.main(
        [
            "answer",
            str(tmp_path),
            "--model",
            "4b",
            "--topic",
            "git",
            "--arm",
            "base",
            "--n",
            "40",
            "--repeat",
            "2",
        ]
    )
    assert answers_file(tmp_path, "4b-git-base-n0-r0").exists()


@pytest.mark.parametrize(
    "argv",
    [
        [
            "answer",
            "folder",
            "--model",
            "70b",
            "--topic",
            "git",
            "--arm",
            "base",
            "--n",
            "5",
            "--repeat",
            "0",
        ],
        [
            "answer",
            "folder",
            "--model",
            "4b",
            "--topic",
            "git",
            "--arm",
            "other",
            "--n",
            "5",
            "--repeat",
            "0",
        ],
        ["answer", "folder", "--model", "4b", "--topic", "git", "--arm", "prompt"],
        [],
    ],
)
def test_bad_answer_arguments_exit_non_zero(argv):
    with pytest.raises(SystemExit) as stopped:
        run.main(argv)
    assert stopped.value.code != 0


class FakeTrainer:
    def __init__(self, code=0):
        self.code = code
        self.calls = []

    def __call__(self, command, log):
        self.calls.append((command, log))
        return self.code


def training(epochs=3, learning_rate=1e-4, validate=False):
    return run.Training(epochs, learning_rate, validate)


def adapter_folder(folder, name="4b-git-n5-r0"):
    return folder / "adapters" / name


def flag(command, name):
    return command[command.index(name) + 1]


def test_training_writes_one_chat_line_per_sampled_pair_in_sample_order(git, tmp_path):
    run.train(tmp_path, run.Job.of("4b", "git", "adapter", 5, 0), git, training(), FakeTrainer())
    written = lines(adapter_folder(tmp_path) / "data" / "train.jsonl")
    assert written == [
        {
            "messages": [
                {"role": "system", "content": run.SYSTEM},
                {"role": "user", "content": pair.question},
                {"role": "assistant", "content": pair.answer},
            ]
        }
        for _, pair in run.sample(git, 5, 0)
    ]


def test_training_without_validate_writes_no_validation_file(git, tmp_path):
    run.train(tmp_path, run.Job.of("4b", "git", "adapter", 5, 0), git, training(), FakeTrainer())
    assert not (adapter_folder(tmp_path) / "data" / "valid.jsonl").exists()


def test_validate_holds_the_undrawn_pool_pairs_of_the_sampled_items(git, tmp_path):
    run.train(tmp_path, run.Job.of("4b", "git", "adapter", 5, 0), git, training(validate=True), FakeTrainer())
    drawn = run.sample(git, 5, 0)
    sampled = {item_id for item_id, _ in drawn}
    expected = [pair for item_id, pair in pool(git) if item_id in sampled and (item_id, pair) not in drawn]
    written = lines(adapter_folder(tmp_path) / "data" / "valid.jsonl")
    assert [(line["messages"][1]["content"], line["messages"][2]["content"]) for line in written] == [
        (pair.question, pair.answer) for pair in expected
    ]
    assert written


def test_training_runs_mlx_lm_lora_with_the_run_settings(git, tmp_path):
    trainer = FakeTrainer()
    run.train(tmp_path, run.Job.of("9b", "git", "adapter", 40, 1), git, training(3, 2e-4), trainer)
    adapter = adapter_folder(tmp_path, "9b-git-n40-r1")
    [(command, log)] = trainer.calls
    assert command[:4] == [sys.executable, "-m", "mlx_lm", "lora"]
    assert flag(command, "--model") == run.MODELS["9b"]
    assert "--train" in command
    assert "--mask-prompt" in command
    assert "--grad-checkpoint" in command
    assert flag(command, "--data") == str(adapter / "data")
    assert flag(command, "--adapter-path") == str(adapter)
    assert flag(command, "--iters") == "30"
    assert flag(command, "--batch-size") == "4"
    assert flag(command, "--learning-rate") == "0.0002"
    assert flag(command, "--steps-per-eval") == "30"
    assert flag(command, "--save-every") == "30"
    assert flag(command, "--seed") == "0"
    assert log == adapter / "train.log"


@pytest.mark.parametrize(("n", "epochs", "iters", "batch"), [(5, 3, 4, 4), (160, 2, 80, 4), (10, 1, 3, 4)])
def test_iterations_cover_the_epochs_in_whole_batches(git, tmp_path, n, epochs, iters, batch):
    trainer = FakeTrainer()
    run.train(tmp_path, run.Job.of("4b", "git", "adapter", n, 0), git, training(epochs), trainer)
    [(command, _)] = trainer.calls
    assert (flag(command, "--iters"), flag(command, "--batch-size")) == (str(iters), str(batch))


def test_batches_never_exceed_the_sample():
    assert run.Training(3, 1e-4, False).batch_size(2) == 2


def test_a_trained_adapter_is_skipped(git, tmp_path):
    adapter = adapter_folder(tmp_path)
    adapter.mkdir(parents=True)
    (adapter / "adapters.safetensors").write_bytes(b"")
    trainer = FakeTrainer()
    run.train(tmp_path, run.Job.of("4b", "git", "adapter", 5, 0), git, training(), trainer)
    assert trainer.calls == []


def test_failed_training_raises_with_the_log_path(git, tmp_path):
    with pytest.raises(RuntimeError, match=str(adapter_folder(tmp_path) / "train.log")):
        run.train(tmp_path, run.Job.of("4b", "git", "adapter", 5, 0), git, training(), FakeTrainer(1))


def test_the_logged_runner_keeps_both_streams_and_the_exit_code(tmp_path):
    log = tmp_path / "train.log"
    script = "import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)"
    assert run.run_logged([sys.executable, "-c", script], log) == 3
    assert sorted(log.read_text().split()) == ["err", "out"]


def test_the_train_command_unloads_ollama_then_trains(git, tmp_path, monkeypatch):
    events = []
    trainer = FakeTrainer()

    def logged(command, log):
        events.append("train")
        return trainer(command, log)

    monkeypatch.setattr(run, "unload_ollama", lambda: events.append("unload"))
    monkeypatch.setattr(run, "run_logged", logged)
    run.main(
        [
            "train",
            str(tmp_path),
            "--model",
            "4b",
            "--topic",
            "git",
            "--n",
            "40",
            "--repeat",
            "2",
            "--epochs",
            "3",
            "--lr",
            "1e-4",
            "--validate",
        ]
    )
    assert events == ["unload", "train"]
    [(command, log)] = trainer.calls
    assert log == adapter_folder(tmp_path, "4b-git-n40-r2") / "train.log"
    assert flag(command, "--learning-rate") == "0.0001"
    assert (adapter_folder(tmp_path, "4b-git-n40-r2") / "data" / "valid.jsonl").exists()


@pytest.mark.parametrize(
    "argv",
    [
        ["train", "folder", "--model", "4b", "--topic", "git", "--n", "40", "--repeat", "0", "--lr", "1e-4"],
        ["train", "folder", "--model", "4b", "--topic", "git", "--n", "40", "--repeat", "0", "--epochs", "3"],
        [
            "train",
            "folder",
            "--model",
            "4b",
            "--topic",
            "git",
            "--n",
            "7",
            "--repeat",
            "0",
            "--epochs",
            "3",
            "--lr",
            "1e-4",
        ],
        [
            "train",
            "folder",
            "--model",
            "4b",
            "--topic",
            "git",
            "--arm",
            "adapter",
            "--n",
            "40",
            "--repeat",
            "0",
            "--epochs",
            "3",
            "--lr",
            "1e-4",
        ],
    ],
)
def test_bad_train_arguments_exit_non_zero(argv):
    with pytest.raises(SystemExit) as stopped:
        run.main(argv)
    assert stopped.value.code != 0


class SavingTrainer(FakeTrainer):
    def __call__(self, command, log):
        (log.parent / "adapters.safetensors").write_text("")
        return super().__call__(command, log)


class FakeModels:
    def __init__(self):
        self.loaded = []
        self.recorders = []

    def __call__(self, repo, adapter):
        self.loaded.append((repo, adapter))
        recorder = Recorder()
        self.recorders.append(recorder)
        return recorder


def timings(folder):
    return lines(folder / "timings.jsonl")


def steps(folder):
    return [(each["step"], each["job"]) for each in timings(folder)]


def run_grid(folder, models=("4b",), topics=("git",), sizes=(5, 10), repeats=(0,), trainer=None, loader=None):
    run.grid(
        folder, models, topics, sizes, repeats, training(), loader or FakeModels(), trainer or SavingTrainer()
    )


def test_the_grid_answers_base_then_trains_and_answers_each_size_in_order(tmp_path):
    run_grid(tmp_path)
    assert steps(tmp_path) == [
        ("answer", "4b-git-base-n0-r0"),
        ("train", "4b-git-n5-r0"),
        ("answer", "4b-git-prompt-n5-r0"),
        ("answer", "4b-git-adapter-n5-r0"),
        ("answer", "4b-git-both-n5-r0"),
        ("train", "4b-git-n10-r0"),
        ("answer", "4b-git-prompt-n10-r0"),
        ("answer", "4b-git-adapter-n10-r0"),
        ("answer", "4b-git-both-n10-r0"),
    ]


def test_the_grid_loads_each_arm_with_its_adapter(tmp_path):
    models = FakeModels()
    run_grid(tmp_path, sizes=(5,), loader=models)
    adapter = adapter_folder(tmp_path)
    assert models.loaded == [
        (run.MODELS["4b"], None),
        (run.MODELS["4b"], None),
        (run.MODELS["4b"], adapter),
        (run.MODELS["4b"], adapter),
    ]


def test_the_grid_answers_base_once_per_model_and_topic(tmp_path):
    run_grid(tmp_path, models=("4b", "9b"), topics=("git", "style"))
    base = [job for step, job in steps(tmp_path) if "-base-" in job]
    assert base == ["4b-git-base-n0-r0", "4b-style-base-n0-r0", "9b-git-base-n0-r0", "9b-style-base-n0-r0"]
    assert [job for step, job in steps(tmp_path)].index("9b-git-base-n0-r0") > [
        job for step, job in steps(tmp_path)
    ].index("4b-style-both-n10-r0")


def test_the_grid_trains_every_size_repeat_and_topic_with_small_sizes_first(tmp_path):
    run_grid(tmp_path, topics=("git", "style"), repeats=(0, 1))
    assert [job for step, job in steps(tmp_path) if step == "train"] == [
        "4b-git-n5-r0",
        "4b-style-n5-r0",
        "4b-git-n5-r1",
        "4b-style-n5-r1",
        "4b-git-n10-r0",
        "4b-style-n10-r0",
        "4b-git-n10-r1",
        "4b-style-n10-r1",
    ]


def test_each_grid_step_records_its_seconds_and_prints_the_same_line(tmp_path, capsys):
    run_grid(tmp_path, sizes=(5,))
    recorded = timings(tmp_path)
    assert all(set(each) == {"step", "job", "seconds"} for each in recorded)
    assert all(isinstance(each["seconds"], float) and each["seconds"] >= 0 for each in recorded)
    printed = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert printed == recorded


def test_the_grid_trains_without_validation(tmp_path):
    run_grid(tmp_path, sizes=(5,))
    assert (adapter_folder(tmp_path) / "data" / "train.jsonl").exists()
    assert not (adapter_folder(tmp_path) / "data" / "valid.jsonl").exists()


def test_a_second_grid_run_trains_nothing_and_answers_nothing_new(tmp_path):
    run_grid(tmp_path)
    answered_before = {path.name: path.read_text() for path in (tmp_path / "answers").iterdir()}
    trainer = SavingTrainer()
    models = FakeModels()
    run_grid(tmp_path, trainer=trainer, loader=models)
    assert trainer.calls == []
    assert models.loaded == []
    assert {path.name: path.read_text() for path in (tmp_path / "answers").iterdir()} == answered_before


def test_a_failed_training_stops_the_grid(tmp_path):
    with pytest.raises(RuntimeError):
        run_grid(tmp_path, trainer=FakeTrainer(code=1))
    assert steps(tmp_path) == [("answer", "4b-git-base-n0-r0")]


def test_the_grid_command_unloads_ollama_once_then_runs_the_grid(tmp_path, monkeypatch):
    events = []
    trainer = SavingTrainer()
    models = FakeModels()

    def logged(command, log):
        events.append("train")
        return trainer(command, log)

    def loaded(repo, adapter):
        events.append("load")
        return models(repo, adapter)

    monkeypatch.setattr(run, "unload_ollama", lambda: events.append("unload"))
    monkeypatch.setattr(run, "run_logged", logged)
    monkeypatch.setattr(run, "mlx_generator", loaded)
    run.main(
        ["grid", str(tmp_path), "--models", "9b", "--topics", "style", "--sizes", "20", "--repeats", "2"]
        + ["--epochs", "3", "--lr", "1e-4"]
    )
    assert events == ["unload", "load", "train", "load", "load", "load"]
    [(command, log)] = trainer.calls
    assert log == adapter_folder(tmp_path, "9b-style-n20-r2") / "train.log"
    assert flag(command, "--learning-rate") == "0.0001"
    assert models.loaded[0] == (run.MODELS["9b"], None)


def test_the_grid_command_defaults_to_every_model_topic_size_and_repeat():
    arguments = run.parser().parse_args(["grid", "folder", "--epochs", "3", "--lr", "1e-4"])
    assert arguments.models == list(run.MODELS)
    assert arguments.topics == list(run.TOPICS)
    assert arguments.sizes == list(run.SIZES)
    assert arguments.repeats == list(run.REPEATS)


@pytest.mark.parametrize(
    "extra",
    [
        ["--epochs", "3"],
        ["--lr", "1e-4"],
        ["--epochs", "3", "--lr", "1e-4", "--sizes", "7"],
        ["--epochs", "3", "--lr", "1e-4", "--repeats", "5"],
        ["--epochs", "3", "--lr", "1e-4", "--topics", "cooking"],
        ["--epochs", "3", "--lr", "1e-4", "--models", "2b"],
        ["--epochs", "3", "--lr", "1e-4", "--models"],
    ],
)
def test_bad_grid_arguments_exit_non_zero(extra):
    with pytest.raises(SystemExit) as stopped:
        run.main(["grid", "folder", *extra])
    assert stopped.value.code != 0
