import datetime
import json
import os

import pytest

from tinkerkit.memory.housekeeping import Compacted, Housekeeping
from tinkerkit.memory.memories import Memories, Traits
from tinkerkit.memory.routes import Routes
from tinkerkit.settings import (
    INSTRUCTIONS_KEPT_BYTES,
    JOBS_KEPT_BYTES,
    LOG_ZIPS_KEPT_BYTES,
    RETIRED_KEPT_BYTES,
    Home,
)

NOW = datetime.datetime(2026, 11, 20, 12, 0, 0)
BUDGET = "tinkerkit.memory.housekeeping.RETIRED_KEPT_BYTES"
JOBS_BUDGET = "tinkerkit.memory.housekeeping.JOBS_KEPT_BYTES"
ZIPS_BUDGET = "tinkerkit.memory.housekeeping.LOG_ZIPS_KEPT_BYTES"
INSTRUCTIONS_BUDGET = "tinkerkit.memory.housekeeping.INSTRUCTIONS_KEPT_BYTES"


def stamp(day):
    return f"2026-11-{day:02d}T12:00:00"


def memory(memory_id, day, retired="wrong"):
    return {
        "id": memory_id,
        "kind": "fact",
        "gist": "a gist",
        "text": "x" * 500,
        "sources": ["e1", "e2"],
        "first_seen": stamp(1),
        "last_seen": stamp(day),
        "recalled": 0,
        "last_recalled": "",
        "strength": 1,
        "retired": retired,
    }


def trait(trait_id, day, status="retired"):
    return {
        "id": trait_id,
        "text": "likes short answers",
        "status": status,
        "sources": ["e1", "e2", "e3"],
        "history": [
            {"event": "add", "at": stamp(1), "text": "y" * 300},
            {"event": "reject", "at": stamp(day), "text": "no"},
        ],
    }


def route(route_id, day, status="retired"):
    return {
        "id": route_id,
        "pattern": "show jobs",
        "line": "/jobs",
        "status": status,
        "retired": "no" if status == "retired" else "",
        "history": [
            {"event": "add", "at": stamp(1), "text": "z" * 300},
            {"event": "retire", "at": stamp(day), "text": "no"},
        ],
    }


def put_all(store, memories=(), traits=(), routes=()):
    for name, items in ((Memories.MEMORIES, memories), (Traits.TRAITS, traits), (Routes.ROUTES, routes)):
        for item in items:
            store.put(name, item["id"], item)


def memory_stub(item, at):
    return dict(item, text="", sources=[], stub=True, at=at)


def trait_stub(item, at):
    return dict(item, sources=[], history=[], stub=True, at=at)


def route_stub(item, at):
    return dict(item, history=[], stub=True, at=at)


def size(*items):
    return sum(len(json.dumps(item)) for item in items)


def test_the_retired_kept_space_is_a_million_bytes():
    assert RETIRED_KEPT_BYTES == 1_000_000


@pytest.mark.spec("DRM-14")
def test_retired_ones_within_the_kept_space_are_not_changed(home_store):
    put_all(home_store, [memory("m1", 3)], [trait("t1", 4)], [route("r1", 5)])

    assert Housekeeping().compact() == []
    assert home_store.get("memories", "m1") == memory("m1", 3)


@pytest.mark.spec("DRM-14")
def test_the_oldest_retired_one_of_any_kind_is_shrunk_first_until_they_fit(home_store, monkeypatch):
    items = memory("m1", 5), trait("t1", 3), route("r1", 4)
    put_all(home_store, [items[0]], [items[1]], [items[2]])
    monkeypatch.setattr(BUDGET, size(*items) - 1)

    assert Housekeeping().compact() == [Compacted("trait", "t1", "stub")]
    assert home_store.get("traits", "t1")["stub"] is True
    assert "stub" not in home_store.get("memories", "m1")
    assert "stub" not in home_store.get("routes", "r1")


@pytest.mark.spec("DRM-14")
def test_each_kind_shrinks_to_its_stub(home_store, monkeypatch):
    items = memory("m1", 5), trait("t1", 3), route("r1", 4)
    put_all(home_store, [items[0]], [items[1]], [items[2]])
    stubs = (
        memory_stub(items[0], stamp(5)),
        trait_stub(items[1], stamp(3)),
        route_stub(items[2], stamp(4)),
    )
    monkeypatch.setattr(BUDGET, size(*stubs))

    changes = Housekeeping().compact()

    assert changes == [
        Compacted("trait", "t1", "stub"),
        Compacted("route", "r1", "stub"),
        Compacted("memory", "m1", "stub"),
    ]
    assert home_store.get("memories", "m1") == stubs[0]
    assert home_store.get("traits", "t1") == stubs[1]
    assert home_store.get("routes", "r1") == stubs[2]


@pytest.mark.spec("DRM-14")
def test_stubs_are_deleted_oldest_first_only_when_all_are_stubs_and_still_over(home_store, monkeypatch):
    put_all(home_store, [memory("m1", 5), memory("m2", 2)], [trait("t1", 3)])
    stub_m1 = memory_stub(memory("m1", 5), stamp(5))
    stub_t1 = trait_stub(trait("t1", 3), stamp(3))
    monkeypatch.setattr(BUDGET, size(stub_m1, stub_t1))

    changes = Housekeeping().compact()

    assert changes == [
        Compacted("memory", "m2", "stub"),
        Compacted("trait", "t1", "stub"),
        Compacted("memory", "m1", "stub"),
        Compacted("memory", "m2", "delete"),
    ]
    assert home_store.get("memories", "m2") is None
    assert home_store.get("memories", "m1") == stub_m1
    assert home_store.get("traits", "t1") == stub_t1


@pytest.mark.spec("DRM-14")
def test_stubs_keep_their_at_which_orders_their_deletion(home_store, monkeypatch):
    late = trait_stub(trait("t1", 3), stamp(6))
    early = trait_stub(trait("t2", 3), stamp(2))
    put_all(home_store, traits=[late, early])
    monkeypatch.setattr(BUDGET, size(late))

    assert Housekeeping().compact() == [Compacted("trait", "t2", "delete")]
    assert home_store.get("traits", "t1") == late


@pytest.mark.spec("DRM-14")
def test_living_ones_are_never_touched(home_store, monkeypatch):
    living = (
        memory("m1", 1, retired=""),
        trait("t1", 1, status="confirmed"),
        route("r1", 1, status="candidate"),
    )
    put_all(home_store, [living[0]], [living[1]], [living[2]])
    monkeypatch.setattr(BUDGET, 0)

    assert Housekeeping().compact() == []
    assert home_store.get("memories", "m1") == living[0]
    assert home_store.get("traits", "t1") == living[1]
    assert home_store.get("routes", "r1") == living[2]


@pytest.mark.spec("DRM-14", "RTE-5")
def test_a_retired_route_stub_still_drops_an_add_of_the_same_pattern_and_line(home_store, monkeypatch):
    add = {"op": "add", "pattern": "show jobs", "line": "/jobs", "source": "model"}
    Routes().apply([add, {"op": "retire", "id": "r1", "why": "no"}], NOW)
    retired = home_store.get("routes", "r1")
    monkeypatch.setattr(BUDGET, size(route_stub(retired, retired["history"][-1]["at"])))

    assert Housekeeping().compact() == [Compacted("route", "r1", "stub")]
    assert home_store.get("routes", "r1")["history"] == []
    assert Routes().apply([add], NOW) == []


def job(number, day, state="finished"):
    return {"number": number, "state": state, "argv": ["make"], "output": "o" * 200, "updated": stamp(day)}


def put_jobs(store, *jobs):
    for one in jobs:
        store.put("jobs", str(one["number"]), one)


def log_zip(stamp_text, size):
    path = Home.tinker_log_archive(stamp_text)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"z" * size)
    return path


def test_the_jobs_kept_space_is_five_million_bytes():
    assert JOBS_KEPT_BYTES == 5_000_000


def test_the_log_zips_kept_space_is_fifty_megabytes():
    assert LOG_ZIPS_KEPT_BYTES == 50_000_000


@pytest.mark.spec("DRM-14")
def test_ended_jobs_within_their_space_are_not_deleted(home_store):
    put_jobs(home_store, job(1, 3), job(2, 4, state="stopped"), job(3, 5, state="archived"))

    assert Housekeeping().compact() == []
    assert home_store.get("jobs", "1") == job(1, 3)


@pytest.mark.spec("DRM-14")
def test_ended_jobs_are_deleted_oldest_updated_first_until_they_fit(home_store, monkeypatch):
    jobs = job(1, 6), job(2, 2, state="stopped"), job(3, 4, state="archived")
    put_jobs(home_store, *jobs)
    monkeypatch.setattr(JOBS_BUDGET, size(jobs[0]))

    assert Housekeeping().compact() == [Compacted("job", "2", "delete"), Compacted("job", "3", "delete")]
    assert home_store.get("jobs", "1") == jobs[0]
    assert home_store.get("jobs", "2") is None
    assert home_store.get("jobs", "3") is None


@pytest.mark.spec("DRM-14")
def test_queued_running_and_paused_jobs_are_never_deleted(home_store, monkeypatch):
    waiting = job(1, 1, state="running"), job(2, 2, state="queued"), job(3, 3, state="paused")
    put_jobs(home_store, *waiting)
    monkeypatch.setattr(JOBS_BUDGET, 0)

    assert Housekeeping().compact() == []
    assert [home_store.get("jobs", str(one["number"])) for one in waiting] == list(waiting)


@pytest.mark.spec("DRM-14", "LOG-2")
def test_log_zips_within_their_space_are_not_deleted(home_store, monkeypatch):
    kept = log_zip("20261111-120000-42", 100)
    monkeypatch.setattr(ZIPS_BUDGET, 100)

    assert Housekeeping().compact() == []
    assert kept.exists()


@pytest.mark.spec("DRM-14", "LOG-2")
def test_log_zips_are_deleted_oldest_stamp_first_until_they_fit(home_store, monkeypatch):
    newest = log_zip("20261113-120000-42", 100)
    oldest = log_zip("20261111-120000-42", 100)
    middle = log_zip("20261112-120000-42", 100)
    monkeypatch.setattr(ZIPS_BUDGET, 150)

    assert Housekeeping().compact() == [
        Compacted("log zip", oldest.name, "delete"),
        Compacted("log zip", middle.name, "delete"),
    ]
    assert [newest.exists(), oldest.exists(), middle.exists()] == [True, False, False]


def instruction(store, number, size, live=False):
    folder = Home.root / "instruction" / str(number)
    run = folder / "1"
    run.mkdir(parents=True)
    run.joinpath("state").write_text(json.dumps({"pid": os.getpid() if live else 0, "began": None}))
    run.joinpath("output.log").write_bytes(b"o" * size)
    entry = {"number": number, "line": "make", "runs": [{"folder": str(run)}]}
    store.put("instructions", str(number), entry)
    return folder


def instruction_size(folder):
    return sum(path.stat().st_size for path in folder.rglob("*") if path.is_file())


def test_the_instructions_kept_space_is_two_gigabytes():
    assert INSTRUCTIONS_KEPT_BYTES == 2_000_000_000


@pytest.mark.spec("DRM-14")
def test_instructions_within_their_space_are_not_deleted(home_store):
    folders = instruction(home_store, 1, 100), instruction(home_store, 2, 100)

    assert Housekeeping().compact() == []
    assert [folder.exists() for folder in folders] == [True, True]


@pytest.mark.spec("DRM-14")
def test_instructions_are_deleted_lowest_number_first_until_they_fit(home_store, monkeypatch):
    oldest, middle, newest = (instruction(home_store, number, 100) for number in (1, 2, 3))
    monkeypatch.setattr(INSTRUCTIONS_BUDGET, instruction_size(middle))

    assert Housekeeping().compact() == [Compacted("instruction", "1", "delete")]
    assert [oldest.exists(), middle.exists(), newest.exists()] == [False, True, True]
    assert home_store.get("instructions", "1") is None
    assert home_store.get("instructions", "2") is not None


@pytest.mark.spec("DRM-14")
def test_the_newest_instruction_and_one_with_a_live_run_are_never_deleted(home_store, monkeypatch):
    live = instruction(home_store, 1, 100, live=True)
    ended = instruction(home_store, 2, 100)
    newest = instruction(home_store, 3, 100)
    monkeypatch.setattr(INSTRUCTIONS_BUDGET, 0)

    assert Housekeeping().compact() == [Compacted("instruction", "2", "delete")]
    assert [live.exists(), ended.exists(), newest.exists()] == [True, False, True]
    assert home_store.get("instructions", "1") is not None
    assert home_store.get("instructions", "3") is not None


@pytest.mark.spec("DRM-14")
def test_an_instruction_without_a_folder_takes_no_space(home_store, monkeypatch):
    home_store.put("instructions", "1", {"number": 1, "line": "make", "runs": []})
    instruction(home_store, 2, 100)
    monkeypatch.setattr(INSTRUCTIONS_BUDGET, 0)

    assert Housekeeping().compact() == []
    assert home_store.get("instructions", "1") is not None
