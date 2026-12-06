import re
import signal
from collections import namedtuple
from dataclasses import dataclass
from pathlib import Path
lazy import os
lazy import shutil
lazy import sqlite3
lazy import subprocess
lazy import sys

lazy from .messages import say
lazy from .store import Store

DEFAULT_CONFIG = frozendict(
    {
        "model": None,
        "ollama_url": "http://localhost:11434",
        "keep_alive": "30m",
        "max_growth": 1.15,
        "test_timeout": 60,
        "web_timeout": 30,
        "learn_missing": 2,
        "learn_cutoff": 0.0,
        "learn_coverage": 0.6,
        "learn_pages": 8,
        "learn_min_pages": 2,
        "learn_searches": 3,
        "tool_docs_pages": 5,
        "docs_latest_days": 30,
        "fetch_workers": 6,
        "fetch_timeout": 15,
        "fetch_max_bytes": 2000000,
        "embed_model": "",
        "projects": "~/Projects",
    }
)


class Setting(namedtuple("Setting", "kind owner least whole above", defaults=("config", None, False, False))):
    __slots__ = ()
    SECONDS_OR_DURATION_RE = re.compile(r"-?\d+|-?(\d+(\.\d+)?(ns|us|ms|s|m|h))+")

    def read(self, text):
        if self.kind == "duration" and re.fullmatch(r"-?\d+", text):
            return int(text)
        if self.kind == "number":
            for kind in (int, float):
                try:
                    return kind(text)
                except ValueError:
                    continue
        return text

    def fits(self, value):
        match self.kind:
            case "number":
                return self.in_range(value)
            case "duration":
                return bool(self.SECONDS_OR_DURATION_RE.fullmatch(str(value)))
        return value is None or isinstance(value, str)

    def in_range(self, value):
        if not is_number(value) or (self.whole and not isinstance(value, int)):
            return False
        return value > self.least if self.above else value >= self.least

    def described(self):
        match self.kind:
            case "number":
                whole = "a whole number" if self.whole else "a number"
                return f"{whole} above {self.least}" if self.above else f"{whole}, {self.least} or more"
            case "duration":
                return "seconds (0, 300; -1 keeps the model loaded) or a duration (10m, 1h)"
        return "text"


SETTINGS = frozendict(
    {
        "model": Setting("text", "model"),
        "ollama_url": Setting("text"),
        "keep_alive": Setting("duration"),
        "max_growth": Setting("number", least=1, above=True),
        "test_timeout": Setting("number", least=1, whole=True),
        "web_timeout": Setting("number", least=0, above=True),
        "learn_missing": Setting("number", least=1, whole=True),
        "learn_cutoff": Setting("number", least=0),
        "learn_coverage": Setting("number", least=0),
        "learn_pages": Setting("number", least=1, whole=True),
        "learn_min_pages": Setting("number", least=1, whole=True),
        "learn_searches": Setting("number", least=1, whole=True),
        "tool_docs_pages": Setting("number", least=0, whole=True),
        "docs_latest_days": Setting("number", least=0),
        "fetch_workers": Setting("number", least=1, whole=True),
        "fetch_timeout": Setting("number", least=1),
        "fetch_max_bytes": Setting("number", least=1000, whole=True),
        "embed_model": Setting("text", "model"),
        "projects": Setting("text"),
    }
)

STATE_DIR = ".tinker"
HOME_ENV = "TINKER_HOME"
PROJECT_DB = "project.db"
ENV_FILE, ENV_EXAMPLE = ".env", ".env.example"

PHASES = (
    "recall",
    "spec",
    "design",
    "review",
    "setup",
    "tests",
    "code",
    "verify",
    "tidy",
    "docs",
    "final_review",
    "lessons",
    "done",
)
FIX_PHASES = ("recall", "reproduce", "verify", "final_review", "lessons", "done")
STATUS_TEXT = frozendict({"green": "passes", "todo": "to do", "active": "in progress", "blocked": "parked"})
KINDS = ("code", "test", "template", "config", "docs")
MAX_FILE_LINES = 60
TESTS_PER_CALL = 10

DEFAULT_MAX_STALL = 3
MAX_CALLS_PER_CRITERION_PASS = 8
STALLED_REVIEW_TRIES = 2
BROKEN_BUILD_FIXES = 3
FAILURE_OUTPUT_CHARS = 1600
TESTS_LOCKED_REASON = "tests do not change now"
FILES_SHOWN_PER_FIX = 7

NETWORK_RETRY_SECONDS = 30
ONLINE_PROBES = (("1.1.1.1", 443), ("8.8.8.8", 443))
NETWORK_WAIT_NOTE_SECONDS = 600
SETUP_TIMEOUT = 900
COMMAND_TIMEOUT = 300

STARTING_CHARS_PER_TOKEN = 2.8
STANDIN_SETTINGS = {
    "num_ctx": 4096,
    "max_prompt_tokens": 2048,
    "max_reply_tokens": 1024,
    "fix_max_tokens": 1024,
    "think": None,
    "chars_per_token": 3,
}
MIN_CHARS_PER_TOKEN = 2.0
MAX_CHARS_PER_TOKEN = 4.0
PROMPT_BUDGET_SHARE = 0.95
MIN_TRIMMED_PROSE_CHARS = 300
MIN_PROMPT_TOKENS = 512

MIN_REPLY_TOKENS = 1024
LAST_CHUNK_WAIT_SECONDS = 3.0
PROGRESS_UPDATE_SECONDS = 2.0
LOOPING_REPEATED_LINES = 20

FIX_MAX_TOKENS = 4096
TEST_FILE_MAX_TOKENS = 8192
CHECK_MAX_TOKENS = 12288
UNFINISHED_THOUGHT_KEPT_CHARS = 4000

OLLAMA_SILENCE_TIMEOUT = 600
EMBED_KEEP_ALIVE = "5m"
QUICK_REPLY_TIMEOUT = 600
TRANSCRIBE_TIMEOUT = 600
PULL_TIMEOUT = 600
GIGABYTE = 10**9
AUDIO_MODELS = {"lfm3-audio:2b": 1.7, "gemma4:e2b": 4.6, "gemma4:e4b": 6.6}
AUDIO_MODEL_MEMORY_SHARE = 0.25
STALL_RETRIES = 2
OOM_RETRIES = 2
OOM_RETRY_PROMPT_SHARE = 0.75
REPLY_ERROR_RETRIES = 1
CRASH_RECOVERY_SECONDS = 10
CALIBRATION_KEEP_ALIVE = "5m"
QUALITY_ATTEMPTS = 3
QUALITY_TASK_SECONDS = 120
QUALITY_VERSION = 2
QUALITY_REPLY_TOKENS = 2048
LONG_REQUEST_WORDS = 60
SHORT_REQUEST_WORDS = 12
MANY_PARTS = 3
MANY_FILES = 3
REVIEW_REPLY_TOKENS = 1024
FIRST_CHAT_CONTEXT = 4096
CRASH_RETRIES = 3
CRASHED_LIMIT_SHARE = 0.9
CRASH_NEAR_LIMIT_SHARE = 0.5

DEFAULT_THINK = "high"
WORK_THINK = "medium"
UNKNOWN_CONTEXT_TOKENS = 32768
CAPACITY_SEARCH_PRECISION = 0.1
RUNNER_OVERHEAD_BYTES = 1.5e9
PROBE_NUM_BATCH = 256
PROBE_SAMPLE_TOKENS = 2048

LESSON_PHASES = ("design", "config", "tests", "code", "toolchain")
LESSONS_PER_PROMPT = 5
SAME_FACT_SIMILARITY = 0.75
PRESENT_WHENS = ("now", "right now", "currently", "today", "at the moment")
TRAIT_OBVIOUS_SOURCES = 3
SAME_MEANING = 0.87
TOOLCHAIN_HINT_SIMILARITY = 0.7
EVENTS_KEPT_PER_ITEM = 20
RETIRED_KEPT_PER_LIST = 50
RUNS_KEPT = 200

SIMILAR_LESSON_MEANING = 0.75
SIMILAR_LESSON_WORDS = 0.5

MEMORY_ITEMS_SHOWN = 25
ASK_ITEMS_SHOWN = 6
ASK_ITEM_CHARS = 240
ASK_PASSAGES_SHOWN = 3
MEMORY_ID_CHARS = 6
MEMORY_FOUND_SHOWN = 20
TEACH_CLAIMS = 4
TEACH_CHECK_COMMANDS = 3
CHECK_SOURCE_CHARS = 200
TEACH_CHECK_SEARCHES = 3
TEACH_PAGES = 4
TEACH_PAGE_CHARS = 3500
RESEARCH_EXCERPT_CHARS = 16000

EPISODE_FOUND_CHARS = 1200
EPISODE_GIST_CHARS = 200
EPISODES_KEPT_BYTES = 1_000_000
MEMORIES_KEPT_BYTES = 1_000_000
RETIRED_KEPT_BYTES = 1_000_000
JOBS_KEPT_BYTES = 5_000_000
INSTRUCTIONS_KEPT_BYTES = 2_000_000_000
LOG_ZIPS_KEPT_BYTES = 50_000_000
THREAD_TURNS = 4
THREAD_MINUTES = 30
CONFIRM_WORDS = ("yes", "y", "ok", "okay", "sure", "yep", "yeah", "go ahead", "do it")
CANCEL_WORDS = ("no", "n", "nope", "cancel", "dont")
RECALL_MEANING = 0.65
RECALL_SHOWN = 6
TRAITS_CHARS = 800
DREAM_IDLE_SECONDS = 300
DREAM_PROPOSAL_HOLD_SECONDS = 600
JOB_START_TRIES = 3
DREAM_BATCH_EPISODES = 12
DREAM_KEEP_STRENGTH = 3
REFLECT_EPISODES = 20
REFLECT_GAPS = 10
SELF_FAILED_SHOWN = 3
REFLECT_ANSWERED = 20
REFLECT_THOUGHTS = 10
REFLECT_WAITING = 12
REFLECT_ROUNDS = 20
INTERACT_TURNS = 6
ANSWER_LASTS_DAYS = {"day": 1, "month": 30, "always": None}
ANSWER_SAME_MEANING = 0.9
QUESTION_SAME_MEANING = 0.9
ANSWER_SAME_WORDS = 0.9
ROUTE_SAME_WORDS = 0.75
ROUTE_COMMON_WORDS = frozenset(
    {"show", "list", "please", "my", "me", "all", "what", "whats", "the", "a", "can", "you", "i", "want"}
    | {"see", "give", "tell", "get", "check", "display", "view", "current", "do", "have", "is", "are"}
)
NOTE_SAME_WORDS = 0.6
NOTES_KEPT_BYTES = 20_000
ROUTE_CORRECTION_SECONDS = 120
FAILED_OUTPUT_WORDS = (
    "no such file",
    "cannot open",
    "can't open",
    "not a valid",
    "permission denied",
    "command not found",
)
ANSWER_COMMON_WORDS = frozenset(
    {"a", "an", "the", "is", "are", "was", "were", "what", "how", "in", "of", "to", "for", "on", "do", "does"}
    | {"i", "me", "my", "you", "it", "and", "or", "please", "tell", "about", "with", "at", "by", "be"}
)
DREAM_REPLY_TOKENS = 1500

READ_MAX_BYTES = 50_000_000
READ_MIN_CHAPTERS = 5
READ_WINDOW_CHARS = 20_000
READ_INDEX_TERMS = 40
READ_KEY_TERMS = 12
READ_FOCUS_CHAPTERS = 3
READ_CHAPTER_TEXT_SHARE = 0.6
READ_FOCUS_CHUNKS = 3
READ_FACTS_PER_CHAPTER = 8
BOOK_PASSAGES_SHOWN = 4

EXERCISE_FOLDER = "tinker-exercise"
EXERCISE_ENV = "TINKER_EXERCISE"
EXERCISE_BUILD_LOOK_SECONDS = 2
EARLIER_MEASURES_SHOWN = 8
REFLECTION_PROBLEMS = 12

FACT_PHASES = ("spec", "design", "config", "tests", "code", "toolchain")
MAX_VERSION_COMMANDS = 6
VERSION_TIMEOUT = 20
RESULTS_PER_RESEARCH_SEARCH = 3
CHUNKS_PER_PAGE = 2
FACTS_PER_CHUNK = 4
MAX_FACT_CHARS = 400
TOOL_ROLES = ("environment", "packages", "build", "tests", "format", "lint", "types")
MAX_RULE_WHEN_CHARS = 80
INDUCE_KNOWN_SHOWN = 12

DOCS_SITE_SEARCH = "{topic} official documentation"
DOCS_VERSION_SEARCH = "{name} {version} documentation"
DOCS_NAME_SEARCH = "{name} documentation"
NOT_REFERENCE_WORDS = ("news", "release", "releases", "changelog", "changes", "download", "downloads")
RESULTS_PER_LEARN_SEARCH = 10
SEARCHES_PER_ENGINE = 2
MAX_PLANNED_SEARCHES = 8
MIN_USABLE_PAGE_CHARS = 400
MAX_REDIRECTS = 5
FETCH_USER_AGENT = "Tinker/1.0 (a local coding agent learning from documentation)"
MAX_PASSAGE_CHARS = 1200
MENU_LINK_SHARE = 0.8
NEAR_DUPLICATE_OVERLAP = 0.8
SLOT_RELEVANT_SIMILARITY = 0.6
SLOT_CANDIDATE_PASSAGES = 60
MMR_BALANCE = 0.7
FACTS_PER_SLOT = 6

RESEARCH_QUESTIONS = 4
SEARCHES_PER_RESEARCH_QUESTION = 2
RESEARCH_PAGES_PER_ROUND = (6, 4)
RESEARCH_GAPS = 2
RESEARCH_FACTS_CHECKED = 2
SAME_CLAIM_SIMILARITY = 0.8
REPEAT_CLAIM_SIMILARITY = 0.9
MAX_RECALL_TOPICS = 6
TOPIC_RELEVANT_SIMILARITY = 0.6
PER_PAGE = 10
NUMBERED_PARTS = ("jobs", "read")
JOB_STOP_SIGNAL = signal.SIGUSR2
MESSAGE_KEPT_SECONDS = 24 * 3600
GLANCE_KEPT_SECONDS = 120


Paged = namedtuple("Paged", "items pages")


@dataclass(frozen=True)
class Page:
    path: Path

    def seen(self):
        return self.path.stat().st_mtime_ns if self.path.exists() else None

    def changed_since(self, mark):
        return self.path.exists() and self.seen() != mark


def home_root():
    named = os.environ.get(HOME_ENV)
    return Path(named) if named else Path(__file__).resolve().parent.parent / STATE_DIR


@dataclass(frozen=True)
class Part:
    collections: tuple
    about: str
    logs: tuple = ()

    def entries(self, store):
        return sum(store.count(collection) for collection in self.collections) + sum(
            len(store.entries(log)) for log in self.logs
        )

    def delete(self, store):
        for collection in self.collections:
            store.delete(collection)
        for log in self.logs:
            store.drop_log(log)


class Home:
    root = home_root()
    stores = {}

    @classmethod
    def store(cls):
        return cls.stores.setdefault(cls.database(), Store(cls.database()))

    @classmethod
    def database(cls):
        return cls.root / "tinker.db"

    @classmethod
    def web_log(cls):
        cls.root.mkdir(parents=True, exist_ok=True)
        return cls.root / "web-requests.log"

    @classmethod
    def tinker_log(cls):
        cls.root.mkdir(parents=True, exist_ok=True)
        return cls.root / "tinker.log"

    @classmethod
    def tinker_log_archive(cls, stamp):
        return cls.root / f"tinker-{stamp}.log.zip"

    @classmethod
    def graph_page(cls):
        cls.root.mkdir(parents=True, exist_ok=True)
        return cls.root / "knowledge.html"

    @classmethod
    def memory_page(cls):
        cls.root.mkdir(parents=True, exist_ok=True)
        return cls.root / "memory.html"

    @classmethod
    def prompt_history(cls):
        cls.root.mkdir(parents=True, exist_ok=True)
        return cls.root / "prompt_history"

    @classmethod
    def reading_file(cls, name):
        folder = cls.root / "reading"
        folder.mkdir(parents=True, exist_ok=True)
        return folder / (re.sub(r"[^\w.-]+", "-", Path(name).name).strip("-.") or "book")

    @classmethod
    def job_folder(cls, number):
        folder = cls.job_path(number)
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    @classmethod
    def job_path(cls, number):
        return cls.root / "jobs" / str(number)

    @classmethod
    def instruction_folder(cls, number):
        return cls.root / "instruction" / str(number)

    @classmethod
    def run_folder(cls, number):
        folder = cls.instruction_folder(number)
        folder.mkdir(parents=True, exist_ok=True)
        run = 1
        while True:
            try:
                (made := folder / str(run)).mkdir()
                return made
            except FileExistsError:
                run += 1

    @classmethod
    def skill_folder(cls, name):
        folder = cls.root / "skills"
        folder.mkdir(parents=True, exist_ok=True)
        stem = re.sub(r"[^\w.-]+", "-", name).strip("-.") or "skill"
        run = 1
        while True:
            try:
                (made := folder / f"{stem}-{run}").mkdir()
                return made
            except FileExistsError:
                run += 1

    @classmethod
    def lock_file(cls, name):
        cls.root.mkdir(parents=True, exist_ok=True)
        return cls.root / f"channel-{name}.lock"

    @classmethod
    def question_waiting(cls):
        cls.root.mkdir(parents=True, exist_ok=True)
        return cls.root / "question-waiting"

    @classmethod
    def reset(cls, yes=False):
        home = cls.root
        if not home.is_dir():
            say.info(f"Nothing to reset: {home} does not exist.")
            return
        if home.name != STATE_DIR:
            raise SystemExit(f"Not deleting {home}: it is not a .tinker folder.")
        say.info("Projects are not touched (each keeps its own .tinker folder).", "📁")
        confirm_deletion(
            "This deletes:",
            [f"{home}: Tinker's settings, measured models, what it knows and its list of projects"],
            "tinker reset",
            yes,
        )
        shutil.rmtree(home)
        cls.stores.pop(cls.database(), None)
        say.done(f"Deleted {home}. The next command starts fresh.")

    @staticmethod
    def parts():
        return {
            "languages": Part(
                ("languages", "memory"),
                "the toolchain that worked per language, its fixes, and the lessons per language and for any",
            ),
            "memory": Part(
                ("episodes", "memories", "traits", "routes", "questions", "dream"),
                "what tinker memory shows: episodes, memories, traits, routes, questions, the dream",
                ("dream events",),
            ),
            "learned": Part(("learned", "embeddings"), "what tinker learn learned, and its index"),
            "docs": Part(
                ("sources",),
                "the documentation pages tinker learn fetched, cleaned, per topic and version",
            ),
            "searches": Part(("search plans",), "the web searches the model planned for each need"),
            "models": Part(("models",), "what calibration measured for each model"),
            "runs": Part(
                ("projects", "runs"),
                "the list of projects and a line about each run (projects keep their own .tinker)",
            ),
            "commands": Part(("commands",), "your commands Tinker may use"),
            "history": Part(
                ("chat history",),
                "what the chats showed, and what you asked (their messages go from the chats in a day)",
            ),
            "exercise": Part(
                ("exercise",),
                "the exercises: each language's practice projects, what they "
                "measured, and where each stopped",
            ),
        }

    @classmethod
    def clear(cls, names, yes=False):
        names = cls.known_parts(names)
        held = {name: entries for name in names if (entries := cls.entries_in(name))}
        if not held:
            say.info(f"Nothing to clear: {', '.join(names)} {'is' if len(names) == 1 else 'are'} empty.")
            return
        confirm_deletion(
            "This deletes:",
            [f"{name}: {cls.parts()[name].about} ({entries} entries)" for name, entries in held.items()],
            f"tinker clear {' '.join(names)}",
            yes,
        )
        for name in names:
            cls.delete_part(name)
        say.done(f"Cleared {', '.join(names)}.")

    @classmethod
    def known_parts(cls, names):
        unknown = [name for name in names if name not in cls.parts()]
        if unknown:
            raise SystemExit(
                f"tinker clear: no part {', '.join(unknown)}; the parts are: "
                + ", ".join([*cls.parts(), *NUMBERED_PARTS])
            )
        return list(dict.fromkeys(names))

    @classmethod
    def entries_in(cls, name):
        return cls.parts()[name].entries(cls.store())

    @classmethod
    def delete_part(cls, name):
        cls.parts()[name].delete(cls.store())

    @classmethod
    def keep_awake(cls, pid=None):
        command = cls.stay_awake_command(str(pid or os.getpid()))
        if not command:
            return
        try:
            subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError:
            pass

    @staticmethod
    def stay_awake_command(pid):
        if shutil.which("caffeinate"):
            return ["caffeinate", "-i", "-s", "-w", pid]
        if shutil.which("systemd-inhibit"):
            return [
                "systemd-inhibit",
                "--what=idle:sleep",
                "--why=Tinker is working",
                "tail",
                f"--pid={pid}",
                "-f",
                "/dev/null",
            ]
        return None

    @classmethod
    def ensure(cls):
        try:
            new = not cls.database().exists()
            cls.store().connect().close()
            if new:
                say.done(f"Created {cls.database()} (Tinker's settings and memory)")
        except (OSError, SystemExit, sqlite3.Error) as exc:
            raise SystemExit(f"Tinker keeps its settings in {cls.root}, which cannot be written: {exc}")


class Config:
    @staticmethod
    def load():
        stored = Home.store().items("config")
        return {key: stored.get(key, default) for key, default in DEFAULT_CONFIG.items()}

    @staticmethod
    def save(**changes):
        for key, value in changes.items():
            Home.store().put("config", key, value)

    @classmethod
    def get(cls, key):
        return Home.store().get("config", key, DEFAULT_CONFIG[key])

    @staticmethod
    def settable():
        return [key for key, row in SETTINGS.items() if row.owner == "config"]

    @classmethod
    def set(cls, key, text):
        cls.refuse_unsettable(key)
        value = SETTINGS[key].read(text.strip())
        cls.check_one(key, value)
        cls.save(**{key: value})
        return value

    @classmethod
    def refuse_unsettable(cls, key):
        if key not in SETTINGS:
            raise SystemExit(
                f"tinker config: no setting {key!r}; the settings are: {', '.join(cls.settable())}"
            )
        if SETTINGS[key].owner != "config":
            raise SystemExit(f"tinker config: {key} is set with tinker {SETTINGS[key].owner} NAME")

    @classmethod
    def check(cls):
        for key in SETTINGS:
            cls.check_one(key, cls.get(key))

    @staticmethod
    def check_one(key, value):
        if not SETTINGS[key].fits(value):
            raise SystemExit(f"{key} must be {SETTINGS[key].described()}; it is {value!r}")

    @classmethod
    def ollama_url(cls):
        return str(cls.get("ollama_url")).rstrip("/")

    @staticmethod
    def keep_alive(value):
        return int(value) if re.fullmatch(r"-?\d+", str(value)) else value


def confirm_deletion(said, items, command, yes=False, verb="delete"):
    say.warn(said)
    with say.section():
        for item in items:
            say.item(item)
    if yes:
        return
    if not sys.stdin.isatty():
        raise SystemExit(f"Nothing {verb}d: run {command} in a terminal to confirm, or add --yes.")
    if not say.agreed(f"{verb.capitalize()} {'it' if len(items) == 1 else 'them'}?"):
        raise SystemExit(f"Nothing {verb}d.")


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class Numbered:
    def __init__(self, collection, counter):
        self.collection, self.counter = collection, counter

    def add(self, entry):
        return self.put(dict(entry, number=self.next_number()))

    def next_number(self):
        return Home.store().update(self.counter, "last", lambda last: (last or 0) + 1)

    def get(self, number):
        return Home.store().get(self.collection, str(number))

    def put(self, entry):
        Home.store().put(self.collection, str(entry["number"]), entry)
        return entry

    def update(self, number, change):
        return Home.store().update(self.collection, str(number), change)

    def delete(self, number):
        Home.store().delete(self.collection, str(number))

    def newest(self):
        entries = Home.store().items(self.collection).values()
        return sorted(entries, key=lambda entry: entry["number"], reverse=True)

    @staticmethod
    def page(entries, number):
        pages = max(1, -(-len(entries) // PER_PAGE))
        shown = min(number, pages)
        return Paged(entries[(shown - 1) * PER_PAGE : shown * PER_PAGE], pages)


class NotAPytestClass:
    __test__ = False


def projects_folder():
    return Path(str(Config.get("projects") or "~/Projects")).expanduser().resolve()
