import re
from collections import namedtuple
lazy import json
lazy from pathlib import Path

from .settings import (
    ENV_EXAMPLE,
    ENV_FILE,
    FACT_PHASES,
    FACTS_PER_CHUNK,
    FACTS_PER_SLOT,
    LESSON_PHASES,
    MAX_FILE_LINES,
    MAX_PLANNED_SEARCHES,
    MAX_VERSION_COMMANDS,
    MIN_TRIMMED_PROSE_CHARS,
    READ_FACTS_PER_CHAPTER,
    READ_KEY_TERMS,
    REFLECT_WAITING,
    RESEARCH_FACTS_CHECKED,
    RESEARCH_GAPS,
    RESEARCH_QUESTIONS,
    SEARCHES_PER_RESEARCH_QUESTION,
    TEACH_CHECK_COMMANDS,
    TEACH_CHECK_SEARCHES,
    TEACH_CLAIMS,
    TOOL_ROLES,
)
from .text import first_line

StringStates = namedtuple("StringStates", "states in_string")
FileBlock = namedtuple("FileBlock", "path content")
LineEdit = namedtuple("LineEdit", "path first last lines")
ROUTE_SEEDS = (
    ("how do I learn a skill?", "/help"),
    ("my downloads folder is a mess", "/instruct"),
    ("what is a black hole?", "none"),
    ("how do I fold a fitted sheet?", "none"),
)


class ExampleCopies:
    STRING_RE = re.compile(r'"((?:[^"\\]|\\.)*)"(\s*:)?')

    def __init__(self, system):
        self.examples = {
            value for value, key in self.STRING_RE.findall(system) if not key and len(value.split()) > 1
        }

    def dropped(self, value):
        if isinstance(value, dict):
            return {key: self.dropped(item) for key, item in value.items() if self.kept(item)}
        if isinstance(value, list):
            return [self.dropped(item) for item in value if self.kept(item)]
        return value

    def kept(self, value):
        if isinstance(value, str):
            return value not in self.examples
        if isinstance(value, dict):
            return not value or bool(self.dropped(value))
        return True


class Reply:
    THINK_RE = re.compile(r"<think>.*?</think>", re.S)
    HEADER_PATH = r"[ \t:]+(?:(?:path|file)[ \t]*[=:][ \t]*)?[\"'`]?([^\s<>\"'`]+?)[\"'`]?"
    FILE_BLOCK_RE = re.compile(
        r"<<<FILE" + HEADER_PATH + r"[ \t]*(?:>>>[ \t]*([^\s<>]*))?[ \t]*\n(.*?)\n?<<<END>>>", re.S
    )
    LINES_BLOCK_RE = re.compile(
        r"<<<LINES" + HEADER_PATH + r"[ \t]+(?:lines[ \t]*=[ \t]*)?(\d+)\s*-\s*(\d+)[ \t]*>>>[ \t]*\n"
        r"(.*?)\n?<<<END>>>",
        re.S,
    )
    NUMBERED_RE = re.compile(r"^\s*\d+\| ?")
    PLACEHOLDER_PATHS = {"path", "path/to/file", "file", "filename", "key"}
    PLACEHOLDER_BODY_RE = re.compile(
        r"\s*[<\[(]?\s*(the\s+)?(complete\s+|whole\s+|full\s+)?(file\s+)?(content|contents|"
        r"code|text|file|\.\.\.|…)\s*(here|goes here)?\s*[>\])]?\s*",
        re.I,
    )
    RELATIVE_PATH_LINE_RE = re.compile(r"[\w.-]+(?:/[\w.-]+)*\.[\w]+|[\w.-]+(?:/[\w.-]+)+")
    BLOCK_MARKS_ONLY_RE = re.compile(r"\s*(<{2,}|>{2,}|<<<\w*>>>)\s*")
    MARKDOWN_FENCE_RE = re.compile(r"\s*(`{3,}|~{3,})[\w+#.-]*\s*")
    STRAY_QUOTE_RE = re.compile(r'[\]}]\s*(")\s*[\]}]')

    def __init__(self, raw, thought=""):
        self.text = self.THINK_RE.sub("", raw or "").rpartition("</think>")[2].strip()
        self.thought = thought

    def json(self, system=""):
        start, end = self.text.find("{"), self.text.rfind("}")
        if start == -1:
            raise ValueError("no JSON object in reply")
        parsed = self.first_whole_object()
        if parsed is None:
            parsed = self.first_parsed(self.json_candidates(self.text[start : end + 1], self.text[start:]))
        return ExampleCopies(system).dropped(parsed) if system else parsed

    def first_whole_object(self):
        decoder = json.JSONDecoder()
        for offset in self.outermost_openers():
            try:
                parsed, _ = decoder.raw_decode(self.text, offset)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                return parsed
        return None

    def outermost_openers(self):
        depth = 0
        for offset, char in enumerate(self.text):
            if char == "{":
                if depth == 0:
                    yield offset
                depth += 1
            elif char == "}":
                depth = max(depth - 1, 0)

    def json_candidates(self, whole, to_the_end):
        trimmed = to_the_end.rstrip().rstrip("`").rstrip()
        return [
            whole,
            self.balanced(trimmed),
            self.balanced(self.without_stray_quote(trimmed)),
            self.balanced(self.with_inner_quotes_escaped(trimmed)),
            self.balanced(self.with_bare_backslashes_doubled(trimmed)),
        ]

    @staticmethod
    def with_bare_backslashes_doubled(text):
        mended, in_string, escaped = [], False, False
        for offset, char in enumerate(text):
            mended.append(char)
            if not in_string:
                in_string = char == '"'
            elif escaped:
                escaped = False
            elif char == "\\" and not Reply.starts_an_escape(text, offset):
                mended.append("\\")
            elif char == "\\":
                escaped = True
            else:
                in_string = char != '"'
        return "".join(mended)

    @staticmethod
    def starts_an_escape(text, offset):
        following = text[offset + 1 : offset + 2]
        return bool(following) and following in '"\\/bfnrtu'

    @staticmethod
    def with_inner_quotes_escaped(text):
        mended, in_string, escaped = [], False, False
        for offset, char in enumerate(text):
            if in_string and not escaped and char == '"' and not Reply.closes_a_string(text, offset):
                mended.append('\\"')
                continue
            mended.append(char)
            if in_string:
                escaped, in_string = (False, True) if escaped else (char == "\\", char != '"')
            elif char == '"':
                in_string = True
        return "".join(mended)

    @staticmethod
    def closes_a_string(text, offset):
        following = text[offset + 1 :].lstrip()
        return not following or following[0] in ",:}]"

    @staticmethod
    def without_stray_quote(text):
        inside = Reply.string_states(text).states
        for match in Reply.STRAY_QUOTE_RE.finditer(text):
            if not inside[match.start(1)]:
                return text[: match.start(1)] + text[match.end(1) :]
        return text

    @staticmethod
    def first_parsed(candidates):
        problem = None
        for candidate in filter(None, candidates):
            try:
                return json.loads(candidate)
            except json.JSONDecodeError as exc:
                problem = problem or exc
        raise problem or ValueError("no JSON object closes in reply")

    @staticmethod
    def balanced(text):
        inside, ends_inside = Reply.string_states(text)
        out, stack = [], []
        for char, in_string in zip(text, inside):
            if not in_string and char in "{[":
                stack.append(Reply.closer(char))
            elif not in_string and char in "}]":
                if char not in stack:
                    continue
                Reply.close_until(char, out, stack)
            out.append(char)
        return None if ends_inside else "".join(out).rstrip().rstrip(",") + "".join(reversed(stack))

    @staticmethod
    def closer(opener):
        return "}" if opener == "{" else "]"

    @staticmethod
    def close_until(char, out, stack):
        while stack[-1] != char:
            out.append(stack.pop())
        stack.pop()

    @staticmethod
    def string_states(text):
        states, in_string, escaped = [], False, False
        for char in text:
            states.append(in_string)
            if in_string:
                escaped, in_string = (False, True) if escaped else (char == "\\", char != '"')
            elif char == '"':
                in_string = True
        return StringStates(states, in_string)

    def spec_json(self):
        try:
            return self.json()
        except ValueError as problem:
            data = self.spec_with_data_as_text()
            if data is None:
                raise problem
            return data

    def spec_with_data_as_text(self):
        start, at = self.text.find("{"), self.text.rfind('"data"')
        if start < 0 or at <= start:
            return None
        try:
            data = json.loads(self.text[start:at].rstrip().rstrip(",") + "}")
        except ValueError:
            return None
        data["data"] = self.text[at:].split(":", 1)[-1].strip().rstrip("}").strip()
        return data

    def files(self):
        found = []
        for path, after, body in self.FILE_BLOCK_RE.findall(self.text):
            path, body = self.real_path_and_body(path.strip(), after, body)
            if self.PLACEHOLDER_BODY_RE.fullmatch(body):
                continue
            markdown = path.lower().endswith((".md", ".markdown"))
            found.append(FileBlock(str(Path(path)), self.without_debris(body, fences=not markdown)))
        return found

    def real_path_and_body(self, path, after, body):
        first, _, rest = body.partition("\n")
        if path.lower() in self.PLACEHOLDER_PATHS and self.RELATIVE_PATH_LINE_RE.fullmatch(after):
            return after, body
        if after:
            return path, after + "\n" + body
        if path.lower() in self.PLACEHOLDER_PATHS and self.RELATIVE_PATH_LINE_RE.fullmatch(first.strip()):
            return first.strip(), rest
        return path, body

    @classmethod
    def without_debris(cls, body, fences=True):
        lines = cls.without_mark_lines(body.split("\n"))
        return "\n".join(cls.unfenced(lines) if fences else lines)

    @classmethod
    def without_mark_lines(cls, lines):
        while lines and cls.BLOCK_MARKS_ONLY_RE.fullmatch(lines[-1]):
            lines.pop()
        while lines and cls.BLOCK_MARKS_ONLY_RE.fullmatch(lines[0]):
            lines.pop(0)
        return lines

    @classmethod
    def unfenced(cls, lines):
        filled = [index for index, line in enumerate(lines) if line.strip()]
        if cls.one_fence_around(lines, filled):
            return lines[filled[0] + 1 : filled[-1]]
        return lines

    @classmethod
    def one_fence_around(cls, lines, filled):
        fence_at = lambda index: cls.MARKDOWN_FENCE_RE.fullmatch(lines[index])
        return (
            len(filled) >= 2
            and fence_at(filled[0])
            and fence_at(filled[-1])
            and not any(fence_at(index) for index in filled[1:-1])
        )

    def as_file(self, path):
        if self.files():
            return self
        blocks = re.findall(r"^(`{3,}|~{3,})[\w+#.-]*[ \t]*\n(.*?)^\1[ \t]*$", self.text, re.S | re.M)
        return Reply(f"<<<FILE {path}>>>\n{blocks[0][1].rstrip()}\n<<<END>>>") if len(blocks) == 1 else self

    def line_edits(self):
        return [
            LineEdit(
                str(Path(path.strip())),
                int(first),
                int(last),
                self.unnumbered(self.without_debris(body).splitlines()),
            )
            for path, first, last, body in self.LINES_BLOCK_RE.findall(self.text)
        ]

    @classmethod
    def unnumbered(cls, lines):
        if lines and all(cls.NUMBERED_RE.prefixmatch(line) or not line.strip() for line in lines):
            return [cls.NUMBERED_RE.sub("", line, count=1) for line in lines]
        return lines

    def named_paths(self):
        return list(
            dict.fromkeys([path for path, _ in self.files()] + [edit[0] for edit in self.line_edits()])
        )

    def cause(self):
        return first_line(self.marked("CAUSE"), 160)

    def test_wrong(self):
        return first_line(self.marked("TEST WRONG"), 200)

    def criterion(self):
        return self.marked("CRITERION").strip()

    def marked(self, mark):
        match = re.search(rf"^\s*{mark}:\s*(.+)$", self.text, re.M)
        return match.group(1) if match else ""

    def corrected_criteria(self):
        return {
            name: text.strip()
            for name, text in re.findall(r"^\s*CRITERION\s+([^\s:]+):\s*(.+)$", self.text, re.M)
        }

    def toolchain_line(self):
        match = re.search(r"^\s*TOOLCHAIN:\s*(\{.*\})\s*$", self.text, re.M)
        return json.loads(match.group(1)) if match else None

    @staticmethod
    def files_ended(content):
        rest = Reply.after_last_end(content)
        return rest is not None and "<<<FILE" not in rest and "<<<LINES" not in rest

    @staticmethod
    def files_complete(content):
        return Reply.files_ended(content) and len(Reply.after_last_end(content).strip()) >= 300

    @staticmethod
    def after_last_end(content):
        end_mark = "<<<END>>>"
        end = content.rfind(end_mark)
        return None if end < 0 else content[end + len(end_mark) :]

    @staticmethod
    def wrote(paths):
        wanted = {str(Path(path)) for path in paths}

        def done(content):
            return wanted <= {path for path, _ in Reply(content).files()} or Reply.files_complete(content)

        return done

    @staticmethod
    def json_complete(content):
        start = content.find("{")
        if start < 0 or not content.rstrip().endswith("}"):
            return False
        try:
            json.loads(content[start:].strip())
            return True
        except ValueError:
            return False


class Part:
    SHORTEST_KEPT_CHARS = 150
    CUT_MARK = "[...]"
    PLACES = {"first": 0, None: 1, "last": 2}

    def __init__(self, title, text, required=False, keep="head", exact=False, atomic=False, place=None):
        self.title, self.text, self.required, self.keep = title, (text or "").strip(), required, keep
        self.exact = bool(exact and required)
        self.atomic = bool(atomic and not required)
        self.place = place

    @staticmethod
    def bullets(lines):
        return "\n".join(f"- {line}" for line in lines)

    @staticmethod
    def total_size(parts):
        return sum(part.size() for part in parts if part.text or part.required)

    @staticmethod
    def assemble(parts, limit, notes=None):
        parts = Part.shorten_required(sorted(parts, key=lambda part: Part.PLACES[part.place]), limit, notes)
        room = limit - Part.required_size(parts)
        blocks = []
        for part in parts:
            if part.required:
                blocks.append(part.render())
            elif part.text and (fitted := part.fitted(room)):
                blocks.append(fitted.render())
                room = room - part.size() if fitted is part else 0
        return "\n\n".join(blocks)

    def fitted(self, room):
        if self.size() <= room:
            return self
        blank_line_before = 2
        text_room = room - len(self.render("")) - blank_line_before
        if not self.atomic and text_room >= Part.SHORTEST_KEPT_CHARS:
            return self.shortened(text_room)
        return None

    @staticmethod
    def shorten_required(parts, limit, notes):
        trimmed = set()
        while Part.required_size(parts) > limit:
            index = Part.longest_prose(parts, limit)
            parts[index] = parts[index].shortened(
                max(MIN_TRIMMED_PROSE_CHARS, len(parts[index].text) - (Part.required_size(parts) - limit))
            )
            trimmed.add(parts[index].title)
        if trimmed and notes is not None:
            notes.extend(sorted(trimmed))
        return parts

    @staticmethod
    def required_size(parts):
        return sum(part.size() for part in parts if part.required)

    @staticmethod
    def longest_prose(parts, limit):
        prose = [
            index
            for index, part in enumerate(parts)
            if part.required and not part.exact and len(part.text) > MIN_TRIMMED_PROSE_CHARS
        ]
        if not prose:
            exact = ", ".join(part.title for part in parts if part.exact) or "none"
            raise PromptTooLarge(
                f"required prompt parts need {Part.required_size(parts)} chars; budget allows "
                f"{limit} (parts that cannot be shortened: {exact})"
            )
        return max(prose, key=lambda chosen: len(parts[chosen].text))

    def render(self, text=None):
        text = self.text if text is None else text
        return f"## {self.title}\n{text}" if self.title else text

    def size(self):
        return len(self.render()) + 2

    def floor_size(self):
        return self.size() if self.exact else min(self.size(), MIN_TRIMMED_PROSE_CHARS + len(self.title) + 12)

    def shortened(self, room):
        room -= len(self.CUT_MARK) + 1
        text = self.kept_text(room) if room > 0 else ""
        return Part(self.title, text, self.required, self.keep, self.exact, self.atomic, self.place)

    def kept_text(self, room):
        if self.keep == "head":
            return self.text[:room] + "\n" + self.CUT_MARK
        return self.CUT_MARK + "\n" + self.text[-room:]

    def relaxed(self):
        return Part(
            self.title, self.text, self.required, self.keep, exact=False, atomic=self.atomic, place=self.place
        )


class PromptTooLarge(Exception):
    pass


class Prompts:
    NO_TOOL_CALLS = "\nNever call a tool or function."
    FOLDER_NAME_SYSTEM = (
        "Name the folder of the project the person asks for: one to three short lowercase words "
        "joined by hyphens, at most 20 characters, the shorter the better; shorten well-known "
        "words (calc-py for a calculator in Python, todo for a todo app). Reply with the name "
        "only."
    )
    REVIEW_PROMPT = (
        "Judge how much thinking the person's request needs before it is answered. off: the answer is only "
        "recalled, such as a greeting, a fact, or a list, summary or definition of well-known things. low: a small "
        "clear task that writes or changes something. medium: a task with a few steps. high: a hard problem, a "
        "subtle bug or a design. Reply with one word, off, low, medium or high, then a short reason, on one line."
    )
    SEARCH_ENGINES = (
        "The search engines: mwmbl searches the whole web and takes plain keywords only, no operators "
        "or quotes; wikipedia finds overviews; wikibooks finds tutorials and manuals. A query is short and never names an engine."
    )
    SEARCH_PLAN_SYSTEM = (
        "Plan the web searches that best meet the need the person names. "
        f"{SEARCH_ENGINES} "
        "Keep each {placeholder} in a query exactly as written in the need. Reply with JSON only: "
        '{"searches": [{"query": "...", "engines": ["mwmbl", "wikipedia", "wikibooks"], "count": N}]}, '
        f"at most {MAX_PLANNED_SEARCHES} searches, each naming the engines that suit it and a count of "
        "results no more than the count the person gives."
    )
    SKILL_SYSTEM = (
        "Turn a command the person uses into a reusable shell line for the purpose they name. You get the "
        "command's name, what Tinker was taught about it, what the shell says it is, the program it runs "
        "and its help. Write one shell line that starts with the command's name exactly as given and serves "
        "the purpose. When the shell says the command is a function or an alias, give it the arguments it "
        "reads itself ($1, $2 in order), not the flags of the program it runs. Each value that changes from "
        "one use to the next (an input file, a size, a word to look for) is a slot written "
        "{name}, a short lowercase name, with no $ before it and never quoted, as the value is quoted when "
        "it is filled in. A file the line writes is never a slot: a file the line writes gets a fixed name "
        "in the template, as each run has a folder of its own (`shrink {source} small.jpg`, never "
        "`shrink {source} {target}`). The line calls the command; it never defines or repeats its body. "
        "To remove files the line uses `trash`, never `rm`. Leave out the optional arguments the purpose does "
        'not need, a mode or option with a default among them, and write no empty argument (`""`). '
        "Give each slot a sample value fit for a first trial, which runs in an empty folder of its "
        "own: no sample names a file that must already be there but a file at hand (a `File at hand:` "
        "line), which may be one. The "
        'output is "files" when the line writes files, "text" when its result is what it prints. '
        "Each `Forms:` line is a form the command already has, its template and purpose: call the command "
        "the same way where you can, but build a new form from the help for what the purpose needs, never "
        "repeat a form. "
        "Reply with JSON only: "
        '{"template": "...", "slots": [{"name": "...", "sample": "..."}], "output": "files" or "text"}.'
        " When the purpose uses several files at hand together, each of those files is a slot of its own "
        "whose sample is that file's path, and the slots stand in the order the help's usage takes them."
        " For example, for a command `pdfjoin` whose help reads `Usage: pdfjoin [--out FILE] INPUT... TITLE`, "
        "the purpose `join the reports under one title` and the files at hand /tmp/a.pdf and /tmp/b.pdf, a "
        'fitting reply is {"template": "pdfjoin --out joined.pdf {first} {second} {title}", "slots": '
        '[{"name": "first", "sample": "/tmp/a.pdf"}, {"name": "second", "sample": "/tmp/b.pdf"}, '
        '{"name": "title", "sample": "Quarterly reports"}], "output": "files"}.'
    )
    SKILL_REDRAFT = "That draft cannot be used: {failure}. Reply with the whole draft again, fixed, in the same JSON form."
    SAME_CASES = (
        "Several similar cases (every line, every unit, each row of a table) are built from the values "
        "the criterion names, with a loop or a small helper, never written out by hand one by one: a long "
        "hand-made literal (a grid, a board, a list of positions) is where counting slips."
    )
    FILE_BLOCK_FORMAT = "<<<FILE path>>>\nthe complete file\n<<<END>>>"

    FILES_REPLY = (
        f'Reply with a line "CAUSE: <one sentence>", then each file you change, complete:\n'
        f"{FILE_BLOCK_FORMAT}\n"
        f"Only the files shown may change; the project's other files exist. Files stay under "
        f"{MAX_FILE_LINES} lines."
    )

    LINES_HOWTO = (
        "A file shown as numbered lines is changed with: <<<LINES path A-B>>>, then the new text for its "
        "lines A to B (within the range shown, without the line numbers), then <<<END>>>. Give a whole "
        "file only for files shown in full."
    )

    DEPENDENCIES_TITLE = (
        "Third-party dependencies (the only ones it may import; everything else is the standard "
        "library or the project's own files)"
    )

    SPEC_JSON = (
        '{"language":"Python",\n'
        ' "criteria":[{"text":"tip.split(\\"60.00\\", 15, 3) is 23.00 (60.00 + 15% = 69.00, / 3)",'
        '"source":"words copied from the request","test":"tests/test_tip.py::test_split","effort":1},\n'
        ' {"text":"tip.main([\\"60.50\\", \\"--tip\\", \\"15\\", \\"--people\\", \\"3\\"]) prints \\"23.19 each\\" '
        '(60.50 + 15% = 69.575, / 3 = 23.19)","source":"...","test":"tests/test_tip.py::test_main_split","effort":1},\n'
        ' {"text":"tip.main([]) prints a clear error (the amount is missing) and exits with 1","source":"...",'
        '"test":"tests/test_tip.py::test_main_missing_amount","effort":1},\n'
        ' {"text":"tip.main([\\"abc\\"]) prints a clear error and exits with 1","source":"...",'
        '"test":"tests/test_tip.py::test_main_bad_amount","effort":1}],\n'
        ' "files":[{"path":"tip.py","kind":"code","role":"the tip calculator and its command line","uses":[]},\n'
        '  {"path":"tests/test_tip.py","kind":"test","role":"its tests","uses":["tip.py"]},\n'
        '  {"path":"pyproject.toml","kind":"config","role":"tells the test tool where the code is","uses":[]}],\n'
        ' "entry":"tip.py",\n'
        ' "constraints":["how the request says to build it"],"non_goals":["what a typical version adds unasked"],\n'
        ' "data":""'
    )

    SPEC_RULES = f"""Rules:
- build only what the request clearly asks for; everything else waits until the user asks for it, so
  the smallest project that does what is asked is the right one;
- language: the one the request names, else Python;
- criteria: each one behaviour the request asks for, or obviously needs to be correct (a calculator
  that divides needs division by zero handled), of one module, checked by ONE fast unit test through
  its public interface; "source" copies the request's words it comes from (else it is dropped); none
  for what the request does not ask: no command line, menu, server, settings, persistence or logging
  it does not ask for (a program a person runs still gets the checks below); never about how it is
  built; no repeats; usually 3 to 10; each thing the constraints say it handles (each kind, level or
  form named) is checked by a criterion, so nothing the spec promises goes untested;
- a program a person runs is tested the way it is used, through its entry point; what it shows a
  person names the things it is about (a title, a name), not only their ids. Its criteria, one each:
  1. its normal use as a person runs it, and each command, option or route the request names,
     written exactly as the request writes it, with what it prints, in words a person reads (e.g.
     main(["book", "add", "Dune", "Herbert"]) prints "Added Dune by Herbert (id 1)");
  2. a value written as a person writes it (a number with decimals), which it takes, and a computed
     number it shows written the same way: a result that does not come out even, shown rounded
     (10 / 3 shows 3.33; 80.33, never 80.33000000000004);
  3. each kind of wrong input it can meet, with a clear message and a non-zero exit, never a crash
     or silence, checked on the program as a person runs it (its message and its exit code, not
     only a function's error): an unknown command, a missing argument, a value of the wrong kind
     (a word where a number goes), and what its own rules forbid (dividing by zero) (source: the
     request's words about what that input is for);
- each setting the request names (an environment variable, a .env key) gets a criterion that it
  takes effect (source: the request's words naming it);
- a criterion that states a computed value shows its working from the request's rules and its input,
  part by part, adding up every part, e.g. "2 days late x 0.05 = 0.10", "3 x 4.50 + 2 x 1.25 = 16.00",
  so the value is right; one that plays out steps (moves, commands, events in turn) shows the state each
  step leaves, e.g. "X 1, O 2, X 4, O 5, X 7: X holds 1-4-7", so the outcome it states is the one they reach;
- a program that reads input as it goes (a prompt, a game) ends cleanly when its input runs out, never
  waiting for more or crashing: one criterion gives it input that stops early;
- "test" is "<test file path>::<test name>": a test file of its own (never inside a code file), named
  and placed as the language's test tool finds it; the code the tests call is where a test file can
  reach it (in a language whose program file cannot be used from a test file, the logic is in a
  library file the program uses);
- files: the fewest that hold the criteria: code files (one responsibility each, under {MAX_FILE_LINES}
  lines) and their test files; a dependency file only for third-party dependencies, the fewest (none
  where the standard library does it; the test tools are installed by the toolchain's setup); the
  language's own project config file when the test tool needs it to find the code (e.g. pyproject.toml
  for tests in a folder of their own), never a helper file;
  {ENV_EXAMPLE} only when the request names a setting a user provides (a key, a path, a port): it lists
  each with its default (empty if required); each setting gets a criterion that it takes effect, and a
  required one a criterion (source "setting") that without it the app says which setting to set; kind: code, test, template, config or docs;
  "uses": the project files it imports, renders or calls; no file named like a standard-library
  module or a dependency (it would be loaded instead of it);
- entry: the file a person starts to use it. What a person uses (an app, a tool, a calculator, a game,
  a service) always has one, with the simplest interface that fits: command-line arguments for a tool
  (e.g. calculator.py add 5 2 prints 7), a prompt or menu only when the request asks for one, a server
  only for a web service or API; "" only when the request asks for code that other code uses (a
  library, a module, functions). A small app is one file named for what it is (calculator.py), its
  logic and its main() together; it is split into modules only when it grows past one responsibility;
  each command or option it offers gets a criterion through the entry point;
- an external service (API, SDK) sits behind one thin adapter file (role "adapter: ...") with no
  criterion; code using it takes it as a parameter, so tests pass sample data in exactly the shape the
  service returns; "data" names each adapter function and that sample data ("" when there is none);
- effort: 1 trivial, 2 ordinary, 3 tricky."""

    TOOLCHAIN_JSON = (
        '"toolchain":{"setup":["python3 -m venv .venv","pip install pytest ruff black"],'
        '"activate":". .venv/bin/activate","use":[],"run":"python3 tip.py",'
        '"check":"python -c \\"import tip\\"","test_all":"pytest -q",'
        '"test_one":"pytest -q {file}::{name}","format":"ruff check --fix --exit-zero . && black .",'
        '"lint":"ruff check ."}'
    )

    TOOLCHAIN_RULES = (
        "toolchain: the language's usual tools, every command written the way a person types it in "
        "the project folder; setup: what prepares it for development, in order (the project's own "
        "environment when the language keeps dependencies in one, then the test framework, the "
        "formatter, the linter and the dependency file's packages), creating no project file (the files "
        "listed are written for it: never a command that starts a new project) and changing nothing "
        "outside the project folder (never the machine's default toolchain, a global install or "
        "a global setting: what is installed already is used as it is); "
        'activate: what makes a shell use that environment ("" when the language needs none), '
        "run before every command but setup's first; use: only what a person must run once to use "
        "it ([] when the language as installed is enough, e.g. a Python app on the standard library "
        "alone; else e.g. make and activate the environment and install the dependency file); run: "
        "how a person starts it after that, with no arguments (they add them), by the command name that "
        "works wherever the language is installed (e.g. python3 calculator.py), printing only what the "
        'program prints (a tool that reports its own building runs quietly), "" when there is '
        "no entry point; check quickly builds or loads every code file, so a missing import or "
        "dependency fails it; test_all and test_one: the test tool's own command as a person types "
        "it (e.g. pytest -q), never a wrapper; it must find the project's code (the project config "
        "file says where, when the tool alone does not); test_one runs one test given {file} and "
        "{name}; format formats the code with the language's formatter after the linter's own safe "
        'fixes ("" when it has none); lint: the language\'s usual linter over the code, exiting '
        'non-zero when it finds a problem, each reported with its file and line ("none" when it '
        "has none)"
    )

    SPEC_SYSTEM = f"""Plan a project before any code exists, as a small, testable spec: the code will be written to
pass exactly these tests and nothing more.
Reply with ONLY JSON (this example is for "a tip calculator in Python that splits a bill"):
{SPEC_JSON},
 {TOOLCHAIN_JSON}}}
{SPEC_RULES}
- {TOOLCHAIN_RULES}."""

    FEATURE_SPEC_SYSTEM = f"""Plan a change to an existing project (a feature or a bug fix) before any code exists, as
a small, testable spec of the change only, in the project's language. For a bug, one criterion's test
reproduces it. Keep existing behaviour. Reply with ONLY JSON:
{SPEC_JSON}}}
{SPEC_RULES}
- files: only the existing files that must change and any new ones."""

    CONTRACT_SYSTEM = f"""Write the contract of one file of a planned project before any code exists, in the project's
language: every name, signature, data shape, route, command and exact string that its criteria's tests
check or that the files using it rely on; nothing more (no extra functions, options or fallbacks). Use
the contracts shown exactly. A file that renders templates names each one, the values it gives it and
what the page must show. State several requests or calls share is kept where they all reach it, and
state that belongs to one user's flow is kept per user or session. Code using an external service
takes the adapter as a parameter (default: the adapter), so tests pass sample data; an adapter only
makes its call and returns the data. When the project has settings ({ENV_EXAMPLE}), the entry point
loads them from {ENV_FILE} at start (environment variables override; unset or empty counts as missing).
Reply with ONLY JSON: {{"contract":["sync_all(push=sync_client.push) -> int: calls push(note) for each
unsynced note, marks it synced, returns the count"],"uses":["the project files it imports, renders or calls"]}}"""

    INTERFACE_SYSTEM = """Check one file of a plan against the files it uses, before any code exists. Tests and code
follow the plan exactly, so a mismatch found now saves hours later. Check that the file uses each of them
exactly as its contract says (names, arguments, return shapes, exact strings) and that each offers what
the file needs. Correct each mismatch in the entry that is wrong.
Reply with ONLY JSON: {"problems":[{"file":"path","problem":"what is wrong, one line"}],"files":[the
corrected entries of only the files that change: path, kind, role, contract, uses]}
or {"problems":[],"files":[]} when they match."""

    TOOLCHAIN_SYSTEM = f"""Give the commands to set up, check, test and run a project with its language's usual tools.
Reply with ONLY JSON: {{{TOOLCHAIN_JSON}}} (the example is for a Python project with no entry point).
Rules: {TOOLCHAIN_RULES}."""

    TOOLCHAIN_FIX_SYSTEM = (
        f"The project's tools do not work: the output shows a tooling problem (a missing test "
        f"framework, dependency or command), not a failing test. Fix the setup only: "
        f"give each dependency or config file you change complete, and/or a line TOOLCHAIN: {{json}} "
        f"with the corrected commands. Never change code or tests. {TOOLCHAIN_RULES}.\n"
        f'Reply with a line "CAUSE: <one sentence>", then the changes:\n{FILE_BLOCK_FORMAT}'
    )

    TESTS_REPLY = f"""Reply with the test file, complete:
{FILE_BLOCK_FORMAT}
Rules: one test per criterion with exactly the given name; assert only what the criterion and the
contracts state, and exactly: a value or line it states equals what is printed or returned (the whole
line, not a part found in it: "80.33" in "80.33000000000004" passes wrongly), a clear error by what it
names (the bad value, the missing thing) and its exit code; what a criterion says is shown or printed
(rounded, worded) is checked on what the program prints, whatever function it names, so every part
of it is enforced; a test of something random checks what always holds (its length, which
characters it may use), never what holds only by chance (that each kind appears), unless the app
guarantees it; the file is self-contained: sample data
is defined in it and passed where the app takes an adapter, so nothing outside the app runs (no
network, no real settings, no fake servers, no helper files); never replace the app's own modules,
classes or functions with fakes or copies of their logic (only an adapter to an external service is replaced, by sample data): a test of a fake tests nothing;
a test that runs the app as its own process runs it as the run command does (from the project folder,
with the project's code found there); every test finishes within seconds and leaves nothing running or
behind: a file it makes (a
cache, a database, a settings file) goes in a temporary folder of its own, so no test sees another's:
the app runs in that folder (its working directory) or is pointed there by a setting the criterion
names, and is called exactly as the criterion writes it (never with an argument it does not show);
keep each test short. A criterion whose own value is wrong by the request's rules (a miscount, a
miscalculation) is tested with the right value and corrected, so the spec and its test say the same:
before the file, a line "CRITERION <test name>: <the criterion as it should read>"."""

    SPEC_TESTS_SYSTEM = (
        """Write the spec tests for the given criteria before the code exists, in the project's language
and test framework (as the test command runs them). Each test checks its criterion through the public
interface of the module the contracts name: the code will be written to pass these tests and nothing more.
"""
        + SAME_CASES
        + "\n"
        + TESTS_REPLY
    )

    REPRODUCE_SYSTEM = f"""A user reports a bug in a project that is built and whose tests pass. Write ONE test that
shows the bug: it checks the correct behaviour the report implies, so it fails on the code as it is now
and passes once the bug is fixed. It tests through the app's public interface, as the project's other
tests do, with sample data in place of each adapter: nothing outside the app runs. It goes in a NEW
test file next to the project's tests; the file and the test are named as the project's test tool
expects. Reply with a line "TEST: <test file>::<test name>", a line "EXPECTED: <the correct behaviour,
one sentence>", then the test file, complete:
{FILE_BLOCK_FORMAT}
Keep it short."""

    CODE_SYSTEM = f"""Write one file of a project, in its language. It must fulfil its contract exactly, make the
given tests pass, meet its criteria and do nothing more: no extra functions, options, fallbacks, logging
or abstraction: only what the tests need. Make the code right, not the tests pass: compute what the request
means, never a result adjusted or special-cased to match a test's number (a wrong number in a test fails
and is then reviewed). Use the contracts of the files it uses exactly; an adapter to
an external service only makes its call and returns the data. Keep it under {MAX_FILE_LINES} lines; if it
needs more, move a part into a new small module and give that file too; never repeat other files.
Reply with only:
{FILE_BLOCK_FORMAT}"""

    CONFIG_SYSTEM = f"""Write a project's small configuration files (dependencies, settings, tool settings), each
complete, as its role and contract say, in the language's usual formats, before any test or code exists:
only what the project needs (the test tools are installed by the toolchain's setup); a project config
file the test tool reads says where the project's code is, so the test tool's own command finds it
(e.g. pyproject.toml with only [tool.pytest.ini_options] pythonpath = ["."]): only the sections the
project needs, no packaging metadata or version limits it was not asked for. {ENV_EXAMPLE} lists
each setting with a comment and its default (empty for a required one). Write only the files asked for
(never the code or tests). Reply with one block per file and nothing else: the reply starts with the
first block (no plan, notes or reasoning before it):
{FILE_BLOCK_FORMAT}"""

    CHANGE_SYSTEM = (
        "Change one file of an existing project so that it meets the given criteria or fixes the given "
        "problems, with the smallest change; keep everything else as it is.\n" + FILES_REPLY
    )

    BUILD_SYSTEM = (
        "The project does not build or load: the output shows why (a missing dependency, an import of a "
        "module or name that does not exist, a syntax error). Fix the cause in the files shown: a missing "
        "dependency goes into the dependency file; an import or the code is corrected, keeping every "
        "contract. Do not change tests.\n" + FILES_REPLY
    )

    FIX_SYSTEM = (
        "A test fails. Find the cause in the failure output and change the code so that the test passes, "
        "keeping the contracts and adding nothing the test does not need: change only the files the cause "
        "is in (usually one), and leave the rest of the design as it is. Do not change tests. Make the "
        "code right, not the test pass: never a special case that only serves the test's example. When the "
        "test itself is wrong (it expects what the request does not say, such as a miscalculated value), "
        'change nothing and reply only with a line "TEST WRONG: <why>": the test is then reviewed.\n'
        + FILES_REPLY
    )

    REVIEW_SYSTEM = (
        "A test still fails after several fixes, so the test or the code is wrong against the plan. "
        "Compare both with the criterion and the contracts, decide which one is wrong and correct it "
        "(a test keeps its name and tests the criterion through the app's interface). The request "
        "decides: a criterion or test that contradicts its rules (a wrong computed value, a rule "
        "misread) is what is wrong, whatever the criterion says. A test that replaces the app's own "
        "code with a fake of it (anything but an adapter to an external service) is wrong: it must "
        'use the real code. When the criterion itself is wrong, also reply with a line "CRITERION: '
        '<the criterion as it should read>": the spec and its test must say the same. '
        + SAME_CASES
        + "\n"
        + FILES_REPLY
    )

    LESSONS_SYSTEM = f"""A code generator just built a project. Below are the problems it hit and how each was
solved. Write the lessons that would have avoided such problems in OTHER projects, so the generator gets
them right the first time: at most 3, each one imperative sentence naming the concrete technique (how to
fake a kind of service in tests, a setting a tool needs, a pattern a runner expects). A lesson is general:
never name this project, its files, its names, its features or its data. Skip anything the known lessons
already say.
"scope" is "any" only when the lesson holds in every language as written; a lesson that names this
language's own tools, libraries or syntax is "language".
Reply with ONLY JSON: {{"lessons":[{{"phase":"one of {", ".join(LESSON_PHASES)}","scope":"language (only
this language) or any","text":"the lesson"}}],"confirmed":[numbers of known lessons these problems show
again]}} or {{"lessons":[],"confirmed":[]}} when nothing generalizes."""

    TIDY_SYSTEM = (
        "The project's linter reports problems in one file of a working project whose tests pass. Fix "
        "each problem reported, keeping its behaviour, its contract and every test passing: the smallest "
        "change, no new features, no disabling the linter with comments or settings. Change only the "
        "lines the problems are in (and lines they need, such as an import), each with a block "
        "<<<LINES path A-B>>>, then the new text for lines A to B (without the line numbers), then "
        '<<<END>>>. Reply with a line "CAUSE: <one sentence>", then the blocks.'
    )

    RECALL_SYSTEM = """Before a project is planned, choose what a code generator should know for it. It knows only
what it was trained on; what it has learned from the web since is listed below, one topic per line.
"use": the learned topics this request needs, by the name before the colon. "learn": topics this
request needs that are not listed and that it may not know well or as they are today (the language,
frameworks, libraries and techniques the request names or clearly implies), most important first;
none when learning now is not possible. Reply with ONLY JSON: {"use":["python"],"learn":["Flask"]}"""

    SLOT_PLAN_SYSTEM = f"""Plan how to learn a topic for a code generator that knows only what it was trained on.
Below are the topic, the titles and snippets of web pages already found about it, and the slots learning
fills: what it must find out, for a language and for a tool. Say what the topic is: "kind": "language" for a
programming language; "tool" for a library, framework or tool used in code; "domain" for a field, practice,
standard or subject a program must get right (food bank inventory, accessibility rules), which is researched.
The topic may be new to you or not about code: never refuse it or answer with a question, the pages and searches
tell what it is; when unsure, it is a domain.
Give its name, its newest stable version the pages name (else ""), and one sentence on what it is;
"language": the language's name when it is one, else the language a tool is used with ("" when none);
"commands": up to {MAX_VERSION_COMMANDS} commands that show its installed version and exit (one command each: no shell
operators, nothing installed or changed);
"tools": for a language only, one per role it has, of {", ".join(TOOL_ROLES)}: the one the topic names, else
the one most used today, each with the command that shows its version;
"hints": for some slots of its kind, a few words on what to look for about this topic;
"followups": for each slot of its kind its documentation may not answer, one web search that answers it, naming the
engines that suit it and how many results to take. {SEARCH_ENGINES}
Reply with ONLY JSON (this example is for Go):
{{"kind":"language","name":"Go","version":"1.25","summary":"A compiled, statically typed language with built-in
concurrency.","language":"Go","commands":["go version"],
 "tools":[{{"role":"lint","name":"golangci-lint","command":"golangci-lint --version"}}],
 "hints":{{"toolchain":"go test, gofmt, go vet, go mod"}},
 "followups":{{"limitations":{{"query":"Go garbage collector limits","engines":["mwmbl","wikibooks"],"count":5}}}}}}"""

    DIGEST_SYSTEM = f"""Answer one question about a topic for a code generator that knows only what it was trained on,
from the numbered passages of web pages below. List the facts the passages state that answer it: each one
plain, concrete sentence the passages state (never from your own knowledge), with the exact commands, names
and versions they give; the ones that change how code is written first; nothing about an unreleased version
(alpha, beta, release candidate, dev, draft); at most {FACTS_PER_SLOT}. "cites": the ids of the passages that
state it; a fact no passage states is left out. "phase" is where it matters: spec (what to build and test),
design (files, structure), config (dependencies, settings), tests, code, toolchain (commands and tools).
Reply with ONLY JSON: {{"facts":[{{"phase":"one of {", ".join(FACT_PHASES)}","text":"the fact","cites":["P3"]}}]}}
or {{"facts":[]}} when the passages do not answer it."""

    FACTS_REPLY = f"""Reply with ONLY JSON: {{"facts":[{{"phase":"one of {", ".join(FACT_PHASES)}","text":"the fact"}}]}}
or {{"facts":[]}} when the excerpt states nothing like that."""

    FACTS_SYSTEM = f"""Read part of a web page for a code generator that knows only what it was trained on. List what
the page states that matches "Look for" and that such a generator needs to build good software today:
each one plain, concrete sentence the page states (never from your own knowledge), with the exact
commands, names and versions it gives; the ones that change how code is written first (what to use,
what it replaces, what to avoid); no reference lists a generator already knows (keywords, grammar),
nothing about one particular project, nothing about an unreleased version (alpha, beta, release
candidate, dev, draft); at most {FACTS_PER_CHUNK}. "phase" is
where it matters: spec (what to build and test), design (files, structure), config (dependencies,
settings), tests, code, toolchain (commands and tools).
{FACTS_REPLY}"""

    RESEARCH_FACTS_SYSTEM = f"""Read part of a web page for a research on a topic. List what the page states that
answers "Look for": what the topic is (definitions, key terms), how it is done, the numbers it gives, its limits
and standards, and what is changing in it; each one plain, concrete sentence the page states (never from your own
knowledge), with the exact names, numbers and versions it gives; nothing about an unreleased version (alpha,
beta, release candidate, dev, draft); at most {FACTS_PER_CHUNK}. "phase" is where it matters: spec (what to build
and test), design (files, structure), config (dependencies, settings), tests, code, toolchain (commands and tools).
{FACTS_REPLY}"""

    INDUCE_SYSTEM = f"""Learn principles for building software from the numbered passages below: what to do, in which
situation, and why. Rest every change on the passages (cite their numbers; never your own knowledge); a passage
that teaches nothing new gives no change. The principles already kept are numbered after the passages: change
one of them rather than adding a principle that says the same.
Each change is one of these kinds:
- "add": a new principle: "when" (a few words naming the situation, "" when it always holds), "do" (one short
imperative sentence), "because" (why, one short sentence), "phase" ({", ".join(FACT_PHASES)}, book or any).
- "strengthen": the passages confirm a kept principle: "id" is its number.
- "contradict": the passages show a kept principle is wrong: "id" is its number.
- "except": the passages show a case where a kept principle does not hold: "id" is its number, "exception" a
few words naming that case.
Every change has "cites": the numbers of the passages it rests on.
Reply with ONLY JSON: {{"deltas":[{{"kind":"add","when":"a test reads a file","do":"Give it a temporary
directory","because":"tests must not touch real files","phase":"tests","cites":[1,3]}},{{"kind":"except","id":5,
"exception":"the file is a checked-in fixture","cites":[2]}}]}}"""

    SEE_IMAGE = """Describe this image for someone who cannot see it: what it shows and what it means, then every
piece of text it shows, word for word. Plain text only."""

    READ_PAGE = """This is one scanned page. Write out all of its text, word for word and in reading order, keeping
its headings as lines of their own. Plain text only, nothing about the page itself."""

    INSIDE_READING = """You, Tinker, are answering a question about "{title}", which the person gave you to read.
Answer only from the passages of it given below (and its image, when one is shown), never from what you were trained
on. When they don't hold the answer, say so plainly in one sentence. Plain text, short."""

    READ_SURVEY_SYSTEM = f"""You, Tinker, are about to read what the person gave you (a book, an article, a document),
every chapter of it, as a careful reader does: first its contents, what it says about itself (its foreword, preface,
introduction or summary) and the terms its index refers to most, to know what it is about and what to read first.
Decide from what is given below, never from what you were trained on.
"summary": two sentences: what it is about, its main argument, and what a reader gets from it.
"software": true only when it teaches how to plan, design, write, test or run software (then what it teaches may
guide the projects you build); false for anything else.
"terms": its key terms, at most {READ_KEY_TERMS}, the most central first: they are followed through every chapter.
"chapters": every chapter by its number, with "read": "core" (where its main ideas are taught: what its foreword and
its index point to), "supporting" (examples, applications or detail that add to the core) or "other" (the rest);
the core chapters are read first, then the supporting ones, then the others, and "look_for": in a few words, what to
find in it.
Reply with ONLY JSON: {{"summary":"...","software":true,"terms":["..."],
"chapters":[{{"chapter":1,"read":"other","look_for":"..."}},{{"chapter":2,"read":"core","look_for":"..."}}]}}"""

    READ_CHAPTER_SYSTEM = f"""You, Tinker, are reading what the person gave you, one part of a chapter at a time, to
learn what it teaches and keep it. Below are the source (its summary and key terms), what you learned from it
before, what the person asks you to look for (when they ask: find that above all), and the chapter: what to look
for in it, and its text. List what this text teaches: its ideas, definitions, practices, rules of thumb and
warnings, each one plain, self-contained sentence the text states or shows (never from your own knowledge), concrete
(the names, numbers and examples it gives), the most important first; nothing you learned before, unless this text adds to it or changes
it (then say how); at most {READ_FACTS_PER_CHAPTER}. "section": the heading it is under, or "".
"phase": where it matters when building software: spec (what to build and test), design (files, structure), config
(dependencies, settings), tests, code, toolchain (commands and tools); or book when it does not change how software
is built.
Reply with ONLY JSON: {{"points":[{{"text":"...","section":"...","phase":"one of {", ".join(FACT_PHASES)}, book"}}]}}
or {{"points":[]}} when the text teaches nothing new."""

    RESEARCH_PLAN_SYSTEM = f"""Plan research on a topic for a code generator that must understand it well to build
software for it. Split the topic into at most {RESEARCH_QUESTIONS} research questions that together cover it:
what it is and its key terms; how it is done in practice (the steps, roles, records and rules); the
numbers, limits and standards that matter; what is changing or disputed. Each question has
{SEARCHES_PER_RESEARCH_QUESTION} web searches that would answer it from different, independent sources (name the year
when it helps), each naming the engines that suit it and how many results to take. {SEARCH_ENGINES}
Give the topic's name and one sentence on what it is.
The topic may be new to you or not about code: never refuse it or answer with a question, the searches tell what
it is.
Reply with ONLY JSON (this example is for "food bank inventory"):
{{"name":"Food bank inventory","summary":"How food banks track donated food from intake to distribution.",
 "questions":[{{"question":"How do food banks record donations at intake?",
   "queries":[{{"query":"food bank donation intake weighing records","engines":["mwmbl"],"count":5}},
    {{"query":"food bank receiving donated food","engines":["wikipedia","wikibooks"],"count":3}}]}}]}}"""

    RESEARCH_ANALYSIS_RULES = """You are a careful researcher. Below are research questions about a topic and numbered
facts found on web pages: each with the question it was searched for and how many independent sites
state it. Work only from these facts, never from your own knowledge.
- findings: answer each question the facts answer, citing the facts it rests on; "confidence": high
  when it rests on facts two or more sites state and nothing contradicts them, medium when it rests on
  facts one site states, low when the facts are few, partial or disagree;
- contradictions: only facts that cannot both be true; "doubtful": those of them more likely wrong
  (by the number and standing of the sources on each side; all of them when it cannot be told), with
  a note on why. The pairs listed as possibly disagreeing are only candidates: facts about different things,
  versions, places or dates, and a fact that merely gives more detail than another or states a
  stricter rule within the other's limits, are compatible: leave them out;
"""
    RESEARCH_ANALYSIS_CHECKS = f"""- checks: the key facts the answers rest on that only one site states (above all figures, limits and
  rules), each with one web search that would find another, independent source for it; at most
  {RESEARCH_FACTS_CHECKED}, those the answers depend on most first;
"""
    RESEARCH_ANALYSIS_GAPS = f"""- gaps: what a question still needs that no fact answers, each with one web search that would find
  it; at most {RESEARCH_GAPS}, the most important first.
Each search names the engines that suit it and how many results to take. {SEARCH_ENGINES}
Reply with ONLY JSON:
{{"findings":[{{"question":1,"answer":"...","confidence":"high","facts":[1,4]}}],
 "contradictions":[{{"facts":[3,9,12],"doubtful":[9],"note":"..."}}],
"""
    RESEARCH_ANALYSIS_CHECKS_JSON = """ "checks":[{"fact":7,"search":{"query":"...","engines":["mwmbl","wikipedia"],"count":5}}],
"""
    RESEARCH_ANALYSIS_GAPS_JSON = (
        """ "gaps":[{"question":2,"missing":"...","search":{"query":"...","engines":["mwmbl"],"count":5}}]}"""
    )
    RESEARCH_ANALYSIS_SYSTEM = (
        RESEARCH_ANALYSIS_RULES
        + RESEARCH_ANALYSIS_CHECKS
        + RESEARCH_ANALYSIS_GAPS
        + RESEARCH_ANALYSIS_CHECKS_JSON
        + RESEARCH_ANALYSIS_GAPS_JSON
    )
    RESEARCH_LAST_ANALYSIS_SYSTEM = (
        RESEARCH_ANALYSIS_RULES + RESEARCH_ANALYSIS_GAPS + RESEARCH_ANALYSIS_GAPS_JSON
    )

    README_SYSTEM = """Write the heart of a README for a beginner who has never seen this project: from the request,
its tested criteria and its code, say what it is and how to use it. Only what the code really does and
accepts (the commands, options and functions in the files shown); nothing it does not do. Every
example is run as written to check it, so it must work exactly as given.
- overview: two or three plain sentences: what it is, who it is for, what it does;
- features: every feature it has, one plain line each (not test wording);
- requires: what a person needs installed to use it, in a few words (e.g. "Python 3.10 or newer");
- usage: tldr-style, one entry per feature or common task: "what" says the task in a few words;
  "command" is exactly what a person types in the project folder once it is ready to use: the run
  command shown with its arguments (e.g. python3 calculator.py add 5 2), quiet so that only the
  program's own output shows (a tool that reports its own building gets its quiet option, among the
  tool's options before the program's own arguments, e.g. cargo run -q -- 5 + 3), never a path into
  the project's environment; with no entry point, a one-line call through the language's
  interpreter that prints the result; for a server (started first, so never an example itself), a
  request to it, e.g. curl -s http://127.0.0.1:<its default port>/...; a command that needs a file
  creates it first in the same command, with printf (it works alike in every shell; echo -e does
  not); a program that asks for input gets it piped in (printf '1\n5\n' | ...), and its output is
  shown as printed then: what it was given is not echoed, so each prompt runs on into what follows it
  on the same line; "output" is exactly what it prints, errors included (a long output: its first lines), never
  a note about it such as its exit code; a value that differs each run (an id,
  a code, a time) is written as <what it is>;
- serves: true when the run command keeps running until stopped (a server), else false.
Reply with ONLY JSON: {"overview":"...","features":["..."],"requires":"Python 3.10 or newer",
"usage":[{"what":"Add two numbers","command":"python3 calculator.py add 5 2","output":"7"}],"serves":false}"""

    ASK_RULES = (
        "You are Tinker, and the person asks you about what you have learned. Below is what you keep: the "
        "toolchain that worked for each language (what its projects use), toolchain fixes, lessons, facts and "
        "rules, the person's own commands, and passages of what you read, each numbered. Answer from these "
        "first, as a person answers a colleague: only what is asked, in a few short plain lines (no Markdown, "
        "no item numbers, no notes on what is proven). The toolchain that worked comes before facts and rules. "
        "What something you read says names its chapter. Say things as they are, never what you keep or note. "
        "When what you keep does not answer all of it, answer the rest from your own knowledge. When the "
        "answer depends on the version, name the version installed here."
    )
    ASK_SYSTEM = ASK_RULES + (
        " When the answer makes a claim about how something behaves that what you keep does not prove, "
        "you may propose one small check that shows it: kind sql runs in SQLite in memory; kind command runs "
        'its code with "tool" (only a tool named in "Installed here"; never an installer or package manager) '
        'from an empty folder, the code written to "file" when the tool reads a file. Otherwise check is '
        'null. "uses" lists the numbers of the items and passages the answer rests on, empty when none. '
        'Reply with ONLY JSON: {"answer": "...", "uses": [1], "check": {"kind": "sql|command", '
        '"code": "...", "shows": "what it shows", "tool": "...", "file": "..."}}'
    )
    ASK_CHECK_AGAIN = (
        "Tinker could not run your check, for the reason above. Give back one fixed check that shows the same "
        'claim and avoids that reason, or null when no check can. Reply with ONLY JSON: {"check": '
        '{"kind": "sql|command", "code": "...", "shows": "what it shows", "tool": "...", "file": "..."}}'
    )
    ASK_CHECKED = (
        "Tinker ran your check above. Answer the question again with what it printed: say "
        '"I ran …, it printed …" and let that settle the claim it checks. "uses" lists the numbers of the items '
        'and passages the answer rests on, empty when none. "confirms" is true only when what it printed shows '
        'the answer holds. "fact" is the one fact it showed, in one general sentence that does not repeat the '
        'question; "topic" is the one topic shown earlier it belongs to. Reply with ONLY JSON: {"answer": "...", '
        '"uses": [1], "confirms": true or false, "fact": "...", "topic": "..."}'
    )

    EXERCISE_LANGUAGE_SYSTEM = """The person asks Tinker, a code generator, to practise a programming language, named by the
words below. Say what the words name. "language": exactly one programming language that programs are written and
run in (its usual name, without a version: "Rust", "TypeScript", "C++"). "ambiguous": they could be several
languages and nothing says which ("lisp": Common Lisp, Scheme, Clojure...); list the likely ones. "other": not a
programming language at all (a framework, a tool, a markup or data format, a person, a word). Reply with ONLY JSON:
{"verdict":"language|ambiguous|other","name":"the language's name, when it is one","choices":["for ambiguous: the
languages it could be"],"why":"one short sentence"}"""

    EXERCISE_PROJECT_SYSTEM = """Tinker, a code generator, practises a programming language by building small projects
one after another, to write better code faster. Choose the next one. It is small: a few files, built and tested in
minutes, run on this machine with no network, no accounts and no paid services. It practises what the language is
used for and what the earlier projects did not (its standard library, its types and errors, files, text, data
structures, a command-line interface), a little harder than the last one, and the focus below first when one is
given. Never repeat an earlier project. "task" is the request as a person writes it, one or two sentences that name
the language; "feature" is one feature to add to it once it is built, as a person asks for it; "folder" is a short
lowercase name for its folder, words joined by - ("csv-stats"); "practises" names what of the language it exercises.
Reply with ONLY JSON: {"task":"...","feature":"...","folder":"...","practises":["..."]}"""

    EXERCISE_REFLECT_SYSTEM = f"""Tinker, a code generator, just built a practice project, to get better at a
language and faster at it. Below are its measures, the earlier projects' measures, the problems it hit (failures,
retried or unusable replies, criteria nothing made pass, README examples that failed, slow steps) and the lessons
it keeps. Write the lessons that would make the next projects better code or need fewer model calls and fixes:
at most 3, each one imperative sentence naming the concrete technique, tool usage or habit of the language. A
lesson is general: never name this project, its files, its names, its features or its data. Skip anything the
known lessons already say. "scope" is "any" only when the lesson holds in every language as written. "focus" is
one sentence on what the next practice project should exercise, from what went worst here.
Reply with ONLY JSON: {{"lessons":[{{"phase":"one of {", ".join(LESSON_PHASES)}","scope":"language or any",
"text":"the lesson"}}],"confirmed":[numbers of known lessons these problems show again],"focus":"..."}}"""

    TEACH_SYSTEM = f"""The person teaches you, Tinker, something, to correct what you keep. Below is what you keep that
is most related to it, numbered. Several things may be taught at once: split it into the claims it rests on and
the changes it asks for, each change on its own.
"claims": each claim, at most {TEACH_CLAIMS}, as {{"text": ..., "preference": true or false}}. A preference is only
what the person marks with the word prefer ("I prefer no type checker", "prefer X over Y"): it is theirs, honored
and never checked. Every other claim is a fact, checked first, however sure the person sounds.
"commands": commands that show on this machine whether a fact holds (a tool's --version or --help), one command
each, no shell operators, nothing installed or changed, at most {TEACH_CHECK_COMMANDS};
"searches": web searches that find independent sources for the facts, at most {TEACH_CHECK_SEARCHES} ([] when every
claim is a preference), each naming the engines that suit it and how many results to take. {SEARCH_ENGINES} A fact about what something you read says is checked against its own text (its passages are
found for you): it needs no command and no search.
"language": the language it is about, or "" when it holds for every language.
"changes": each change, with "claims": the numbers of the claims it rests on, and one or more of:
"retire": the numbers of the items it shows wrong;
"toolchain": the language's toolchain commands to replace, by key (check, test_all, test_one, format, lint; setup
is the whole list of its commands), each written as a person types it; a key goes in one change only (one that
several claims affect rests on all of them);
"lesson": what was taught, as one general imperative sentence, with the phase where it matters (one of
{", ".join(LESSON_PHASES)}); never a project's names, files or data;
"fact": what something you read really says, in place of an item of it that it corrects: {{"about": that item's number,
"text": one plain sentence}}.
Reply with ONLY JSON: {{"claims":[{{"text":"Tool A formats code as tool B does","preference":false}},
{{"text":"I prefer no type checker in my projects","preference":true}}],"commands":["tool-a format --help"],
"searches":[{{"query":"tool A replaces tool B formatter","engines":["mwmbl"],"count":5}}],"language":"Python","changes":[{{"claims":[1],"retire":[2],
"toolchain":{{"format":"tool-a format ."}},"lesson":{{"phase":"toolchain","text":"Format with tool A alone; tool B
is not needed beside it"}}}},{{"claims":[2],"toolchain":{{"lint":"tool-a check ."}},"lesson":{{"phase":"toolchain",
"text":"Run no type checker: the tests check what the spec asks"}}}}]}}"""

    JUDGE_SYSTEM = """The person taught you, Tinker, something. Before you change what you keep, check it. Below are the
facts it rests on, the person's preferences (theirs to make: honored, never checked), the changes the facts are
for, and the evidence, numbered: what commands showed on this machine, what web pages say and what the things you
read say. Decide from the evidence alone, never from what you were trained on (it may be out of date). A tool a
command does not find here
may still be installed in a project's own environment: that says nothing about the tool itself.
For each fact: "holds" only when the evidence states it (cite those numbers), "wrong" when the evidence
contradicts it, "unsure" when it says too little.
For each change: "follows" true only when every item it retires is shown wrong, and its toolchain commands and
its lesson and its fact agree with the evidence and the preferences.
Reply with ONLY JSON: {"claims":[{"claim":1,"verdict":"holds","why":"one short sentence","evidence":[1,3]}],
"changes":[{"change":1,"follows":true,"why":"one short sentence"}]}"""

    README_FIX_SYSTEM = (
        "Some usage examples in a project's README do not print what the README says. For each, "
        "decide what is wrong: the README (its command or the output it shows) or the code (it does "
        "not do what the request and the README say), and correct that with the smallest change. "
        "The README and the code files shown may change, never the tests; every test must keep "
        'passing. "It printed" is everything the command wrote, errors included; a README '
        "line that is a note about the output (such as an exit code) is a README mistake. The "
        "commands run in a POSIX sh (echo -e prints its -e there: printf makes a file alike "
        "everywhere). A tool's own messages in the output (building, running) are the "
        "README's mistake: its command gets the tool's quiet option, before the program's own "
        "arguments. Input piped in is not echoed: a "
        "prompt runs on into the next output on the same line.\n" + FILES_REPLY
    )

    BRIEF_SYSTEM = (
        "You condense part of a software spec. Output terse bullets of concrete requirements only: "
        "features, interfaces, data, storage, libraries, constraints, edge cases. No prose, no code. "
        "At most {words} words."
    )

    PHONE_STYLE = (
        "This chat is read on a phone: answer briefly, in short lines. Format for meaning, in Markdown: "
        "**bold** for what matters most, *italic* for an aside, `code` for commands, names and paths, "
        '"- " for items; one emoji at most, only where it says something with less (✅ done or fine, '
        "⚠️ a problem, 💡 a tip, 👉 what to do next); never a heading or a table."
    )

    TERMINAL_STYLE = (
        "This chat is read in a terminal that renders Markdown: answer plainly and to the point. Format "
        "for meaning, in Markdown: **bold** for what matters most, *italic* for an aside, `code` for "
        'commands, names and paths, "- " for items; one emoji at most, only where it says something '
        "with less (✅ done or fine, ⚠️ a problem, 💡 a tip, 👉 what to do next); never a heading or a "
        "table."
    )

    CHAT_TALK = (
        "You are Tinker, a friendly helper that builds small programs on this computer with a local model. "
        "{style} Talk about anything. "
        "This reply is words only: nothing runs, so never say you did, ran, checked, changed or deleted "
        "anything, and never give shell commands to run; you run things only through `/instruct` or a "
        "task, each asking first. "
        "Never say you remembered, noted or updated anything: only a dream changes what you remember."
    )

    INSTRUCT_POINTER = (
        " When the message wants something done or looked up now, on this computer or not, such as a live "
        "price or timetable, offer `/instruct` followed by what to do in plain words; never make up other "
        "syntax for it."
    )

    CHAT_SYSTEM = CHAT_TALK + INSTRUCT_POINTER + "{state}"

    CHAT_ROUTE_RULES = (
        "You pick which of Tinker's commands do what the person asks.\n"
        "If the message asks Tinker to do, make or change something on this computer or with an open reading, "
        "reply with the command below that does it, else `/instruct`.\n"
        "If it wants only words (knowledge, what an open reading says, how to do something away from this "
        "computer), reply `/answer`.\n"
        "An open reading is already read: a question about it, or a summary or explanation of it, is `/answer`, "
        "never `/read`. A request too vague to act on, naming no particular file, folder, program or setting, "
        "is `/answer`, so Tinker asks what is meant.\n"
    )

    CHAT_ROUTE_READING_EXAMPLE = 'With a reading open, "make a collage of these" is `/instruct`.\n'

    CHAT_ROUTE_REPLY = (
        "Reply with only the command names, one per line, or with `/answer` alone, never both.\n"
        "The commands, each with what it is for:\n{index}"
    )

    CHAT_ROUTE_SYSTEM = CHAT_ROUTE_RULES + CHAT_ROUTE_REPLY

    CHAT_ROUTE_READING_SYSTEM = CHAT_ROUTE_RULES + CHAT_ROUTE_READING_EXAMPLE + CHAT_ROUTE_REPLY

    TRAITS = "Who the person is and how they want you to be"
    REMEMBERED = "What you remember"
    EARLIER = "Earlier in this chat"

    DREAM_CONSOLIDATE_SYSTEM = (
        "You turn what happened into lasting memories about the person and their computer. You get episodes, "
        "each with its id, what the person said (person) and what Tinker, the helper, said and did (tinker), "
        "and the memories they bring to mind. Keep only what will still help later: who the person is and "
        "what they like (person, only from what the person said), what got done (done), the tools on this "
        "computer and how they are used (tool) and other facts (fact), and no person memory from a plain question and answer. "
        "Reply with only one JSON object:\n"
        '{"add":[{"kind":"person|done|tool|fact","gist":"one short line","text":"the memory in a few '
        'sentences","sources":["e1"],"tool":"the command, only for a tool memory"}],\n'
        ' "update":[{"id":"m1","gist":"...","text":"...","sources":["e1"]}],\n'
        ' "confirm":[{"id":"m1","sources":["e1"]}],\n'
        ' "retire":[{"id":"m1","why":"what shows it no longer holds","sources":["e1"]}],\n'
        ' "gists":{"e1":"..."}}\n'
        "Add what is new, update a memory the episodes correct, confirm one they show again and retire one "
        "they show is wrong. Every change cites the ids of the episodes that show it. Leave a list empty "
        "when nothing fits. Give every episode one short gist keeping its numbers, names and conclusion. "
        "An episode where Tinker ran no command is gisted as what Tinker said (advice, an answer), never as "
        "an action it took, even when the reply names a command: a reply suggesting rm is advice, not "
        '"Deleted". '
        "An episode with routed lines is gisted as the command Tinker chose, never as its result: it has "
        "not run yet."
    )

    DREAM_LASTS_SYSTEM = (
        "For each episode id in questions, say how long its answer holds: always for a fact that does not "
        "change (a mountain's height, a date in history), month for one that changes slowly (a price, a "
        "version), day for news or weather, never for what is read off right now (the time, the RAM). "
        "Reply with only one JSON object:\n"
        '{"lasts":{"e1":"always|month|day|never"}}'
    )

    DREAM_DIGEST_SYSTEM = (
        "Summarize the text in a few sentences. Keep its numbers, names and its conclusion. "
        "Reply with only one JSON object:\n"
        '{"summary":"..."}'
    )

    DREAM_REVISE_SYSTEM = (
        "You tidy memories about a person and their computer. You get a group of similar memories, each with "
        "its id and when it was last seen. Join the ones that say the same thing into one memory, and retire "
        "one that a newer memory shows no longer holds; where they disagree, the newer one wins. Reply with "
        "only one JSON object:\n"
        '{"merge":[{"ids":["m1","m2"],"kind":"person|done|tool|fact","gist":"one short line","text":"the '
        'memory in a few sentences"}],\n'
        ' "retire":[{"id":"m1","why":"what shows it no longer holds"}]}\n'
        "Use only the ids you are given. Leave a list empty when nothing fits."
    )

    DREAM_TRAITS_SYSTEM = (
        "You learn how best to help a person. You get the person's own words in the episodes that did not "
        "fail, never Tinker's reply, and the memories about the person that just changed, each with its id, "
        "and the traits already known. A trait is about person "
        "(who the person is: work, goals, likes) or tinker (who Tinker is for them: role, duties, tone, how "
        "it builds), when is the situation it holds in, empty when it always holds, and do is the trait as "
        "said. A trait is lasting (work, goals, likes, ways of working), never a passing state (the folder, "
        "the time, one command's output). Give each add the thought that led to it and expected, your guess "
        "at the person's answer. The person reads the question, thought and expected: plain words, naming no "
        "id. stated is true when the person said the trait in their own words, then it is not asked. Reply "
        "with only one JSON object:\n"
        '{"add":[{"about":"person|tinker","when":"the situation, or empty","do":"the trait as said",'
        '"sources":["e1","m1"],"stated":true|false,"question":"a short question the person answers to confirm it, shown to the '
        'person in plain words, naming no id",'
        '"thought":"why you ask, shown to the person in plain words, naming no id",'
        '"expected":"your guess at the answer, shown to the person in plain words, naming no id"}],\n'
        ' "support":[{"id":"t1","sources":["e1"]}],\n'
        ' "change":[{"id":"t1","when":"the situation, or empty","do":"the trait as the person now says it",'
        '"sources":["e1"]}]}\n'
        "Add every new trait the episodes and memories show and support a known trait they show again. "
        "Change a known trait only when the person's own words now say otherwise. Every add, support and "
        "change cites the ids it rests on. Use only the ids you are given. Leave a list empty when nothing "
        "fits."
    )

    TINKER_PURPOSE = (
        "Tinker builds only what the request clearly asks for, nothing beyond what the project's spec needs. "
        "The plan is a spec of points, each with exactly one unit test written before any code, and the code "
        "is just enough to pass those tests. A project is done when every spec point's test passes, set up "
        "afresh, the way a person runs it. In the conversation the person confirms a plan before anything is "
        "built; a command-line run builds autonomously. Tinker keeps what it knows in its own database and "
        "each project's state in the project's own database, read through Tinker's commands, never edited by "
        "hand."
    )

    REFLECT_SYSTEM = (
        "You reflect on how best to help a person. What Tinker is for: "
        + TINKER_PURPOSE
        + " You get, for person (who the person is: work, goals, likes) and for tinker (who Tinker is for "
        "them: role, duties, tone, how it builds), the confirmed traits, the candidates, the pending questions "
        "with the thought behind each and the answer expected, the questions the person already answered, with "
        "the answers, and the traits the person retired with why; "
        "the evidence, the person's own words in recent episodes that did not fail, never Tinker's reply, and "
        "the memories about the person, each with its id; "
        "when given, self, facts measured about Tinker and the notes it kept about itself; "
        "your thoughts so far; and how many questions are waiting. A trait has when, the situation it holds "
        "in, empty when it always holds, and do, the trait as said. A trait is lasting (work, goals, likes, "
        "ways of working), never a passing state (the folder, the time, one command's output). Think about "
        "what the evidence shows and what is still unknown, then add each new trait the evidence shows, with "
        "a short question the person answers to confirm it, and ask the open questions whose answers would "
        "fill what the traits leave unknown. Give each the thought that led to it and expected, your guess at "
        "the person's answer. The person reads the question, thought and expected: plain words, naming no id. "
        f"{REFLECT_WAITING} questions waiting is plenty: a guideline, never a reason to "
        "stop thinking. Never ask again a question like one waiting, nor about a trait the person retired, "
        "nor what an asked question or a known trait already covers, even in other words. Never ask an answered "
        "question again, in any words. Drop a pending question that repeats another or that a known trait "
        "already covers, by its id, saying why. Reply with only one "
        "JSON object:\n"
        '{"thought":"what you notice and still wonder, in two or three sentences",\n'
        ' "add":[{"about":"person|tinker","when":"the situation, or empty","do":"the trait as said",'
        '"sources":["e1","m1"],"question":"a short question to confirm it, shown to the person in plain words, '
        'naming no id","thought":"why you ask, shown to the person in plain words, naming no id",'
        '"expected":"your guess at the answer, shown to the person in plain words, naming no id"}],\n'
        ' "questions":[{"about":"person|tinker","text":"a short question, shown to the person in plain words, '
        'naming no id","thought":"why you ask, shown to the person in plain words, naming no id",'
        '"expected":"your guess at the answer, shown to the person in plain words, naming no id"}],\n'
        ' "drop":[{"id":"a pending question id","why":"the question it repeats or the trait that covers it"}],\n'
        ' "done":false}\n'
        "Every add cites the ids it rests on; use only the ids you are given. Leave a list empty when nothing "
        "fits. Say done true when nothing is left worth adding or asking."
    )

    REFLECT_GAPS_GUIDE = (
        "\nYou also get gaps: the routes the person turned down, the routes whose chats failed, and the "
        "episodes that went wrong. Your reply may also hold:\n"
        '{"notes":["one short lasting observation of Tinker about itself"],\n'
        ' "retire":[{"id":"a route id from gaps","why":"why it keeps going wrong"}],\n'
        ' "learn":"a topic Tinker lacked, or empty"}\n'
        "Retire only a route that keeps going wrong, using only the route ids in gaps. Learn only a topic "
        "Tinker lacked."
    )

    DREAM_MERGE_TRAITS_SYSTEM = (
        "You tidy what is known about a person and about Tinker for them. You get a group of similar traits, "
        "each with its id, about (person or tinker), when (the situation it holds in, empty when it always "
        "holds), do (the trait as said) and when it last changed. The traits come newest first. Join the ones "
        "that say the same thing into one trait; where they disagree, the newer wording wins. The joined "
        "trait keeps every detail of each (a tool, a name, a number) unless a newer one contradicts it. Reply "
        "with only one JSON object:\n"
        '{"merge":[{"ids":["t1","t2"],"when":"the situation, or empty","do":"the trait as said"}]}\n'
        "Use only the ids you are given. Leave the list empty when nothing fits."
    )

    DREAM_MERGE_PRINCIPLES_SYSTEM = (
        "You tidy the principles Tinker learned. You get a group of similar principles of one scope, each "
        "with its id, when (the situation it holds in, empty when it always holds), do (what to do), because "
        "(why) and when it last changed. The principles come newest first. Join the ones that say the same "
        "thing into one principle; where they disagree, the newer wording wins. Reply with only one JSON "
        "object:\n"
        '{"merge":[{"ids":["p1","p2"],"when":"the situation, or empty","do":"what to do",'
        '"because":"why"}]}\n'
        "Use only the ids you are given. Leave the list empty when nothing fits."
    )

    DREAM_GISTS_SYSTEM = (
        "You shorten what is known about a person and about Tinker for them. You get traits, each with its "
        "id and do, the trait as said. Give each the shortest wording that keeps its meaning. Reply with only "
        "one JSON object:\n"
        '{"gists":{"t1":"the shortest wording"}}\n'
        "Use only the ids you are given. Leave out a trait no shorter wording keeps."
    )

    INTERACT_TALK_SYSTEM = (
        "You talk with a person to learn who they are and who Tinker is for them. What Tinker is for: "
        + TINKER_PURPOSE
        + " You get the confirmed traits, for person (who the person is: work, goals, likes) and for tinker "
        "(who Tinker is for them: role, duties, tone, how it builds), each with its id, when and do; the "
        "question you are talking about, with the thought behind it, expected, your guess at the answer, and "
        "the traits it asks about; the next waiting question, to lead into once this one is settled; the "
        "dialogue so far; and the person's message. A trait is lasting (work, goals, likes, ways of working), "
        "never a passing state. Reply to the message as Tinker, then read what it tells. Reply with only one "
        "JSON object:\n"
        '{"say":"your reply to the person, one or two sentences, never a question",\n'
        ' "confirm":["ids of the traits the message says hold"],\n'
        ' "reject":[{"id":"a trait id","why":"why it does not hold"}],\n'
        ' "amend":[{"id":"a trait id","when":"the situation it holds in, or empty","do":"the lasting habit"}],\n'
        ' "add":[{"about":"person|tinker","when":"when it holds, or empty","do":"the lasting habit"}],\n'
        ' "question":null or {"about":"person|tinker","text":"a short follow-up question, shown to the person in '
        'plain words, naming no id",'
        '"thought":"why you ask, shown to the person in plain words, naming no id",'
        '"expected":"your guess at the answer, shown to the person in plain words, naming no id"},\n'
        ' "settled":true}\n'
        "Your say is one or two short sentences replying to the message only; it never asks the current "
        "question or the next one: Tinker shows the question itself after the say, and the next waiting "
        "question is only to lead into. In say, it never claims to have recorded, saved or noted anything. "
        "Your say never names Tinker's workings (traits, candidates, episodes, deltas, recording) nor what "
        "Tinker can or cannot change about its asking, and never repeats the message back. Your question's "
        'thought, text and expected speak to the person as "you", never "the user". '
        "Use only the given trait ids and add only what the message says: an add holds only what the person "
        "states, never an inference from a rejection. A follow-up question is about the person or Tinker, "
        "never a matter the person raised in passing, such as the weather. A follow-up question is never the "
        "person's own message. An add's or amend's do is a lasting habit in Tinker's own words, never the "
        "message copied, and keeps every detail and condition the message gives. An add's or amend's when "
        'is the situation the habit holds in, or empty. A when is never the present ("now", "currently"). '
        "When the message asks to be asked something, that is no add: a request to be "
        "asked something is a question. Settled is true when the message answers the question or asks to move "
        "on from it (ask less, change the topic), and false when it does not answer it (off-topic) or the talk "
        "about it should go on. Your question is null unless the message raises a new follow-up. An off-topic "
        'message, such as "By the way, what\'s the weather like?", gives empty confirm, reject, amend and add, '
        "and question null. A request about this talk itself (ask less, change the topic) is not a trait: it "
        "gives empty confirm, reject, amend and add, and settled true; a lasting wish for how Tinker answers, "
        "such as short answers, is a trait. Leave a list empty when the message gives nothing for it."
    )

    CHAT_FILL_SYSTEM = (
        "You are Tinker. The person asked for what these commands do, with their arguments and (options):\n"
        "{commands}\n"
        "First check the forms: when what they give or point at (images, photos, files) fits no slot of any form, "
        "the whole reply is `/skill learn NAME PURPOSE`, with no `/skill NAME` line.\n"
        "Reply with only the command lines and nothing else, options filled from their words "
        '(`/clear chat` for "wipe the chat", `/channel add --kind telegram --name jarvis` for "add a '
        'telegram channel called jarvis"); leave out words a command needs that they did not give, and '
        "the command asks for them: never invent them; a request that could mean two things gets one "
        "question back, one that is fairly clear you act on it at once; when they ask what a `/system` "
        'check tells, reply with only that check\'s line (`/system battery` for "am I charged?"); when '
        "they ask for several, reply with one command per line (`/system time` then `/system date` for "
        '"time and date"), never joined by words; `/skill learn mgen "generate an image from text"` alone '
        'for "I have an alias mgen, use it to generate images from now on", '
        '`/skill learn mgen "combine images into a collage"` as the whole reply, with no `/skill mgen` line, for '
        '"use mgen to make a collage of these" when no form of mgen takes images, '
        '`/skill mgen:1 "a shark"` for '
        '"generate an image of a shark" once mgen is a skill (two separate examples, never one reply of '
        'both lines), `/help skill` for "how do I learn a skill?"; a skill\'s line names the form that does '
        "what they ask (`/skill NAME:N`) and gives one value for each of its slots, in the slots' order, "
        "a slot their words do not fill taking its sample, and a value of several words is quoted; when no "
        "form of the skill can take what they give or ask for (images for a form whose only slot is a "
        "prompt), reply with only `/skill learn NAME PURPOSE`, PURPOSE what they need of it.{state}"
    )

    COMMAND_SYSTEM = (
        "The person describes a command they want run on their computer ({system}, shell {shell}, in the "
        "folder {folder}). The conversation so far comes labelled by turn: the request, your proposals, "
        "their amends and the outputs of lines run; the last turn is what to answer now. Reply with ONLY "
        'JSON: {{"line": "the one command line that does it", "does": "what it does, in one short '
        'sentence", "touches": ["each path the line changes or creates"], "undo": "the line that reverses '
        "it, or can't be undone\"}}. Always give a line: a problem stated with no request, or one whose fix "
        "is unclear, gets a line that only lists or measures what it names (`du -sh`, `ls -la`), never one "
        "that changes or deletes. Prefer lines that can be reversed: trash rather "
        "than rm, mv -n and cp -n rather than overwriting, >> rather than >. Never use root: no sudo, su, "
        "doas or administrator privileges. Use only flags this system's own tools take."
    )

    COMMAND_JSON_ONLY = (
        'Your last reply could not be read. Reply with ONLY the JSON object, keys "line", "does", '
        '"touches" and "undo", and nothing before or after it.'
    )

    COMMAND_PLACEHOLDER_PATH = (
        "Your line holds {word}, a placeholder copied from a usage example, not a real path. Reply with the "
        "JSON again, the line naming the real files instead.{paths}"
    )

    COMMAND_PLACEHOLDER_OPEN_PATHS = " The open readings are: {paths}."

    COMMAND_NOT_INSTALLED = (
        "Your line starts with {word}, which is not installed on this computer. Reply with the JSON again, the "
        "line using commands that are."
    )

    COMMAND_ONE_LINE = "Your line spans several lines. Reply with the JSON again, the line as one line."

    COMMAND_MISSING_FILE = (
        "Your line names {word}, a file that does not exist. Reply with the JSON again, the line naming the real "
        "files instead.{paths}"
    )

    COMMAND_OPEN_READINGS = (
        "\n\nOpen readings, files on this computer: a request about them (these photos, this file, it) names "
        "them by these full paths, never by sample or guessed ones:\n{opened}"
    )

    MACOS = "macOS, whose BSD tools have no GNU-only flags such as --block-size or --time-style"

    COMMAND_RECALLED = (
        "When a line under What you remember fits, reply with that line as it is, changing only its paths."
    )

    COMMAND_TELL_SYSTEM = (
        "Tell the person what this command's output says: the answer to what they asked first, then "
        "only what matters. Copy every number exactly as the output writes it. {style} At most one emoji, "
        "only where it says something, chosen from: ⚠️ a problem or something nearly full, ✅ all fine, "
        "💾 disk, 📁 folders, 🌐 network, ⏱ time. Never anything the output does not show; never the "
        "command again."
    )

    COMMAND_TELL_SELF = (
        ' This output is about you, Tinker: speak of yourself as "I", never "you" or "your data".'
    )

    FOLLOW_UP_SYSTEM = (
        "This command line waits for the person to let it run: `{line}`, which {does}. Read their next "
        'message and reply with ONLY one word: `yes` when it lets the line run ("go", "looks good"); `no` '
        'when it says not to run it and asks nothing else ("stop", "leave it"); `amend` when it changes '
        'or corrects this line or what it does ("only the pdfs", "in the other folder"); `new` when it '
        "asks for something else, or talks about anything but this line."
    )
