import contextlib
import os
import re
import signal
import sys
from collections import namedtuple
from dataclasses import dataclass
from itertools import takewhile
from typing import NamedTuple
lazy import datetime
lazy import json
lazy import shlex
lazy import subprocess
lazy import termios
lazy import threading
lazy import time
lazy from pathlib import Path

from .build.project import Runs, Tracker, saved
from .chat.console import EXIT_WORDS, ConsoleChannel, PreviewFailed, keep_typing, typed_here
from .chat.markup import Markup, Message, md
from .chat.reports import (
    PROGRESS_EDIT_SECONDS,
    Progress,
    Reporter,
    described,
    exercise_board,
    exercise_switch,
    exercising_now,
    headline,
    keep_exercise_board,
    printed_since,
    signal_task,
    until_ended,
)
from .chat.shell import (
    CANT_BE_UNDONE,
    CHAT_COMMAND_OUTPUT_SHOWN_CHARS,
    Cancelled,
    Checked,
    InstructionReply,
    Question,
    Replaced,
    Shell,
    first_words,
    in_shell,
    remembered_part,
    thread_reply,
    unreviewed_level,
)
from .commands import (
    BY_NAME,
    CHAT_COMMANDS,
    COMMANDS,
    GROUPS,
    command_of,
    command_words,
    deletes,
    kind_of,
    model_pick,
    refs,
)
from .jobs import (
    JOBS,
    Jobs,
    Queue,
    Runner,
    answer_stopped,
    answering,
    emptied_queue,
    ending,
    holds_the_memory,
    job_number,
    job_view,
    printed_lines,
    queue_action,
    queue_lines,
    stop_answers,
    tinker_command,
    tinker_environment,
    tinker_process,
)
from .memory.memories import Memories, Scratchpad
from .memory.routes import CANCEL as CHAT_CANCEL
from .memory.routes import CONFIRM as CHAT_CONFIRM
from .memory.routes import (
    INSTRUCT,
    NO_ACTION,
    PROPOSAL_ANSWERS,
    ChatEpisodes,
    NoRoutes,
    RouteFeedback,
    Routes,
    mask,
)
from .memory.routes import LEAVE as CHAT_LEAVE
from .skills import SkillLearner, Skills
lazy from .chat.ledger import DONE_NOTE_KEPT_SECONDS, Ledger
lazy from .instructions import Instructions, Run
lazy from .messages import human_duration, next_page_line, next_page_words, say
lazy from .messages import styled as styled_choice
lazy from .model.models import Cut, Models, Ollama, OllamaError, system_turn
lazy from .prompts import ROUTE_SEEDS, Part, Prompts
lazy from .ranking import Embeddings, Retriever, traits_part
lazy from .settings import (
    CANCEL_WORDS,
    CONFIRM_WORDS,
    EPISODE_GIST_CHARS,
    EXERCISE_FOLDER,
    FAILED_OUTPUT_WORDS,
    JOB_STOP_SIGNAL,
    THREAD_MINUTES,
    THREAD_TURNS,
    Config,
    Home,
    Page,
    projects_folder,
)
lazy from .workspace import Toolchain

CHANNEL_REPORTS_ENV = "TINKER_CHANNELS"
BUILD_STOP_GRACE_SECONDS = 120
STATUS_LOOK_SECONDS = 10
EXPIRED_MESSAGES_SWEEP_SECONDS = 2
ENDED_LOOK_SECONDS = 0.1
CHAT_MAX_REPLY_TOKENS = 1024
CHAT_THINK_TOKENS = 2048
CHAT_ROUTE_TOKENS = 64
LEARN_FILES = "--files"
MODEL_BUSY_NOTE_AFTER_SECONDS = 5
MODEL_BUSY_NOTE_EDIT_SECONDS = 30
TINKER_RUN_DEFAULT_SECONDS = 120
TINKER_RUN_SECONDS = {"read": 600}

CHAT_COMMAND_OUTPUT_READ_CHARS = 6000

PLAN_CONFIRMING_COMMANDS = tuple(
    command.name for command in COMMANDS if "--confirm" in (option.flag for option in command.options)
)
USAGE = frozendict(
    {
        command.name: f"✍️ Write `/{command.synopsis}`"
        + (f", e.g. `/{command.example}`" if command.example else "")
        for command in COMMANDS
        if command.name
    }
)
COMMANDS_ASKING_FOR_WORDS = tuple(
    command.name
    for command in COMMANDS
    if command.chat
    and command.name != "clear"
    and any(argument.nargs in ("+", None) for argument in command.arguments)
) + ("instruct",)
PLACEHOLDER_RE = re.compile(r"\b[A-Z][A-Z_]+\b")
SYNOPSIS_PART_RE = re.compile(r"\[[^\]]*\]")
SKILL_ACTIONS = tuple(synopsis.split()[1] for synopsis, what in BY_NAME["skill"].rows)
CHAT_APP_START = "/start"
CHAT_FRESH = "/fresh"
CHAT_SKIP = "/skip"
RUN_BUTTON = "✅ Run"
YES_BUTTON = "✅ Yes"
NO_BUTTON = "❌ No"
NEXT_PAGE_BUTTON = "Next page ›"
FRESH_ANSWER_BUTTON = "🔄 Fresh answer"
LEAVE_READING_BUTTON = "📕 Leave #{number}"
LEAVE_JOB_BUTTON = "⚙️ Leave #{number}"
LEAVE_INSTRUCTION_BUTTON = "🚪 Leave #{number}"
SKIP_QUESTION_BUTTON = "⏭ Skip"
LEAVE_INTERVIEW_BUTTON = "🚪 Leave"
INTERVIEW_ENTERED = "💬 **Interview**: answer, /skip · /leave leaves it"
INTERVIEW_LEFT = "💬 **Left the interview**"
STILL_THINKING = "💭 Still thinking, one moment."
NO_QUESTION_YET = "❓ **No question yet** to ask again."
START_WELCOME = """👋 **Hi, I'm Tinker!**
I build small programs for you, on this computer, with an AI model that runs right here.

🔨 **Build something**
- Tell me what you want: `/task a calculator in Python`
- I reply with a plan: what I will build, and how I will test it
- Like it? Send `/confirm`. Want a change? `/amend also handle negative numbers`
- I build it, and you see my progress here, in one message

📂 **Your projects**
- `/runs` lists them all, newest first
- `/run 5 + 3` uses the one built last
- `/add @calc-py a history of results` adds a feature
- `/fix @calc-py 2/0 crashes` fixes a bug

💬 **Ask me anything**
- Just write to me: what is not a command is a normal chat
- `/research the newest Python release`: I study it on the web, thoroughly, and keep what I find (it takes a while)
- `/instruct how full is my disk`: I find the command lines, and run each once you `/confirm`
- `/learn rust`: I study it, and use it in my builds

⏳ **While I work**
- `/status` tells what I am doing
- `/stop` stops it (it is saved): `/jobs` lists what runs and what stopped, `/resume #3` goes on
- Just write to me: I pause what runs, answer you, and go on with it

❓ `/help` lists everything I can do, and `/help task` explains one command."""


MenuEntry = namedtuple("MenuEntry", "name what")
WordsAsked = namedtuple("WordsAsked", "question example")
AppRequest = namedtuple("AppRequest", "project args stdin")
Secret = namedtuple("Secret", "key question")


class NoShelf:
    def sources(self, words):
        return words

    def entered(self, sources):
        return None

    def exists(self, number):
        return False

    def answered(self, numbers, text):
        return None


ALL_FOR_NOW = "That's all I had on my mind for now."
PAUSE_OUTSIDE = "🛠 `/pause` works inside an instruction (`/instructions #N` enters one)"
UNDO_OUTSIDE = "🛠 `/undo` works inside an instruction (`/instructions #N` enters one)"


class Turn(NamedTuple):
    text: str
    over: bool


class NoInterview:
    def turn(self, chat, now=None):
        return Turn(ALL_FOR_NOW, True)

    def skipped(self, chat):
        return self.turn(chat)

    def answered(self, chat, text, now=None):
        return self.turn(chat)


class InsideReading(NamedTuple):
    readings: tuple

    def numbers(self):
        return tuple(number for number, _ in self.readings)

    def names(self):
        return " · ".join(f"#{number} {title}" for number, title in self.readings)

    def leave_button(self):
        return LEAVE_READING_BUTTON.format(number=" #".join(map(str, self.numbers())))

    def offer_leave_on_answer(self, channel, chat, shown):
        if shown:
            channel.offer_leave(chat, shown[-1], self.leave_button())

    def opened(self, shelf):
        return shelf.opened(self.numbers())

    def reading_paths(self, shelf):
        return shelf.reading_paths(self.numbers())

    def answered_from_readings(self, shelf, text):
        return shelf.answered(self.numbers(), text)

    def offer(self, desk, channel, chat, shown):
        pass

    def entered_line(self, chat):
        return md(t"\n📕 **Inside {self.names()}**: ask me about it · `/leave` leaves it")

    def left_line(self):
        return md(t"📕 **Left {self.names()}**")

    def env(self):
        return {"TINKER_INSIDE": " ".join(map(str, self.numbers()))}

    def gone(self, shelf):
        return not all(map(shelf.exists, self.numbers()))

    def prompt(self):
        return f"📕 {self.names()} › "

    def takes(self, text):
        return False

    def cancels_quietly(self, text):
        return False

    def run_control(self, desk, channel, chat, command):
        return None

    def undo(self, desk, channel, chat):
        return None


class InsideInterview(NamedTuple):
    interview: object

    def answer(self, desk, channel, message):
        if desk.turn_busy(message.chat):
            channel.send(message.chat, STILL_THINKING)
            return
        desk.take_turn(channel, message.chat, self, lambda: self.next_turn(message), str)

    def next_turn(self, message):
        if message.text.split() == [CHAT_SKIP]:
            return self.interview.skipped(message.chat)
        return self.interview.answered(message.chat, message.text)

    def offer(self, desk, channel, chat, shown):
        channel.offer_answers(chat, shown)

    def opening(self, turn):
        return f"{INTERVIEW_ENTERED}\n\n{turn}"

    def left_line(self):
        return INTERVIEW_LEFT

    def env(self):
        return {}

    def gone(self, shelf):
        return False

    def prompt(self):
        return "💬 interact › "

    def takes(self, text):
        return text.split() == [CHAT_SKIP] or not text.startswith("/")

    def cancels_quietly(self, text):
        return False

    def opened(self, shelf):
        return ""

    def reading_paths(self, shelf):
        return []

    def offer_leave_on_answer(self, channel, chat, shown):
        pass

    def run_control(self, desk, channel, chat, command):
        return None

    def undo(self, desk, channel, chat):
        return None


class InsideJob(NamedTuple):
    number: int
    title: str

    def offer(self, desk, channel, chat, shown):
        JobFollower(desk, channel, chat, self, shown).start()
        self.offer_leave(channel, chat, shown)

    def run_control(self, desk, channel, chat, command):
        return None

    def undo(self, desk, channel, chat):
        return None

    def offer_leave(self, channel, chat, shown):
        channel.offer_leave(chat, shown, LEAVE_JOB_BUTTON.format(number=self.number))

    def entered_line(self, chat):
        return md(t"⚙️ **Inside #{self.number} {self.title}** · `/leave` leaves it\n{self.view():block}")

    def shown_once(self):
        return md(t"⚙️ **jobs #{self.number}**\n{self.view():block}")

    def ended_line(self):
        return md(t"⚙️ **jobs #{self.number}**\n{self.ended_view():block}\n{ending(self.number)}")

    def ended_view(self):
        header, *lines = self.lines()
        if self.still_listed_as_running():
            header = f"#{self.number} ended {self.title}"
        return "\n".join([header, *lines])

    def still_listed_as_running(self):
        job = JOBS.get(self.number)
        return job is not None and job["state"] in ("running", "queued")

    def view(self):
        return "\n".join(self.lines())

    def lines(self):
        return job_view(self.number) or [f"#{self.number} gone {self.title}"]

    def left_line(self):
        return md(t"⚙️ **Left #{self.number} {self.title}**")

    def env(self):
        return {}

    def gone(self, shelf):
        return self.number not in Queue.ordered()

    def prompt(self):
        return f"⚙️ #{self.number} {self.title} › "

    def takes(self, text):
        return False

    def cancels_quietly(self, text):
        return False

    def opened(self, shelf):
        return ""

    def reading_paths(self, shelf):
        return []

    def offer_leave_on_answer(self, channel, chat, shown):
        pass


class InstructionShell(Shell):
    def __init__(self, talk, questions, number):
        super().__init__(talk, Path(Instructions.working_folder(number)).expanduser(), questions)
        self.number = number

    def wait_for_confirm(self, channel, chat, proposed):
        self.note_proposal(proposed)
        super().wait_for_confirm(channel, chat, proposed)

    def start_at_once(self, channel, chat, proposed):
        self.note_proposal(proposed)
        super().start_at_once(channel, chat, proposed)

    def note_proposal(self, proposed):
        Instructions.said(self.number, "proposal", proposed["line"])

    def offer_run(self, channel, chat, ids):
        if ids:
            channel.offer_run(chat, ids[-1], LEAVE_INSTRUCTION_BUTTON.format(number=self.number))

    def run(self, channel, chat, proposed):
        line = proposed["line"]
        try:
            run_folder = Run.start(self.number, line, str(self.folder), proposed["touches"])
        except OSError as error:
            channel.show(
                chat,
                proposed["shown"],
                md(t"❌ **Could not start** {line:code}: {error.strerror}"),
                done=True,
            )
            self.not_started()
            return
        Instructions.ran(self.number, run_folder, chat, self.carried(proposed))
        channel.show(chat, proposed["shown"], f"▶️ **Running** `{line}` …", done=True)

    def carried(self, proposed):
        return proposed

    def not_started(self):
        pass


class FirstInstructionShell(InstructionShell):
    def __init__(self, talk, questions, number, failed, episode_ids):
        super().__init__(talk, questions, number)
        self.failed = failed
        self.episode_ids = episode_ids
        self.once_shown = do_nothing

    def carried(self, proposed):
        return proposed | {"episodes": self.episode_ids()}

    def drop(self, channel, chat, proposed, cancel=Cancelled):
        super().drop(channel, chat, proposed, cancel)
        self.failed()

    def gave_no_line(self, channel, chat):
        super().gave_no_line(channel, chat)
        self.once_shown = self.failed

    def proposal_shown(self, channel, chat, ids):
        super().proposal_shown(channel, chat, ids)
        once_shown, self.once_shown = self.once_shown, do_nothing
        once_shown()

    def not_started(self):
        self.failed()


class RoutedInstructionShell(FirstInstructionShell):
    def __init__(self, talk, questions, number, failed, episode_ids, unrouted, route_line):
        super().__init__(talk, questions, number, failed, episode_ids)
        self.unrouted = unrouted
        self.route_line = route_line

    def confirm_question(self, channel, chat, proposed):
        return super().confirm_question(channel, chat, proposed)._replace(leaves=self.left)

    def drop(self, channel, chat, proposed, cancel=Cancelled):
        super().drop(channel, chat, proposed, cancel)
        self.unrouted()

    def gave_no_line(self, channel, chat):
        super().gave_no_line(channel, chat)
        self.once_shown = self.left

    def left(self):
        self.failed()
        self.unrouted()

    def keep_episode(self, *answered):
        pass

    def carried(self, proposed):
        return super().carried(proposed) | {"routed": self.route_line}


def do_nothing():
    pass


class UndoShell(InstructionShell):
    def confirm_question(self, channel, chat, proposed):
        return super().confirm_question(channel, chat, proposed)._replace(follows=None)

    def note_proposal(self, proposed):
        if proposed["line"]:
            super().note_proposal(proposed)

    def run(self, channel, chat, proposed):
        Run.restore(proposed["run_folder"])
        Instructions.undone(self.number, proposed["run_folder"])
        if proposed["line"]:
            return super().run(channel, chat, proposed)
        channel.show(chat, proposed["shown"], md(t"↩️ **Undone** {proposed['undoes']:code}"), done=True)

    def drop(self, channel, chat, proposed):
        channel.show(chat, proposed["shown"], md(t"🚫 _Not undone:_ {proposed['undoes']:code}"), done=True)

    @staticmethod
    def preview(proposed, overwritten):
        def shown(path):
            mark = " (overwritten: changed since the run)" if path in overwritten else ""
            return md(t"{path:code}") + mark

        restores = ", ".join(shown(path) for path in proposed["restores"]) or "nothing"
        then = md(t"\n**Then runs:** {proposed['line']:code}") if proposed["line"] else ""
        return md(
            t"↩️ **Undo** {proposed['undoes']:code}?\n**Puts back:** {restores:md}{then:md}\n"
            t"👉 `/confirm` to undo it · anything else cancels it"
        )


class InsideInstruction(NamedTuple):
    number: int
    title: str

    def answer(self, desk, channel, message):
        turn = "request" if isinstance(message, NewRequest) else "amend"
        Instructions.said(self.number, turn, message.text)
        self.propose(desk, channel, message)

    def propose(self, desk, channel, message):
        self.propose_in(InstructionShell(desk.talk, desk.questions, self.number), desk, channel, message)

    def propose_in(self, shell, desk, channel, message, opened=""):
        thread = Instructions.get(self.number)["thread"]
        shell.name(channel, message, desk.running_now, thread, opened)

    def offer(self, desk, channel, chat, shown):
        pass

    def entered_line(self, chat):
        return md(t"🛠 **Inside #{self.number} {self.title}** · `/leave` leaves it")

    def left_line(self):
        return md(t"🛠 **Left #{self.number} {self.title}**")

    def env(self):
        return {}

    def gone(self, shelf):
        return Instructions.get(self.number) is None

    def prompt(self):
        return f"🛠 #{self.number} {self.title} › "

    def takes(self, text):
        return not text.startswith("/")

    def cancels_quietly(self, text):
        return self.takes(text)

    def opened(self, shelf):
        return ""

    def reading_paths(self, shelf):
        return []

    def offer_leave_on_answer(self, channel, chat, shown):
        pass

    def run_control(self, desk, channel, chat, command):
        runs = Instructions.get(self.number)["runs"]
        if not runs:
            return md(t"🤷 **No run to {command}** in #{self.number}")
        controls = {"stop": self.stop_run, "pause": self.pause_run, "resume": self.resume_run}
        return controls[command](desk, channel, chat, runs[-1])

    def stop_run(self, desk, channel, chat, run):
        if not Run.stop(run["folder"]):
            return self.ended_line(run)
        return md(t"⏹ **Stopping** {run['line']:code}")

    def pause_run(self, desk, channel, chat, run):
        if not Run.pause(run["folder"]):
            return self.ended_line(run)
        return md(t"⏸ **Paused** {run['line']:code} · `/resume` goes on")

    def resume_run(self, desk, channel, chat, run):
        if Run.go_on(run["folder"]):
            return md(t"▶️ **Going on** {run['line']:code}")
        shell = InstructionShell(desk.talk, desk.questions, self.number)
        proposed = {
            "line": run["line"],
            "asked": run.get("asked", ""),
            "shown": None,
            "does": run.get("does", ""),
            "touches": run.get("touches", []),
            "undo": run.get("undo") or "",
        }
        return Checked.of(run["line"], shell.folder).offer(shell, channel, chat, proposed)

    def undo(self, desk, channel, chat):
        run = self.run_to_undo()
        if run is None:
            return md(t"🤷 **Nothing to undo** in #{self.number}")
        if self.irreversible(run):
            Instructions.undone(self.number, run["folder"])
            return md(t"⚠️ {run['line']:code} can't be undone")
        proposed = {
            "line": self.undo_line(run),
            "undoes": run["line"],
            "run_folder": run["folder"],
            "restores": list(Run.backups(run["folder"]).restores),
            "asked": run.get("asked", ""),
            "shown": None,
            "does": "",
            "touches": (),
            "undo": CANT_BE_UNDONE,
        }
        UndoShell(desk.talk, desk.questions, self.number).wait_for_confirm(channel, chat, proposed)
        return UndoShell.preview(proposed, Run.overwritten(run["folder"]))

    def run_to_undo(self):
        while (run := Instructions.to_undo(self.number)) is not None:
            if Run.ended(run["folder"]) is None:
                Run.stop(run["folder"])
            if self.irreversible(run) or self.undo_line(run) or Run.backups(run["folder"]).restores:
                return run
            Instructions.undone(self.number, run["folder"])
        return None

    @staticmethod
    def irreversible(run):
        return Run.backups(run["folder"]).irreversible or run.get("irreversible")

    @staticmethod
    def undo_line(run):
        return "" if run.get("undo") == CANT_BE_UNDONE else run.get("undo") or ""

    @staticmethod
    def ended_line(run):
        return md(t"🤷 {run['line']:code} has ended")


class JobFollower:
    def __init__(self, desk, channel, chat, mode, sent):
        self.desk, self.channel, self.chat, self.mode = desk, channel, chat, mode
        self.shown, self.text = [sent], mode.entered_line(chat)

    def start(self):
        threading.Thread(target=self.keep_up, daemon=True).start()

    def keep_up(self):
        while True:
            time.sleep(PROGRESS_EDIT_SECONDS)
            if not self.step():
                return

    def step(self):
        if self.desk.inside.get(self.chat) is not self.mode:
            return False
        if self.mode.gone(self.desk.shelf):
            self.end()
            return False
        self.follow()
        return True

    def end(self):
        self.channel.show(self.chat, self.shown, self.mode.ended_line(), done=True)
        if self.desk.inside.get(self.chat) is self.mode:
            self.desk.leave_mode(self.channel, self.chat)

    def follow(self):
        text = self.mode.entered_line(self.chat)
        if text == self.text:
            return
        self.text = text
        self.shown = self.channel.show_growing(self.chat, self.shown, text)
        self.mode.offer_leave(self.channel, self.chat, self.shown[-1])


def session(root, shelf=None, interview=None, interviewing=False):
    try:
        chats = chat_channels()
    except SystemExit as exc:
        say.warn(f"Chats left out: {exc}")
        chats = []
    Desk(
        [ConsoleChannel()] + chats,
        root,
        shelf=shelf or NoShelf(),
        interview=interview,
        interviewing=interviewing,
    ).run()


def chat_channels():
    try:
        from .chat.channels import Channels
    except ImportError:
        return []
    return Channels.enabled()


def one_shot(command, text):
    console, talk = ConsoleChannel(), Talk(commands_brief())
    message, chat = Message(ConsoleChannel.CHAT, text, "you"), ConsoleChannel.CHAT
    if command == "history":
        console.send(chat, history_text(text.split()[:1]))
        return None
    if not text and command != "run":
        return f"tinker {command} needs words after it, e.g. tinker {command} {'hello' if command == 'chat' else '...'}"
    if command == "chat":
        console.show(chat, None, talk.reply(console, message), done=True)
    else:
        Desk([console], Path.cwd()).run_app(console, chat, [text])
    return None


@dataclass
class WaitingPlan:
    run: str
    folder: Path
    title: str
    plan: str
    so_far: str
    new: bool

    def owns(self, target):
        return target in (self.run, self.folder.name)

    def asks_name(self, command, name):
        return command == "confirm" and not name and self.new

    def named(self):
        return WaitingName(**vars(self))

    def shown(self):
        return Progress.waits(self.plan, self.so_far)

    def asked(self):
        return self.shown()

    def next_steps(self):
        return "`/confirm` · `/amend WHAT`"

    def renamed(self, name):
        old, self.folder = self.folder, self.folder.parent / name
        self.title = f"{name}: {self.title.split(': ', 1)[-1]}"
        self.plan = self.plan.replace(f"📁 `{old.name}`", f"📁 `{name}`")

    def run_for(self, name):
        return self.run if name and name == self.folder.name else name or None

    def moves_on(self, folder):
        return self.folder == folder

    def resumed(self):
        return ["resume", f"@{self.run}"]

    def after_rename(self, desk, audience, name):
        desk.renamed_in_place(audience, self, name)


class WaitingName(WaitingPlan):
    def asks_name(self, command, name):
        return False

    def asked(self):
        return (
            f"{self.shown()}\n\n📁 **Its folder:** `{self.folder.name}`\n👉 `/confirm` to build it "
            f"there · `/rename NAME` to name it otherwise (it builds then)"
        )

    def next_steps(self):
        return "`/confirm` · `/rename NAME`"

    def after_rename(self, desk, audience, name):
        return desk.build_renamed(audience, self, name)


class NoWaitingPlan:
    run = None

    def __bool__(self):
        return False

    def owns(self, target):
        return False

    def asks_name(self, command, name):
        return False

    def shown(self):
        return ""

    def run_for(self, name):
        return name or None

    def moves_on(self, folder):
        return False


class Desk:
    COMMANDS = CHAT_COMMANDS
    TRACKER_LOOK_SECONDS = 1.0

    def __init__(self, channels, root, shelf=None, interview=None, interviewing=False):
        self.channels, self.root = channels, Path(root).resolve()
        self.shelf, self.inside, self.turning = shelf or NoShelf(), {}, {}
        self.interview, self.interviewing = interview or NoInterview(), interviewing
        self.last_task = self.reporter = self.task = None
        self.questions = Questions()
        self.routes = Routes(deletes=line_deletes)
        self.routes.seed(seed_routes())
        self.feedback = RouteFeedback(self.routes, self.route_state, quiet_line, asks_for_words)
        self.episodes = ChatEpisodes(self.route_state)
        self.told_episodes = {}
        self.exits = Exits()
        self.lock, self.talk = (
            threading.Lock(),
            Talk(
                commands_brief(),
                pausing_jobs=answering,
                routes=self.routes,
                known=self.route_state,
                feedback=self.feedback,
                episodes=self.episodes,
            ),
        )
        self.waiting_plan = NoWaitingPlan()
        self.messages_by_run = {}
        self.seconds_by_run = {}
        self.consoles = [channel for channel in channels if isinstance(channel, ConsoleChannel)]
        self.said_status = None
        self.shown_banner, self.shown_states = self.banner_lines(), {}
        self.chats_started, self.post_lock = set(), threading.Lock()
        self.said_endings = {job["number"] for job in Desk.ended_idle_calibrations()}
        self.stop_question = None
        self.exercise_reporter = None
        self.echo_to_terminal = not self.consoles
        self.leaving = Exiting()
        if threading.current_thread() is threading.main_thread():
            signal.signal(JOB_STOP_SIGNAL, stop_answers)

    def run(self):
        terminal = terminal_mode()
        self.claim_chats()
        self.hosting = Runner.host()
        self.open_banner()
        self.talk.warm()
        Memories(Retriever(Embeddings.configured())).add_starter_tools()
        self.say_status(anew=True)
        if self.interviewing:
            self.open_interview()
        if not self.consoles:
            names = ", ".join(channel.name for channel in self.channels)
            say.info(f"Listening on {names}; projects go in {self.root}. Ctrl-C stops.", "👂")
        try:
            self.listen_until_ended()
        except KeyboardInterrupt:
            self.close_channels()
            self.stop_task()
            self.leaving.part(self)
            if not self.consoles:
                say.title("Stopped listening.", "🛑")
        finally:
            Desk.unload_models()
            restore_terminal(terminal)
        self.leaving.after()

    @staticmethod
    def unload_models():
        for name in {Config.get("model"), Config.get("embed_model")} - {None, ""}:
            Ollama.unload(name)

    def claim_chats(self):
        for channel in [channel for channel in self.channels if channel not in self.consoles]:
            if not channel.claim({"pid": os.getpid()}):
                held = held_by_another(channel)
                if not self.consoles:
                    raise SystemExit(f"tinker: {held}: stop it first")
                say.warn(f"{held}: this one talks here only")
                self.channels.remove(channel)

    def listen_on(self, names):
        from .chat.channels import ChannelCommand, Channels

        listened = {channel.name for channel in self.channels}
        try:
            found = [Channels.make(ChannelCommand.named(names, "start"))] if names else Channels.enabled()
            new = [channel for channel in found if channel.name not in listened]
            for channel in new:
                ChannelCommand.check(channel)
        except SystemExit as exc:
            return f"⚠️ {exc}"
        if not new:
            return "🤷 No enabled channel is new to listen on (tinker channel enable NAME, or start NAME)."
        held = [channel for channel in new if not channel.claim({"pid": os.getpid()})]
        claimed = [channel for channel in new if channel not in held]
        self.channels.extend(claimed)
        if claimed:
            self.renew_banner()
        for channel in claimed:
            threading.Thread(target=self.listen, args=(channel,), daemon=True).start()
        lines = [f"⚠️ {held_by_another(channel)}: stop it first" for channel in held]
        if claimed:
            lines.insert(0, f"📡 Listening on {', '.join(channel.name for channel in claimed)}.")
        return "\n".join(lines)

    def open_banner(self):
        self.shown_banner = self.banner_lines()
        self.banner_on_consoles()

    def banner_on_consoles(self):
        self.note_shown_states()
        for console in self.consoles:
            console.banner(self.shown_banner)

    def note_shown_states(self):
        self.shown_states = {chat: chat.state for chat in self.chats()}

    def say_state_changes(self):
        for chat in self.chats():
            if chat.state != self.shown_states.get(chat):
                self.shown_states[chat] = chat.state
                for console in self.consoles:
                    console.note(Desk.chat_with_state(chat))

    @staticmethod
    def ended_idle_calibrations():
        return [
            job
            for job in Jobs.every()
            if job.get("idle")
            and job["state"] == "finished"
            and job["arguments"][:2] == ["model", "calibrate"]
        ]

    def say_idle_endings(self):
        for job in Desk.ended_idle_calibrations():
            if job["number"] not in self.said_endings:
                self.said_endings.add(job["number"])
                self.say_everywhere(Desk.ending_of(job))

    @staticmethod
    def ending_of(job):
        return "\n".join(printed_lines(job["number"]))

    def say_everywhere(self, text):
        for channel in self.channels:
            if channel not in self.consoles:
                with self.post_lock:
                    if channel in self.chats_started:
                        for chat in channel.allowed:
                            channel.show(chat, None, text, done=True)
        for console in self.consoles:
            console.show(ConsoleChannel.CHAT, None, text, done=True)

    def say_run_endings(self):
        for number, run in Instructions.unposted_runs():
            end = Run.ended(run["folder"])
            if end is None:
                continue
            self.say_in_chat(run["chat"], self.run_ending(run["line"], end))
            self.send_in_chat(run["chat"], made_files(run["folder"], end))
            Instructions.said(number, "output", end.output)
            episode = Shell.kept(run["chat"], run, end.code, end.output)
            worked = run_worked(run["line"], end)
            if not worked:
                for episode_id in run.get("episodes", []):
                    Scratchpad.fail(episode_id)
            if run.get("routed"):
                self.routed_instruction_ended(run["chat"], run["routed"], worked, end.code)
            if worked and "undoes" not in run and not run.get("at_once"):
                folder = Path(Instructions.working_folder(number)).expanduser()
                keep_tool_memory(run["corrected"] or run["asked"], run["line"], [episode["id"]], folder)
            Instructions.posted(number, run["folder"])

    @staticmethod
    def run_ending(line, end):
        head = Desk.run_ending_head(line, end)
        if end.needs_terminal:
            return f"{head}\nRuns have no terminal, so this line can't run here."
        return f"{head}\n{Shell.folded(end.output)}"

    @staticmethod
    def run_ending_head(line, end):
        if end.code == "stopped":
            return md(t"⏹ {line:code} · _stopped_")
        return md(t"{'✅' if end.code == 0 else '❌'} {line:code} · _exit {end.code}_")

    def say_in_chat(self, chat, text):
        self.in_chat(chat, lambda channel: channel.show(chat, None, text, done=True))

    def send_in_chat(self, chat, files):
        self.in_chat(chat, lambda channel: Desk.send_files(channel, chat, files))

    def in_chat(self, chat, act):
        for channel in self.channels:
            if channel in self.consoles:
                if chat == ConsoleChannel.CHAT:
                    act(channel)
            elif chat in channel.allowed:
                with self.post_lock:
                    act(channel)

    @staticmethod
    def send_files(channel, chat, files):
        for path in files:
            send = channel.send_photo if Reporter.is_image(path) else channel.send_file
            send(chat, str(path), path.name)

    def renew_banner_when_changed(self):
        if self.banner_lines() != self.shown_banner:
            self.renew_banner()

    def renew_banner(self):
        self.shown_banner = self.banner_lines()
        self.clear_all_chats()
        with self.post_lock:
            for channel in self.chats_started:
                self.post_banner(channel, self.shown_banner)
        self.say_status(anew=True)

    def banner_lines(self):
        chats = self.chats_line(Desk.chat_name)
        details = [f"model {Config.get('model') or 'no model yet'}"]
        details += [f"embedding {Config.get('embed_model') or 'none'}"]
        details += [f"projects {self.shown_root()}"]
        details += [chats] if chats else []
        return ["🔧 Tinker", *details, "help lists commands · exit quits"]

    def chats(self):
        return [channel for channel in self.channels if channel not in self.consoles]

    def chats_line(self, shown):
        chats = [shown(chat) for chat in self.chats()]
        return f"chats {', '.join(chats)}" if chats else None

    @staticmethod
    def chat_name(chat):
        return chat.name

    @staticmethod
    def chat_with_state(chat):
        return f"{chat.name} · {chat.state}" if chat.state else chat.name

    def shown_root(self):
        home = Path.home()
        return str("~" / self.root.relative_to(home)) if self.root.is_relative_to(home) else str(self.root)

    def say_goodbye(self):
        status = "💤 **Tinker** · not listening"
        for console in self.consoles:
            console.show(ConsoleChannel.CHAT, None, status, done=True)
        goodbye = self.goodbye(status)
        if goodbye["channels"] or goodbye["question"]:
            with self.post_lock:
                tinker_process(["channel", "goodbye", json.dumps(goodbye)], output=subprocess.DEVNULL)

    def goodbye(self, status):
        started = [channel.name for channel in self.channels if channel in self.chats_started]
        question = None
        if self.stop_question:
            channel, chat, shown = self.stop_question
            question = {"channel": channel.name, "chat": chat, "messages": list(shown)}
        return {"status": status, "channels": started, "question": question}

    def say_status(self, text=None, anew=False):
        text = text or self.status()
        if text == self.said_status and not anew:
            return
        anew = anew or headline(text) != headline(self.said_status)
        self.said_status = text
        for channel in self.channels:
            if channel not in self.consoles:
                with self.post_lock:
                    if channel in self.chats_started and not self.a_channel_closed():
                        self.post_status(channel, text)
            elif (anew and not self.terminal_follows_job()) or text.startswith("💤"):
                channel.show(ConsoleChannel.CHAT, None, text, done=True)
        self.keep_job_at_bottom()

    def terminal_follows_job(self):
        audience = self.reporter.audience if self.reporter else []
        return self.busy() and any(channel in self.consoles for channel, _ in audience)

    def keep_job_at_bottom(self):
        reporter = self.reporter
        if self.busy() and reporter.sent and not reporter.ended:
            with reporter.lock:
                reporter.send_at_bottom = True
                reporter.update()

    def status(self):
        head, *queued = Queue.ordered() or [None]
        job = Jobs.get(head) if head is not None else None
        if job:
            behind = f" · {len(queued)} queued" if queued else ""
            return md(t"🔄 **Tinker** · working on {job['title']}{behind}")
        if self.waiting_plan:
            then = self.waiting_plan.next_steps()
            return md(t"🙋 **Tinker** · {self.waiting_plan.title} waits for you: {then:md}")
        return "🟢 **Tinker** · idle: send a task"

    @staticmethod
    def post_status(channel, text):
        mine = Home.store().get("listening", channel.name) or {}
        for chat in channel.allowed:
            before = mine.get(chat)
            going = threading.Thread(target=channel.delete, args=(chat, before), daemon=True)
            if before:
                going.start()
            shown = channel.show(chat, None, text, bottom=False, status=True)
            channel.lasting(chat, shown)
            mine[chat] = shown[0] if shown else None
            if going.is_alive():
                going.join()
        Home.store().put("listening", channel.name, mine)

    def listen_until_ended(self):
        threads = [
            threading.Thread(target=self.listen, args=(channel,), daemon=True) for channel in self.channels
        ]
        for thread in threads:
            thread.start()
        threading.Thread(target=self.keep_up, daemon=True).start()
        while any(thread.is_alive() for thread in threads) and not self.a_channel_closed():
            time.sleep(ENDED_LOOK_SECONDS)
        raise KeyboardInterrupt

    def close_channels(self):
        for channel in self.channels:
            channel.closed = True

    def a_channel_closed(self):
        return any(channel.closed for channel in self.channels)

    def keep_up(self):
        self.adopt_exercise()
        self.say_run_endings()
        looked = collected = 0.0
        while not self.a_channel_closed():
            time.sleep(ENDED_LOOK_SECONDS)
            self.say_state_changes()
            self.say_idle_endings()
            self.say_run_endings()
            if time.monotonic() - collected >= EXPIRED_MESSAGES_SWEEP_SECONDS:
                collected = time.monotonic()
                for channel in self.channels:
                    channel.collect()
            if time.monotonic() - looked >= STATUS_LOOK_SECONDS:
                looked = time.monotonic()
                self.say_status()
                if self.exercise_reporter is None:
                    self.adopt_exercise()

    def listen(self, channel):
        if channel not in self.consoles:
            self.start_chat(channel)
        while not channel.closed:
            for message in channel.listened(timeout=1 if channel in self.consoles else 20):
                if channel not in self.consoles:
                    say.text(f"[{time.strftime('%H:%M:%S')}] {channel.name}: {message.text}")
                self.hear(channel, message)

    def start_chat(self, channel):
        channel.skip_waiting()
        channel.offer(offered())
        with self.post_lock:
            self.chats_started.add(channel)
            channel.clear()
            self.post_banner(channel, self.banner_lines())
            self.post_status(channel, self.said_status)

    @staticmethod
    def post_banner(channel, lines):
        mine = Home.store().get("banner", channel.name) or {}
        for chat in channel.allowed:
            if mine.get(chat):
                channel.delete(chat, mine[chat])
            sent = channel.send_banner(chat, lines)
            channel.lasting(chat, [sent])
            mine[chat] = sent
        Home.store().put("banner", channel.name, mine)

    def hear(self, channel, message):
        self.handle(channel, message)
        self.renew_banner_when_changed()

    def handle(self, channel, message, asked=None):
        self.handled(channel, message, asked)
        self.left_if_gone(channel, message.chat)

    def heard(self, message):
        now = datetime.datetime.now()
        if self.feedback.proposes(message.chat) or message.text.split() in PROPOSAL_ANSWERS:
            self.episodes.heard_answer(message.chat)
        else:
            self.episodes.heard(message.chat, message.text, now)
        self.feedback.heard(message.chat, message.text, now, self.runs_a_routed_line(message.chat))

    @staticmethod
    def runs_a_routed_line(chat):
        return any(run["chat"] == chat and run.get("routed") for _, run in Instructions.unposted_runs())

    def handled(self, channel, message, asked):
        message = self.answered_in_words(channel, message)
        self.leave_if_left_by(channel, message)
        if asked is None:
            self.heard(message)
        answers_a_question = bool(self.questions.waiting(channel, message.chat))
        said = self.as_said(channel, self.with_words_wanted(channel, message))
        cancelled = said.text.split() == [CHAT_CANCEL] and bool(self.questions.waiting(channel, said.chat))
        if self.cancel_left_mode(channel, said) or cancelled:
            return
        if message.text.split()[:1] == [CHAT_APP_START]:
            channel.send(message.chat, welcome())
            return
        if message.text.split() == [CHAT_FRESH]:
            self.fresh(channel, message)
            return
        message = said
        if message.text.split() == [CHAT_LEAVE]:
            channel.send(message.chat, self.left(channel, message.chat))
            return
        if self.answered_inside(channel, message):
            return
        command = command_of(message.text)
        unknown = not command and unknown_command(message.text)
        if unknown:
            channel.send(message.chat, unknown)
            return
        already_answered_in_a_message = message.id and (
            command in ("confirm",) + EXIT_WORDS or exercise_switch(message.text)
        )
        if already_answered_in_a_message:
            channel.delete(message.chat, message.id)
        if self.settle(channel, message, command):
            return
        if asks_for_words(message.text):
            self.questions.ask(channel, message.chat, Question(wanted=command))
            channel.ask_for(message.chat, *words_asked(command))
            return
        if self.chose(channel, message, command):
            return
        if not command:
            if answers_a_question:
                self.talk.answering_question(message.chat)
            self.talk.answer(
                channel,
                message,
                self.running_now,
                ChatState(self, message.chat),
                on_shown=self.leave_offered(channel, message.chat),
                on_command=self.unless_mode_changed(channel, message),
            )
            return
        if command == "instruct" and asked is not None:
            self.instruct_routed(channel, message)
            return
        mode_before = self.inside.get(message.chat)
        self.exits.nonzero = self.exits.timed_out = False
        reply = self.answer(message, channel)
        if not reply:
            return
        if isinstance(message, RoutedMessage):
            self.routed_line_answered(message, reply)
        if self.exits.nonzero and (asked is not None or isinstance(message, RoutedMessage)):
            self.routed_line_failed(message.chat)
        if asked is not None:
            words = self.told(channel, message, reply, asked)
            sent = channel.send(message.chat, words)
            self.episode_told(message.chat, words)
        else:
            sent = channel.send(message.chat, reply)
            if kind_of(command_words(message.text)) == "glance":
                channel.glance(message.chat, message.id, [sent])
        if words := next_page_words(reply):
            channel.offer_next(message.chat, sent, words)
        self.offer_if_entered(channel, message.chat, sent, mode_before)

    def answered_in_words(self, channel, message):
        question = self.questions.waiting(channel, message.chat)
        if not question or question.wanted:
            return message
        words = " ".join(re.sub(r"[^\w\s]|_", "", message.text.lower()).split())
        command = CHAT_CONFIRM if words in CONFIRM_WORDS else CHAT_CANCEL if words in CANCEL_WORDS else None
        if command:
            return Message(message.chat, command, message.sender, message.id)
        if question.follows and not message.text.startswith("/"):
            return read_as(message, question.follows(message.text))
        return message

    def leave_if_left_by(self, channel, message):
        question = self.questions.waiting(channel, message.chat)
        if question and question.leaves and isinstance(message, NewRequest):
            self.questions.answered(channel, message.chat).leaves()

    def offer_if_entered(self, channel, chat, sent, mode_before):
        mode = self.inside.get(chat)
        if mode is not None and mode is not mode_before:
            mode.offer(self, channel, chat, sent)

    def left(self, channel, chat):
        if chat not in self.inside:
            return "📕 **Not inside a reading, the interview, a job or an instruction**"
        return self.leave_mode(channel, chat).left_line()

    def left_if_gone(self, channel, chat):
        mode = self.inside.get(chat)
        if mode and mode.gone(self.shelf):
            self.leave_mode(channel, chat)

    def leave_mode(self, channel, chat):
        mode = self.inside.pop(chat)
        channel.now_inside(chat, None)
        return mode

    def answered_inside(self, channel, message):
        if not self.taken_inside(channel, message):
            return False
        self.inside[message.chat].answer(self, channel, message)
        return True

    def taken_inside(self, channel, message):
        self.left_if_gone(channel, message.chat)
        return message.chat in self.inside and self.inside[message.chat].takes(message.text)

    def leave_offered(self, channel, chat):
        def offer(shown):
            mode = self.inside.get(chat)
            if mode:
                mode.offer_leave_on_answer(channel, chat, shown)

        return offer

    def fresh(self, channel, message):
        question = last_asked(message.chat)
        if not question:
            channel.send(message.chat, NO_QUESTION_YET)
            return
        asked = Message(message.chat, question, message.sender)
        self.talk.answer(
            channel,
            asked,
            self.running_now,
            ChatState(self, asked.chat),
            write=self.talk.asked_reply,
            on_command=self.unless_mode_changed(channel, asked),
        )

    def unless_mode_changed(self, channel, message, then=None):
        mode_asked = self.inside.get(message.chat)

        def run(line):
            if self.inside.get(message.chat) is mode_asked:
                (then or self.replied)(channel, message, line)

        return run

    def told(self, channel, message, reply, asked):
        kind = kind_of(command_words(message.text))
        if kind == "glance":
            return self.talk.told(channel, message.chat, asked, message.text, reply)
        if kind == "own" and not self.questions.waiting(channel, message.chat):
            return f"✅ {reply}"
        return reply

    def episode_told(self, chat, words):
        episode_id = (self.episodes.ids(chat) or [""])[-1]
        if not episode_id:
            return
        told_id, told_before = self.told_episodes.get(chat, ("", ""))
        reply = f"{told_before}\n{words}" if told_id == episode_id else words
        self.told_episodes[chat] = (episode_id, reply)
        Scratchpad.told(episode_id, reply)

    def chose(self, channel, message, command):
        pick = model_pick(message.text)
        if not pick:
            return False
        try:
            rows = Models.command_choices(pick.split()[-1])
        except SystemExit:
            return False
        names = [Models.row_name(row) for row in rows if styled_choice(row)[1].selectable]
        if not names or channel.choose(message.chat, model_asked(pick, rows), names) is None:
            return False
        self.questions.ask(channel, message.chat, Question(wanted=pick))
        return True

    def as_said(self, channel, message):
        matched = self.said_match(message.text, message.chat)
        said = matched.line if matched else ""
        answers_a_question = said != CHAT_CONFIRM and self.questions.waiting(channel, message.chat)
        if not said or answers_a_question or self.taken_inside(channel, message):
            return message
        self.feedback.routed(message.chat, message.text, said, matched.route, datetime.datetime.now())
        return RoutedMessage(message, said, matched.route)

    def routed_line_answered(self, message, reply):
        episode = answered_episode(
            message.heard,
            [reply],
            [message.text],
            message.route["id"],
            self.episodes.corrects(message.chat),
        )
        kept = Scratchpad.write(episode)
        self.episodes.kept(message.chat, kept["id"], message.heard.text, datetime.datetime.now())

    def routed_line_failed(self, chat):
        self.episodes.fail(chat)
        self.feedback.exited_nonzero(chat, datetime.datetime.now())

    def routed_instruction_ended(self, chat, route_line, worked, code):
        if worked:
            self.feedback.ran(chat, route_line, datetime.datetime.now())
        elif isinstance(code, int):
            self.feedback.instruction_failed(chat, route_line, datetime.datetime.now())

    def route_state(self, chat):
        return route_names(self.channels) | {
            "FOLDER": self.chat_folder(chat),
            "READING": self.reading_paths(chat),
        }

    def reading_paths(self, chat):
        mode = self.inside.get(chat)
        return mode.reading_paths(self.shelf) if mode else []

    def chat_folder(self, chat):
        mode = self.inside.get(chat)
        if isinstance(mode, InsideInstruction) and Instructions.get(mode.number):
            return Path(Instructions.working_folder(mode.number)).expanduser()
        return Path.cwd()

    def said_match(self, text, chat):
        matched = None if text.startswith("/") else confirmed_match(self.routes, text, self.route_state(chat))
        line = matched.line if matched else ""
        return matched if line.startswith("/") and line.split()[0] != INSTRUCT else None

    def with_words_wanted(self, channel, message):
        question = self.questions.waiting(channel, message.chat)
        if not question or not question.wanted:
            return message
        wanted = self.questions.answered(channel, message.chat).wanted
        if message.text.startswith("/") or self.is_new_request(message.text, message.chat):
            return message
        return Message(message.chat, f"/{wanted} {message.text}", message.sender, message.id)

    def is_new_request(self, text, chat):
        matched = self.said_match(text, chat)
        return bool(matched) and matched.line != CHAT_CONFIRM

    def replied(self, channel, message, line):
        if self.feedback.proposes(message.chat):
            self.propose_routed(channel, message, line)
            return
        self.run_routed(channel, message, line)

    def run_routed(self, channel, message, line):
        self.handle(channel, Message(message.chat, line, message.sender), message.text)

    def propose_routed(self, channel, message, line):
        held = self.talk.use_held_for(channel, message.chat, line)
        proposal = routed_proposal(line, held)
        shown = channel.send(message.chat, proposal)
        channel.offer_yes_no(message.chat, shown)
        self.questions.ask(
            channel,
            message.chat,
            Question(
                runs=lambda: self.routed_yes(channel, message, line, held, shown),
                cancels=lambda cancel: self.routed_cancelled(
                    channel, message.chat, held, shown, proposal, cancel
                ),
                amends=lambda said: self.routed_amend(channel, message, held, shown, proposal),
            ),
        )

    def routed_amend(self, channel, message, held, shown, proposal):
        self.routed_no(channel, message.chat, shown, proposal, Cancelled)
        self.talk.drop_use(held)
        self.talk.amend(message.chat, message.text, proposal)

    def routed_yes(self, channel, message, line, held, shown):
        channel.delete(message.chat, shown)
        if held:
            self.feedback.withdrawn(message.chat)
            held.with_learn = True
        else:
            self.feedback.answered(message.chat, True, datetime.datetime.now())
        self.run_routed(channel, message, line)

    def routed_no(self, channel, chat, shown, proposal, cancel):
        self.feedback.answered(chat, False, datetime.datetime.now())
        self.episodes.fail(chat)
        channel.show(chat, [shown], f"{proposal}\n{cancel.ROUTED_NOT_RUN}", done=True, bottom=False)

    def routed_cancelled(self, channel, chat, held, shown, proposal, cancel):
        self.routed_no(channel, chat, shown, proposal, cancel)
        if self.talk.drop_use(held):
            held.not_done()

    def cancel_left_mode(self, channel, said):
        mode_before = self.inside.get(said.chat)
        self.cancel_unless_confirmed(channel, said)
        return mode_before is not None and said.chat not in self.inside

    def cancel_unless_confirmed(self, channel, said):
        question = self.questions.waiting(channel, said.chat)
        if not question or question.naming or said.text.split() == [CHAT_CONFIRM]:
            return
        answered = self.questions.answered(channel, said.chat)
        if answered.amends and not said.text.startswith("/"):
            answered.amends(said)
        elif not self.cancels_quietly(said):
            answered.cancels(Cancelled)

    def cancels_quietly(self, said):
        return said.chat in self.inside and self.inside[said.chat].cancels_quietly(said.text)

    def settle(self, channel, message, command):
        confirm = command == "confirm" and len(message.text.split()) == 1
        question = self.questions.waiting(channel, message.chat)
        if question and question.naming:
            if confirm:
                channel.send(
                    message.chat, "⏳ The command is still being worked out: `/confirm` once it is shown."
                )
            return confirm
        question = self.questions.answered(channel, message.chat)
        if question and confirm:
            threading.Thread(target=self.settled, args=(channel, message.chat, question), daemon=True).start()
            return True
        return False

    def settled(self, channel, chat, question):
        question.runs()
        self.left_if_gone(channel, chat)

    def answer(self, message, channel):
        words = command_words(message.text)
        handler = self.handlers(channel, message, words).get(words[0])
        with channel.waiting(message.chat, f"Running /{' '.join(words)}"):
            return handler() if handler is not None else self.by_table(channel, message.chat, words)

    def by_table(self, channel, chat, words):
        kind = kind_of(words)
        if kind == "terminal":
            return self.terminal_kind(channel, chat, words)
        return self.run_listed(channel, chat, words, kind)

    def terminal_kind(self, channel, chat, words):
        here = channel in self.consoles
        if here and words[1] == "add" and typed_here():
            return self.added_and_started(channel, words[2:])
        if here and words[1] == "start":
            return self.listen_on(words[2:])
        if here and words[1] == "remove":
            return self.run_listed(channel, chat, words, "terminal")
        if words[1] == "add":
            return (
                "🖥 Channels are set up from the terminal: `tinker channel add` there "
                "(its token would land in the chat's history, and pairing needs the terminal)"
            )
        return f"🖥 `{' '.join(words[:2])}` asks in a terminal: `tinker {' '.join(words[:2])}` there"

    def added_and_started(self, console, options):
        from .chat.channels import Channels

        name = console.channel_added(options)
        if name is None:
            return ""
        Channels.keep(name, dict(Channels.settings()[name], enabled=True))
        return self.listen_on([name])

    def run_listed(self, channel, chat, words, kind):
        if deletes(words) and "--yes" not in words:
            return self.ask_first(channel, chat, words)
        if kind == "job":
            return self.start_task([(channel, chat)], words, self.root, " ".join(words))
        shown = self.tinker(words)
        return md(t"⚙️ **{' '.join(words)}**\n{shown:block}") + self.listen_once_enabled(channel, words)

    def listen_once_enabled(self, channel, words):
        from .chat.channels import Channels

        if channel not in self.consoles or words[:2] != ["channel", "enable"] or len(words) < 3:
            return ""
        name = words[2]
        listened = {listening.name for listening in self.channels}
        if name in listened or not Channels.settings().get(name, {}).get("enabled"):
            return ""
        return "\n" + self.listen_on([name])

    def controlled(self, channel, chat, words, on_jobs):
        if words[1:] or chat not in self.inside:
            return on_jobs()
        controlled = self.inside[chat].run_control(self, channel, chat, words[0])
        return on_jobs() if controlled is None else controlled

    def undo(self, channel, chat):
        undone = self.inside[chat].undo(self, channel, chat) if chat in self.inside else None
        return UNDO_OUTSIDE if undone is None else undone

    def handlers(self, channel, message, words):
        command = words[0]
        return {
            "task": lambda: self.new_task([(channel, message.chat)], words),
            "confirm": lambda: self.decide([(channel, message.chat)], command, words),
            "amend": lambda: self.decide([(channel, message.chat)], command, words),
            "rename": lambda: self.decide([(channel, message.chat)], command, words),
            "resume": lambda: self.controlled(
                channel, message.chat, words, lambda: self.resume([(channel, message.chat)], words)
            ),
            "stop": lambda: self.controlled(channel, message.chat, words, lambda: self.stop(words)),
            "pause": lambda: self.controlled(channel, message.chat, words, lambda: PAUSE_OUTSIDE),
            "undo": lambda: self.undo(channel, message.chat),
            "queue": lambda: self.queue(words),
            "research": lambda: self.research([(channel, message.chat)], words),
            "exercise": lambda: self.exercise(channel, message, words),
            "runs": lambda: self.report(command, words),
            "status": lambda: self.report(command, words),
            "help": lambda: help_text(words[1:2]),
            "history": lambda: history_text(words[1:2]),
            "run": lambda: self.run_app_apart(channel, message),
            "clear": lambda: self.clear(channel, message.chat, words),
            "read": lambda: self.read(channel, message.chat, words),
            "knowledge": lambda: self.knowledge(channel, message.chat, words),
            "memory": lambda: self.memory_or_dream(channel, message.chat, words),
            "dream": lambda: self.memory_or_dream(channel, message.chat, words),
            "interact": lambda: self.interviewed(channel, message.chat),
            "jobs": lambda: self.jobs(channel, message.chat, words),
            "instruct": lambda: self.instruct(channel, message),
            "instructions": lambda: self.instructions(channel, message.chat, words),
            **{word: lambda: self.ask_to_exit(channel, message.chat, command) for word in EXIT_WORDS},
            "reboot": lambda: self.reboot(),
        }

    def reboot(self):
        self.leaving = Rebooting()
        self.close_channels()

    def run_app_apart(self, channel, message):
        threading.Thread(
            target=self.run_app, args=(channel, message.chat, message.text.split(None, 1)[1:]), daemon=True
        ).start()

    def clear(self, channel, chat, words):
        if words[1:] in ([], ["chat"]):
            return self.clear_chat(channel, chat, "Chat cleared", " · `/history` shows any of them again")
        return self.by_table(channel, chat, words)

    def read(self, channel, chat, words):
        if words[1:2] in (["list"], ["show"]):
            return md(t"📚 **{' '.join(words)}**\n{self.tinker(words, env=self.inside_env(chat)):block}")
        sources = self.shelf.sources(words[1:])
        reply = self.by_table(channel, chat, words)
        if self.exits.timed_out:
            return reply
        return reply and reply + self.entered(channel, chat, sources)

    def inside_env(self, chat):
        return self.inside[chat].env() if chat in self.inside else {}

    def entered(self, channel, chat, sources):
        readings = self.shelf.entered(sources)
        if not readings:
            return ""
        return self.entered_mode(channel, chat, InsideReading(tuple(readings)))

    def open_interview(self):
        self.interviewed(self.consoles[0], ConsoleChannel.CHAT)

    def interviewed(self, channel, chat):
        mode = InsideInterview(self.interview)
        self.now_in(channel, chat, mode)
        self.take_turn(channel, chat, mode, lambda: self.interview.opened(chat), mode.opening)

    def turn_busy(self, chat):
        return chat in self.turning

    def take_turn(self, channel, chat, mode, work, shown):
        self.turning[chat] = mode
        self.apart(lambda: self.turned(channel, chat, mode, work, shown))

    def apart(self, work):
        threading.Thread(target=work, daemon=True).start()

    def turned(self, channel, chat, mode, work, shown):
        try:
            turn = work()
        except OllamaError as exc:
            turn = Turn(md(t"⚠️ **The model did not answer:** {first_words(exc)}"), over=True)
        finally:
            if self.turning.get(chat) is mode:
                del self.turning[chat]
        if self.inside.get(chat) is not mode:
            return
        if turn.over:
            channel.send(chat, turn.text)
            self.leave_mode(channel, chat)
        else:
            mode.offer(self, channel, chat, channel.send(chat, shown(turn.text)))

    def jobs(self, channel, chat, words):
        number = job_number(words[1]) if len(words) == 2 else None
        if number is None:
            listing = self.by_table(channel, chat, words)
            return listing if deletes(words) or not listing else listing + live_runs_lines()
        job = Jobs.get(number)
        if job is None:
            return md(t"⚙️ **No job #{number}** (`/jobs` lists them)")
        mode = InsideJob(number, job["title"])
        if mode.gone(self.shelf):
            return mode.shown_once()
        return self.entered_mode(channel, chat, mode)

    def instruct(self, channel, message):
        request = after_word(message)
        opened = ChatState(self, message.chat).opened()
        mode = self.entered_instruction(channel, request)
        shell = FirstInstructionShell(
            self.talk,
            self.questions,
            mode.number,
            self.episode_failer(message.chat),
            self.episode_ids(message.chat),
        )
        mode.propose_in(shell, self, channel, request, opened)

    def instruct_routed(self, channel, message):
        request = after_word(message)
        opened = ChatState(self, message.chat).opened()
        mode = self.entered_instruction(channel, request)

        def unrouted():
            self.feedback.refused(message.chat, datetime.datetime.now())
            channel.send(message.chat, self.left(channel, message.chat))

        failed = self.episode_failer(message.chat)
        episode_ids = self.episode_ids(message.chat)
        shell = RoutedInstructionShell(
            self.talk, self.questions, mode.number, failed, episode_ids, unrouted, message.text
        )
        mode.propose_in(shell, self, channel, request, opened)

    def episode_failer(self, chat):
        return lambda: self.episodes.fail(chat)

    def episode_ids(self, chat):
        return lambda: self.episodes.ids(chat)

    def entered_instruction(self, channel, request):
        entry = Instructions.add(request.text)
        mode = InsideInstruction(entry["number"], entry["title"])
        channel.send(request.chat, self.entered_mode(channel, request.chat, mode))
        return mode

    def instructions(self, channel, chat, words):
        number = job_number(words[1]) if len(words) == 2 else None
        if number is None:
            return instructions_page(int(words[1]) if words[1:2] and words[1].isdigit() else 1)
        entry = Instructions.get(number)
        if entry is None:
            return md(t"🛠 **No instruction #{number}** (`/instructions` lists them)")
        return self.entered_mode(channel, chat, InsideInstruction(number, entry["title"]))

    def entered_mode(self, channel, chat, mode):
        self.now_in(channel, chat, mode)
        return mode.entered_line(chat)

    def now_in(self, channel, chat, mode):
        self.inside[chat] = mode
        channel.now_inside(chat, mode)

    def knowledge(self, channel, chat, words):
        if words[1:] == ["graph"]:
            return self.knowledge_graph(channel, chat, words)
        return md(t"🧠 **{' '.join(words)}**\n{self.tinker(words):block}")

    def memory_or_dream(self, channel, chat, words):
        if words[1:] == ["graph"]:
            return self.memory_graph(channel, chat, words)
        return self.by_table(channel, chat, words)

    def research(self, audience, words):
        return (
            self.start_task(audience, words, self.root, " ".join(words))
            if len(words) > 1
            else USAGE["research"]
        )

    def exercise(self, channel, message, words):
        if len(words) < 2:
            return USAGE["exercise"]
        if words[1].lower() != "status":
            return self.start_exercise([(channel, message.chat)], words)

        def answer():
            sent = channel.send(message.chat, md(t"🏋️ **{' '.join(words)}**\n{self.tinker(words):block}"))
            channel.glance(message.chat, message.id, [sent])

        threading.Thread(target=answer, daemon=True).start()
        return None

    def stop_exercise(self):
        running_one = exercising_now()
        if not running_one:
            return "🤷 No exercise runs: `/resume #N` goes on with one (`/jobs stopped` lists them)"
        signal_task(running_one["pid"], JOB_STOP_SIGNAL)
        self.exercise_says("🛑 Stopping: its build saves itself first")
        return None

    def start_exercise(self, audience, words, title=None):
        log = projects_folder() / EXERCISE_FOLDER / "exercise.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        start = log.stat().st_size if log.exists() else 0
        try:
            with open(log, "a", encoding="utf-8") as output:
                process = tinker_process(
                    words, self.root, output, **{CHANNEL_REPORTS_ENV: "off", "NO_COLOR": "1"}
                )
        except OSError as exc:
            return md(t"⚠️ **Could not start it:** {exc}")
        self.follow_exercise(
            audience, process.pid, title or " ".join(words), process.wait, (log, start), anew=True
        )
        return None

    def adopt_exercise(self):
        exercise = exercising_now()
        lost = next((job for job in Jobs.lost() if job["command"] == "exercise"), None)
        audience = shown_in(self.channels, exercise_board())
        if exercise and not exercise["reports"]:
            self.follow_exercise(
                audience, exercise["pid"], exercise["title"], lambda: until_ended(exercise["pid"]), anew=True
            )
        elif not exercise and lost:
            self.start_exercise(audience, ["resume", f"#{lost['number']}"], lost["title"])

    def follow_exercise(self, audience, pid, title, ended, log=None, anew=False):
        sent = exercise_board()
        if anew:
            self.take_out(sent)
        if self.exercise_reporter is not None:
            self.exercise_reporter.ended = True
        reporter = self.exercise_reporter = Reporter(
            audience,
            title,
            pid=pid,
            sent=sent,
            on_step=lambda: (keep_exercise_board(sent), self.say_status()),
        )
        reporter.refresh()

        def follow():
            ended()
            went_to_another_exercise = reporter is not self.exercise_reporter
            if went_to_another_exercise:
                return
            printed = printed_since(*log) if log and reporter.tracked() is None else ""
            reporter.finish()
            if printed:
                reporter.say(md(t"⚠️ **{title}**\n{printed:block}"), done=True)
            keep_exercise_board(sent)
            if self.exercise_reporter is reporter:
                self.exercise_reporter = None
            self.say_status()

        threading.Thread(target=follow, daemon=True).start()

    def take_out(self, sent):
        for channel in self.channels:
            for (name, chat), ids in list(sent.items()):
                if name == channel.name:
                    for old in ids or []:
                        channel.delete(chat, old)
                    del sent[(name, chat)]

    def exercise_says(self, line):
        reporter = self.exercise_reporter
        if reporter is None:
            return
        with reporter.lock:
            reporter.progress.snapshot["latest"] = line
            reporter.send_at_bottom = True
            reporter.update()

    def knowledge_graph(self, channel, chat, words):
        return self.page_sent(channel, chat, words, Home.graph_page(), "🧠", "Tinker's memory")

    def memory_graph(self, channel, chat, words):
        return self.page_sent(
            channel, chat, words, Home.memory_page(), "💭", "Tinker's episodes and memories"
        )

    def page_sent(self, channel, chat, words, page, icon, title):
        before = Page(page).seen()
        shown = self.tinker(words)
        if not Page(page).changed_since(before):
            return md(t"{icon} **{' '.join(words)}**\n{shown:block}")
        channel.send_file(chat, page, md(t"{icon} **{title}**\n{shown}"))
        return None

    def new_task(self, audience, words):
        if len(words) < 2:
            return USAGE["task"]
        request = " ".join(words[1:])
        return self.start_task(audience, ["task", request], self.root, request)

    def decide(self, audience, command, words):
        waiting = self.waiting_plan
        if command == "rename":
            return self.rename(audience, waiting, words)
        name, rest = refs(words[1:])
        if command == "amend" and not rest:
            return USAGE["amend"]
        if waiting.asks_name(command, name):
            return self.ask_folder_name(audience, waiting)
        target = name or waiting.run
        if not target:
            return (
                "🤷 Nothing waits for confirmation: start a plan with `/task WHAT TO BUILD`, "
                "or a command line with `/instruct WHAT`"
            )
        mine = waiting.owns(target)
        folder, title = (waiting.folder, waiting.title) if mine else (self.root, f"@{target}")
        target = waiting.run if mine else target
        if command == "confirm":
            started = self.start_task(
                audience,
                ["resume", f"@{target}"],
                folder,
                title,
                "✅ **Confirmed:** building it",
                keep=waiting.plan if mine else "",
            )
        else:
            change = " ".join(rest)
            started = self.start_task(
                audience,
                ["amend", f"@{target}", change],
                folder,
                title,
                md(t"✏️ **Changing the plan:** {change}"),
            )
        return self.on_task(audience, waiting if mine else NoWaitingPlan(), started)

    def ask_folder_name(self, audience, waiting):
        self.waiting_plan = named = waiting.named()
        self.on_board(audience, named, named.asked())
        return None

    def on_task(self, audience, waiting, said):
        if said and waiting:
            self.on_board(audience, waiting, f"{waiting.asked()}\n\n{said}")
            return None
        return said

    def on_board(self, audience, waiting, text):
        board = self.messages_by_run.setdefault(waiting.run, {})
        for channel, chat in audience:
            board[(channel.name, chat)] = channel.show(chat, board.get((channel.name, chat)), text, done=True)
        self.say_status()

    def rename(self, audience, waiting, words):
        if len(words) != 2:
            return USAGE["rename"]
        if not waiting:
            return "🤷 No plan waits for confirmation, so no folder can be renamed (once built, it stays)."
        if self.busy():
            return self.on_task(audience, waiting, "⏳ A task is running: wait for it, or `/stop` it first.")
        why = self.rename_folder(waiting, words[1])
        if why is not None:
            return self.on_task(audience, waiting, md(t"⚠️ **Not renamed:** {why}"))
        waiting.renamed(words[1])
        return waiting.after_rename(self, audience, words[1])

    def renamed_in_place(self, audience, waiting, name):
        self.on_board(audience, waiting, f"{waiting.shown()}\n\n📁 **Renamed:** its folder is `{name}`")

    def build_renamed(self, audience, waiting, name):
        return self.on_task(
            audience,
            waiting,
            self.start_task(
                audience,
                waiting.resumed(),
                waiting.folder,
                waiting.title,
                f"✅ **Renamed** to `{name}`: building it",
                keep=waiting.plan,
            ),
        )

    def rename_folder(self, waiting, name):
        done = self.run_tinker(["rename", f"@{waiting.run}", name], 60)
        if done.returncode:
            return first_lines((done.stdout + done.stderr).strip(), 10).splitlines()[-1]
        return None

    def resume(self, audience, words):
        name, rest = refs(words[1:])
        if name and not rest:
            return self.start_task(audience, ["resume", f"@{name}"], self.root, f"resume @{name}")
        number = job_number(words[1]) if len(words) == 2 else None
        if len(words) > 2 or (len(words) == 2 and number is None):
            return USAGE["resume"]
        job, why = Jobs.resumable(number)
        if job is None:
            return md(t"🤷 {why.replace('tinker ', '')}")
        again = ["resume", f"#{job['number']}"]
        if job["command"] == "exercise":
            return self.start_exercise(audience, again, job["title"])
        return self.start_task(audience, again, self.root, job["title"])

    def stop(self, words):
        if len(words) > 1:
            number = job_number(words[1])
            return self.stop_job(number) if number is not None else USAGE["stop"]
        said = [self.stop_job(job["number"]) for job in Jobs.listed("running")]
        return "\n".join(line for line in said if line) or (None if said else "💤 No job is running.")

    def stop_job(self, number):
        job = Jobs.get(number)
        if job is None or number not in Queue.ordered():
            return f"🤷 Job #{number} is not in the queue (`/queue list` shows it)."
        if job["state"] == "queued":
            self.stop_with_its_held_use(job)
        elif self.busy() and job["pid"] == self.last_task.pid:
            self.stop_task()
        elif job["command"] == "exercise":
            return self.stop_exercise()
        else:
            self.stop_with_its_held_use(job)
        if job["command"] == "chat":
            return md(t"⏹ **Stopped #{number}**, the answer.")
        return md(t"⏹ **Stopping #{number}** {job['title']}: it is saved; `/resume #{number}` goes on later.")

    def queue(self, words):
        action = queue_action(words[1:])
        if action is None:
            return USAGE["queue"]
        if action == "list":
            return "\n".join(queue_lines())
        if action != "all":
            return self.stop_job(action)
        head = emptied_queue()
        said = ["🧹 Every waiting job is out of the queue."]
        if head is not None:
            said.append(self.stop_job(head))
        return "\n".join(line for line in said if line)

    def report(self, command, words):
        if command == "status" and len(words) == 1:
            return "\n\n".join([self.status()] + [run["text"] for run in self.running_now()])
        title = "📚 **Runs**" if command == "runs" else md(t"📊 **Status** {' '.join(words[1:2])}").rstrip()
        return f"{title}\n```\n{Markup.fenced(self.tinker([command] + words[1:2]))}\n```"

    def ask_to_exit(self, channel, chat, command):
        shown = channel.show(
            chat,
            None,
            "🛑 **Stop Tinker?** It cannot be started again from here.\n"
            "👉 `/confirm` to stop it · anything else keeps it",
            done=True,
        )
        self.wait_for_confirm(channel, chat, {"words": [command], "shown": shown})
        return None

    def ask_first(self, channel, chat, words):
        try:
            asks, preview = self.previewed(words)
        except PreviewFailed as failed:
            return md(t"⚙️ **{' '.join(words)}**\n{str(failed):block}")
        if not asks:
            return md(t"🤷 **{' '.join(words)}**\n{preview:block}")
        shown = channel.show(
            chat,
            None,
            md(
                t"🗑 **{' '.join(words)}**\n{preview:block}\n"
                t"👉 `/confirm` to delete it · anything else cancels it"
            ),
            done=True,
        )
        self.wait_for_confirm(channel, chat, {"words": words, "shown": shown})
        return None

    def wait_for_confirm(self, channel, chat, asking):
        self.questions.ask(
            channel,
            chat,
            Question(
                runs=lambda: self.delete(channel, chat, asking),
                cancels=lambda cancel: self.not_done(channel, chat, asking),
            ),
        )

    @staticmethod
    def not_done(channel, chat, asking):
        channel.show(
            chat, asking["shown"], f"🚫 _Not done:_ `{' '.join(asking['words'])}`", done=True, bottom=False
        )

    def delete(self, channel, chat, asking):
        if asking["words"][0] in EXIT_WORDS:
            self.stop_question = (channel, chat, asking["shown"])
            self.close_channels()
            return
        words = asking["words"] + ["--yes"]
        if kind_of(words) == "job":
            refused = self.start_task([(channel, chat)], words, self.root, " ".join(asking["words"]))
            if refused:
                channel.show(chat, asking["shown"], refused, done=True)
            return
        clears_history = words[0] == "clear" and "history" in words
        if clears_history:
            self.tinker(words)
            self.clear_chat(channel, chat, md(t"{' '.join(asking['words'])}: done, and the chat"))
            return
        channel.show(
            chat,
            asking["shown"],
            md(t"🗑 **{' '.join(asking['words'])}**\n{self.tinker(words):block}"),
            done=True,
        )

    def clear_all_chats(self):
        taken = sum(each.clear() for each in self.channels)
        self.wipe_consoles()
        return taken

    def wipe_consoles(self):
        self.note_shown_states()
        for console in self.consoles:
            console.wipe(self.shown_banner)

    def clear_chat(self, channel, chat, cleared, after=""):
        taken = channel.clear()
        if channel in self.consoles:
            return self.wipe_console_to_status(channel)
        sent = channel.send(chat, f"🧹 **{cleared}:** {taken} messages taken out{after}")
        channel.glance(chat, None, [sent], DONE_NOTE_KEPT_SECONDS)
        return None

    def wipe_console_to_status(self, console):
        self.wipe_consoles()
        if not self.terminal_follows_job():
            console.show(ConsoleChannel.CHAT, None, self.status(), done=True)
        self.keep_job_at_bottom()

    def run_app(self, channel, chat, said):
        name, args, stdin = app_request(said[0] if said else "")
        workdir, toolchain, refusal = self.runnable(name)
        if refusal:
            channel.show(chat, None, refusal, done=True)
            return
        title = workdir.name
        line = " ".join([toolchain.run] + [shlex.quote(arg) for arg in args])
        shown = channel.show(chat, None, md(t"▶️ **{title}** {line:code} …"))
        code, output = in_shell(Shell.LOGIN_SHELL, toolchain.shell(line), workdir, stdin)
        channel.show(chat, shown, self.app_ran(title, line, code, output, stdin), done=True)

    @staticmethod
    def runnable(name):
        project = built_project(name)
        if project is None:
            return (
                None,
                None,
                md(t"🤷 **No project @{name}:** `/runs` lists them")
                if name
                else "🤷 **No project is built yet:** `/task WHAT TO BUILD` builds one",
            )
        workdir = Path(project["workdir"])
        toolchain = Toolchain((saved(workdir, "spec", "plan", {}) or {}).get("toolchain"))
        if not toolchain.run:
            return (
                workdir,
                toolchain,
                md(t"🤷 **{workdir.name} has no run command:** it is not a program a person runs"),
            )
        return workdir, toolchain, ""

    @staticmethod
    def app_ran(title, line, code, output, stdin):
        fed = md(t"\n_input:_ `{stdin.strip()}`") if stdin else ""
        printed = (
            f"```\n{Markup.fenced(output[-CHAT_COMMAND_OUTPUT_SHOWN_CHARS:])}\n```"
            if output
            else "_(it printed nothing)_"
        )
        return md(
            t"{'✅' if code == 0 else '❌'} **{title}** {line:code} · _exit {code}_{fed:md}\n{printed:md}"
        )

    def start_task(self, audience, arguments, folder, title, phase=Tracker.STARTING, sent=None, keep=""):
        run = self.run_named(arguments)
        sent = sent if sent is not None else self.messages_by_run.get(run) if run else None
        with self.lock:
            self.task = {"arguments": arguments, "folder": folder, "title": title, "run": run}
            self.reporter = Reporter(
                audience,
                title,
                sent=sent,
                phase=phase,
                plan_on_top=keep,
                before=self.seconds_by_run.get(run, 0.0),
            )
            try:
                self.last_task = self.spawn(arguments)
            except OSError as exc:
                self.last_task = None
                return md(t"⚠️ **Could not start it:** {exc}")
            self.reporter.pid = self.last_task.pid
            self.say_status()
            with self.reporter.lock:
                self.reporter.update()
        if self.waiting_plan.moves_on(folder):
            self.waiting_plan = NoWaitingPlan()
        threading.Thread(
            target=self.follow, args=(self.last_task, self.reporter, self.task), daemon=True
        ).start()
        return None

    def run_named(self, arguments):
        name = refs(arguments[1:2])[0] if arguments[0] in ("resume", "amend") else ""
        return self.waiting_plan.run_for(name)

    def spawn(self, arguments):
        arguments = arguments + ["--confirm"] if arguments[0] in PLAN_CONFIRMING_COMMANDS else arguments
        return tinker_process(
            arguments, self.root, subprocess.PIPE, **{CHANNEL_REPORTS_ENV: "off"}, NO_COLOR="1"
        )

    def follow(self, process, reporter, task):
        looked = 0.0
        for line in process.stdout:
            if self.echo_to_terminal:
                sys.stdout.write(line)
            reporter.printed(line)
            if time.monotonic() - looked >= self.TRACKER_LOOK_SECONDS:
                looked = time.monotonic()
                self.learn(task, reporter, reporter.tracked())
        process.wait()
        self.ended(process, reporter, task)

    def learn(self, task, reporter, state):
        if not state:
            return
        if state.get("run"):
            task["run"] = state["run"]
            self.messages_by_run[task["run"]] = reporter.sent
        if state.get("folder"):
            task["folder"] = Path(state["folder"])
        if state.get("title"):
            task["title"] = state["title"]

    def ended(self, process, reporter, task):
        final = reporter.tracked()
        self.learn(task, reporter, final)
        if task["run"]:
            self.seconds_by_run[task["run"]] = reporter.progress.snapshot.get("before", 0.0) + (
                final or {}
            ).get("seconds", 0.0)
        reporter.finish(final)
        if task["run"] and reporter.progress.waiting():
            plan = reporter.progress.snapshot["waiting"]
            self.waiting_plan = WaitingPlan(
                task["run"],
                Path(task["folder"]),
                task["title"],
                reporter.progress.planned(plan),
                reporter.progress.time_taken(),
                plan.get("kind") == "project",
            )
        self.say_status()
        self.hand_on_held_use(task["arguments"])

    def stop_with_its_held_use(self, job):
        Jobs.stop(job)
        if held := self.talk.learn_use(learning_skill(job.get("arguments", []))):
            held.not_done()

    def hand_on_held_use(self, arguments):
        name = learning_skill(arguments)
        held = self.talk.learn_use(name) if name else None
        if not held:
            return
        if not Skills.get(name):
            held.not_done()
            return
        channel, message = held.channel, held.message
        self.talk.answer(
            channel,
            message,
            self.running_now,
            ChatState(self, message.chat),
            write=self.talk.skill_use(name),
            on_command=self.unless_mode_changed(channel, message, self.confirmed_use),
        )

    def confirmed_use(self, channel, message, line):
        if line.split()[0] == INSTRUCT:
            self.replied(channel, message, line)
            return
        self.run_routed(channel, message, line)
        self.feedback.used(message.chat, line, datetime.datetime.now())

    def stop_task(self):
        if not self.busy():
            return False
        try:
            os.killpg(self.last_task.pid, signal.SIGINT)
        except ProcessLookupError, PermissionError:
            return False
        return True

    def busy(self):
        return self.last_task is not None and self.last_task.poll() is None

    def running_now(self):
        ordered = Queue.ordered()
        jobs = [job for job in (Jobs.get(number) for number in ordered) if job and job["command"] != "chat"]
        return [self.running(job, job["number"] == ordered[0]) for job in jobs]

    def running(self, job, at_head):
        holding = {"holds": job["holds"]} if holds_the_memory(job) else {}
        return dict(self.shown(job, at_head), number=job["number"], **holding)

    def shown(self, job, at_head):
        if at_head and self.busy():
            progress = self.reporter.progress
            return {"title": progress.title, "brief": progress.brief(), "text": progress.text()}
        return described(dict({"title": job["title"]}, **(job.get("progress") or {})))

    def tinker(self, arguments, env=None):
        timeout = TINKER_RUN_SECONDS.get(arguments[0], TINKER_RUN_DEFAULT_SECONDS)
        try:
            done = self.run_tinker(arguments, timeout, env)
        except subprocess.TimeoutExpired:
            self.exits.nonzero = self.exits.timed_out = True
            return f"⏱ /{' '.join(arguments)} took over {timeout} s and was stopped"
        self.exits.nonzero = bool(done.returncode)
        self.exits.timed_out = False
        return shown_output(done.stdout + done.stderr)

    def previewed(self, arguments):
        done = self.run_tinker(arguments, 120)
        if done.returncode and not done.stdout.strip():
            raise PreviewFailed(shown_output(done.stderr))
        return bool(done.returncode), shown_output(done.stdout)

    def run_tinker(self, arguments, timeout, env=None):
        return subprocess.run(
            tinker_command() + arguments,
            cwd=self.root,
            text=True,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            env=tinker_environment(NO_COLOR="1", **(env or {})),
            timeout=timeout,
        )


class Exits(threading.local):
    nonzero = False
    timed_out = False


class ChatState:
    PIECES = ("channels", "model", "running", "waiting", "projects")
    USES = frozendict(
        channel=("channels",),
        model=("model",),
        stop=("running", "waiting"),
        jobs=("running", "waiting"),
        resume=("running", "waiting"),
        queue=("running", "waiting"),
        confirm=("waiting",),
        amend=("waiting",),
        rename=("waiting",),
    )

    def __init__(self, desk, chat):
        self.desk = desk
        self.chat = chat

    def everyday(self):
        return self.joined(("running", "waiting"))

    def for_commands(self, names):
        used = {piece for name in names for piece in self.pieces_of(name)}
        return self.joined([piece for piece in self.PIECES if piece in used] + ["opened"])

    def opened(self):
        mode = self.desk.inside.get(self.chat)
        return mode.opened(self.desk.shelf) if mode else ""

    def answered_from_readings(self, text):
        answer = self.desk.inside[self.chat].answered_from_readings(self.desk.shelf, text)
        return answer and FromReadings(answer)

    def pieces_of(self, name):
        command = BY_NAME.get(name)
        takes_a_project = command and any(
            "@PROJECT" in (argument.metavar or "") for argument in command.arguments
        )
        return self.USES.get(name, ()) + (("projects",) if takes_a_project else ())

    def joined(self, pieces):
        return "\n\n".join(text for text in (getattr(self, piece)() for piece in pieces) if text)

    def running(self):
        running = self.desk.running_now()
        return "Running now:\n" + "\n\n".join(run["text"] for run in running) if running else ""

    def waiting(self):
        plan = self.desk.waiting_plan.shown()
        return (
            f"A spec waits for the person (confirm builds it, amend WHAT changes it):\n{plan}" if plan else ""
        )

    def channels(self):
        from .chat.channels import Channels

        listened = {channel.name for channel in self.desk.channels}
        channels = [
            f"- {name} ({settings.get('kind', '?')}, {'enabled' if settings.get('enabled') else 'disabled'}): "
            + ("listening" if name in listened else "not listening")
            for name, settings in Channels.settings().items()
        ]
        return "Channels:\n" + "\n".join(channels) if channels else "Channels: none set up"

    def model(self):
        return f"Model in use: {Config.get('model') or 'none picked yet'}"

    def projects(self):
        entries = Runs.entries()
        lines = [
            f"@{entry.get('id', '?')} {Runs.short_folder(entry.get('workdir', ''))}: {Runs.task_of(entry)}"
            for entry in entries
        ]
        return "Known projects:\n" + "\n".join(lines) if lines else ""


class NoChatState:
    def everyday(self):
        return ""

    def for_commands(self, names):
        return ""

    def opened(self):
        return ""


NO_CHAT_STATE = NoChatState()


def shown_output(output):
    return first_lines(output.strip() or "(nothing)", 40)


def replied_commands(reply):
    lines = [line.strip().strip("`").strip() for line in reply.splitlines()]
    lines = [line for line in lines if line]
    if lines and all(line.startswith("/") and command_of(line) not in ("", "confirm") for line in lines):
        return [without_yes(line) for line in lines]
    return glance_in_sentence(reply)


def without_yes(line):
    return re.sub(r"\s+--yes(?=\s|$)", "", line)


class RoutedMessage(Message):
    def __init__(self, heard, line, route):
        super().__init__(heard.chat, line, heard.sender, heard.id)
        self.heard, self.route = heard, route


class NewRequest(Message):
    def __init__(self, heard):
        super().__init__(heard.chat, heard.text, heard.sender, heard.id)


FOLLOW_UP_COMMANDS = {"yes": CHAT_CONFIRM, "no": CHAT_CANCEL}


def read_as(message, word):
    if word == "new":
        return NewRequest(message)
    command = FOLLOW_UP_COMMANDS.get(word)
    return Message(message.chat, command, message.sender, message.id) if command else message


def answered_episode(message, reply, lines, route="", corrects=""):
    said = reply[0] if reply else ""
    failed = not said or said.startswith("⚠️")
    episode = {
        "chat": message.chat,
        "message": message.text,
        "reply": said,
        "route": route,
        "corrects": corrects,
    }
    routed = {"routed": lines} if lines else {}
    instruction = {"instruction": True} if isinstance(said, InstructionReply) else {}
    return dict(episode, **routed, **instruction, status=reply_status(said, failed))


def reply_status(said, failed):
    if failed:
        return "failed"
    return "remembered" if isinstance(said, Remembered) else "answered"


def confirmed_match(routes, text, known):
    matched = routes.match(text, known)
    return matched if matched and matched.route["status"] == "confirmed" else None


def routed_proposal(line, held=None):
    words = line.split()
    if words[:2] == ["/skill", "learn"] and len(words) > 2:
        return learn_proposal(line, held)
    used = used_form(words)
    if used:
        skill, form = used
        return proposal(proposed_name(skill.name, form.purpose), words[2:])
    command = command_of(line)
    return proposal(proposed_name(command, what_of(command)), words[1:])


def learn_proposal(line, held):
    name, *words = command_words(line)[2:]
    purpose = " ".join(takewhile(lambda word: word != LEARN_FILES, words))
    used = f", then use it: {held.message.text}" if held else ""
    shown = name if held and purpose == held.message.text else proposed_name(name, purpose)
    return f"I think you mean to learn {shown}{used}. Shall I?"


def used_form(words):
    used = words[:1] == ["/skill"] and words[1:2] and words[1] not in SKILL_ACTIONS
    return named_form(words[1]) if used else None


def named_form(name):
    skill_name, _, number = name.partition(":")
    skill = Skills.get(skill_name)
    form = skill.form(int(number) if number.isdigit() else 1) if skill else None
    return (skill, form) if form else None


def proposal(name, values):
    shown = f" ({' '.join(values)})" if values else ""
    return f"I think you mean {name}{shown}. Shall I?"


def proposed_name(name, what):
    return f"{name}: {what}" if what else name


def what_of(command):
    return BY_NAME[command].what if command in BY_NAME else ""


def command_with_what(line):
    what = what_of(command_of(line))
    return f"{line} — {what}" if what else line


SELF_VIEWS = {"dream self"}


def self_view_part(line):
    return Prompts.COMMAND_TELL_SELF if is_self_view(line) else ""


def is_self_view(line):
    return bool(command_of(line)) and " ".join(command_words(line)[:2]) in SELF_VIEWS


def asks_for_words(line):
    return command_of(line) in COMMANDS_ASKING_FOR_WORDS and len(line.split()) == 1


def quiet_line(line):
    return line == NO_ACTION or bool(command_of(line)) and kind_of(command_words(line)) == "glance"


def glance_in_sentence(reply):
    spans = [span.strip() for span in re.findall(r"`([^`\n]+)`", reply) if span.strip().startswith("/")]
    if len(spans) == 1 and command_of(spans[0]) and kind_of(command_words(spans[0])) == "glance":
        return spans
    return []


def seed_routes():
    phrases = said_phrases()
    return [
        *((" ".join(phrase), "/" + " ".join(phrase)) for phrase in sorted(phrases)),
        *left_out_name_seeds(phrases),
        *((mask(message, {}).pattern, line) for message, line in ROUTE_SEEDS),
    ]


def line_deletes(line):
    return deletes(line.lstrip("/").split())


def route_names(channels):
    return {
        "MODEL": list(Home.store().items("models")),
        "SKILL": [skill.name for skill in Skills.all()],
        "CHANNEL": [channel.name for channel in channels],
    }


def left_out_name_seeds(phrases):
    by_rest = {}
    for phrase in sorted(phrases):
        if phrase[1:] and phrase[1:] not in phrases:
            by_rest.setdefault(phrase[1:], []).append(phrase)
    return [
        (" ".join(rest), "/" + " ".join(named))
        for rest, (named, *others) in by_rest.items()
        if not others and not deletes(list(named))
    ]


def said_phrases():
    return {
        (command.name, *words)
        for command in COMMANDS
        if command.chat
        for synopsis, _ in command.rows
        for words in synopsis_phrases(synopsis.split()[1:])
    }


def synopsis_phrases(words):
    tokens = re.findall(r"\[|\]|\||[^\s\[\]|]+", " ".join(words))
    phrases, _ = alternatives_phrases(tokens, 0)
    return phrases


def alternatives_phrases(tokens, at):
    phrases, at = sequence_phrases(tokens, at)
    while at < len(tokens) and tokens[at] == "|":
        more, at = sequence_phrases(tokens, at + 1)
        phrases |= more
    return phrases, at


def sequence_phrases(tokens, at):
    phrases = {()}
    while at < len(tokens) and tokens[at] not in ("|", "]"):
        item, at = item_phrases(tokens, at)
        phrases = {phrase + more for phrase in phrases for more in item}
    return phrases, at


def item_phrases(tokens, at):
    token = tokens[at]
    if token == "[":
        inside, at = alternatives_phrases(tokens, at + 1)
        return {()} | inside, at + 1
    if token.startswith("--"):
        return {()}, at + 1
    return ({(token,)} if re.fullmatch(r"[a-z]+", token) else set()), at + 1


def unknown_command(text):
    word = text.split()[0].partition("@")[0] if text.startswith("/") else ""
    is_a_path = "/" in word[1:]
    return f"❓ No command {word}: /help lists them" if len(word) > 1 and not is_a_path else ""


def held_by_another(channel):
    return f"{channel.name} is listened to by another Tinker (process {channel.holder().get('pid', '?')})"


def offered():
    return [MenuEntry(command.name, command.what) for command in COMMANDS if command.chat]


def words_asked(command):
    found = BY_NAME[command]
    needed = found.synopsis.split(None, 1)[1]
    example = found.example.split(None, 1)[1] if " " in found.example else ""
    question = md(t"✍️ **/{command}** · {found.what}\nSend {needed:code} now")
    return WordsAsked(question + (md(t", e.g. {example:code}") if example else ""), example or needed)


def model_asked(pick, rows):
    current = Config.get("model")
    asked = md(t"🧠 **/{pick}** · choose a model") + (md(t" (in use: {current})") if current else "")
    listed = Markup.fenced("\n".join(Models.label(row) for row in rows))
    return "\n".join([asked, *(md(t"{line}") for line in Models.shown_recipe()), f"```\n{listed}\n```"])


def instructions_page(page):
    entries, pages = Instructions.listed(page)
    if not entries:
        return "🛠 **No instructions yet** (`/instruct WHAT` makes one)"
    lines = [f"#{entry['number']} {entry['title']} {last_run_state(entry)}" for entry in entries]
    more = [next_page_line(page, pages, f"instructions {page + 1}")] if page < pages else []
    return "\n".join([md(t"🛠 **Instructions**\n{chr(10).join(lines):block}"), *more])


def live_runs_lines():
    live = Instructions.live()
    if not live:
        return ""
    lines = [f"#{entry['number']} {entry['title']} {live_run_state(entry)}" for entry in live]
    return "\n" + md(t"🛠 **Live runs**\n{chr(10).join(lines):block}")


def live_run_state(entry):
    run_folder = entry["runs"][-1]["folder"]
    return f"{last_run_state(entry)} {human_duration(Run.seconds_since_began(run_folder))}"


def last_run_state(entry):
    if not entry["runs"]:
        return "new"
    run_folder = entry["runs"][-1]["folder"]
    end = Run.ended(run_folder)
    if end is None:
        return "paused" if Run.is_paused(run_folder) else "running"
    return end.code if end.code in ("unknown", "stopped") else f"exit {end.code}"


def after_word(message):
    return Message(message.chat, message.text.split(None, 1)[1], message.sender)


def app_request(given):
    words, _, fed = given.partition("<<<")
    stdin = fed.strip() + "\n" if "<<<" in given else None
    try:
        words = shlex.split(words)
    except ValueError:
        words = words.split()
    name, args = refs(words)
    return AppRequest(name, args, stdin)


def welcome():
    return START_WELCOME


def thread_episodes(chat, now):
    since = now - datetime.timedelta(minutes=THREAD_MINUTES)
    said = [
        episode for episode in asked_in(chat) if datetime.datetime.fromisoformat(episode["time"]) >= since
    ]
    return said[-THREAD_TURNS:]


def last_asked(chat):
    said = asked_in(chat)
    return said[-1]["message"] if said else None


def asked_in(chat):
    return sorted(
        (
            episode
            for episode in Home.store().items(Scratchpad.EPISODES).values()
            if episode["chat"] == chat and "message" in episode
        ),
        key=written_order,
    )


def written_order(episode):
    return episode["time"], int(episode["id"].removeprefix("e"))


def thread_line(episode):
    if episode["dreamt"] and episode.get("gist"):
        line = episode["gist"]
    else:
        line = f"{episode['message']} → {' '.join(thread_reply(episode).split())}"
    return line[:EPISODE_GIST_CHARS]


def thread_part(lines):
    if not lines:
        return ""
    return f"\n\n{Part(Prompts.EARLIER, Part.bullets(lines)).render()}"


class NoFeedback:
    def routed(self, chat, text, line, route, now):
        pass


class NoEpisodes:
    def kept(self, chat, episode_id, text, now, memory_id=""):
        pass

    def corrects(self, chat):
        return ""


class Talk:
    def __init__(
        self,
        commands,
        pausing_jobs=contextlib.nullcontext,
        routes=None,
        known=lambda chat: {},
        feedback=None,
        episodes=None,
    ):
        self.commands, self.turn = commands, threading.Lock()
        self.pausing_jobs = pausing_jobs
        self.routes, self.known, self.used_routes = routes or NoRoutes(), known, {}
        self.feedback = feedback or NoFeedback()
        self.episodes = episodes or NoEpisodes()
        self.amending, self.amended_texts = {}, {}
        self.answering_chats = set()
        self.held_uses = {}

    def amend(self, chat, original, proposal):
        self.amending[chat] = (original, proposal)

    def answering_question(self, chat):
        self.answering_chats.add(chat)

    def answer(
        self,
        channel,
        message,
        now,
        state=NO_CHAT_STATE,
        write=None,
        on_shown=None,
        on_command=None,
        keep=None,
    ):
        threading.Thread(
            target=self.answering,
            args=(channel, message, now, state, write or self.reply, on_shown, on_command, keep),
            daemon=True,
        ).start()

    def answering(self, channel, message, now, state, write_reply, on_shown, on_command, keep=None):
        running, written, reply = now(), threading.Event(), []
        asked = (channel, message, state, CHAT_MAX_REPLY_TOKENS)
        threading.Thread(target=self.write, args=(write_reply, asked, reply, written), daemon=True).start()
        note = self.busy_until(written, running, now, channel, message.chat)
        lines = replied_commands(reply[0]) if on_command and reply else []
        route = self.used_routes.pop(id(message), None)
        learned_text = self.amended_texts.pop(id(message), message.text)
        if not (reply and isinstance(reply[0], Cut)):
            if keeps_episode(reply):
                (keep or self.keep_episode)(message, reply, lines, route)
            if on_command and len(lines) <= 1 and reply_teaches(reply):
                line = lines[0] if lines else NO_ACTION
                self.feedback.routed(message.chat, learned_text, line, route, datetime.datetime.now())
        if lines:
            for shown in note or []:
                channel.delete(message.chat, shown)
            for line in lines:
                on_command(line)
            return
        note = channel.show(
            message.chat, note, reply[0] if reply else "⚠️ **The model did not answer.**", done=True
        )
        if reply and isinstance(reply[0], Remembered) and note:
            channel.offer_fresh(message.chat, note[-1])
        if on_shown:
            on_shown(note)

    def keep_episode(self, message, reply, lines, route):
        corrects = self.episodes.corrects(message.chat)
        kept = Scratchpad.write(
            answered_episode(message, reply, lines, route["id"] if route else "", corrects)
        )
        self.episodes.kept(
            message.chat, kept["id"], message.text, datetime.datetime.now(), answered_from(reply)
        )

    def write(self, write_reply, asked, reply, written):
        try:
            with self.turn, self.pausing_jobs():
                reply.append(write_reply(*asked))
        finally:
            written.set()

    def busy_until(self, written, running, now, channel, chat):
        note = None
        if running or not written.wait(MODEL_BUSY_NOTE_AFTER_SECONDS):
            note = channel.show(chat, None, self.busy_note(running))
            while not written.wait(MODEL_BUSY_NOTE_EDIT_SECONDS):
                note = channel.show(chat, note, self.busy_note(now()))
        return note

    @staticmethod
    def busy_note(running):
        if not running:
            lines = [
                "⏳ **Getting ready to answer** (the AI model is loading, or finishing something). "
                "I'll answer here in a moment."
            ]
        elif running[0].get("holds"):
            holder = running[0]
            lines = [
                f"⏳ Waiting for **{holder['holds']}** (#{holder['number']}), which needs the memory; "
                "I'll answer when it's done."
            ]
        else:
            lines = [
                "⏸ **Pausing** " + "; ".join(run["brief"] for run in running) + " to answer you.",
                "It goes on once you have your answer.",
            ]
        return "\n".join(lines)

    def reply(self, channel, message, state=NO_CHAT_STATE, tokens=CHAT_MAX_REPLY_TOKENS):
        remembered = Models.quick() and not state.opened() and remembered_answer(message.text)
        if remembered:
            self.amending.pop(message.chat, None)
            self.answering_chats.discard(message.chat)
            return remembered
        return self.asked_reply(channel, message, state, tokens)

    def asked_reply(self, channel, message, state=NO_CHAT_STATE, tokens=CHAT_MAX_REPLY_TOKENS):
        return self.modeled_reply(channel, message, state, tokens, self.routed_reply)

    def modeled_reply(self, channel, message, state, tokens, replying):
        if not Models.quick():
            return (
                "⚠️ **No model is in use yet**, so I cannot chat: `tinker model NAME` picks "
                f"one. These still work:\n{self.commands}"
            )
        memories = Memories(Retriever(Embeddings.configured()))
        episodes = thread_episodes(message.chat, datetime.datetime.now())
        thread = thread_part(
            [thread_line(episode) for episode in unanswered(memories, message.text, episodes)]
        )
        asked = [{"role": "user", "content": message.text}]
        try:
            text = replying(channel, message, asked, memories, state, thread, tokens)
        except OllamaError as exc:
            return Unanswered(md(t"⚠️ **The model did not answer:** {first_words(exc)}"))
        return text or "_(no answer)_"

    def routed_reply(self, channel, message, asked, memories, state, thread, tokens):
        asked, line = self.learned_route(message, asked)
        if line:
            return self.learned_reply(channel, message, asked, memories, state, thread, tokens, line)
        return self.modeled_route_reply(channel, message, asked, memories, state, thread, tokens)

    def learned_route(self, message, asked):
        answering = message.chat in self.answering_chats
        self.answering_chats.discard(message.chat)
        if amended := self.amending.pop(message.chat, None):
            self.amended_texts[id(message)] = amended[0]
            return amend_turns(*amended) + asked, None
        if answering:
            return asked, None
        matched = self.routes.match(message.text, self.known(message.chat))
        if not matched:
            return asked, None
        self.used_routes[id(message)] = matched.route
        return asked, matched.line

    def learned_reply(self, channel, message, asked, memories, state, thread, tokens, line):
        if line == NO_ACTION:
            return self.unrouted(channel, message, asked, memories, state, thread, tokens)
        if line.split()[0] == INSTRUCT:
            return instruct_line(message)
        return line

    def modeled_route_reply(self, channel, message, asked, memories, state, thread, tokens):
        text = self.routed(channel, message, asked, state)
        names = named_commands(text)
        if not names:
            return self.unrouted(channel, message, asked, memories, state, thread, tokens)
        if {"instruct", "skill"} <= {routed_name(name) for name in names}:
            skills = [name for name in names if routed_name(name) == "skill"]
            return self.skill_before_use(channel, message, asked, skills, state, thread, tokens)
        if "instruct" in names:
            return instruct_line(message)
        if any(takes_words(name) for name in names):
            filled = self.filled(channel, message, asked, names, state, thread, tokens)
            learn = stored_skill_learn(filled)
            if learn:
                return self.learn_and_use_plan(channel, message, learn)
            return self.resolved(channel, message, routed_lines(filled, names)) or slashed_lines(text)
        return "\n".join(f"/{name}" for name in names)

    def skill_before_use(self, channel, message, asked, skills, state, thread, tokens):
        filled = self.filled(channel, message, asked, skills, state, thread, tokens)
        lines = routed_lines(filled, skills)
        if not lines:
            return instruct_line(message)
        return self.learn_and_use_plan(channel, message, lines)

    def learn_and_use_plan(self, channel, message, lines):
        for name in learned_names(lines)[:1]:
            self.hold_use(channel, message, name)
        readings = self.readings(message)
        learning = learning_for_use(without_learned_uses(lines), message, readings)
        return self.resolved(channel, message, learning)

    def readings(self, message):
        return self.known(message.chat).get("READING", [])

    def resolved(self, channel, message, lines):
        readings = self.readings(message)
        return "\n".join(self.resolved_line(channel, message, line, readings) for line in lines.splitlines())

    def resolved_line(self, channel, message, line, readings):
        bare = bare_line(line)
        if holds_a_placeholder(bare):
            return f"/{command_of(bare)}"
        name = skill_named(bare)
        if name and Skills.get(name) is None and SkillLearner.findable(name):
            self.hold_use(channel, message, name)
            return learn_for_use_line(name, message, readings)
        for learned in learned_names(bare):
            if Skills.get(learned) is not None:
                self.hold_use(channel, message, learned)
        return learn_carrying_files(line, readings)

    def hold_use(self, channel, message, name):
        held = HeldUse(channel, message, name)
        replaced = self.held_uses.get(held.key)
        if replaced and replaced.holds(message, name):
            return
        if replaced:
            replaced.not_done()
        self.held_uses[held.key] = held

    def held_use(self, channel, chat):
        return self.held_uses.get((channel.name, chat))

    def use_held_for(self, channel, chat, line):
        held = self.held_use(channel, chat)
        return held if held and not held.with_learn and held.name in learned_names(line) else None

    def drop_use(self, held):
        if held and self.held_uses.get(held.key) is held:
            del self.held_uses[held.key]
            return True
        return False

    def learn_use(self, name):
        learning = [held for held in self.held_uses.values() if held.with_learn and held.name == name]
        return learning[0] if learning and self.drop_use(learning[0]) else None

    def skill_use(self, name):
        def write(channel, message, state=NO_CHAT_STATE, tokens=CHAT_MAX_REPLY_TOKENS):
            return self.modeled_reply(
                channel, message, state, tokens, lambda *asked: self.skill_used(name, *asked)
            )

        return write

    def skill_used(self, name, channel, message, asked, memories, state, thread, tokens):
        filled = self.filled(channel, message, asked, [f"skill {name}"], state, thread, tokens)
        uses = [line for line in filled.splitlines() if bare_line(line).split()[:2] == ["/skill", name]]
        return "\n".join(uses) or instruct_line(message)

    def unrouted(self, channel, message, asked, memories, state, thread, tokens):
        if state.opened():
            return state.answered_from_readings(message.text)
        return self.answered(channel, message, asked, memories, state, thread, tokens)

    def routed(self, channel, message, asked, state):
        opened = state.opened()
        route = Prompts.CHAT_ROUTE_READING_SYSTEM if opened else Prompts.CHAT_ROUTE_SYSTEM
        system = route.format(index=chat_index()) + state_part(opened)
        return (
            self.ask(channel, message.chat, [system_turn(system)] + asked, CHAT_ROUTE_TOKENS, "off", 0) or ""
        )

    def answered(self, channel, message, asked, memories, state, thread, tokens, prompt=Prompts.CHAT_SYSTEM):
        recalled = unanswered(memories, message.text, memories.recall(message.text))
        level = unreviewed_level(message.text)
        system = (
            prompt.format(style=channel.STYLE, state=state_part(state.everyday()))
            + traits_part(message.text)
            + remembered_part(recalled)
            + thread
        )
        return self.ask(channel, message.chat, [system_turn(system)] + asked, tokens, level)

    def filled(self, channel, message, asked, names, state, thread, tokens):
        system = (
            Prompts.CHAT_FILL_SYSTEM.format(
                commands=command_details(names), state=state_part(state.for_commands(names))
            )
            + traits_part(message.text)
            + thread
        )
        return self.ask(channel, message.chat, [system_turn(system)] + asked, tokens, "off", 0)

    def told(self, channel, chat, asked, line, output):
        try:
            told = self.tell(channel, chat, asked, line, "", output, "low")
        except OllamaError:
            return output
        return told or output

    def tell(self, channel, chat, asked, line, exit_line, output, level):
        return self.ask(
            channel,
            chat,
            [
                {
                    "role": "system",
                    "content": Prompts.COMMAND_TELL_SYSTEM.format(style=channel.STYLE)
                    + self_view_part(line)
                    + traits_part(asked),
                },
                {
                    "role": "user",
                    "content": f"They asked: {asked}\nCommand: {command_with_what(line)}\n"
                    f"{exit_line}Output:\n{tail_from_a_line_start(output)}",
                },
            ],
            CHAT_MAX_REPLY_TOKENS,
            level,
        )

    def ask(self, channel, chat, messages, tokens, level, temperature=None):
        done = threading.Event()
        threading.Thread(target=keep_typing, args=(channel, chat, done), daemon=True).start()
        try:
            return answer_or_stop(lambda: self.thought_reply(messages, tokens, level, temperature))
        finally:
            done.set()

    @staticmethod
    def thought_reply(messages, tokens, level, temperature=None):
        if level == "off":
            return Models.quick_reply(messages, tokens, level, temperature)
        reply = Models.quick_reply(messages, tokens + CHAT_THINK_TOKENS, level, temperature)
        if isinstance(reply, Cut) and not reply:
            return Models.quick_reply(messages, tokens, "off", temperature)
        return reply

    def warm(self):
        threading.Thread(target=self.load, daemon=True).start()

    def load(self):
        if Models.quick():
            try:
                Models.quick_reply([{"role": "user", "content": "hi"}], 1)
            except OllamaError as exc:
                say.warn(f"The model did not load for chat: {first_words(exc)}")


def tail_from_a_line_start(output):
    if len(output) <= CHAT_COMMAND_OUTPUT_READ_CHARS:
        return output
    tail = output[-CHAT_COMMAND_OUTPUT_READ_CHARS:]
    boundary = "\n" if "\n" in tail else " "
    if output[-CHAT_COMMAND_OUTPUT_READ_CHARS - 1] in {"\n", boundary}:
        return tail
    _, found, rest = tail.partition(boundary)
    return rest if found else tail


class Questions:
    def __init__(self):
        self.by_chat = {}

    def ask(self, channel, chat, question):
        if waiting := self.by_chat.get((channel.name, chat)):
            waiting.cancels(Replaced)
        self.by_chat[(channel.name, chat)] = question
        Home.question_waiting().touch()

    def waiting(self, channel, chat):
        return self.by_chat.get((channel.name, chat))

    def answered(self, channel, chat):
        question = self.by_chat.pop((channel.name, chat), None)
        if not self.by_chat:
            Home.question_waiting().unlink(missing_ok=True)
        return question


def shown_in(channels, board):
    return [(channel, chat) for channel in channels for name, chat in board if name == channel.name]


def help_text(words=()):
    try:
        done = subprocess.run(
            tinker_command() + ["help", *words],
            text=True,
            capture_output=True,
            timeout=30,
            stdin=subprocess.DEVNULL,
            env=tinker_environment(NO_COLOR="1", TINKER_FORMAT="markup"),
        )
    except OSError, subprocess.SubprocessError:
        return "❓ `/help` lists what you can send"
    shown = (done.stdout + done.stderr).strip()
    return shown if not words else md(t"❓ **help {' '.join(words)}**\n{shown:block}")


def history_text(words=()):
    word = words[0] if words else ""
    if word.startswith("#"):
        return history_thing(word)
    page = int(word) if word.isdigit() and int(word) > 0 else 1
    things, pages = Ledger.page(page)
    page = min(page, pages)
    if not things:
        return "📜 **History:** nothing shown in the chats yet"
    lines = [f"📜 **History** · page {page} of {pages}"]
    for thing in things:
        asked = md(t" · _you: {first_words(thing['asked'], 40)}_") if thing.get("asked") else ""
        lines.append(
            md(t"`#{thing['number']}` {thing['time'][5:]} · {entry_headline(thing['text'])}") + asked
        )
    older = [next_page_line(page, pages, f"history {page + 1}")] if page < pages else []
    return "\n".join(lines + ["👉 `/history #N` shows one again"] + older)


def history_thing(word):
    thing = Ledger.thing(word[1:]) if word[1:].isdigit() else None
    if thing is None:
        return md(t"🤷 **No {word} in the history:** `/history` lists what it keeps")
    asked = md(t"💬 _you:_ {thing['asked']}\n") if thing.get("asked") else ""
    return md(t"📜 **#{thing['number']}** · {thing['time']}\n") + asked + "\n" + thing["text"]


def entry_headline(text):
    lines = [line for line in Markup.plain(text).splitlines() if line.strip()]
    return first_words(lines[0] if lines else "", 60)


def commands_brief():
    return "\n".join(re.findall(r"^- `[^`]+`.*$", help_text(), re.MULTILINE)) or "help"


def chat_index():
    chat_commands = [command for command in COMMANDS if command.name and command.chat]
    lines = []
    for group in GROUPS:
        purposes = [
            f"/{command.name} — {command.what}" for command in chat_commands if command.group == group
        ]
        lines += [f"{group}:", *purposes] if purposes else []
    skills = [f"/skill {skill.name} — {skill.purposes()}" for skill in Skills.all()]
    return "\n".join([*lines, LEARN_A_TOOL, *skills])


LEARN_A_TOOL = (
    "/skill learn NAME PURPOSE — learn a tool on this computer that is not a skill below, to use it"
)


def command_details(names):
    return "\n".join(line for name in names for line in details_of(name))


def details_of(name):
    if name in BY_NAME:
        return [f"- `/{synopsis}` {what}" for synopsis, what in BY_NAME[name].rows]
    skill = learned_skill(name)
    return skill_details(skill) if skill else []


def skill_details(skill):
    return [line for number, form in enumerate(skill.forms, 1) for line in form_details(skill, number, form)]


def form_details(skill, number, form):
    slots = ", ".join(f"{slot['name']} (e.g. {slot['sample']})" for slot in form.slots)
    samples = (shlex.quote(slot["sample"]) for slot in form.slots)
    sample_use = " ".join(["/skill", f"{skill.name}:{number}", *samples])
    return [
        f"- `{sample_use}` {form.purpose}",
        f"  template: {form.template}",
        f"  slots: {slots or 'none'}",
    ]


def learned_skill(name):
    words = name.split()
    return Skills.get(words[1]) if len(words) == 2 and words[0] == "skill" else None


def named_commands(reply):
    lines = read_route_lines([line for line in map(bare_line, reply.splitlines()) if line])
    names = [line_name(part) for line in lines for part in named_parts(line.removeprefix("/"))]
    return names if names and all(names) else []


def read_route_lines(lines):
    if lines and is_command_line(lines[0]):
        return list(takewhile(is_command_line, lines))
    return [line for line in lines if is_command_line(line)][-1:]


def is_command_line(line):
    return line.startswith("/") or bool(line_name(line))


def named_parts(line):
    words = line.split()
    starts = [0, *(at for at, word in enumerate(words) if at and is_further_name(word))]
    ends = [*starts[1:], len(words)]
    return [" ".join(words[start:end]).removeprefix("/") for start, end in zip(starts, ends)]


def is_further_name(word):
    return word.startswith("/") and names_a_chat_command(word.removeprefix("/"))


def routed_lines(reply, names):
    return "\n".join(line for line in reply.splitlines() if is_routed(line, names)).strip()


def stored_skill_learn(reply):
    learns = routed_lines(reply, ["skill"]).splitlines()
    return next((line for line in learns if learns_a_stored_skill(line)), "")


def learns_a_stored_skill(line):
    return any(Skills.get(name) is not None for name in learned_names(line))


def slashed_lines(reply):
    bare = (bare_line(line) for line in reply.splitlines())
    return "\n".join(f"/{line.removeprefix('/')}" for line in bare if line)


def is_routed(line, names):
    bare = bare_line(line)
    routed = {routed_name(name) for name in names}
    return (
        bare.startswith("/")
        and bool(command_of(bare))
        and routed_name(line_name(bare.removeprefix("/"))) in routed
    )


def routed_name(name):
    return "skill" if learned_skill(name) else name


def holds_a_placeholder(line):
    words = (word.strip("\"'").lstrip("@#") for word in line.split()[1:])
    return bool(SYNOPSIS_PART_RE.search(line)) or any(
        word in placeholders(command_of(line)) for word in words
    )


def placeholders(command):
    found = BY_NAME.get(command)
    synopses = [found.synopsis, *(synopsis for synopsis, what in found.rows)] if found else []
    return {word for synopsis in synopses for word in PLACEHOLDER_RE.findall(synopsis)}


def skill_named(line):
    words = line.removeprefix("/").split()
    named = command_of(line) == "skill" and len(words) > 1 and words[1] not in SKILL_ACTIONS
    return words[1].partition(":")[0] if named else ""


def instruct_line(message):
    return f"/instruct {message.text}"


def learned_names(lines):
    learns = (bare_line(line).split() for line in lines.splitlines())
    return [words[2] for words in learns if words[1:2] == ["learn"] and len(words) > 2]


def without_learned_uses(lines):
    learned = set(learned_names(lines))
    return "\n".join(line for line in lines.splitlines() if skill_named(bare_line(line)) not in learned)


def learning_for_use(lines, message, readings):
    return "\n".join(learn_with_purpose(line, message, readings) for line in lines.splitlines())


def learn_with_purpose(line, message, readings):
    words = bare_line(line).split()
    if words[1:2] == ["learn"] and len(words) == 3:
        return learn_for_use_line(words[2], message, readings)
    return learn_carrying_files(line, readings)


def learn_carrying_files(line, readings):
    words = bare_line(line).split()
    learns = words[1:2] == ["learn"] and len(words) > 3 and LEARN_FILES not in words
    return learn_line_with_files(line, readings) if learns else line


def learn_line_with_files(line, readings):
    return " ".join([bare_line(line), shlex.join(files_words(readings))]) if readings else line


def learn_for_use_line(name, message, readings):
    return shlex.join(["/skill", "learn", name, message.text, *files_words(readings)])


def files_words(readings):
    return [LEARN_FILES, *readings] if readings else []


def learning_skill(arguments):
    return arguments[2] if arguments[:2] == ["skill", "learn"] and len(arguments) > 2 else ""


def not_done(channel, message):
    channel.send(message.chat, md(t"⚠️ **Not done:** {message.text}"))


class HeldUse:
    def __init__(self, channel, message, name):
        self.channel, self.message, self.name = channel, message, name
        self.with_learn = False

    @property
    def key(self):
        return (self.channel.name, self.message.chat)

    def holds(self, message, name):
        return (self.message, self.name) == (message, name)

    def not_done(self):
        not_done(self.channel, self.message)


def amend_turns(original, proposal):
    return [{"role": "user", "content": original}, {"role": "assistant", "content": proposal}]


def bare_line(line):
    return line.strip().strip("`").strip()


def line_name(line):
    words = line.split()
    leading = (" ".join(words[:count]) for count in range(len(words), 0, -1))
    return next((name for name in leading if names_a_chat_command(name)), "")


def names_a_chat_command(name):
    command = BY_NAME.get(name)
    return bool(command and command.chat) or learned_skill(name) is not None


def takes_words(name):
    if name not in BY_NAME:
        return True
    return any(synopsis != name for synopsis, what in BY_NAME[name].rows)


def state_part(state):
    return f"\n\n{state}" if state else ""


def unanswered(memories, request, items):
    asking = [item for item in items if question_of(item)]
    matches = memories.matching_questions(request, [question_of(item) for item in asking])
    answered = {asking[index]["id"] for index in matches}
    return [item for item in items if item["id"] not in answered]


def question_of(item):
    if item["id"].startswith("m"):
        return item["gist"] if item["kind"] == "answer" else ""
    return item.get("message", "")


class Remembered(str):
    def __new__(cls, text, memory_id=""):
        remembered = super().__new__(cls, text)
        remembered.memory_id = memory_id
        return remembered


class FromReadings(str):
    keeps_episode = False


def keeps_episode(reply):
    return getattr(reply[0] if reply else None, "keeps_episode", True)


def answered_from(reply):
    return reply[0].memory_id if reply and isinstance(reply[0], Remembered) else ""


class Unanswered(str):
    pass


def reply_teaches(reply):
    return bool(reply) and not isinstance(reply[0], (Unanswered, Remembered))


def run_worked(line, end):
    output = (end.output or "").lower()
    said_it_failed = any(word in output for word in FAILED_OUTPUT_WORDS)
    printed_nothing_it_was_asked_to_read = Checked.read_only(line) and not output.strip()
    return end.code == 0 and not said_it_failed and not printed_nothing_it_was_asked_to_read


def keep_tool_memory(request, line, sources, folder):
    memories = Memories(Retriever(Embeddings.configured()))
    gist = paths_named(request, folder)
    alike = next(iter(alike_tool_memories(memories, line, folder)), None)
    if alike:
        memories.confirm(alike, sources)
    else:
        memories.add("tool", gist=gist, text=line, sources=sources)


def paths_named(request, folder):
    return re.sub(r"\S+", lambda word: "PATH" if Checked.is_path(word[0], folder) else word[0], request)


def alike_tool_memories(memories, line, folder):
    shape = Checked.shape(line, folder)
    if shape is None:
        return []
    return [
        memory
        for memory in memories.living()
        if memory["kind"] == "tool" and Checked.shape(memory["text"], folder) == shape
    ]


def remembered_answer(request):
    memory = Memories(Retriever(Embeddings.configured())).answer_to(request)
    if not memory:
        return None
    return Remembered(
        f'💭 From memory (you asked "{memory["gist"]}" on {memory["last_seen"][:10]}):\n'
        f"{memory['text']}\n_`/fresh` asks the model again._",
        memory["id"],
    )


def started_by_a_conversation():
    return os.environ.get(CHANNEL_REPORTS_ENV) == "off"


def answer_or_stop(answer):
    outcome = {}

    def run():
        try:
            outcome["reply"] = answer()
        except Exception as error:
            outcome["error"] = error

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    stopped = answer_stopped()
    while thread.is_alive() and not stopped.wait(0.1):
        pass
    if "error" in outcome:
        raise outcome["error"]
    return outcome.get("reply", "⏹ Stopped.")


def built_project(name=""):
    projects = [run for run in Runs.entries() if Path(str(run.get("workdir", ""))).is_dir()]
    if name:
        try:
            found = Runs.find(name)
        except SystemExit:
            return None
        return next((run for run in projects if run.get("id") == found.get("id")), None)
    done = [run for run in projects if run.get("status") == "done"]
    return max(done, key=lambda run: str(run.get("updated", "")), default=None)


def first_lines(text, count):
    lines = text.splitlines()
    return "\n".join(lines[:count] + ([f"… {len(lines) - count} more lines"] if len(lines) > count else []))


class Exiting:
    def part(self, desk):
        desk.say_goodbye()

    def after(self):
        pass


class Rebooting(Exiting):
    def part(self, desk):
        pass

    def after(self):
        command = tinker_command()
        os.execv(command[0], command + sys.argv[1:])


def made_files(run_folder, end):
    lines = [line.strip() for line in end.output.splitlines() if line.strip()]
    began = run_began_at(Path(run_folder))
    if end.code != 0 or not lines or began is None:
        return []
    paths = [Path(end.folder or run_folder, os.path.expanduser(line)) for line in lines]
    fresh = [path for path in paths if path.is_file() and path.stat().st_mtime >= began]
    return fresh if len(fresh) == len(paths) else []


def run_began_at(run_folder):
    marks = (run_folder / name for name in ("backups", "run.sh", "state"))
    return next((mark.stat().st_mtime for mark in marks if mark.exists()), None)


def terminal_mode():
    return termios.tcgetattr(0) if os.isatty(0) else None


def restore_terminal(mode):
    if mode is not None:
        termios.tcsetattr(0, termios.TCSADRAIN, mode)
