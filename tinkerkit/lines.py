import os
import shlex
from pathlib import Path

ROOT_VERBS = {"sudo", "su", "doas"}
UNDONE_VERBS = {"rm", "dd", "kill"}
UNDONE_FLAGS = {"git reset": {"--hard"}, "git push": {"--force", "-f"}, "chmod": {"-R"}}
OVERWRITES = {">", ">|"}
FIND_RUNS = {"-exec", "-execdir", "-ok", "-okdir"}


class LineRisk:
    refusal = ""

    def __init__(self, line):
        self.line = line

    @staticmethod
    def of(line, folder):
        try:
            words_of = commands(line)
        except ValueError:
            return UndoneRisk(line)
        if any(is_root(words) for words in words_of):
            return RootRisk(line)
        if any(is_undone(words, Path(folder)) for words in words_of):
            return UndoneRisk(line)
        return NoRisk(line)


class RootRisk(LineRisk):
    refusal = "needs root"


class UndoneRisk(LineRisk):
    refusal = "cannot be undone"


class NoRisk(LineRisk):
    pass


def commands(line):
    lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    found, words = [], []
    for token in lexer:
        if token and set(token) <= set(";&|()"):
            found.append(words)
            words = []
        else:
            words.append(token)
    return [words for words in [*found, words] if words]


def is_root(words):
    verb = Path(words[0]).name
    return verb in ROOT_VERBS or (verb == "osascript" and "with administrator privileges" in " ".join(words))


def is_undone(words, folder):
    verb = Path(words[0]).name
    flagged = UNDONE_FLAGS.get(" ".join([verb, *words[1:2]]), UNDONE_FLAGS.get(verb, set()))
    return (
        verb in UNDONE_VERBS
        or bool(flagged & set(words))
        or any(
            word in OVERWRITES and target != os.devnull and (folder / target).exists()
            for word, target in zip(words, words[1:])
        )
        or (verb == "find" and finds_to_undo(words[1:], folder))
    )


def finds_to_undo(arguments, folder):
    return "-delete" in arguments or any(
        word in FIND_RUNS and is_undone(arguments[at + 1 :], folder) for at, word in enumerate(arguments[:-1])
    )
