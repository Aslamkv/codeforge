import os
import re
import shlex
from collections import namedtuple
from functools import cache
lazy import shutil
lazy import subprocess
lazy from pathlib import Path

from ..jobs import calls_log
from ..lines import LineRisk, RootRisk, UndoneRisk, commands
from ..memory.memories import EPISODE_BOOKKEEPING, Memories, Scratchpad
from ..settings import EPISODE_FOUND_CHARS
from .markup import Markup, md
lazy from ..model.models import Models, OllamaError
lazy from ..model.thinking import RequestReview
lazy from ..prompts import Part, Prompts, Reply
lazy from ..ranking import Embeddings, Retriever
lazy from ..skills import SKILL_HELP_CHARS, SkillLearner
lazy from ..text import field

COMMAND_NAMING_MAX_TOKENS = 300
FOLLOW_UP_TOKENS = 10
FOLLOW_UP_WORDS = frozenset(["amend", "new", "yes", "no"])
CHAT_COMMAND_TIMEOUT = 120
CHAT_COMMAND_OUTPUT_SHOWN_CHARS = 3000
CANT_BE_UNDONE = "can't be undone"
ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=.*", re.DOTALL)
WORD = re.compile(r"[\w.+-]+")
SYSTEM_FOLDERS = frozenset(["/bin", "/sbin", "/usr/bin", "/usr/sbin"])
WORDS_FILE = "/usr/share/dict/words"
TLDR_TIMEOUT = 10
SHELL_BUILTINS_AND_KEYWORDS = frozenset(
    "cd export source . alias unset set eval exec echo printf test [ [[ if for while until case function"
    " { ( ! time true false pwd read type command builtin trap wait kill ulimit umask pushd popd history"
    " jobs fg bg disown which whence where noglob nocorrect setopt".split()
)


class InstructionReply(str):
    pass


ShellRun = namedtuple("ShellRun", "code output")


Question = namedtuple(
    "Question",
    "runs cancels held wanted naming amends leaves follows",
    defaults=(None, lambda cancel: None, None, None, False, None, False, None),
)


class Cancelled:
    ROUTED_NOT_RUN = "🚫 _Not run_"

    @staticmethod
    def not_run(line):
        return f"🚫 _Not run:_ `{line}`"


class Replaced(Cancelled):
    ROUTED_NOT_RUN = "🚫 _Not run: a newer question replaced it_"

    @staticmethod
    def not_run(line):
        return f"{Cancelled.not_run(line)} _(a newer question replaced it)_"


def names_a_command(line):
    word = first_word(line)
    return bool(word) and (word in SHELL_BUILTINS_AND_KEYWORDS or shutil.which(word) is not None)


def first_word(line):
    try:
        words = shlex.split(line)
    except ValueError:
        return None
    return next((word for word in words if not ASSIGNMENT.fullmatch(word)), None)


def thread_reply(episode):
    if episode.get("status") == "remembered":
        return "\n".join(episode["reply"].splitlines()[1:-1])
    return episode["reply"]


class Checked:
    READ_ONLY_COMMANDS = frozenset(
        "ls du df stat wc cat head tail file sort uniq grep pwd find echo which date whoami uname tree"
        " basename dirname realpath readlink id true".split()
    )
    READ_ONLY_FIRST_ARGUMENTS = {"command": {"-v", "-V"}, "sips": {"-g", "--getProperty"}}
    WRITING_OPTIONS = {
        "find": re.compile(r"-(delete|exec|execdir|ok|okdir|fprint|fprint0|fprintf|fls)"),
        "sort": re.compile(r"-[^-]*o.*|--output.*|--compress-program.*"),
        "tree": re.compile(r"-o.*"),
        "file": re.compile(r"-[^-]*C.*|--compile"),
        "date": re.compile(r"-[^-]*s.*|--set.*"),
        "sips": re.compile(r"-(?!(g|-getProperty|1|-oneLine)$).*"),
    }
    UNIQ_OPTIONS_WITH_VALUES = {"-f", "-s", "-w"}

    def __init__(self, line):
        self.line = line

    @classmethod
    def of(cls, line, folder, known=()):
        risky = {RootRisk: RootLine, UndoneRisk: UndoneLine}.get(type(LineRisk.of(line, folder)))
        if risky:
            return risky(line)
        guess, at_once = (
            (ReadOnlyLine, AtOnceReadOnlyLine) if cls.read_only(line) else (PlainLine, AtOnceLine)
        )
        return (at_once if cls.shaped_like(line, Path(folder), known) else guess)(line)

    @classmethod
    def shaped_like(cls, line, folder, known):
        shape = cls.shape(line, folder)
        return shape is not None and any(cls.shape(other, folder) == shape for other in known)

    @classmethod
    def shape(cls, line, folder):
        if "$(" in line or "`" in line:
            return None
        try:
            found = commands(line)
        except ValueError:
            return None
        return [[word for word in words if not cls.is_path(word, folder)] for words in found]

    @staticmethod
    def is_path(word, folder):
        return "/" in word or "~" in word or (folder / word).exists()

    @classmethod
    def read_only(cls, line):
        if "$(" in line or "`" in line:
            return False
        try:
            found = commands(line)
        except ValueError:
            return False
        return bool(found) and all(cls.only_reads(words) for words in found)

    @classmethod
    def only_reads(cls, words):
        verb = Path(words[0]).name
        writing = cls.WRITING_OPTIONS.get(verb)
        return (
            cls.reads_by_name(verb, words[1:])
            and not cls.redirects(words)
            and not (writing and any(writing.fullmatch(word) for word in words[1:]))
            and not (verb == "uniq" and cls.names_uniq_output(words[1:]))
        )

    @classmethod
    def reads_by_name(cls, verb, arguments):
        if verb in cls.READ_ONLY_FIRST_ARGUMENTS:
            return bool(arguments) and arguments[0] in cls.READ_ONLY_FIRST_ARGUMENTS[verb]
        return verb in cls.READ_ONLY_COMMANDS

    @classmethod
    def redirects(cls, words):
        return any(
            cls.is_redirection(word) and not cls.writes_nothing(word, target)
            for word, target in zip(words, [*words[1:], ""])
        )

    @staticmethod
    def is_redirection(word):
        return bool(set(word) & set("<>")) and set(word) <= set("<>&|")

    @staticmethod
    def writes_nothing(redirection, target):
        duplicates = redirection.endswith("&") and (target.isdigit() or target == "-")
        return target == os.devnull or duplicates

    @classmethod
    def names_uniq_output(cls, arguments):
        operands, taking_value = [], False
        for word in arguments:
            if taking_value:
                taking_value = False
            elif word in cls.UNIQ_OPTIONS_WITH_VALUES:
                taking_value = True
            elif word == "-" or not word.startswith("-"):
                operands.append(word)
        return len(operands) > 1


class RootLine(Checked):
    def offer(self, shell, channel, chat, proposed):
        shell.questions.answered(channel, chat)
        return md(t"⛔ **sudo isn't supported yet:** {self.line:code} needs root, so it is not run.")


class PlainLine(Checked):
    irreversible = False

    def offer(self, shell, channel, chat, proposed):
        proposed["undo"] = self.undo(proposed["undo"], proposed["touches"], shell.folder)
        proposed["irreversible"] = self.irreversible
        return self.offered(shell, channel, chat, proposed)

    def offered(self, shell, channel, chat, proposed):
        shell.wait_for_confirm(channel, chat, proposed)
        return shell.proposal(proposed, self.undo_line(proposed))

    def undo(self, undo, touches, folder):
        if undo == CANT_BE_UNDONE:
            return undo
        return undo if names_a_command(undo) and not risky_undo(undo, touches, folder) else ""

    @staticmethod
    def undo_line(proposed):
        return f"{undo_shown(proposed)}\n"


def risky_undo(undo, touches, folder):
    risk = LineRisk.of(undo, folder)
    beyond_touches = isinstance(risk, UndoneRisk) and bool(path_words(undo) - set(touches))
    return isinstance(risk, RootRisk) or beyond_touches


def path_words(line):
    return {word for words in commands(line) for word in words if "/" in word or "*" in word}


class ReadOnlyLine(PlainLine):
    def undo(self, undo, touches, folder):
        return ""

    @staticmethod
    def undo_line(proposed):
        return ""


class AtOnceLine(PlainLine):
    def offered(self, shell, channel, chat, proposed):
        if proposed["touches"] and proposed["undo"] == CANT_BE_UNDONE:
            return super().offered(shell, channel, chat, proposed)
        proposed["at_once"] = True
        shell.start_at_once(channel, chat, proposed)
        return shell.running(proposed)


class AtOnceReadOnlyLine(AtOnceLine, ReadOnlyLine):
    pass


class UndoneLine(PlainLine):
    irreversible = True

    def undo(self, undo, touches, folder):
        return CANT_BE_UNDONE


class Shell:
    LOGIN_SHELL = os.environ.get("SHELL") or "/bin/sh"

    def __init__(self, talk, folder, questions):
        self.talk, self.folder, self.questions = talk, folder, questions
        self.shell = self.LOGIN_SHELL
        self.starting = None

    def name(self, channel, message, now, thread, opened=""):
        self.questions.ask(channel, message.chat, Question(naming=True))
        self.talk.answer(
            channel,
            message,
            now,
            write=lambda channel, message, state, tokens: InstructionReply(
                self.propose(channel, message, opened, tokens, thread)
            ),
            on_shown=lambda ids: self.proposal_shown(channel, message.chat, ids),
            keep=self.keep_episode,
        )

    def keep_episode(self, *answered):
        self.talk.keep_episode(*answered)

    def proposal_shown(self, channel, chat, ids):
        starting, self.starting = self.starting, None
        if starting:
            starting["shown"] = ids
            self.run(channel, chat, starting)
            return
        question = self.questions.waiting(channel, chat)
        if question and question.held:
            question.held["shown"] = ids
            self.offer_run(channel, chat, ids)

    def offer_run(self, channel, chat, ids):
        pass

    def propose(self, channel, message, opened, tokens, thread):
        if not Models.quick():
            self.gave_no_line(channel, message.chat)
            return "⚠️ **No model is in use yet:** `tinker model NAME` picks one."
        latest = thread[-1]["text"]
        recalled = recall(latest, ("tool",))
        system = (
            Prompts.COMMAND_SYSTEM.format(
                system=system_name(os.uname().sysname), shell=Path(self.shell).name, folder=self.folder
            )
            + remembered_part(recalled)
            + recalled_tool_rule(recalled)
            + (Prompts.COMMAND_OPEN_READINGS.format(opened=opened) if opened else "")
        )
        level = unreviewed_level(latest)
        turns = probed(thread, recalled)
        try:
            data = self.readable_answer(channel, message.chat, system, turns, level)
            retry = retry_turn(data, opened, self.folder)
            if retry:
                data = self.proposal_answer(channel, message.chat, system, [*turns, retry], level)
        except OllamaError as exc:
            self.gave_no_line(channel, message.chat)
            return md(t"⚠️ **The model did not answer:** {first_words(exc)}")
        if data is None:
            self.gave_no_line(channel, message.chat)
            return "🤷 **Couldn't read the model's answer:** describe it another way"
        line, does = field(data, "line"), field(data, "does")
        if not usable_line(data):
            self.gave_no_line(channel, message.chat)
            return md(t"🤷 **No command found:** {does or 'describe it another way'}")
        proposed = {
            "line": line,
            "asked": message.text,
            "level": level,
            "shown": None,
            "does": does,
            "touches": touched_paths(data),
            "undo": field(data, "undo"),
        }
        known = [item["text"] for item in recalled if item.get("kind") == "tool"]
        return Checked.of(line, self.folder, known).offer(self, channel, message.chat, proposed)

    def readable_answer(self, channel, chat, system, turns, level):
        data = self.proposal_answer(channel, chat, system, turns, level)
        if data is not None:
            return data
        return self.proposal_answer(
            channel, chat, system, [*turns, format_turn(Prompts.COMMAND_JSON_ONLY)], level
        )

    def proposal_answer(self, channel, chat, system, turns, level):
        return json_answer(
            self.talk.ask(
                channel,
                chat,
                [{"role": "system", "content": system}, {"role": "user", "content": thread_text(turns)}],
                COMMAND_NAMING_MAX_TOKENS,
                level,
            )
        )

    def gave_no_line(self, channel, chat):
        self.questions.answered(channel, chat)

    def wait_for_confirm(self, channel, chat, proposed):
        self.questions.ask(channel, chat, self.confirm_question(channel, chat, proposed))

    def confirm_question(self, channel, chat, proposed):
        return Question(
            runs=lambda: self.run(channel, chat, proposed),
            cancels=lambda cancel: self.drop(channel, chat, proposed, cancel),
            held=proposed,
            follows=lambda text: self.follow_up(channel, chat, proposed, text),
        )

    def follow_up(self, channel, chat, proposed, text):
        system = Prompts.FOLLOW_UP_SYSTEM.format(line=proposed["line"], does=proposed["does"])
        messages = [{"role": "system", "content": system}, {"role": "user", "content": text}]
        try:
            reply = self.talk.ask(channel, chat, messages, FOLLOW_UP_TOKENS, "off", 0)
        except OllamaError:
            return "new"
        return follow_up_word(reply)

    def start_at_once(self, channel, chat, proposed):
        self.questions.answered(channel, chat)
        self.starting = proposed

    @staticmethod
    def running(proposed):
        return md(t"▶️ **Running:**\n{proposed['line']:block}")

    def proposal(self, proposed, undo_line):
        touches = ", ".join(md(t"{path:code}") for path in proposed["touches"]) or "nothing"
        return md(
            t"🖥 **I think you meant to do it like this:**\n{proposed['line']:block}\n**Am I right?**\n"
            t"{proposed['does']}\n"
            t"**Touches:** {touches:md}\n{undo_line:md}"
            t"👉 `/confirm` to run it · anything else cancels it"
        )

    def take(self, channel, chat):
        question = self.questions.waiting(channel, chat)
        if not question or not question.held:
            return None
        return self.questions.answered(channel, chat).held

    def drop(self, channel, chat, proposed, cancel=Cancelled):
        channel.show(chat, proposed["shown"], cancel.not_run(proposed["line"]), done=True)

    @staticmethod
    def kept(chat, proposed, code, output):
        return Scratchpad.write(
            {
                "chat": chat,
                "request": proposed.get("asked", ""),
                "line": proposed["line"],
                "output": output,
                "code": code,
            }
        )

    def run(self, channel, chat, proposed):
        line = proposed["line"]
        sent = channel.show(chat, proposed["shown"], f"▶️ **Running** `{line}` …")
        code, output = in_shell(self.shell, line, self.folder)
        self.kept(chat, proposed, code, output)
        head = md(t"{'✅' if code == 0 else '❌'} {line:code} · _exit {code}_")
        folded = self.folded(output)
        tells = bool(output) and bool(Models.quick())
        sent = channel.show(chat, sent, f"{head}\n{folded}", done=not tells)
        if not tells:
            return
        with self.talk.pausing_jobs():
            told = self.told(channel, chat, proposed, code, output)
        channel.show(chat, sent, f"{head}\n{told}\n{folded}" if told else f"{head}\n{folded}", done=True)

    @staticmethod
    def folded(output):
        if not output:
            return "_(no output)_"
        shown = (
            output
            if len(output) <= CHAT_COMMAND_OUTPUT_SHOWN_CHARS
            else "… (the start is left out)\n" + output[-CHAT_COMMAND_OUTPUT_SHOWN_CHARS:]
        )
        return f"```output\n{Markup.fenced(shown)}\n```"

    def told(self, channel, chat, proposed, code, output):
        try:
            return self.talk.tell(
                channel,
                chat,
                proposed["asked"],
                proposed["line"],
                f"Exit code: {code}\n",
                output,
                proposed["level"],
            )
        except OllamaError:
            return ""


def in_shell(shell, line, folder, given=None):
    try:
        done = subprocess.run(
            [shell, "-lc", line],
            cwd=folder,
            text=True,
            capture_output=True,
            input=given,
            stdin=None if given else subprocess.DEVNULL,
            timeout=CHAT_COMMAND_TIMEOUT,
        )
        return ShellRun(done.returncode, (done.stdout + done.stderr).strip())
    except subprocess.TimeoutExpired as exc:
        return ShellRun(
            f"stopped after {CHAT_COMMAND_TIMEOUT}s", (text_of(exc.stdout) + text_of(exc.stderr)).strip()
        )
    except OSError as exc:
        return ShellRun("not started", str(exc))


PLACEHOLDER_PREFIX = "path/to/"
OPEN_READING_PATH = re.compile(r"^open: #\d+ .* \([^,()]+, (.+)\)$")


def usable_line(data):
    line = proposed_line(data)
    return line if line and "\n" not in line and names_a_command(line) else ""


def retry_turn(data, opened, folder):
    line = proposed_line(data)
    if not line.strip():
        return None
    if "\n" in line:
        return format_turn(Prompts.COMMAND_ONE_LINE)
    if not names_a_command(line):
        return format_turn(Prompts.COMMAND_NOT_INSTALLED.format(word=shell_words(line)[0]))
    if word := placeholder_word(line):
        return naming_turn(Prompts.COMMAND_PLACEHOLDER_PATH, word, opened)
    if open_reading_paths(opened) and (word := missing_file(line, touched_paths(data), folder)):
        return naming_turn(Prompts.COMMAND_MISSING_FILE, word, opened)
    return None


def proposed_line(data):
    return field(data, "line") if data is not None else ""


def missing_file(line, created, folder):
    named = (word for word in shell_words(line)[1:] if names_a_file(word) and word not in created)
    return next((word for word in named if not (folder / Path(word).expanduser()).exists()), "")


def names_a_file(word):
    return "://" not in word and Path(word).suffix[1:].isalpha()


def placeholder_word(line):
    return next((word for word in shell_words(line) if word.startswith(PLACEHOLDER_PREFIX)), "")


def shell_words(line):
    try:
        return shlex.split(line)
    except ValueError:
        return line.split()


def naming_turn(prompt, word, opened):
    paths = open_reading_paths(opened)
    named = Prompts.COMMAND_PLACEHOLDER_OPEN_PATHS.format(paths=", ".join(paths)) if paths else ""
    return format_turn(prompt.format(word=word, paths=named))


def format_turn(text):
    return {"said": "format", "text": text}


def open_reading_paths(opened):
    found = (OPEN_READING_PATH.match(line) for line in opened.splitlines())
    return [match[1] for match in found if match]


def thread_text(thread):
    return "\n\n".join(f"{turn['said']}: {turn_cut(turn)}" for turn in thread)


def turn_cut(turn):
    if turn["said"] == "probe":
        return turn["text"]
    return turn["text"][:EPISODE_FOUND_CHARS]


def probed(thread, recalled):
    if any(turn["said"] == "proposal" for turn in thread):
        return thread
    return [*probe_turns(thread[0]["text"], recalled), *thread]


def probe_turns(request, recalled):
    used = {word for item in recalled if item.get("kind") == "tool" for word in WORD.findall(item["text"])}
    names = dict.fromkeys(
        word for word in WORD.findall(request) if word not in used and is_probed_program(word)
    )
    return [{"said": "probe", "text": text} for text in map(probe_text, names) if text]


def is_probed_program(word):
    found = shutil.which(word)
    if found is None:
        return False
    return str(Path(found).parent) not in SYSTEM_FOLDERS or word.lower() not in english_words(WORDS_FILE)


@cache
def english_words(path):
    try:
        return frozenset(Path(path).read_text(errors="replace").lower().split())
    except OSError:
        return frozenset()


def probe_text(name):
    try:
        probe = SkillLearner.probe(name)
    except SystemExit:
        return ""
    return f"Program: {name}\nHelp:\n{help_cut(tldr_page(name) or probe.help) or 'none'}"


def tldr_page(name):
    if shutil.which("tldr") is None:
        return ""
    try:
        found = subprocess.run(
            ["tldr", name], capture_output=True, text=True, timeout=TLDR_TIMEOUT, check=False
        )
    except OSError, subprocess.TimeoutExpired:
        return ""
    return found.stdout.strip() if found.returncode == 0 else ""


def help_cut(help_text):
    if len(help_text) <= SKILL_HELP_CHARS:
        return help_text
    line_start = help_text.rfind("\n", 0, SKILL_HELP_CHARS + 1)
    return help_text[:line_start] if line_start > 0 else help_text[:SKILL_HELP_CHARS]


def touched_paths(data):
    touches = data.get("touches")
    return [str(path) for path in touches] if isinstance(touches, list) else []


def undo_shown(proposed):
    undo = proposed["undo"]
    if undo == CANT_BE_UNDONE:
        return "⚠️ **It can't be undone:** read it before you confirm."
    if undo:
        return md(t"**Undo:** {undo:code}")
    return backups_put_back(proposed["touches"])


def backups_put_back(touches):
    if not touches:
        return "**Undo:** nothing to undo"
    paths = ", ".join(md(t"{path:code}") for path in touches)
    return md(t"**Undo:** puts back the backups of {paths:md}")


def system_name(sysname):
    return {"Darwin": Prompts.MACOS}.get(sysname, sysname)


def recalled_tool_rule(recalled):
    if not any(item.get("kind") == "tool" for item in recalled):
        return ""
    return f"\n\n{Prompts.COMMAND_RECALLED}"


def remembered_part(recalled):
    if not recalled:
        return ""
    lines = [recalled_line(item) for item in recalled]
    return f"\n\n{Part(Prompts.REMEMBERED, Part.bullets(lines)).render()}"


def recalled_line(item):
    if item.get("kind") in ("tool", "answer"):
        return f"{item['gist']} → {item['text']}"
    if item["id"].startswith("m"):
        return item["gist"]
    return "; ".join(
        f"{key}: {value}"
        for key, value in shown_episode(item).items()
        if key not in EPISODE_BOOKKEEPING and value not in ("", [])
    )


def shown_episode(episode):
    if "reply" not in episode:
        return episode
    return {**episode, "reply": thread_reply(episode)}


def recall(request, kinds=None):
    return Memories(Retriever(Embeddings.configured())).recall(request, kinds=kinds)


def json_answer(text):
    try:
        data = Reply(text).json()
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def follow_up_word(reply):
    word = (reply or "").strip().strip("`'\".,;:!?*() \n").lower()
    return word if word in FOLLOW_UP_WORDS else "new"


def text_of(output):
    return output.decode(errors="replace") if isinstance(output, bytes) else (output or "")


def unreviewed_level(text):
    level, _ = RequestReview(calls_log()).without_review(text)
    return level


def first_words(text, size=160):
    return " ".join(str(text).split())[:size]
