import io
import json
import os
import signal
import socket
import sys
import time

import pytest

os.environ.pop("TINKER_HOME", None)

import tinkerkit.cli  # noqa: F401
from tinkerkit import desk, jobs, logger
from tinkerkit.build.project import Project
from tinkerkit.chat import reports
from tinkerkit.chat import shell as shell_module
from tinkerkit.jobs import Queue
from tinkerkit.messages import say
from tinkerkit.model.models import Model, Models, Ollama
from tinkerkit.ranking import Likeness
from tinkerkit.settings import MAX_PLANNED_SEARCHES, Home
from tinkerkit.store import Log, Store
from tinkerkit.web.internet import WebPage, readable

REAL_HOME = Home.root
ACCENT, DIM, BOLD, GREY, RESET = "\033[38;5;67m", "\033[2m", "\033[1m", "\033[48;5;236m", "\033[0m"
MODEL = "fake-model"
FOREWORD = (
    "This book teaches how to write small programs that stay easy to change. Its heart is naming and testing."
)
NAMING = (
    "Name each function after what it does, so that its callers read like prose and need no comment at all."
)
TESTING = "Write one test for each behaviour before the code, and run every test after each change you make."
INDEX = "- naming, 3, 7, 12\n- testing, 4–6, 9\n- coupling, 11"

MARKDOWN = f"""# The Craft of Small Programs

## Foreword

{FOREWORD}

## Naming

{NAMING}

## Stories

Once a team wrote a very long program, and then another one, and then a third one after that.

## Testing

{TESTING}

## Index

{INDEX}
"""
LOADING_PHASE = "📦 Loading the model into memory"
MEASURED = {
    "model": MODEL,
    "calibrated": "2026-10-20 10:00",
    "max_prompt_tokens": 8192,
    "num_ctx": 32768,
    "max_reply_tokens": 16384,
    "fix_max_tokens": 4096,
    "think": "high",
    "chars_per_token": 3.0,
}
CALC = "def add(a, b):\n    return a + b\n\n\ndef sub(a, b):\n    return a - b\n"
CALC_TESTS = (
    "import calc\n\n\ndef test_add():\n    assert calc.add(2, 3) == 5\n\n\n"
    "def test_sub():\n    assert calc.sub(5, 3) == 2\n"
)
CALC_FILES = {
    "calc.py": {"kind": "code", "role": "the calculator", "contract": [], "uses": []},
    "test_calc.py": {"kind": "test", "role": "tests", "contract": [], "uses": ["calc.py"]},
}


class Terminal(io.StringIO):
    def isatty(self):
        return True


@pytest.fixture
def clock(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    return clock


@pytest.fixture(autouse=True, scope="session")
def home_between_tests(tmp_path_factory):
    Home.root = tmp_path_factory.mktemp("home-between-tests") / ".tinker"


@pytest.fixture(autouse=True)
def tinker_home(tmp_path, monkeypatch):
    home = tmp_path / "tinker-home" / ".tinker"
    monkeypatch.setattr(Home, "root", home)
    monkeypatch.setenv("TINKER_HOME", str(home))
    return home


@pytest.fixture(autouse=True)
def no_embedding_model_failed(monkeypatch):
    monkeypatch.setattr(Likeness, "failed", {})


@pytest.fixture(autouse=True)
def nothing_watched():
    yield
    logger.uninstall()


@pytest.fixture(autouse=True)
def quiet_voice():
    say.reset()
    yield
    say.reset()


@pytest.fixture(autouse=True)
def no_job():
    from tinkerkit.jobs import Jobs
    from tinkerkit.settings import JOB_STOP_SIGNAL

    handler = signal.getsignal(JOB_STOP_SIGNAL)
    Jobs.current = Jobs.journal = Jobs.ended_status = None
    Jobs.resumed_here = False
    yield
    Jobs.current = Jobs.journal = Jobs.ended_status = None
    Jobs.resumed_here = False
    signal.signal(JOB_STOP_SIGNAL, handler)


@pytest.fixture(autouse=True)
def no_reporter_left(monkeypatch):
    made, start = [], reports.Reporter.__init__

    def recorded(reporter, *arguments, **options):
        made.append(reporter)
        start(reporter, *arguments, **options)

    monkeypatch.setattr(reports.Reporter, "__init__", recorded)
    yield
    for reporter in made:
        reporter.ended = True


@pytest.fixture(autouse=True)
def nothing_kept(monkeypatch):
    monkeypatch.setattr(Ollama, "embedders", set())
    handlers = {signum: signal.getsignal(signum) for signum in (signal.SIGTERM, signal.SIGHUP)}
    yield
    for signum, handler in handlers.items():
        signal.signal(signum, handler)


@pytest.fixture
def home_store(tinker_home):
    return Home.store()


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def refuse(self, address):
        raise OSError(f"network is off in tests ({address})")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    for name in ("TINKER_CHANNELS", "NO_COLOR", "TINKER_FORMAT"):
        monkeypatch.delenv(name, raising=False)
    no_stale_bytecode(monkeypatch)


def no_stale_bytecode(monkeypatch):
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "1")


@pytest.fixture(autouse=True)
def tinker_runs_nothing(monkeypatch):
    tinker_runs(monkeypatch, os.devnull)


def tinker_runs(monkeypatch, *arguments):
    for module in (desk, jobs):
        monkeypatch.setattr(module, "tinker_command", lambda: [sys.executable, *map(str, arguments)])


@pytest.fixture(autouse=True)
def quick_queue_look(monkeypatch):
    monkeypatch.setattr(jobs, "QUEUE_LOOK_SECONDS", 0.01)


@pytest.fixture
def no_sleep(monkeypatch):
    slept = []
    monkeypatch.setattr(time, "sleep", lambda seconds: slept.append(seconds))
    return slept


class FakeOllama:
    def __init__(self):
        self.queue, self.calls, self.unloaded = [], [], []
        self.shows, self.digests, self.shown = {}, {}, []

    def show(self, name, answer, digest="d1"):
        self.shows[name], self.digests[name] = answer, digest
        return self

    def get_json(self, path, payload=None, timeout=10, errors=False):
        if path == "/api/show":
            name = (payload or {}).get("model")
            self.shown.append(name)
            return self.shows.get(name)
        if path == "/api/tags" and self.digests:
            return {"models": [{"name": name, "digest": digest} for name, digest in self.digests.items()]}
        return None

    def reply(self, answer, when=None, times=1):
        for _ in range(times):
            self.queue.append((when, answer))
        return self

    def chat(self, name, messages, keep_alive, options, think=None, label=None, done_when=None, timeout=None):
        unloading = not messages
        if unloading:
            self.unloaded.append(name)
            return {"message": {"content": "", "thinking": ""}}
        self.calls.append(
            {
                "name": name,
                "messages": messages,
                "options": options,
                "think": think,
                "label": label or "",
                "keep_alive": keep_alive,
                "timeout": timeout,
            }
        )
        index = next(
            (
                position
                for position, (when, _) in enumerate(self.queue)
                if when is None or when in (label or "")
            ),
            None,
        )
        if index is None:
            raise AssertionError(
                f"no scripted reply for the call {label!r}; queued: {[when for when, _ in self.queue]}"
            )
        answer = self.queue.pop(index)[1]
        if callable(answer) and not isinstance(answer, type):
            answer = answer(messages)
        if isinstance(answer, BaseException):
            raise answer
        prompt = sum(len(message["content"]) for message in messages)
        final = {
            "done": True,
            "done_reason": "stop",
            "prompt_eval_count": max(60, prompt // 3),
            "eval_count": 20,
            "eval_duration": 10**8,
            "load_duration": 0,
        }
        if isinstance(answer, dict):
            final.update({key: value for key, value in answer.items() if key != "content"})
            content, thinking = answer.get("content", ""), answer.get("thinking", "")
        else:
            content, thinking = answer, ""
        final["message"] = {"role": "assistant", "content": content, "thinking": thinking}
        return final

    def labels(self):
        return [call["label"] for call in self.calls]


@pytest.fixture
def fake_ollama(monkeypatch):
    fake = FakeOllama()
    monkeypatch.setattr(Ollama, "chat", staticmethod(fake.chat))
    monkeypatch.setattr(Ollama, "get_json", staticmethod(fake.get_json))
    monkeypatch.setattr(Ollama, "loaded_models", staticmethod(lambda: []))
    return fake


@pytest.fixture
def model_log(tmp_path):
    return Log(Store(tmp_path / "model-log.db"), "calls")


@pytest.fixture
def make_model(model_log, fake_ollama):
    def make(level=None, **overrides):
        return Model(MODEL, dict(MEASURED, **overrides), 0, model_log, level=level)

    return make


@pytest.fixture
def measured_model(home_store):
    home_store.put("config", "model", MODEL)
    home_store.put("models", MODEL, MEASURED)
    return MODEL


@pytest.fixture
def project_dir(tmp_path):
    folder = tmp_path / "project"
    (folder / ".tinker").mkdir(parents=True)
    return folder


PY = sys.executable
PYTEST = f'"{PY}" -m pytest -q -p no:cacheprovider -p no:debugging -p no:doctest -p no:junitxml -p no:pastebin -p no:legacypath'
TOOLCHAIN = {
    "setup": [],
    "activate": "",
    "use": [],
    "run": f'"{PY}" calc.py',
    "check": f'"{PY}" -c "import calc"',
    "test_all": PYTEST,
    "test_one": PYTEST + " {file}::{name}",
    "format": "",
    "lint": "none",
}


@pytest.fixture
def make_project(project_dir):
    def make(criteria=(), files=None, cycles=None, toolchain=None, **spec):
        run = {"id": "abc123", "task": "a calculator", "workdir": str(project_dir), "status": "running"}
        data = {
            "steps": [dict(criterion) for criterion in criteria],
            "counter": len(criteria),
            "files": files or {},
            "cycles": cycles
            if cycles is not None
            else [{"id": "base", "request": "a calculator", "phase": "recall", "kind": "feature"}],
            "language": "Python",
            "toolchain": toolchain if toolchain is not None else dict(TOOLCHAIN),
            **spec,
        }
        return Project(project_dir, run, data)

    return make


@pytest.fixture
def make_session(make_model):
    from tinkerkit.build.session import Session

    def make(project, model=None, internet=None, confirm=True, tracker=None):
        return Session(model or make_model(), project, internet=internet, confirm=confirm, tracker=tracker)

    return make


@pytest.fixture
def session(make_project, make_session, project_dir):
    return make_session(
        make_project(
            toolchain=dict(TOOLCHAIN, setup=["echo ran >> setups.txt"], test_all="echo run >> runs.txt")
        )
    )


def criterion(id, test, behaviour="does it", status="todo", cycle="base", **more):
    return {
        "id": id,
        "title": behaviour[:80],
        "behaviour": behaviour,
        "test": test,
        "effort": 1,
        "source": "request",
        "status": status,
        "cycle": cycle,
        "history": [],
        **more,
    }


def confirmed_trait(do, when="", gist="", about="person"):
    from tinkerkit.memory.memories import Traits
    from tinkerkit.ranking import Retriever

    delta = {"op": "add", "about": about, "when": when, "do": do, "sources": ["e1"], "confirmed": True}
    trait = Traits(Retriever(None)).apply([delta])[0]
    return Home.store().update("traits", trait["id"], lambda trait: dict(trait, gist=gist))


def file_block(path, body):
    return f"<<<FILE {path}>>>\n{body}\n<<<END>>>"


def web_page(url, text, kind="text/plain"):
    title, blocks = readable(text, kind)
    return WebPage(url, kind, text.encode(), blocks, title, "")


class FakeSearch:
    def __init__(self):
        self.entries = []

    @property
    def batches(self):
        return [[entry["query"] for entry in entries] for entries in self.entries]

    def search(self, query, count):
        raise NotImplementedError

    def search_all(self, searches, count):
        entries = [search if isinstance(search, dict) else {"query": search} for search in searches]
        entries = [entry for entry in entries if entry["query"]][:MAX_PLANNED_SEARCHES]
        self.entries.append(entries)
        return [self.search(entry["query"], count) for entry in entries]


def add_back(number):
    Queue.add_back(number)


@pytest.fixture
def shell_world(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    monkeypatch.setenv("SHELL", "/bin/zsh")
    monkeypatch.setenv("ZDOTDIR", str(tmp_path))
    (tmp_path / ".zshrc").write_text("alias thumbs='shrink -q'\n")
    words = tmp_path / "words"
    words.write_text("")
    monkeypatch.setattr(shell_module, "WORDS_FILE", str(words))
    return bin_dir


def made_program(bin_dir, name, script):
    program = bin_dir / name
    program.write_text(f"#!/bin/sh\n{script}\n")
    program.chmod(0o755)
    return program


def quick_model_replying(monkeypatch, reply):
    asked = []

    def replied(messages, tokens, think=None, temperature=None):
        asked.append(messages)
        return reply(messages)

    monkeypatch.setattr(Models, "quick", staticmethod(lambda: ("m", {}, None)))
    monkeypatch.setattr(Models, "quick_reply", staticmethod(replied))
    return asked


def replying(monkeypatch, *replies):
    queue = list(replies)
    return quick_model_replying(monkeypatch, lambda messages: json.dumps(queue.pop(0)))


def ask(text, kind="open", traits=(), sources=("e1",), thought="", expected="", about="person", now=None):
    from tinkerkit.memory.memories import Questions

    return Questions().add(kind, about, text, thought, expected, list(traits), list(sources), now)


def plan_of(folder):
    from tinkerkit.build.project import saved

    return saved(folder, "spec", "plan")


def record_of(folder):
    from tinkerkit.build.project import saved

    return saved(folder, "run", "record")
