from pathlib import Path

import pytest

from experiments.lora_threshold import models


@pytest.fixture
def fetched(monkeypatch):
    calls = []

    def fake_snapshot_download(repo_id):
        calls.append(repo_id)
        return f"/cache/{repo_id}"

    monkeypatch.setattr(models, "snapshot_download", fake_snapshot_download)
    return calls


def test_download_returns_the_local_snapshot_path(fetched):
    assert models.download("org/model") == Path("/cache/org/model")
    assert fetched == ["org/model"]


def test_get_downloads_the_repo_and_prints_its_path(fetched, capsys):
    models.main(["get", "org/model"])
    assert fetched == ["org/model"]
    assert capsys.readouterr().out.strip() == "/cache/org/model"


@pytest.mark.parametrize("argv", [[], ["get"], ["fetch", "org/model"]])
def test_bad_arguments_exit_non_zero(fetched, argv):
    with pytest.raises(SystemExit) as exit_:
        models.main(argv)
    assert exit_.value.code != 0
    assert fetched == []
