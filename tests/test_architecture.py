import ast
import builtins
import io
import re
import runpy
import sys
import tokenize
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
LAYERS = (
    "messages",
    "text",
    "store",
    "settings",
    "formats",
    "memory.memories",
    "logger",
    "system",
    "commands",
    "jobs",
    "instructions",
    "sandbox",
    "knowledge.checks",
    "chat.ledger",
    "prompts",
    "workspace",
    "model.quality",
    "model.models",
    "model.thinking",
    "build.project",
    "web.fetcher",
    "web.search",
    "web.passages",
    "web.internet",
    "ranking",
    "memory.routes",
    "memory.housekeeping",
    "lines",
    "skills",
    "chat.markup",
    "chat.console",
    "chat.shell",
    "chat.reports",
    "desk",
    "chat.channels",
    "knowledge.principles",
    "knowledge.library",
    "knowledge.slots",
    "knowledge.curriculum",
    "knowledge.graph",
    "memory.reflection",
    "memory.dream",
    "memory.interview",
    "shelf",
    "knowledge.tutor",
    "practice",
    "build.session",
    "build.plan",
    "build.code",
    "build.finish",
    "build.cycle",
    "tinker",
    "cli",
)


def imports_of(module):
    tree = ast.parse(module_path(module).read_text(encoding="utf-8"))
    top, inner = set(), set()
    nested = {
        id(node)
        for function in ast.walk(tree)
        if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef))
        for node in ast.walk(function)
        if node is not function
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (target := imported_package_path(module, node)) is not None:
            names = [module_named(target, alias.name) for alias in node.names]
            (inner if id(node) in nested else top).update(names)
    return top, inner


def module_path(module):
    return ROOT / "tinkerkit" / f"{module.replace('.', '/')}.py"


def package_modules():
    return {module_of(path) for path in (ROOT / "tinkerkit").rglob("*.py") if path.name != "__init__.py"}


def module_of(path):
    package = ROOT / "tinkerkit"
    if not path.is_relative_to(package):
        return path.stem
    return ".".join(path.relative_to(package).with_suffix("").parts)


def imported_package_path(module, node):
    if node.level:
        base = module.split(".")[: -node.level]
        return ".".join([*base, *([node.module] if node.module else [])])
    if node.module == "tinkerkit":
        return ""
    if (node.module or "").startswith("tinkerkit."):
        return node.module.removeprefix("tinkerkit.")
    return None


def module_named(target, name):
    dotted = f"{target}.{name}" if target else name
    known = package_modules()
    parts = dotted.split(".")
    prefixes = (".".join(parts[:size]) for size in range(len(parts), 0, -1))
    return next((prefix for prefix in prefixes if prefix in known), target)


@pytest.mark.spec("ARCH-1")
@pytest.mark.parametrize("module", LAYERS)
def test_each_module_imports_only_the_modules_listed_above_it(module):
    above = set(LAYERS[: LAYERS.index(module)])
    top, inner = imports_of(module)
    assert top <= above, f"{module} imports {sorted(top - above)} at module level"
    allowed_inner = above | ({"chat.channels"} if module in ("desk", "chat.console") else set())
    assert inner <= allowed_inner, f"{module} imports {sorted(inner - allowed_inner)} inside a function"


@pytest.mark.spec("ARCH-1")
def test_every_module_of_the_package_is_in_the_layers():
    assert package_modules() == set(LAYERS)


@pytest.mark.spec("ARCH-2")
def test_without_the_channels_plugin_the_conversation_has_no_chats(monkeypatch):
    from tinkerkit import desk

    real_import = builtins.__import__

    def no_channels(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "chat.channels" and level == 1 or name == "tinkerkit.chat.channels":
            raise ImportError("no plugin")
        return real_import(name, globals, locals, fromlist, level)

    installed_plugin = types.SimpleNamespace(Channels=types.SimpleNamespace(enabled=lambda: ["telegram"]))
    monkeypatch.setitem(sys.modules, "tinkerkit.chat.channels", installed_plugin)
    monkeypatch.setattr(builtins, "__import__", no_channels)
    assert desk.chat_channels() == []


def program_files():
    return [*(ROOT / "tinkerkit").rglob("*.py"), ROOT / "tinker.py"]


@pytest.mark.spec("ARCH-3")
def test_only_the_model_web_and_channel_modules_open_connections():
    network = {"urllib.request", "http.client", "urlopen", "HTTPSConnection"}
    users = set()
    for path in program_files():
        text = path.read_text(encoding="utf-8")
        if any(f"import {name}" in text or f"{name}(" in text for name in network):
            users.add(module_of(path))
    assert users <= {
        "model.models",
        "web.internet",
        "web.fetcher",
        "web.search",
        "chat.channels",
        "knowledge.library",
    }, users
    knowledge = (ROOT / "tinkerkit" / "knowledge" / "library.py").read_text(encoding="utf-8")
    assert "urlopen(" not in knowledge, "knowledge goes online only through Internet and Ollama"
    for plugin in ("web.fetcher", "web.search"):
        assert importers_of(plugin) == {"web.internet"}, plugin
    runners = {
        module_of(path) for path in program_files() if "subprocess.Popen(" in path.read_text(encoding="utf-8")
    }
    assert runners <= {"workspace", "settings", "desk", "jobs", "instructions", "skills"}, runners


def importers_of(module):
    return {importer for importer in package_modules() if module in set.union(*imports_of(importer))}


@pytest.mark.spec("ARCH-4")
def test_only_home_knows_where_the_home_is():
    for path in program_files():
        if module_of(path) == "settings":
            continue
        text = path.read_text(encoding="utf-8")
        assert "Home.root /" not in text and '"tinker.db"' not in text, (
            f"{path.name} names a path inside the home"
        )
        assert not re.search(r"\b[A-Z_]+_(FILE|DIR)\s*=\s*HOME\b", text), path.name


@pytest.mark.spec("SES-1")
def test_every_phase_works_through_the_session():
    from tinkerkit.build import session
    from tinkerkit.build.code import Verifier
    from tinkerkit.build.plan import SpecWriter

    assert issubclass(SpecWriter, session.Phase) and issubclass(Verifier, session.Worker)
    for module in ("build.plan", "build.code", "build.finish", "cli"):
        top, inner = imports_of(module)
        assert "build.session" in top, f"{module} takes its phases from the session"


PRAGMA_RE = re.compile(r"# noqa(: [A-Z]+\d+(, [A-Z]+\d+)*)?")


def every_source_file():
    return sorted([*program_files(), *(ROOT / "tests").glob("*.py")])


def comments_of(path):
    text = path.read_text(encoding="utf-8")
    return [
        (token.start[0], token.string)
        for token in tokenize.generate_tokens(io.StringIO(text).readline)
        if token.type == tokenize.COMMENT
    ]


def allowed(path, line, comment):
    shebang = path.name == "tinker.py" and line == 1 and comment.startswith("#!")
    return shebang or bool(PRAGMA_RE.fullmatch(comment))


def docstrings_of(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [
        getattr(node, "name", "the module")
        for node in ast.walk(tree)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        and ast.get_docstring(node, clean=False) is not None
    ]


@pytest.mark.spec("ARCH-5")
@pytest.mark.parametrize("path", every_source_file(), ids=lambda path: path.name)
def test_no_comment_but_the_shebang_and_pragmas(path):
    unwanted = [(line, comment) for line, comment in comments_of(path) if not allowed(path, line, comment)]
    assert not unwanted, f"{path.name} has comments: {unwanted}"


@pytest.mark.spec("ARCH-5")
@pytest.mark.parametrize("path", every_source_file(), ids=lambda path: path.name)
def test_no_docstring(path):
    assert not docstrings_of(path), f"{path.name} has docstrings: {docstrings_of(path)}"


@pytest.mark.spec("ARCH-6")
@pytest.mark.parametrize("version", [(3, 14, 2), (3, 9, 6), (2, 7, 18)])
@pytest.mark.parametrize("platform", ["darwin", "linux", "win32"])
def test_tinker_py_refuses_every_python_below_3_15_before_importing_tinkerkit(monkeypatch, version, platform):
    said = ".".join(map(str, version))
    monkeypatch.setattr(sys, "version_info", version)
    monkeypatch.setattr(sys, "version", f"{said} (main) [Clang]")
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setitem(sys.modules, "tinkerkit", None)
    with pytest.raises(SystemExit) as refused:
        runpy.run_path(str(ROOT / "tinker.py"), run_name="tinker")
    assert (
        refused.value.code
        == f"Tinker needs Python 3.15 or newer; this is {said}. On a Mac: brew install python"
    )


@pytest.mark.spec("ARCH-6")
def test_tinker_py_lets_a_3_15_prerelease_through_to_tinkerkit(monkeypatch):
    monkeypatch.setattr(sys, "version_info", (3, 15, 0, "alpha", 1))
    monkeypatch.setitem(sys.modules, "tinkerkit", None)
    with pytest.raises(ImportError):
        runpy.run_path(str(ROOT / "tinker.py"), run_name="tinker")


@pytest.mark.spec("ARCH-6")
def test_tinker_py_starts_tinkerkit_on_python_3_15():
    started = runpy.run_path(str(ROOT / "tinker.py"), run_name="tinker")
    assert started["cli"].main
