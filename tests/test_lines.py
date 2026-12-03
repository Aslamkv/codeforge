import pytest

from tinkerkit.lines import LineRisk, NoRisk, RootRisk, UndoneRisk


@pytest.mark.spec("INS-3")
@pytest.mark.parametrize(
    "line",
    [
        "sudo ls",
        "su -c ls",
        "doas ls",
        "/usr/bin/sudo ls",
        "ls && sudo reboot",
        "echo hi | sudo tee /etc/x",
        """osascript -e 'do shell script "ls" with administrator privileges'""",
    ],
)
def test_line_risk_finds_root_lines(tmp_path, line):
    risk = LineRisk.of(line, tmp_path)
    assert isinstance(risk, RootRisk)
    assert risk.refusal == "needs root"


@pytest.mark.spec("INS-3")
@pytest.mark.parametrize(
    "line",
    [
        "rm -rf build",
        "dd if=/dev/zero of=disk.img",
        "git reset --hard HEAD~1",
        "git push --force",
        "git push -f origin main",
        "kill 123",
        "chmod -R 755 .",
        "ls; rm x",
        "ls || rm x",
        "echo 'unclosed",
        "find . -delete",
        "find . -name '*.log' -exec rm {} \\;",
        "find . -exec rm -f {} +",
        "find . -execdir rm {} ';' -print",
        "find . -ok rm {} \\;",
        "find . -okdir git reset --hard \\;",
    ],
)
def test_line_risk_finds_irreversible_lines(tmp_path, line):
    risk = LineRisk.of(line, tmp_path)
    assert isinstance(risk, UndoneRisk)
    assert risk.refusal == "cannot be undone"


@pytest.mark.spec("INS-3")
@pytest.mark.parametrize(
    "line",
    [
        "ls -la",
        "git reset HEAD x",
        "git push",
        "chmod 644 x",
        "echo hi > new.txt",
        "echo hi >> kept.txt",
        "trash x",
    ],
)
def test_line_risk_passes_reversible_lines(tmp_path, line):
    (tmp_path / "kept.txt").write_text("")
    risk = LineRisk.of(line, tmp_path)
    assert isinstance(risk, NoRisk)
    assert risk.refusal == ""


@pytest.mark.spec("INS-3")
def test_line_risk_counts_overwriting_an_existing_file_as_irreversible(tmp_path):
    (tmp_path / "kept.txt").write_text("")
    assert isinstance(LineRisk.of("echo hi > kept.txt", tmp_path), UndoneRisk)
    assert isinstance(LineRisk.of("echo hi>kept.txt", tmp_path), UndoneRisk)
    assert isinstance(LineRisk.of("echo hi > fresh.txt", tmp_path), NoRisk)


@pytest.mark.spec("INS-3")
@pytest.mark.parametrize(
    "line", ["ls 2>/dev/null", "ls >/dev/null", "ls 2>&1 | sort", "find . -exec cat {} \\;"]
)
def test_line_risk_keeps_lines_that_write_nothing_reversible(tmp_path, line):
    assert isinstance(LineRisk.of(line, tmp_path), NoRisk)
