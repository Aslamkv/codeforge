import datetime
import json
import os
import signal
import sys
import threading
import time

import pytest
from conftest import add_back
from conftest import tinker_runs as conftest_runs
from test_console import Recorder
from test_reports import everyone

from tinkerkit import cli, jobs, practice
from tinkerkit import desk as desk_module
from tinkerkit.build.project import Tracker
from tinkerkit.chat import reports
from tinkerkit.chat.markup import Message
from tinkerkit.cli import Cli, Commands, JobList, JobView
from tinkerkit.desk import Desk
from tinkerkit.jobs import (
    JOB_OUTPUT_LINES,
    JOBS,
    RUNNER_JOB_ENV,
    Jobs,
    Queue,
    Runner,
    archived,
    began_at,
    calls_log,
    is_job,
    journaled,
    tinker_environment,
    today,
)
from tinkerkit.knowledge.curriculum import SlotLearner
from tinkerkit.knowledge.library import Learner, Researcher
from tinkerkit.model.models import Ollama
from tinkerkit.settings import (
    DREAM_IDLE_SECONDS,
    DREAM_PROPOSAL_HOLD_SECONDS,
    JOB_START_TRIES,
    JOB_STOP_SIGNAL,
    Config,
    Home,
)

DEAD_PID = 999999999


def put_job(home_store, number, **fields):
    job = {
        "number": number,
        "command": "learn",
        "title": "learn go",
        "state": "stopped",
        "pid": DEAD_PID,
        "arguments": ["learn", "go"],
        "started": "x",
        "updated": "x",
        **fields,
    }
    home_store.put("jobs", str(number), job)


def research_job_started_on_jan_2(home_store):
    put_job(
        home_store,
        1,
        command="research",
        title="research go",
        arguments=["research", "go"],
        today="2026-01-02",
    )


def stopped_job(home_store, argv, answers=()):
    with pytest.raises(KeyboardInterrupt), Jobs.run_here(argv):
        for request, answer in answers:
            journaled(request, lambda answer=answer: answer)
        raise KeyboardInterrupt
    return Jobs.get(1)


def asked(answer, calls):
    def ask():
        calls.append(answer)
        return answer

    return ask


@pytest.fixture
def told(monkeypatch):
    told = []
    monkeypatch.setattr(jobs, "signal_job", lambda job: told.append(job["number"]))
    return told


@pytest.mark.spec("JOB-1")
def test_long_commands_are_jobs_and_the_rest_are_not():
    for argv in (
        ["task", "a", "calculator"],
        ["resume", "@calc"],
        ["add", "x"],
        ["learn", "rust"],
        ["ask", "q"],
        ["teach", "t"],
        ["research", "python"],
        ["exercise", "rust"],
        ["confirm"],
        ["amend", "x"],
        ["model", "calibrate", "qwen3"],
        ["ask", "status", "of", "python"],
        ["chat", "hello"],
        ["dream", "run"],
    ):
        assert is_job(argv), argv
    for argv in (
        [],
        ["help"],
        ["model", "calibrate"],
        ["runs"],
        ["jobs"],
        ["stop"],
        ["exercise", "status"],
        ["learn", "ll", "ls -l"],
        ["read", "list"],
        ["dream"],
        ["dream", "status"],
        ["task", "--help"],
    ):
        assert not is_job(argv), argv


@pytest.mark.spec("JOB-1")
def test_an_exercises_build_is_not_a_job_of_its_own(monkeypatch):
    started = []
    monkeypatch.setattr(practice, "tinker_process", lambda arguments, **env: started.append(env))
    monkeypatch.setattr(Jobs, "current", {"number": 7})
    practice.start_tinker(["task", "a", "calculator"])
    monkeypatch.setenv("TINKER_EXERCISE", started[0]["TINKER_EXERCISE"])
    assert started[0]["TINKER_EXERCISE"] == "7" and not is_job(["task", "a", "calculator"])


@pytest.mark.spec("JOB-1")
def test_a_job_is_numbered_and_kept_while_it_runs(home_store):
    with Jobs.run_here(["learn", "rust"]):
        job = Jobs.current
        assert (
            job["state"] == "running" and job["pid"] == os.getpid() and job["arguments"] == ["learn", "rust"]
        )
        assert job["today"] == datetime.date.today().isoformat() and job["title"] == "learn rust"
        assert signal.getsignal(JOB_STOP_SIGNAL) is jobs.interrupted
    with Jobs.run_here(["task", "a", "calculator", "--confirm"]):
        assert Jobs.current["number"] == 2 and Jobs.current["title"] == "task a calculator"
    with Jobs.running(["runs"]):
        assert Jobs.current is None


@pytest.mark.spec("JOB-2")
def test_an_interrupted_job_is_stopped_with_its_journal_kept(home_store):
    job = stopped_job(home_store, ["research", "python"], [({"search": "python"}, ["found"])])
    assert job["state"] == "stopped" and len(home_store.entries("journal #1")) == 1
    with Jobs.run_here(["research", "python"]):
        add_back(Jobs.current["number"])
        journaled({"search": "python"}, lambda: ["found"])
    assert Jobs.get(2)["state"] == "finished" and len(home_store.entries("journal #2")) == 0
    assert Queue.ordered() == []


@pytest.mark.spec("JOB-2")
def test_a_tracker_that_ends_stopped_stops_the_job_and_says_how_to_go_on(home_store):
    tracker = Tracker("Exercising rust")
    with Jobs.run_here(["exercise", "rust"]):
        tracker.end({"status": "stopped", "headline": "stopped", "next": [("See", "x")]}, 1.0)
    assert tracker.state["ended"]["next"] == [("See", "x"), ("Go on", "tinker resume #1")]
    assert Jobs.get(1)["state"] == "stopped"
    outside = Tracker("outside a job")
    outside.end({"status": "stopped"}, 1.0)
    assert "next" not in outside.state["ended"]


@pytest.mark.spec("JOB-2")
def test_a_running_job_out_of_the_queue_is_stopped_and_one_in_it_whose_process_is_gone_is_lost(home_store):
    put_job(home_store, 3, state="running")
    assert (
        Jobs.get(3)["state"] == "stopped" and Jobs.listed("stopped")[0]["number"] == 3 and Jobs.lost() == []
    )
    add_back(3)
    assert Jobs.get(3)["state"] == "running" and [job["number"] for job in Jobs.lost()] == [3]
    stopped_job(home_store, ["learn", "rust"])
    assert [job["number"] for job in Jobs.lost()] == [3]


@pytest.mark.spec("JOB-2")
def test_a_job_whose_process_id_went_to_another_process_is_lost(home_store):
    mine = {"number": 4, "command": "learn", "title": "learn go", "state": "running", "pid": os.getpid()}
    home_store.put("jobs", "4", dict(mine, pid_began=began_at(os.getpid())))
    add_back(4)
    assert Jobs.lost() == []
    home_store.put("jobs", "4", dict(mine, pid_began="Sat Oct 24 16:32:00 2026"))
    assert Jobs.get(4)["state"] == "running" and [job["number"] for job in Jobs.lost()] == [4]


@pytest.mark.spec("JOB-3")
def test_a_resumed_job_is_answered_from_its_journal_and_asks_only_what_is_new(home_store):
    kept_twice, never_kept = {"search": "rust"}, {"search": "rust docs"}
    stopped_job(home_store, ["learn", "rust"], [(kept_twice, ["a"]), (kept_twice, ["b"])])
    calls = []
    with Jobs.run_here(Jobs.arguments(["resume", "#1"])):
        assert Jobs.current["number"] == 1
        assert journaled(kept_twice, asked(["new"], calls)) == ["a"]
        assert journaled(kept_twice, asked(["new"], calls)) == ["b"]
        assert journaled(kept_twice, asked(["c"], calls)) == ["c"]
        assert journaled(never_kept, asked(["d"], calls)) == ["d"]
    assert calls == [["c"], ["d"]] and Jobs.get(1)["state"] == "finished"


@pytest.mark.spec("JOB-3")
def test_outside_a_job_and_after_a_failure_it_asks(home_store):
    calls = []
    assert journaled({"search": "x"}, asked(["a"], calls)) == ["a"] and journaled(
        {"search": "x"}, asked(["a"], calls)
    )
    assert len(calls) == 2
    failed_search = ({"search": "x"}, None)
    stopped_job(home_store, ["research", "x"], [failed_search])
    assert len(home_store.entries("journal #1")) == 0


@pytest.mark.spec("JOB-3")
def test_model_calls_go_through_the_journal(home_store, monkeypatch):
    calls = []

    def streamed(name, messages, *rest):
        calls.append(messages)
        return {"message": {"content": "hi"}}

    monkeypatch.setattr(Ollama, "streamed", staticmethod(streamed))
    say_hi = [{"role": "user", "content": "hi"}]
    with pytest.raises(KeyboardInterrupt), Jobs.run_here(["ask", "hi"]):
        Ollama.chat("m", say_hi, 0, {})
        raise KeyboardInterrupt
    calls.clear()
    a_different_keep_alive, an_unload = 300, []
    with Jobs.run_here(Jobs.arguments(["resume", "#1"])):
        assert Ollama.chat("m", say_hi, a_different_keep_alive, {})["message"]["content"] == "hi"
        Ollama.chat("m", an_unload, 0, None)
    assert calls == [an_unload]


@pytest.mark.spec("JOB-4")
def test_a_job_says_the_day_it_started(home_store):
    assert today() == datetime.date.today()
    put_job(home_store, 1, title="learn rust", arguments=["learn", "rust"], today="2026-01-02")
    with Jobs.run_here(Jobs.arguments(["resume", "#1"])):
        assert today() == datetime.date(2026, 1, 2)


@pytest.mark.spec("JOB-5")
def test_resume_runs_the_jobs_own_command_line(home_store):
    this_folders_run = ["resume"]
    assert Jobs.arguments(this_folders_run) == this_folders_run
    assert Jobs.arguments(["resume", "@calc"]) == ["resume", "@calc"]
    assert Jobs.arguments(["task", "x"]) == ["task", "x"]
    with pytest.raises(SystemExit, match="No job #4"):
        Jobs.arguments(["resume", "#4"])
    stopped_job(home_store, ["learn", "rust"])
    assert Jobs.arguments(["resume"]) == ["learn", "rust"] and Jobs.current["number"] == 1
    Jobs.current = None
    home_store.put(
        "jobs", "1", dict(Jobs.get(1), state="running", pid=os.getppid(), pid_began=began_at(os.getppid()))
    )
    Queue.add_front(1)
    with pytest.raises(SystemExit, match="Job #1 is running"):
        Jobs.arguments(["resume", "#1"])
    put_job(home_store, 2, state="queued", arguments=["learn", "go"])
    add_back(2)
    assert Jobs.get(2)["state"] == "queued"
    assert Jobs.arguments(["resume", "#2"]) == ["learn", "go"] and Jobs.current["number"] == 2
    Jobs.current = None
    Queue.remove(2)
    Queue.remove(1)
    home_store.put("jobs", "1", dict(Jobs.get(1), state="finished"))
    with pytest.raises(SystemExit, match="Job #1 is finished"):
        Jobs.arguments(["resume", "#1"])


@pytest.mark.spec("JOB-5")
def test_confirm_builds_the_folders_plan_and_never_a_stopped_job(home_store):
    stopped_job(home_store, ["learn", "rust"])
    assert Jobs.arguments(["confirm"]) == ["confirm"] and Jobs.current is None
    assert Cli.parse(["confirm"]).command == "resume"


@pytest.mark.spec("JOB-5")
def test_a_tasks_job_is_resumed_as_its_run(home_store):
    with Jobs.run_here(["task", "a", "calculator"]):
        Jobs.retarget(["resume", "@a1b2"])
        assert Jobs.get(1)["arguments"] == ["resume", "@a1b2"] and Jobs.get(1)["title"] == "task a calculator"
    Jobs.retarget(["resume", "@other"])
    assert Jobs.get(1)["arguments"] == ["resume", "@a1b2"]


def keep_jobs(home_store, states):
    for number, state in enumerate(states, 1):
        put_job(
            home_store,
            number,
            title=f"learn topic {number}",
            state=state,
            pid=os.getpid() if state == "running" else DEAD_PID,
            arguments=["learn", f"topic {number}"],
            started="2026-10-23 09:00",
            updated="2026-10-23 09:00",
        )
    for number in reversed(range(1, len(states) + 1)):
        if states[number - 1] == "running":
            add_back(number)


@pytest.mark.spec("JOB-6")
def test_jobs_lists_running_then_stopped_newest_first(home_store, capsys):
    JobList(None, 1).show()
    assert "No running, queued or stopped jobs." in capsys.readouterr().out
    keep_jobs(home_store, ["stopped", "running", "finished", "stopped", "running"])
    assert [job["number"] for job in Jobs.listed()] == [5, 2, 4, 1]
    assert [job["number"] for job in Jobs.listed("finished")] == [3]
    JobList("stopped", 1).show()
    out = capsys.readouterr().out
    assert out.index("#4") < out.index("#1") and "learn topic 4" in out and "#5" not in out


@pytest.mark.spec("JOB-6")
def test_jobs_come_a_page_at_a_time(home_store, capsys):
    keep_jobs(home_store, ["finished"] * 23)
    JobList("finished", 1).show()
    out = capsys.readouterr().out
    assert "#23" in out and "#14" in out and "#13" not in out and "tinker jobs finished 2 for more" in out
    JobList("finished", 3).show()
    out = capsys.readouterr().out
    assert "#3" in out and "#1 " in out and "Page 3 of 3." in out


@pytest.mark.spec("JOB-6")
def test_tinker_jobs_takes_a_state_and_a_page():
    assert Cli.parse(["jobs"]).jobs == JobList(None, 1)
    assert Cli.parse(["jobs", "stopped"]).jobs == JobList("stopped", 1)
    assert Cli.parse(["jobs", "finished", "2"]).jobs == JobList("finished", 2)
    assert Cli.parse(["jobs", "3"]).jobs == JobList(None, 3)
    assert Cli.parse(["jobs", "#4"]).jobs == JobView(4)
    for words in (["jobs", "done"], ["jobs", "0"], ["jobs", "running", "1", "2"], ["jobs", "#4", "2"]):
        with pytest.raises(SystemExit):
            Cli.parse(words)


def print_lines(number, count, exit_code=None):
    folder = Home.job_folder(number)
    (folder / "output.log").write_text("".join(f"line {line}\n" for line in range(1, count + 1)))
    if exit_code is not None:
        (folder / "ended").write_text(f"{exit_code}\n")


@pytest.mark.spec("JOB-6")
def test_jobs_number_shows_the_last_lines_of_its_output(home_store, capsys):
    keep_jobs(home_store, ["finished"])
    print_lines(1, JOB_OUTPUT_LINES + 5, exit_code=0)
    JobView(1).show()
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "#1 finished learn topic 1"
    assert out[1] == "5 earlier lines left out."
    assert out[2:] == [f"line {line}" for line in range(6, JOB_OUTPUT_LINES + 6)]


@pytest.mark.spec("JOB-6")
def test_jobs_number_shows_all_of_a_short_output(home_store, capsys):
    keep_jobs(home_store, ["stopped"])
    print_lines(1, 3)
    JobView(1).show()
    assert capsys.readouterr().out.splitlines() == ["#1 stopped learn topic 1", "line 1", "line 2", "line 3"]


@pytest.mark.spec("JOB-6")
def test_jobs_number_says_when_nothing_is_printed_yet(home_store, capsys):
    keep_jobs(home_store, ["stopped"])
    JobView(1).show()
    assert capsys.readouterr().out.splitlines() == ["#1 stopped learn topic 1", "It has printed nothing yet."]


@pytest.mark.spec("JOB-6")
def test_jobs_number_says_an_archived_output_is_gone(home_store, capsys):
    keep_jobs(home_store, ["archived"])
    JobView(1).show()
    assert capsys.readouterr().out.splitlines() == ["#1 archived learn topic 1", "Its output is gone."]


@pytest.mark.spec("JOB-6")
def test_jobs_number_of_an_unknown_job_is_an_error(home_store):
    with pytest.raises(SystemExit, match="No job #7"):
        JobView(7).show()


@pytest.mark.spec("JOB-7")
def test_stop_tells_a_job_or_the_one_that_runs(home_store, monkeypatch, capsys):
    told = []
    monkeypatch.setattr(Jobs, "stop", staticmethod(lambda job: told.append(job["number"])))
    keep_jobs(home_store, ["running", "stopped", "running"])
    home_store.put("jobs", "3", dict(Jobs.get(3), command="exercise"))
    the_queues_head = [3]
    Commands.stop(None)
    assert told == the_queues_head
    Commands.stop(3)
    assert told == the_queues_head + [3] and "tinker resume #3 goes on" in capsys.readouterr().out
    with pytest.raises(SystemExit, match=r"Job #2 is not in the queue \(tinker queue list shows it\)"):
        Commands.stop(2)
    assert Cli.parse(["stop", "#3"]).stop == 3 and Cli.parse(["stop"]).stop is None
    with pytest.raises(SystemExit):
        Cli.parse(["stop", "3"])


@pytest.mark.spec("JOB-7")
def test_queue_lists_its_jobs_head_first_and_stops_one_or_all(home_store, told, capsys):
    Commands.queue("list")
    assert "The queue is empty." in capsys.readouterr().out
    keep_jobs(home_store, ["running", "stopped", "running"])
    put_job(home_store, 4, title="learn topic 4", state="queued")
    add_back(4)
    Commands.queue("list")
    out = capsys.readouterr().out
    assert (
        out.index("#3 running learn topic 3") < out.index("#1 queued") < out.index("#4 queued learn topic 4")
    )
    assert "#2" not in out
    Commands.queue(1)
    assert Queue.ordered() == [3, 4] and told == [1]
    with pytest.raises(SystemExit, match="Job #2 is not in the queue"):
        Commands.queue(2)
    Commands.queue("all")
    assert Queue.ordered() == [] and told == [1, 3]
    assert "Stopping #3" in capsys.readouterr().out
    assert Cli.parse(["queue", "list"]).queue == "list"
    assert Cli.parse(["queue", "stop", "#4"]).queue == 4
    assert Cli.parse(["queue", "stop", "all"]).queue == "all"
    for words in (
        ["queue"],
        ["queue", "stop"],
        ["queue", "stop", "4"],
        ["queue", "list", "2"],
        ["queue", "go"],
    ):
        with pytest.raises(SystemExit):
            Cli.parse(words)


@pytest.mark.spec("JOB-11")
def test_clear_jobs_archives_them_listed_apart_and_never_resumed(home_store, capsys):
    keep_jobs(home_store, ["stopped", "finished", "running", "stopped"])
    home_store.append("journal #1", {"key": "k", "answer": "a"})
    with pytest.raises(SystemExit, match="Nothing archived: run tinker clear jobs #1"):
        Cli.cleared(["jobs", "#1"], yes=False)
    Cli.cleared(["jobs", "#1"], yes=True)
    assert Jobs.get(1)["state"] == "archived" and Jobs.get(1)["archived_from"] == "stopped"
    assert len(home_store.entries("journal #1")) == 0
    assert [job["number"] for job in Jobs.listed()] == [3, 4] and [
        job["number"] for job in Jobs.listed("archived")
    ] == [1]
    assert Jobs.resumable(1) == (None, "Job #1 is archived: there is nothing left to resume.")
    for words, why in (
        (["jobs", "#3"], "Job #3 is running: stop it first"),
        (["jobs", "#1"], "archived already"),
        (["jobs", "#9"], "No job #9"),
        (["jobs", "soon"], "job numbers alone"),
    ):
        with pytest.raises(SystemExit, match=why):
            Cli.cleared(words, yes=True)
    every_stopped_and_finished = ["jobs"]
    Cli.cleared(every_stopped_and_finished, yes=True)
    assert [job["number"] for job in Jobs.listed("archived")] == [4, 2, 1] and Jobs.get(3)[
        "state"
    ] == "running"
    Cli.cleared(["jobs"], yes=True)
    assert "Nothing to clear: no job is stopped or finished." in capsys.readouterr().out
    assert Cli.parse(["jobs", "archived"]).jobs == ("archived", 1)


@pytest.mark.spec("JOB-7")
def test_the_conversation_stops_and_resumes_jobs(home_store, tmp_path, monkeypatch):
    desk = Desk([Recorder()], tmp_path)
    started, told = [], []
    monkeypatch.setattr(
        desk,
        "start_task",
        lambda audience, arguments, folder, title, *rest, **kwargs: started.append((arguments, title)),
    )
    monkeypatch.setattr(
        desk, "start_exercise", lambda audience, words, title=None: started.append((words, title))
    )
    monkeypatch.setattr(desk, "stop_exercise", lambda: told.append("exercise"))
    monkeypatch.setattr(Jobs, "stop", staticmethod(lambda job: told.append(job["number"])))
    keep_jobs(home_store, ["stopped", "running", "stopped", "running"])
    home_store.put("jobs", "3", dict(Jobs.get(3), command="exercise", title="exercise rust"))
    home_store.put("jobs", "4", dict(Jobs.get(4), command="exercise"))
    answer = lambda text: desk.answer(Message("1", text), desk.channels[0])
    assert (
        answer("stop #2").startswith("⏹ **Stopping #2**")
        and answer("stop #4") is None
        and told == [2, "exercise"]
    )
    assert answer("stop") is None and told == [2, "exercise", "exercise"]
    answer("resume #1")
    answer("resume #3")
    answer("resume @calc")
    assert started == [
        (["resume", "#1"], "learn topic 1"),
        (["resume", "#3"], "exercise rust"),
        (["resume", "@calc"], "resume @calc"),
    ]
    assert answer("stop #1") == "🤷 Job #1 is not in the queue (`/queue list` shows it)."


@pytest.mark.spec("JOB-7")
def test_the_conversation_lists_the_queue_and_stops_one_or_all(home_store, tmp_path, told):
    desk = Desk([Recorder()], tmp_path)
    answer = lambda text: desk.answer(Message("1", text), desk.channels[0])
    assert answer("queue list") == "The queue is empty."
    keep_jobs(home_store, ["running", "stopped", "running"])
    put_job(home_store, 4, title="learn topic 4", state="queued")
    add_back(4)
    listed = answer("queue list")
    assert listed.index("#3 running") < listed.index("#1 queued") < listed.index("#4 queued learn topic 4")
    assert "#2" not in listed
    assert answer("queue stop #1").startswith("⏹ **Stopping #1**")
    assert Queue.ordered() == [3, 4] and told == [1]
    assert answer("queue stop #2") == "🤷 Job #2 is not in the queue (`/queue list` shows it)."
    stopped_all = answer("queue stop all")
    assert Queue.ordered() == [] and told == [1, 3] and "Stopping #3" in stopped_all
    for text in ("queue", "queue stop", "queue stop 4", "queue list 2", "queue go"):
        assert answer(text).startswith("✍️ Write `/queue")


@pytest.mark.spec("JOB-4")
def test_a_research_job_frames_its_topic_on_the_day_the_job_started(home_store, monkeypatch):
    research_job_started_on_jan_2(home_store)
    framed = {"name": "Go", "summary": "", "questions": [{"question": "Which release?", "queries": ["go"]}]}
    given = []
    monkeypatch.setattr(
        Learner,
        "saved_or_asked",
        lambda self, known, read, system, parts, *rest: given.extend(parts) or (framed, True),
    )
    with Jobs.run_here(Jobs.arguments(["resume", "#1"])):
        Researcher(Learner(None, None, None)).frame("go", None)
    assert next(part for part in given if part.title == "Today").text == "2026-01-02"


@pytest.mark.spec("JOB-8")
def test_a_new_front_pushes_back_a_head_that_never_started_without_a_signal(home_store):
    put_job(home_store, 1, state="queued")
    never_started = home_store.get("jobs", "1")
    del never_started["pid"]
    home_store.put("jobs", "1", never_started)
    put_job(home_store, 2)
    add_back(1)
    Queue.add_front(2)
    assert Queue.ordered() == [2, 1]


@pytest.mark.spec("JOB-8", "SKL-6")
def test_a_new_front_goes_second_behind_a_live_head_that_holds_the_memory(home_store, told):
    put_job(home_store, 1, state="running", holds="flux", pid=os.getpid(), pid_began=began_at(os.getpid()))
    put_job(home_store, 2)
    add_back(1)
    Queue.add_front(2)
    assert Queue.ordered() == [1, 2] and told == []


@pytest.mark.spec("JOB-8", "SKL-6")
def test_a_new_front_pushes_back_a_dead_head_that_held_the_memory(home_store, told):
    put_job(home_store, 1, holds="flux")
    put_job(home_store, 2)
    add_back(1)
    Queue.add_front(2)
    assert Queue.ordered() == [2, 1] and told == [1]


@pytest.mark.spec("JOB-8")
def test_the_queue_keeps_job_numbers_in_order_and_a_new_front_stops_the_head(home_store, told):
    put_job(home_store, 1)
    put_job(home_store, 2)
    add_back(1)
    add_back(3)
    assert Queue.ordered() == [1, 3] and Queue.head() == 1 and told == []
    Queue.add_front(2)
    assert Queue.ordered() == [2, 1, 3] and told == [1]
    Queue.add_front(3)
    assert Queue.ordered() == [3, 2, 1] and told == [1, 2]
    Queue.remove(3)
    Queue.remove(7)
    assert Queue.ordered() == [2, 1] and Queue.head() == 2
    Queue.remove(2)
    Queue.remove(1)
    assert Queue.ordered() == [] and Queue.head() is None


@pytest.mark.spec("JOB-2", "JOB-8")
def test_a_jobs_state_follows_the_queue_and_a_queued_job_whose_process_is_gone_stays_queued(home_store):
    alive_now = {"pid": os.getpid(), "pid_began": began_at(os.getpid())}
    put_job(home_store, 1, state="running")
    put_job(home_store, 2, state="running", **alive_now)
    put_job(home_store, 3, state="running", **alive_now)
    put_job(home_store, 4, state="finished")
    add_back(3)
    add_back(1)
    add_back(2)
    assert [Jobs.get(number)["state"] for number in (1, 2, 3, 4)] == [
        "queued",
        "queued",
        "running",
        "finished",
    ]
    assert [job["number"] for job in Jobs.lost()] == [1]
    Queue.remove(1)
    assert Jobs.get(1)["state"] == "stopped"
    assert [job["number"] for job in Jobs.listed()] == [3, 2, 1]
    assert [job["number"] for job in Jobs.listed("queued")] == [2]


@pytest.mark.spec("JOB-2", "JOB-8")
def test_a_job_pushed_back_says_so_and_stays_queued(home_store, monkeypatch):
    monkeypatch.setattr(jobs, "signal_job", lambda job: None)
    put_job(home_store, 5, state="queued")
    tracker = Tracker("Learning go")
    with pytest.raises(KeyboardInterrupt), Jobs.run_here(["learn", "go"]):
        add_back(1)
        Queue.add_front(5)
        tracker.end({"status": "stopped", "headline": "Learning go did not finish"}, 1.0)
        raise KeyboardInterrupt
    ended = tracker.state["ended"]
    assert (
        ended["status"] == "paused"
        and ended["headline"] == "Paused for job #5: it goes on when its turn comes"
    )
    assert tracker.state["doing"].startswith("⏸ Paused for job #5") and "next" not in ended
    assert (
        jobs.JOBS.get(1)["state"] == "queued"
        and Jobs.get(1)["state"] == "queued"
        and Queue.ordered() == [5, 1]
    )
    Queue.remove(1)
    assert Jobs.get(1)["state"] == "stopped"


@pytest.mark.spec("JOB-8", "MOD-31")
def test_a_job_pushed_back_before_it_starts_stops_at_once_and_runs_when_its_turn_comes(home_store):
    put_job(home_store, 5, state="queued")
    Queue.add_front(5)
    add_back(1)
    body_ran = []
    with pytest.raises(KeyboardInterrupt), Jobs.run_here(["learn", "go"]):
        body_ran.append(1)
    assert body_ran == [] and Jobs.get(1)["state"] == "queued" and Queue.ordered() == [5, 1]
    Queue.remove(5)
    with Jobs.run_here(Jobs.arguments(["resume", "#1"])):
        body_ran.append(1)
    assert body_ran == [1] and Jobs.get(1)["state"] == "finished" and Queue.ordered() == []


@pytest.mark.spec("JOB-8")
def test_a_job_that_fails_to_begin_leaves_the_stop_signal_as_it_was(home_store, monkeypatch):
    def failing_begin(argv):
        raise OSError("disk full")

    monkeypatch.setattr(Jobs, "begin", failing_begin)
    handler = signal.getsignal(JOB_STOP_SIGNAL)
    with pytest.raises(OSError), Jobs.run_here(["learn", "go"]):
        pass
    blocked = signal.pthread_sigmask(signal.SIG_BLOCK, set())
    assert JOB_STOP_SIGNAL not in blocked and signal.getsignal(JOB_STOP_SIGNAL) is handler


@pytest.mark.spec("JOB-2")
def test_an_interrupted_head_stays_at_the_head_and_a_stopped_job_leaves_the_queue(home_store, told):
    with pytest.raises(KeyboardInterrupt), Jobs.run_here(["learn", "go"]):
        add_back(1)
        raise KeyboardInterrupt
    assert Queue.ordered() == [1] and Jobs.get(1)["state"] == "running" and told == []
    put_job(home_store, 2, pid=os.getpid(), pid_began=began_at(os.getpid()))
    add_back(2)
    Jobs.stop(Jobs.get(1))
    Jobs.stop(Jobs.get(2))
    assert Queue.ordered() == [] and told == [1, 2]


@pytest.mark.spec("JOB-8")
def test_the_conversation_starts_a_task_while_another_runs(home_store, tmp_path, monkeypatch):
    desk = Desk([Recorder()], tmp_path)
    spawned = []

    class Running:
        pid, stdout = os.getpid(), []

        def poll(self):
            return None

        def wait(self, timeout=None):
            return 0

    monkeypatch.setattr(desk, "spawn", lambda arguments: spawned.append(arguments) or Running())
    monkeypatch.setattr(desk, "follow", lambda process, reporter, task: None)
    assert desk.start_task(everyone(desk.channels), ["learn", "go"], tmp_path, "learn go") is None
    assert (
        desk.start_task(everyone(desk.channels), ["exercise", "python"], tmp_path, "exercise python") is None
    )
    assert spawned == [["learn", "go"], ["exercise", "python"]]
    desk.reporter.ended = True


@pytest.mark.spec("JOB-6")
def test_queued_jobs_are_listed_between_running_and_stopped(home_store):
    keep_jobs(home_store, ["stopped", "running"])
    put_job(home_store, 3, title="learn 3", state="queued", pid=os.getpid(), arguments=["learn", "3"])
    add_back(3)
    assert [job["number"] for job in Jobs.listed()] == [2, 3, 1] and Cli.parse(["jobs", "queued"]).jobs == (
        "queued",
        1,
    )


@pytest.mark.spec("JOB-4")
def test_a_learning_plan_says_the_day_the_job_started(home_store):
    research_job_started_on_jan_2(home_store)
    learner = SlotLearner.__new__(SlotLearner)
    learner.topic = "go"
    with Jobs.run_here(Jobs.arguments(["resume", "#1"])):
        parts = learner.plan_parts([])
    assert next(part for part in parts if part.title == "Today").text == "2026-01-02"


@pytest.mark.spec("JOB-5")
def test_a_job_that_goes_on_starts_its_tracker_resumed(home_store):
    assert Tracker("new").state["resumed"] is None
    stopped_job(home_store, ["learn", "go"])
    Jobs.arguments(["resume", "#1"])
    assert Tracker("Learning go").state["resumed"]


@pytest.mark.spec("JOB-1")
def test_tinker_chat_answers_without_pausing_anything_itself(monkeypatch, capsys):
    paused = []
    monkeypatch.setattr(Queue, "add_front", lambda number: paused.append(number))
    monkeypatch.setattr(desk_module, "commands_brief", lambda: "cmds")
    desk_module.one_shot("chat", "hello")
    assert paused == []


@pytest.mark.spec("JOB-8", "CNV-19")
def test_an_answer_runs_at_the_front_and_pushes_back_the_head(home_store, told):
    Jobs.save(
        dict(Jobs.new(["learn", "rust"]), state="running", pid=os.getpid(), pid_began=began_at(os.getpid()))
    )
    add_back(1)
    with jobs.answering():
        assert Queue.ordered() == [2, 1] and told == [1]
        assert Jobs.get(2)["state"] == "running" and Jobs.get(2)["pid"] == os.getpid()
        assert Runner.startable() is None
    assert Queue.ordered() == [1] and Jobs.get(2)["state"] == "finished"


def answer_behind_a_holder(monkeypatch):
    monkeypatch.setattr(jobs, "QUEUE_LOOK_SECONDS", 0.01)
    Jobs.save(
        dict(
            Jobs.new(["mgen", "a cat"]),
            state="running",
            holds="mgen",
            pid=os.getpid(),
            pid_began=began_at(os.getpid()),
        )
    )
    add_back(1)
    entered = threading.Event()

    def answer():
        with jobs.answering():
            entered.set()

    thread = threading.Thread(target=answer)
    thread.start()
    return thread, entered


@pytest.mark.spec("JOB-8", "CNV-19")
def test_an_answer_behind_a_memory_holder_waits_until_the_holder_leaves(home_store, monkeypatch):
    thread, entered = answer_behind_a_holder(monkeypatch)
    assert not entered.wait(0.2) and Queue.ordered() == [1, 2]
    Queue.remove(1)
    assert entered.wait(2)
    thread.join(2)
    assert Queue.ordered() == []


@pytest.mark.spec("JOB-8", "CNV-19")
def test_a_stop_ends_the_wait_behind_a_memory_holder(home_store, monkeypatch):
    thread, entered = answer_behind_a_holder(monkeypatch)
    assert not entered.wait(0.2)
    for _, stopped in list(jobs.ANSWERS.values()):
        stopped.set()
    assert entered.wait(2)
    thread.join(2)
    assert Queue.ordered() == [1]


@pytest.mark.spec("JOB-7")
def test_a_stopped_answer_here_is_told_without_a_signal_and_a_pushed_back_one_goes_on(
    home_store, monkeypatch
):
    real_kill = os.kill
    monkeypatch.setattr(
        os,
        "kill",
        lambda pid, sig: real_kill(pid, sig) if sig == 0 else pytest.fail(f"signalled {pid} {sig}"),
    )
    with jobs.answering():
        stopped = jobs.answer_stopped()
        Queue.add_front(Jobs.save(Jobs.new(["chat"]))["number"])
        assert not stopped.is_set()
        Jobs.stop(Jobs.get(1))
        assert stopped.is_set()


@pytest.mark.spec("JOB-7")
def test_a_stop_from_another_process_ends_only_answers_out_of_the_queue(home_store):
    with jobs.answering():
        stopped = jobs.answer_stopped()
        jobs.stop_answers(JOB_STOP_SIGNAL, None)
        assert not stopped.is_set()
        Queue.remove(1)
        jobs.stop_answers(JOB_STOP_SIGNAL, None)
        assert stopped.is_set()


@pytest.mark.spec("CLI-6")
def test_a_research_job_says_its_steps_and_ends_with_its_answer(home_store, monkeypatch):
    entry = {
        "name": "Go",
        "summary": "A language.",
        "questions": [{"question": "Which release?"}],
        "findings": [{"question": 1, "answer": "Go 1.25.", "confidence": "high", "facts": [1]}],
        "facts": [{"text": "Go 1.25 is out", "source": "https://go.dev"}],
    }

    class Model:
        def unload(self):
            pass

    def research(self, topic):
        for step in ("frame", "investigate", "keep"):
            self.learner.step(step)
        return entry

    monkeypatch.setattr(
        Commands, "learning_tools", staticmethod(lambda option, request, tracker: (Model(), None, None))
    )
    monkeypatch.setattr(cli.Models, "remember", staticmethod(lambda model: None))
    monkeypatch.setattr(Researcher, "research", research)
    with Jobs.run_here(["research", "go"]):
        Commands(Cli.parse(["research", "go"])).run()
    state = Jobs.get(1)["progress"]
    assert state["title"] == "Researching go" and len(state["steps"]) == 2 and state["step"] == "keep"
    assert state["ended"]["status"] == "done" and state["ended"]["text"] == Researcher.answer(entry)


@pytest.mark.spec("EXR-7")
def test_an_exercise_paused_for_another_hands_it_its_message(home_store, tmp_path):
    channel = Recorder()
    desk = Desk([channel], tmp_path)
    home_store.put(
        "jobs",
        "1",
        {
            "number": 1,
            "command": "exercise",
            "state": "running",
            "pid": os.getpid(),
            "progress": {"title": "Exercising Rust", "exercise": True, "doing": "🔨"},
        },
    )
    paused_one_ends = threading.Event()
    desk.follow_exercise([(channel, "1")], os.getpid(), "exercise rust", paused_one_ends.wait)
    first = desk.exercise_reporter
    desk.follow_exercise([(channel, "1")], os.getpid(), "exercise python", lambda: time.sleep(5))
    assert first.ended and desk.exercise_reporter is not first
    paused_one_ends.set()
    time.sleep(0.2)
    assert desk.exercise_reporter is not None and desk.exercise_reporter is not first
    desk.exercise_reporter.ended = True


@pytest.mark.spec("JOB-5")
def test_a_new_jobs_message_is_kept_up_and_one_that_goes_on_comes_to_the_bottom(home_store, monkeypatch):
    monkeypatch.setattr(reports, "PROGRESS_EDIT_SECONDS", 1000)
    channel = Recorder()
    job = {"number": 1, "command": "learn", "title": "learn html5", "state": "running", "pid": os.getpid()}
    monkeypatch.setattr(Jobs, "current", Jobs.save(job))
    a_new_job = Tracker("learn html5")
    a_new_job.publish()
    reporter = reports.Reporter(everyone([channel]), "learn html5", pid=os.getpid())
    reporter.refresh()
    reporter.refresh()
    the_persons_message = "learn tailwind"
    channel.send("1", the_persons_message)
    sent = len([entry for entry in channel.log if entry[0] == "send"])
    Jobs.resumed_here = True
    gone_on = Tracker("learn html5")
    gone_on.publish()
    reporter.refresh()
    assert len([entry for entry in channel.log if entry[0] == "send"]) == sent + 1
    reporter.ended = True


@pytest.mark.spec("JOB-12")
def test_a_job_keeps_its_model_calls_in_its_own_log_until_it_is_archived(home_store):
    calls_log().add({"note": "outside a job"})
    with Jobs.run_here(["learn", "rust"]):
        calls_log().add({"note": "a model call"})
    assert [entry["note"] for _, entry in home_store.entries("calls #1")] == ["a model call"]
    archived([1], yes=True)
    assert home_store.entries("calls #1") == []


@pytest.mark.spec("JOB-11")
def test_archiving_a_job_deletes_its_job_folder(home_store):
    keep_jobs(home_store, ["finished", "stopped"])
    print_lines(1, 3, exit_code=0)
    archived([1, 2], yes=True)
    assert not (Home.root / "jobs" / "1").exists() and not (Home.root / "jobs" / "2").exists()


@pytest.mark.spec("JOB-6", "JOB-11")
def test_reading_an_archived_job_leaves_its_folder_gone(home_store):
    keep_jobs(home_store, ["finished"])
    print_lines(1, 3, exit_code=0)
    archived([1], yes=True)
    assert jobs.printed_lines(1) == [] and jobs.ending(1) == "It stopped before it ended."
    assert not Runner.running(JOBS.get(1)) and not (Home.root / "jobs" / "1").exists()


def finished_head():
    Queue.remove(Queue.head())


@pytest.mark.spec("JOB-9")
def test_one_runner_holds_the_home_and_one_whose_holder_is_gone_is_taken_over(home_store):
    parent = os.getppid()
    home_store.put("state", "job runner", {"pid": parent, "began": began_at(parent)})
    assert not Runner.claim()
    home_store.put("state", "job runner", {"pid": DEAD_PID, "began": "x"})
    assert Runner.claim() and Runner.claim()
    assert home_store.get("state", "job runner") == {"pid": os.getpid(), "began": began_at(os.getpid())}


@pytest.mark.spec("JOB-9")
def test_the_runner_starts_the_head_detached_and_returns_at_once(home_store, runner):
    put_job(home_store, 1, pid=None)
    put_job(home_store, 2, arguments=["research", "go"])
    add_back(1)
    add_back(2)
    Runner.go_through()
    first_start = (Home.job_folder(1) / "state").read_text()
    assert not (Home.job_folder(2) / "state").exists()
    Runner.go_through()
    assert (Home.job_folder(1) / "state").read_text() == first_start
    finished_head()
    dead_run(1, runner)
    Runner.go_through()
    dead_run(2, runner)
    assert run_output(1) == "['learn', 'go']\n" and run_output(2) == "['resume', '#2']\n"
    assert "start_failures" not in JOBS.get(1)


@pytest.mark.spec("JOB-9")
def test_a_start_deletes_the_ending_of_the_last_start(home_store, monkeypatch):
    monkeypatch.setattr(jobs, "launch", lambda *arguments: None)
    put_job(home_store, 1, pid=None)
    print_lines(1, 2, exit_code=0)
    folder = Runner.detach(JOBS.get(1))
    assert not (folder / "ended").exists() and (folder / "output.log").read_text() == "line 1\nline 2\n"


@pytest.mark.spec("JOB-9")
def test_the_runner_drops_a_head_with_no_job_and_starts_a_job_in_its_folder(home_store, runner, tmp_path):
    put_job(home_store, 2, pid=None, folder=str(tmp_path))
    add_back(1)
    add_back(2)
    Runner.go_through()
    assert Queue.ordered() == [2]
    assert f"cd {tmp_path}" in (Home.job_folder(2) / "run.sh").read_text()


@pytest.mark.spec("JOB-9")
def test_a_head_pushed_back_stays_queued_and_the_new_head_runs_next(home_store, runner):
    put_job(home_store, 1, pid=None, state="queued")
    put_job(home_store, 2, pid=None, arguments=["learn", "rust"])
    add_back(1)
    Runner.go_through()
    Queue.add_front(2)
    dead_run(1, runner)
    Runner.go_through()
    dead_run(2, runner)
    assert run_output(2) == "['learn', 'rust']\n" and Queue.ordered() == [2, 1]
    assert JOBS.get(1).get("start_failures", 0) == 0 and JOBS.get(1)["state"] == "queued"


@pytest.mark.spec("JOB-9")
def test_the_runner_waits_while_the_head_runs_in_a_process_of_its_own(home_store, monkeypatch):
    started = []
    monkeypatch.setattr(jobs, "launch", lambda *arguments: started.append(arguments))
    put_job(home_store, 1, pid=os.getpid(), pid_began=began_at(os.getpid()))
    add_back(1)
    Runner.go_through()
    assert started == [] and Queue.ordered() == [1]


@pytest.mark.spec("JOB-9")
def test_an_add_wakes_the_runner_in_its_own_process(home_store):
    Runner.wake.clear()
    add_back(1)
    assert Runner.wake.is_set()


def fresh_episode():
    from tinkerkit.memory.memories import Scratchpad

    Scratchpad.write({"chat": "telegram:1", "message": "hi", "reply": "Hello.", "status": "answered"})


def queued_dreams():
    return [number for number in Queue.ordered() if JOBS.get(number)["arguments"] == ["dream", "run"]]


@pytest.mark.spec("DRM-1")
def test_an_idle_queue_with_a_fresh_episode_queues_one_dream(home_store, monkeypatch):
    monkeypatch.setattr(Runner, "idle_since", None)
    fresh_episode()
    Runner.dream_when_idle(100.0)
    Runner.dream_when_idle(100.0 + DREAM_IDLE_SECONDS - 1)
    assert Queue.ordered() == []
    Runner.dream_when_idle(100.0 + DREAM_IDLE_SECONDS)
    dreams = queued_dreams()
    assert len(dreams) == 1 and JOBS.get(dreams[0])["state"] == "queued"
    assert JOBS.get(dreams[0])["idle"] is True
    Runner.dream_when_idle(200.0)
    Runner.dream_when_idle(200.0 + DREAM_IDLE_SECONDS)
    assert queued_dreams() == dreams


def question_asked(seconds_ago):
    marker = Home.question_waiting()
    marker.touch()
    asked = time.time() - seconds_ago
    os.utime(marker, (asked, asked))


@pytest.mark.spec("DRM-1", "CNV-10")
def test_a_waiting_question_holds_the_dream_until_the_hold_has_passed(home_store, monkeypatch):
    monkeypatch.setattr(Runner, "idle_since", None)
    fresh_episode()
    question_asked(DREAM_PROPOSAL_HOLD_SECONDS - 60)
    Runner.dream_when_idle(100.0)
    Runner.dream_when_idle(100.0 + DREAM_IDLE_SECONDS)
    assert queued_dreams() == []
    question_asked(DREAM_PROPOSAL_HOLD_SECONDS + 1)
    Runner.dream_when_idle(100.0 + DREAM_IDLE_SECONDS + 1)
    assert len(queued_dreams()) == 1 and Home.question_waiting().exists()


@pytest.mark.spec("DRM-1")
def test_no_dream_is_queued_without_a_fresh_episode_or_while_the_queue_is_busy(home_store, monkeypatch):
    monkeypatch.setattr(Runner, "idle_since", None)
    Runner.dream_when_idle(100.0)
    Runner.dream_when_idle(100.0 + DREAM_IDLE_SECONDS)
    assert Queue.ordered() == []
    fresh_episode()
    put_job(home_store, 1, pid=os.getpid(), pid_began=began_at(os.getpid()))
    add_back(1)
    Runner.dream_when_idle(100.0 + 2 * DREAM_IDLE_SECONDS)
    assert Runner.idle_since is None and Queue.ordered() == [1]


def queued_calibrations():
    return [
        number for number in Queue.ordered() if JOBS.get(number)["arguments"][:2] == ["model", "calibrate"]
    ]


def idle_turn(start):
    Runner.dream_when_idle(start)
    Runner.dream_when_idle(start + DREAM_IDLE_SECONDS)


@pytest.mark.spec("MOD-31", "DRM-1")
def test_an_idle_queue_calibrates_a_never_measured_model_in_use_before_any_dream(home_store, monkeypatch):
    monkeypatch.setattr(Runner, "idle_since", None)
    Config.save(model="fresh")
    fresh_episode()
    Runner.dream_when_idle(100.0)
    Runner.dream_when_idle(100.0 + DREAM_IDLE_SECONDS - 1)
    assert Queue.ordered() == []
    Runner.dream_when_idle(100.0 + DREAM_IDLE_SECONDS)
    assert [JOBS.get(number)["arguments"] for number in Queue.ordered()] == [["model", "calibrate", "fresh"]]
    assert JOBS.get(Queue.ordered()[0])["idle"] is True
    assert Runner.idle_since is None


@pytest.mark.spec("MOD-31")
@pytest.mark.parametrize("state", ["queued", "running", "stopped", "finished"])
def test_a_model_with_a_calibrate_job_is_not_calibrated_again_by_itself(home_store, monkeypatch, state):
    monkeypatch.setattr(Runner, "idle_since", None)
    Config.save(model="fresh")
    Jobs.save(dict(Jobs.new(["model", "calibrate", "fresh"]), state=state))
    idle_turn(100.0)
    assert queued_calibrations() == []


@pytest.mark.spec("MOD-31", "DRM-1")
def test_the_dream_waits_for_the_idle_turn_after_the_calibration(home_store, monkeypatch):
    monkeypatch.setattr(Runner, "idle_since", None)
    Config.save(model="fresh")
    fresh_episode()
    idle_turn(100.0)
    Queue.remove(queued_calibrations()[0])
    idle_turn(200.0)
    assert queued_calibrations() == [] and len(queued_dreams()) == 1


@pytest.mark.spec("MOD-31")
def test_no_calibration_without_a_model_in_use_or_for_a_measured_one(home_store, monkeypatch):
    monkeypatch.setattr(Runner, "idle_since", None)
    idle_turn(100.0)
    Config.save(model="measured")
    home_store.put("models", "measured", {"num_ctx": 8192})
    idle_turn(200.0)
    assert Queue.ordered() == []


@pytest.mark.spec("DRM-1", "JOB-9")
def test_going_through_an_emptied_queue_starts_the_idle_clock(home_store, runner, monkeypatch):
    monkeypatch.setattr(Runner, "idle_since", None)
    fresh_episode()
    Runner.go_through()
    assert Runner.idle_since is not None and Queue.ordered() == []
    monkeypatch.setattr(Runner, "idle_since", Runner.idle_since - DREAM_IDLE_SECONDS)
    Runner.go_through()
    assert len(queued_dreams()) == 1


@pytest.mark.spec("JOB-8", "REF-1")
def test_a_job_tinker_queues_itself_joins_the_back_and_pushes_nothing_back(home_store, told):
    running = Jobs.save(dict(Jobs.new(["dream", "run"]), state="running", pid=os.getpid()))["number"]
    Queue.add_front(running)
    waiting = Jobs.save(dict(Jobs.new(["ask", "why"]), state="queued"))["number"]
    add_back(waiting)
    Runner.queue_idle_job(["learn", "rust"])
    learn = Queue.ordered()[-1]
    assert Queue.ordered() == [running, waiting, learn]
    assert JOBS.get(learn)["arguments"] == ["learn", "rust"]
    assert told == []


def run_output(number):
    return (Home.job_folder(number) / "output.log").read_text()


def dead_run(number, gate, seconds=10):
    gate.touch()
    deadline = time.monotonic() + seconds
    while Runner.running(JOBS.get(number)):
        assert time.monotonic() < deadline
        time.sleep(0.02)


@pytest.fixture
def runner(monkeypatch, tmp_path):
    gate = tmp_path / "gate"
    shows = "import sys, pathlib, time\n"
    shows += f"while not pathlib.Path({str(gate)!r}).exists(): time.sleep(0.02)\n"
    shows += "print(sys.argv[1:])"
    conftest_runs(monkeypatch, "-c", shows)
    monkeypatch.setattr(Runner, "last_started", None)
    monkeypatch.setattr(jobs, "signal_job", lambda job: None)
    yield gate
    gate.touch()


@pytest.mark.spec("JOB-9")
def test_the_runner_gives_up_on_a_head_that_keeps_ending_while_it_is_the_head(home_store, runner):
    put_job(home_store, 1, state="queued", pid=None)
    put_job(home_store, 2, state="queued", pid=None, arguments=["learn", "rust"])
    add_back(1)
    add_back(2)
    for _ in range(JOB_START_TRIES):
        Runner.go_through()
        dead_run(1, runner)
    Runner.go_through()
    assert JOBS.get(1)["state"] == "stopped" and JOBS.get(1)["start_failures"] == 0
    assert Queue.ordered() == [2] and (Home.job_folder(2) / "state").exists()
    assert run_output(1).splitlines()[-1] == (
        f"gave up after {JOB_START_TRIES} failed starts in a row; resume #1 tries it again"
    )


@pytest.mark.spec("JOB-9")
def test_a_head_that_leaves_the_queue_clears_its_failed_starts(home_store, runner):
    put_job(home_store, 1, state="queued", pid=None, start_failures=JOB_START_TRIES - 1)
    add_back(1)
    Runner.go_through()
    finished_head()
    dead_run(1, runner)
    Runner.go_through()
    assert JOBS.get(1)["start_failures"] == 0 and JOBS.get(1)["state"] == "queued"


@pytest.mark.spec("JOB-9")
def test_a_start_by_an_earlier_runner_is_no_failed_start(home_store, runner):
    put_job(home_store, 1, state="queued", pid=None, start_failures=1)
    add_back(1)
    Runner.go_through()
    dead_run(1, runner)
    Runner.last_started = None
    Runner.go_through()
    assert JOBS.get(1)["start_failures"] == 1 and Runner.last_started == 1


class StandInJob:
    def __init__(self):
        self.started, self.folders, self.code = [], [], 0

    def detach(self, job):
        self.started.append(str(job["number"]))
        self.folders.append(job.get("folder"))
        self.restart(job["number"])
        self.run_job(job["number"])
        return Home.job_folder(job["number"])

    @staticmethod
    def restart(number):
        (Home.job_folder(number) / "ended").unlink(missing_ok=True)

    def run_job(self, number):
        folder = Home.job_folder(number)
        with open(folder / "output.log", "a") as output:
            output.write("one\ntwo\n")
        (folder / "ended").write_text(f"{self.code}\n")
        Queue.remove(number)


@pytest.fixture
def stand_in_job(monkeypatch):
    job = StandInJob()
    monkeypatch.setattr(Runner, "last_started", None)
    monkeypatch.setattr(Runner, "idle_since", None)
    monkeypatch.setattr(Runner, "detach", staticmethod(job.detach))
    monkeypatch.setattr(jobs, "signal_job", lambda job: None)
    return job


THREAD_END_SECONDS = 5


def joined(thread):
    thread.join(THREAD_END_SECONDS)
    assert not thread.is_alive(), f"{thread.name} still runs after {THREAD_END_SECONDS}s"


@pytest.fixture
def side_threads():
    threads = []
    yield threads
    for thread in threads:
        joined(thread)


def started_in(threads, target, *args):
    thread = threading.Thread(target=target, args=args)
    threads.append(thread)
    thread.start()


def go_through_queue():
    while Runner.startable() is not None:
        Runner.go_through()


@pytest.fixture
def hosting_go_through(side_threads):
    def host(cls):
        started_in(side_threads, go_through_queue)
        return True

    return host


@pytest.mark.spec("JOB-10")
def test_a_job_command_hosting_the_runner_follows_only_its_own_job(
    home_store, stand_in_job, hosting_go_through, monkeypatch, capsys, tmp_path
):
    monkeypatch.setattr(Runner, "host", classmethod(hosting_go_through))
    put_job(home_store, 1, state="queued", pid=None)
    home_store.put("job numbers", "last", 1)
    add_back(1)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as ended, Jobs.running(["learn", "rust"]):
        raise AssertionError("a job command runs no job itself")
    assert ended.value.code == 0 and capsys.readouterr().out == "one\ntwo\n"
    assert stand_in_job.started[0] == "2" and stand_in_job.folders[0] == str(tmp_path)
    assert 2 not in Queue.ordered() and Jobs.get(2)["title"] == "learn rust"


@pytest.mark.spec("JOB-10")
def test_a_follower_shows_only_output_written_after_it_began(home_store, stand_in_job, monkeypatch, capsys):
    monkeypatch.setattr(Runner, "host", classmethod(lambda cls: False))
    put_job(home_store, 1, state="queued", pid=None)
    add_back(1)
    stand_in_job.run_job(1)
    add_back(1)
    stand_in_job.restart(1)
    follower = jobs.Follower(1)
    stand_in_job.code = 3
    capsys.readouterr()
    late_run = threading.Timer(0.05, stand_in_job.run_job, args=(1,))
    late_run.start()
    code = follower.follow(hosting=False)
    joined(late_run)
    assert code == 3 and capsys.readouterr().out == "one\ntwo\n"


class BufferedOutput:
    def __init__(self):
        self.pending, self.flushed = "", ""

    def write(self, text):
        self.pending += text

    def flush(self):
        self.flushed, self.pending = self.flushed + self.pending, ""


@pytest.mark.spec("JOB-10")
def test_a_follower_flushes_what_it_shows_to_a_buffered_output(home_store, stand_in_job, monkeypatch):
    put_job(home_store, 1, state="queued", pid=None)
    add_back(1)
    follower = jobs.Follower(1)
    stand_in_job.run_job(1)
    output = BufferedOutput()
    monkeypatch.setattr(sys, "stdout", output)
    follower.show(whole_lines=True)
    monkeypatch.undo()
    assert output.flushed == "one\ntwo\n"


@pytest.mark.spec("JOB-10")
def test_ctrl_c_in_a_follower_ends_it_and_leaves_the_job_queued(home_store, stand_in_job, monkeypatch):
    def ctrl_c(seconds):
        raise KeyboardInterrupt

    monkeypatch.setattr(Runner, "host", classmethod(lambda cls: False))
    monkeypatch.setattr(jobs.time, "sleep", ctrl_c)
    put_job(home_store, 1, state="queued", pid=None)
    add_back(1)
    assert jobs.Follower(1).follow(hosting=False) == jobs.Follower.INTERRUPTED
    assert Queue.ordered() == [1] and stand_in_job.started == []


@pytest.mark.spec("JOB-10")
@pytest.mark.parametrize(("code", "ended_with"), [(2, 2), (0, 0), (-15, 0)])
def test_a_job_command_ends_with_its_jobs_exit_code_when_above_0(
    home_store, stand_in_job, hosting_go_through, monkeypatch, tmp_path, code, ended_with
):
    stand_in_job.code = code
    monkeypatch.setattr(Runner, "host", classmethod(hosting_go_through))
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as ended, Jobs.running(["learn", "rust"]):
        raise AssertionError("a job command runs no job itself")
    assert ended.value.code == ended_with


@pytest.mark.spec("JOB-10")
@pytest.mark.parametrize(("code", "ended_with"), [(2, 2), (0, 0), (-15, 0)])
def test_a_follower_returns_its_jobs_exit_code_when_above_0(
    home_store, stand_in_job, monkeypatch, code, ended_with
):
    stand_in_job.code = code
    monkeypatch.setattr(Runner, "host", classmethod(lambda cls: False))
    put_job(home_store, 1, state="queued", pid=None)
    add_back(1)
    follower = jobs.Follower(1)
    stand_in_job.run_job(1)
    assert follower.follow(hosting=False) == ended_with


@pytest.mark.spec("JOB-10")
def test_the_job_a_process_follows_is_found_by_that_process(
    home_store, stand_in_job, hosting_go_through, monkeypatch, tmp_path
):
    monkeypatch.setattr(Runner, "host", classmethod(hosting_go_through))
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit), Jobs.running(["learn", "rust"]):
        raise AssertionError("a job command runs no job itself")
    assert Jobs.of_process(os.getpid())["title"] == "learn rust"


@pytest.mark.spec("JOB-10")
def test_a_job_command_ends_once_its_job_leaves_the_queue(
    home_store, stand_in_job, side_threads, monkeypatch, capsys
):
    asked_to_host = []

    def another_tinker_hosts(cls):
        if not asked_to_host:
            started_in(side_threads, stand_in_job.run_job, Queue.head())
        asked_to_host.append(True)
        return False

    monkeypatch.setattr(Runner, "host", classmethod(another_tinker_hosts))
    put_job(home_store, 1, state="queued", pid=None)
    home_store.put("job numbers", "last", 1)
    add_back(1)
    with pytest.raises(SystemExit), Jobs.running(["learn", "rust"]):
        pass
    assert capsys.readouterr().out == "one\ntwo\n" and Queue.ordered() == [1]


@pytest.mark.spec("SET-1")
def test_a_started_tinker_process_shares_the_home(tinker_home, monkeypatch):
    started = []
    monkeypatch.setattr("subprocess.Popen", lambda command, **options: started.append(options["env"]))
    monkeypatch.delenv("TINKER_HOME")
    jobs.tinker_process(["status"])
    assert started[0]["TINKER_HOME"] == str(tinker_home) and started[0]["PYTHONUNBUFFERED"] == "1"


def test_a_started_tinker_only_has_the_runner_job_it_is_given(tinker_home, monkeypatch):
    monkeypatch.setenv(RUNNER_JOB_ENV, "7")
    assert RUNNER_JOB_ENV not in tinker_environment()
    assert tinker_environment(**{RUNNER_JOB_ENV: "3"})[RUNNER_JOB_ENV] == "3"


def ended_run(folder, seconds=10):
    deadline = time.monotonic() + seconds
    while not (folder / "ended").exists():
        assert time.monotonic() < deadline
        time.sleep(0.02)
    return (folder / "ended").read_text().strip()


@pytest.mark.spec("JOB-9")
def test_a_job_folder_is_the_same_folder_on_every_call(tinker_home):
    folder = Home.job_folder(3)
    assert folder == tinker_home / "jobs" / "3" and folder.is_dir()
    assert Home.job_folder(3) == folder


@pytest.mark.spec("JOB-9")
def test_a_detached_job_returns_at_once_and_runs_its_arguments_as_that_job(
    tinker_home, tmp_path, monkeypatch
):
    gate = tmp_path / "gate"
    shows = "import os, sys, pathlib, time\n"
    shows += f"while not pathlib.Path({str(gate)!r}).exists(): time.sleep(0.02)\n"
    shows += "print(os.environ['TINKER_RUNNER_JOB'], os.environ['TINKER_HOME'], os.getcwd(), sys.argv[1:])"
    conftest_runs(monkeypatch, "-c", shows)
    work = tmp_path / "it's work"
    work.mkdir()
    folder = Runner.detach({"number": 4, "arguments": ["build", "a b"], "folder": str(work)})
    assert folder == Home.job_folder(4)
    assert "pid" in json_of(folder / "state") and not (folder / "ended").exists()
    assert "RUNNER_JOB=4" in (folder / "run.sh").read_text()
    gate.touch()
    assert ended_run(folder) == "0"
    assert (folder / "output.log").read_text() == f"4 {tinker_home} {work.resolve()} ['build', 'a b']\n"


@pytest.mark.spec("JOB-9")
def test_a_job_started_again_resumes_appends_its_output_and_rewrites_its_end(tinker_home, monkeypatch):
    conftest_runs(
        monkeypatch, "-c", "import sys; print(sys.argv[1:]); sys.exit(3 if 'resume' in sys.argv else 0)"
    )
    folder = Runner.detach({"number": 5, "arguments": ["practice"]})
    assert ended_run(folder) == "0"
    (folder / "ended").unlink()
    assert Runner.detach({"number": 5, "arguments": ["practice"], "pid": 1}) == folder
    assert ended_run(folder) == "3"
    assert (folder / "output.log").read_text() == "['practice']\n['resume', '#5']\n"
    assert f"cd {tinker_home}" in (folder / "run.sh").read_text()


def json_of(path):
    return json.loads(path.read_text())
