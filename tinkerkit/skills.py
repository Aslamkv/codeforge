import contextlib
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .build.project import Subsystem
from .lines import LineRisk
from .messages import say
from .model.models import Calibrator, Models, Ollama, OllamaError
from .prompts import Prompts, Reply
from .settings import Home, confirm_deletion
from .text import now_text
from .workspace import TaughtCommands
lazy from .build.project import ending
lazy from .jobs import Jobs, runner_job

COLLECTION = "skills"
SKILL_PROBE_SECONDS = 10
SKILL_MEMORY_SAMPLE_SECONDS = 0.5
SKILL_HELP_CHARS = 4000
SKILL_PATH_BYTES = 4096
SKILL_DRAFT_TOKENS = 800
SKILL_TRIAL_OUTPUT_CHARS = 2000
SKILL_OUTPUTS = ("files", "text")
SKILL_UNREADABLE = "The model's reply for the skill could not be read"
SLOT_RE = re.compile(r"\{(\w+)\}")
DOLLAR_SLOT_RE = re.compile(r'(?P<quote>")?\$(?P<brace>\{)?(?P<name>\w+)(?(brace)\})(?(quote)")')
QUOTED_SLOT_RE = re.compile(r"""(?P<quote>["'])\{(?P<name>\w+)\}(?P=quote)""")
JSON_BLOCK_RE = re.compile(r"(?:(?:`{3,}|~{3,})[\w+#.-]*\s*)?\{.*\}(?:\s*(?:`{3,}|~{3,}))?", re.S)
RM_RE = re.compile(
    r"(?P<lead>(?:^|[;&|(\n]|\s-exec(?:dir)?\s)\s*(?:(?:sudo|doas)\s+)?)(?:[\w./~-]*/)?rm(?:\s+-\S*)*(?=\s|$)"
)
NO_SKILLS = "No skills yet: tinker skill learn NAME [PURPOSE] learns one."


@dataclass
class Form:
    template: str
    slots: list
    purpose: str
    output: str
    peak_memory: int
    state: str = "candidate"
    uses: list = field(default_factory=list)

    def used(self, values, ok):
        self.uses.append({"when": now_text(), "values": dict(values), "ok": ok})

    def values(self, words):
        names = [slot["name"] for slot in self.slots]
        if names and len(words) > len(names):
            words = [*words[: len(names) - 1], " ".join(words[len(names) - 1 :])]
        left_over = self.slots[: len(names) - len(words)]
        samples = {slot["name"]: slot["sample"] for slot in left_over if slot["sample"]}
        return samples | dict(zip(names[len(left_over) :], words))

    def samples(self):
        return {slot["name"]: slot["sample"] for slot in self.slots}

    def fixed(self, file_names):
        written = set(file_names)
        for slot in [slot for slot in self.slots if slot["sample"] in written]:
            name = shlex.quote(slot["sample"])
            self.template = re.sub(rf"\$?\{{{slot['name']}\}}", lambda _, name=name: name, self.template)
            self.slots.remove(slot)

    def trash_instead_of_rm(self):
        self.template = RM_RE.sub(lambda found: f"{found['lead']}trash", self.template)

    def glance(self, name):
        slots = f"slots {', '.join(slot['name'] for slot in self.slots)}" if self.slots else "no slots"
        return f"{name} — {self.purpose or 'no purpose given'} ({self.state}, {slots}; {len(self.uses)} uses)"


@dataclass
class Skill:
    name: str
    command: str
    forms: list

    @classmethod
    def from_dict(cls, record):
        if "forms" not in record:
            return cls.from_one_template(record)
        return cls(record["name"], record["command"], [Form(**form) for form in record["forms"]])

    @classmethod
    def from_one_template(cls, record):
        name, command, form = record["name"], record["command"], dict(record)
        del form["name"], form["command"]
        return cls(name, command, [Form(**form)])

    def to_dict(self):
        return asdict(self)

    def form(self, number):
        return self.forms[number - 1] if 1 <= number <= len(self.forms) else None

    def with_form(self, form):
        if not form.purpose:
            return Skill(self.name, self.command, [form])
        if all(kept.purpose != form.purpose for kept in self.forms):
            return Skill(self.name, self.command, [*self.forms, form])
        return Skill(
            self.name, self.command, [form if kept.purpose == form.purpose else kept for kept in self.forms]
        )

    def forms_lines(self):
        return [f"Forms: {form.template} — {form.purpose}" for form in self.forms]

    def purposes(self):
        return "; ".join(form.purpose for form in self.forms)

    def glances(self):
        return [form.glance(f"{self.name}:{number}") for number, form in enumerate(self.forms, 1)]


def show_list():
    learned = Skills.all()
    if not learned:
        say.text(NO_SKILLS)
    for skill in learned:
        for glance in skill.glances():
            say.text(glance)


def known_skill(name):
    skill_name, _, form_number = name.partition(":")
    skill = Skills.get(skill_name)
    if skill is None:
        glances = [glance for skill in Skills.all() for glance in skill.glances()] or [NO_SKILLS]
        raise SystemExit("\n".join([f"There is no skill {name}", *glances]))
    number = int(form_number) if form_number.isdigit() else 0 if form_number else 1
    if skill.form(number) is None:
        raise SystemExit("\n".join([f"There is no form {name}", *skill.glances()]))
    return skill, number


def use(skill, words, number=1):
    return skill_used(skill, words, number).use_ending(skill.name)


def skill_used(skill, words, number=1):
    form = skill.form(number)
    values = form.values(words)
    SkillRun(skill, form).command(values)
    with held_while(skill.name, make_room_for(form)):
        result = SkillRun(skill, form).run(values)
    form.used(values, result.ok)
    Skills.put(skill)
    return result


def make_room_for(form):
    loaded = Ollama.loaded_models() or []
    total = Calibrator.total_memory()
    if total is None or form.peak_memory + sum(model.size_bytes for model in loaded) > total:
        unloaded(loaded)
        return loaded
    return []


@contextlib.contextmanager
def held_while(name, unloaded_models):
    try:
        with memory_held(name, unloaded_models):
            yield
    finally:
        reloaded(unloaded_models)


@contextlib.contextmanager
def memory_held(name, unloaded_models):
    number = runner_job() if unloaded_models else None
    if number is None:
        yield
        return
    Jobs.update(number, holds=name)
    try:
        yield
    finally:
        Jobs.update(number, holds=None)


def unloaded(models):
    for model in models:
        Ollama.unload(model.name)
    return models


def reloaded(models):
    for model in models:
        Ollama.load(model)


def forgotten(name, yes=False):
    skill = Skills.get(name)
    if skill is None:
        raise SystemExit(f"There is no skill {name}")
    confirm_deletion("This deletes:", skill.glances(), f"tinker skill forget {name}", yes)
    Skills.forget(name)
    say.done(f"Forgot the skill {name}.")


class Skills(Subsystem):
    COMMANDS = ("skill",)

    def handle(self, words, voice):
        match words[1:]:
            case ["list"]:
                return show_list()
            case ["forget", name]:
                return forgotten(name, self.yes)
            case ["learn", name, purpose, *files]:
                return self.learn_skill(name, purpose, files, voice)
        return self.use_skill(words[1], words[2:], voice)

    def use_skill(self, name, words, voice):
        skill, number = known_skill(name)
        self.skill_job(f"Using the skill {name}", lambda: use(skill, words, number), voice)

    def learn_skill(self, name, purpose, files, voice):
        self.skill_job(f"Learning the skill {name}", lambda: SkillLearner.run(name, purpose, files), voice)

    def skill_job(self, title, ended, voice):
        self.tracked(voice, title, lambda tracker: (), lambda tracker: ended())

    @staticmethod
    def put(skill):
        Home.store().put(COLLECTION, skill.name, skill.to_dict())

    @staticmethod
    def get(name):
        record = Home.store().get(COLLECTION, name)
        return None if record is None else Skill.from_dict(record)

    @staticmethod
    def all():
        return [Skill.from_dict(record) for record in Home.store().items(COLLECTION).values()]

    @staticmethod
    def forget(name):
        if Skills.get(name) is None:
            raise SystemExit(f"There is no skill {name}")
        Home.store().delete(COLLECTION, name)


@dataclass
class Probe:
    name: str
    taught: dict | None
    shell: str
    program: str
    help: str


class SkillLearner:
    ALIASED_RE = re.compile(r"aliased to (.+)")
    ASSIGNMENT_RE = re.compile(r"^\w+=")
    SHELL_WORDS = frozenset(
        ["[", "[[", "test", "if", "then", "else", "elif", "fi", "local", "echo", "return", "printf", "read"]
        + ["vared", "export", "typeset", "declare", "print", "true", "false", "while", "for", "do", "done"]
    )

    @staticmethod
    def probe(name):
        taught, shell, program = SkillLearner.found_as(name)
        if not SkillLearner.anywhere(taught, shell, program):
            raise SystemExit(f"{name} is not taught, not known to your shell and not a program on PATH")
        return Probe(name, taught, shell, program, SkillLearner.help(program))

    @staticmethod
    def findable(name):
        return SkillLearner.anywhere(*SkillLearner.found_as(name))

    @staticmethod
    def found_as(name):
        taught = SkillLearner.taught(name)
        shell = SkillLearner.shell_says(name)
        return taught, shell, SkillLearner.program(taught, shell)

    @staticmethod
    def anywhere(taught, shell, program):
        return taught is not None or bool(shell) or bool(program)

    @staticmethod
    def run(name, purpose, files=()):
        return SkillLearner.learned(name, purpose, files).trial_ending(name)

    @staticmethod
    def learned(name, purpose, files=()):
        drafting = SkillLearner.drafting(SkillLearner.probe(name), purpose, files)
        first = SkillLearner.trialled(drafting.drafted())
        if first.ok:
            return first
        second = SkillLearner.retrialled(drafting, first)
        if second.ok or second.text == first.text:
            return second
        return SkillLearner.retrialled(drafting, second)

    @staticmethod
    def retrialled(drafting, failed):
        tail = failed.text.rstrip()[-SKILL_TRIAL_OUTPUT_CHARS:]
        return SkillLearner.trialled(drafting.redrafted(f"its trial failed, printing: {tail}"))

    @staticmethod
    def drafting(probe, purpose, files=()):
        return SkillDrafting(probe, purpose, files)

    @staticmethod
    def trialled(skill):
        form = skill.form(1)
        form.trash_instead_of_rm()
        SkillLearner.check_trial(SkillRun(skill, form).command(form.samples()))
        with held_while(skill.name, unloaded(Ollama.loaded_models() or [])):
            result = SkillRun(skill, form).run(form.samples())
        if result.ok:
            form.state = "proven"
            form.peak_memory = result.peak_memory
            form.fixed(path.name for path in result.files)
            Skills.put(SkillLearner.merged(skill))
        return result

    @staticmethod
    def merged(skill):
        stored = Skills.get(skill.name)
        return stored.with_form(skill.form(1)) if stored else skill

    @staticmethod
    def check_trial(line):
        with tempfile.TemporaryDirectory() as folder:
            refusal = LineRisk.of(line, folder).refusal
        if refusal:
            raise SystemExit(f"The skill's trial would run {line}, which {refusal}, so it was not tried")

    @staticmethod
    def found(probe):
        return (
            f"Command: {probe.name}\n"
            f"Taught to Tinker: {probe.taught or 'nothing'}\n"
            f"Shell says: {probe.shell or 'nothing'}\n"
            f"Program: {probe.program or 'none found'}\n"
            f"Help:\n{probe.help[:SKILL_HELP_CHARS] or 'none'}"
        )

    @staticmethod
    def taught(name):
        entry = TaughtCommands.all().get(name)
        if entry is not None:
            return {key: value for key, value in entry.items() if key != "taught"}
        try:
            return TaughtCommands.look_up(name)
        except SystemExit:
            return None

    @staticmethod
    def shell_says(name):
        shell = os.environ.get("SHELL", "")
        if not shell:
            return ""
        proc = TaughtCommands.interactive_shell(shell, f"which {shlex.quote(name)}", SKILL_PROBE_SECONDS)
        if proc is None or proc.returncode != 0:
            return ""
        return proc.stdout.strip()

    @staticmethod
    def function_definition(name):
        said = SkillLearner.shell_says(name)
        return said + "\n" if said.startswith(f"{name} () {{") else ""

    @staticmethod
    def program(taught, shell):
        for expansion in SkillLearner.expansions(taught, shell):
            found = SkillLearner.first_word_on_path(expansion)
            if found:
                return found
        return ""

    @staticmethod
    def expansions(taught, shell):
        if taught and taught.get("kind") == "alias":
            yield taught["definition"]
        if taught and taught.get("kind") == "program":
            yield shlex.quote(taught["path"])
        for line in shell.splitlines():
            aliased = SkillLearner.ALIASED_RE.search(line)
            yield aliased.group(1) if aliased else line.strip()

    @staticmethod
    def first_word_on_path(expansion):
        try:
            words = shlex.split(expansion)
        except ValueError:
            words = expansion.split()
        if not words or SkillLearner.is_shell_word(words[0]):
            return ""
        return shutil.which(words[0]) or ""

    @staticmethod
    def is_shell_word(word):
        return word in SkillLearner.SHELL_WORDS or bool(SkillLearner.ASSIGNMENT_RE.match(word))

    @staticmethod
    def help(program):
        if not program:
            return ""
        return SkillLearner.output([program, "--help"]) or SkillLearner.output([program, "-h"])

    @staticmethod
    def output(command):
        try:
            proc = subprocess.run(
                command,
                capture_output=True,
                text=True,
                stdin=subprocess.DEVNULL,
                timeout=SKILL_PROBE_SECONDS,
            )
        except OSError, subprocess.TimeoutExpired:
            return ""
        if proc.returncode != 0:
            return ""
        return (proc.stdout or proc.stderr).strip()


class SkillDrafting:
    def __init__(self, probe, purpose, files=()):
        self.probe = probe
        self.purpose = purpose
        self.files = files
        self.messages = [
            {"role": "system", "content": Prompts.SKILL_SYSTEM},
            {"role": "user", "content": self.described()},
        ]
        self.reply = ""

    def drafted(self):
        draft = self.draft()
        try:
            return self.skill(draft)
        except SystemExit as failure:
            return self.redrafted(failure)

    def redrafted(self, failure):
        self.messages += [
            {"role": "assistant", "content": self.reply},
            {"role": "user", "content": Prompts.SKILL_REDRAFT.format(failure=failure)},
        ]
        return self.skill(self.draft())

    def draft(self):
        draft = SkillDraft(self.read(self.asked()))
        why = draft.why_not(Reply(self.reply).text)
        if why:
            raise SystemExit(f"{self.probe.name} cannot {self.purpose or 'be learned'}: {why}")
        return draft

    def skill(self, draft):
        skill = draft.skill(self.probe.name, self.purpose)
        template = skill.forms[0].template
        if template in self.stored_templates():
            raise SystemExit(
                f"The template {template} repeats a stored form; build a new form for the purpose"
            )
        self.check_files_at_hand(skill.forms[0].slots)
        return skill

    def check_files_at_hand(self, slots):
        samples = {slot["sample"].strip() for slot in slots}
        for path in self.files:
            if str(path) not in samples:
                raise SystemExit(f"The file at hand {path} is not the sample of a slot of its own")

    def stored_templates(self):
        stored = self.stored_skill()
        return {form.template for form in stored.forms} if stored else set()

    def stored_skill(self):
        return Skills.get(self.probe.name) if self.purpose else None

    def asked(self):
        if not Models.quick():
            raise SystemExit("No model is set up, so the skill cannot be learned")
        try:
            self.reply = Models.quick_reply(list(self.messages), SKILL_DRAFT_TOKENS)
        except OllamaError:
            raise SystemExit(SKILL_UNREADABLE) from None
        return self.reply

    @staticmethod
    def read(reply):
        try:
            return Reply(reply).json()
        except ValueError:
            raise SystemExit(SKILL_UNREADABLE) from None

    def described(self):
        purpose_line = f"\nPurpose: {self.purpose}" if self.purpose else ""
        files_lines = "".join(f"\nFile at hand: {path}" for path in self.files)
        return f"{SkillLearner.found(self.probe)}{purpose_line}{files_lines}{self.stored_forms()}"

    def stored_forms(self):
        stored = self.stored_skill()
        return "".join(f"\n{line}" for line in stored.forms_lines()) if stored else ""


class SkillDraft:
    def __init__(self, reply):
        self.reply = reply if isinstance(reply, dict) else {}

    def skill(self, name, purpose):
        template = self.braced(self.template())
        slots = self.slots(template)
        return Skill(name, name, [Form(template, slots, purpose, self.output(), 0)])

    def why_not(self, text):
        if self.given_template():
            return ""
        reason = self.reply.get("reason")
        if isinstance(reason, str) and reason.strip():
            return reason.strip()
        return JSON_BLOCK_RE.sub("", text).strip()

    def template(self):
        template = self.given_template()
        if not template:
            raise SystemExit("The model gave no template for the skill")
        return template

    def given_template(self):
        template = self.reply.get("template")
        return template.strip() if isinstance(template, str) else ""

    def braced(self, template):
        names = {self.slot(entry)["name"] for entry in self.listed_slots()}

        def bare(form):
            return f"{{{form['name']}}}" if form["name"] in names else form[0]

        return QUOTED_SLOT_RE.sub(bare, DOLLAR_SLOT_RE.sub(bare, template))

    def slots(self, template):
        slots = [self.slot(entry) for entry in self.listed_slots()]
        named = {slot["name"] for slot in slots}
        held = set(SLOT_RE.findall(template))
        if named - held:
            raise SystemExit(self.unheld(sorted(named - held)))
        if held - named:
            raise SystemExit(f"The template's {', '.join(sorted(held - named))} has no slot")
        return slots

    @staticmethod
    def unheld(names):
        listed = ", ".join(names)
        braced = ", ".join(f"{{{name}}}" for name in names)
        return (
            f"The template does not hold the slots {listed}: put {braced} in the template where the usage takes it, "
            f"or drop the slot {listed}"
        )

    def listed_slots(self):
        slots = self.reply.get("slots") or []
        if not isinstance(slots, list):
            raise SystemExit("The model's slots for the skill are not a list")
        return slots

    @staticmethod
    def slot(entry):
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), str) or not entry["name"]:
            raise SystemExit("A slot of the skill has no name")
        sample = str(entry.get("sample", ""))
        if not sample.strip():
            raise SystemExit(f"The slot {entry['name']} has no sample value")
        return {"name": entry["name"], "sample": sample}

    def output(self):
        output = self.reply.get("output")
        if output not in SKILL_OUTPUTS:
            raise SystemExit(f"The skill's output must be files or text, not {output!r}")
        return output


@dataclass
class SkillResult:
    ok: bool
    files: list
    text: str
    peak_memory: int
    folder: Path

    def trial_ending(self, name):
        if self.ok:
            return ending("done", f"Learned {name}", self.result_lines())
        return ending("blocked", f"{name} did not work with its sample values", self.printed())

    def use_ending(self, name):
        if self.ok:
            done = ending("done", f"Used {name}", self.result_lines())
            return done | {"files": [str(path) for path in self.files]}
        return ending("blocked", f"{name} did not work", self.printed())

    def result_lines(self):
        return [("File", str(path)) for path in self.files] or self.printed()

    def printed(self):
        return [("Printed", line) for line in self.text.splitlines()]


class MemoryRise:
    def __init__(self):
        self.baseline = SkillRun.memory_in_use()
        self.highest = self.baseline
        self.stopped = threading.Event()
        self.sampler = threading.Thread(target=self.sample_until_stopped, daemon=True)
        self.sampler.start()

    def sample_until_stopped(self):
        while not self.stopped.wait(SKILL_MEMORY_SAMPLE_SECONDS):
            self.sample()

    def sample(self):
        reading = SkillRun.memory_in_use()
        if reading is not None and self.baseline is not None:
            self.highest = max(self.highest, reading)

    def stopped_rise(self):
        self.stopped.set()
        self.sampler.join()
        self.sample()
        return 0 if self.baseline is None else self.highest - self.baseline


class SkillRun:
    def __init__(self, skill, form=None):
        self.skill = skill
        self.form = form or skill.form(1)

    def run(self, values):
        line = self.command(values)
        folder = Home.skill_folder(self.skill.name)
        exit_code, text, peak_memory = self.ran(
            self.definition() + TaughtCommands.prelude(line) + line, folder
        )
        files = self.new_files(folder) or self.printed_files(text, folder)
        ok = exit_code == 0 and (files or self.form.output != "files")
        return SkillResult(bool(ok), files, text, peak_memory, folder)

    def definition(self):
        return SkillLearner.function_definition(self.skill.command)

    @staticmethod
    def ran(script, folder):
        shell = os.environ.get("SHELL") or "/bin/sh"
        rise = MemoryRise()
        process = subprocess.Popen(
            [shell, "-c", script],
            cwd=folder,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        text = process.stdout.read().decode(errors="replace")
        process.stdout.close()
        _, status, usage = os.wait4(process.pid, 0)
        process.returncode = os.waitstatus_to_exitcode(status)
        peak = max(rise.stopped_rise(), SkillRun.bytes_of(usage.ru_maxrss))
        return process.returncode, text, peak

    @staticmethod
    def bytes_of(max_rss):
        return max_rss if sys.platform == "darwin" else max_rss * 1024

    @staticmethod
    def memory_in_use():
        try:
            if sys.platform == "darwin":
                return SkillRun.vm_stat_bytes(
                    subprocess.run(["vm_stat"], capture_output=True, text=True).stdout
                )
            return SkillRun.meminfo_bytes(Path("/proc/meminfo").read_text())
        except OSError, ValueError, KeyError, AttributeError:
            return None

    @staticmethod
    def vm_stat_bytes(text):
        page_size = int(re.search(r"page size of (\d+) bytes", text).group(1))
        pages = dict(re.findall(r"^(.+?):\s+(\d+)\.", text, re.MULTILINE))
        in_use = ("Pages wired down", "Pages active", "Pages occupied by compressor")
        return sum(int(pages[name]) for name in in_use) * page_size

    @staticmethod
    def meminfo_bytes(text):
        kilobytes = {name: int(value) for name, value in re.findall(r"^(\w+):\s+(\d+)", text, re.MULTILINE)}
        return (kilobytes["MemTotal"] - kilobytes["MemAvailable"]) * 1024

    @staticmethod
    def new_files(folder):
        made = sorted(path for path in folder.rglob("*") if path.is_file())
        for path in made:
            SkillRun.fill_from_named_file(path)
        return made

    @staticmethod
    def fill_from_named_file(path):
        named = SkillRun.named_file(path)
        if named:
            shutil.copyfile(named, path)

    @staticmethod
    def named_file(path):
        if path.stat().st_size > SKILL_PATH_BYTES:
            return None
        text = path.read_bytes().decode(errors="replace").strip()
        named = path.parent / text
        if text and "\n" not in text and named.is_file() and not named.samefile(path):
            return named
        return None

    @staticmethod
    def printed_files(text, folder):
        return [path for path in (folder / word for word in text.split()) if path.is_file()]

    def command(self, values):
        return SLOT_RE.sub(lambda found: self.filled(found.group(1), values), self.form.template)

    def filled(self, slot, values):
        if not self.given(slot, values.get(slot)):
            raise SystemExit(f"The skill {self.skill.name} needs a value for {slot}")
        return shlex.quote(str(values[slot]))

    @staticmethod
    def given(slot, value):
        return value is not None and str(value).strip("'\"") != f"{{{slot}}}"
