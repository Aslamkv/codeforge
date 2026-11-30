import pytest

from tinkerkit.settings import Home


@pytest.fixture(autouse=True)
def tinker_home(tmp_path, monkeypatch):
    home = tmp_path / "tinker-home" / ".tinker"
    monkeypatch.setattr(Home, "root", home)
    monkeypatch.setenv("TINKER_HOME", str(home))
    return home
