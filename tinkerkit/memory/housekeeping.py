import json
from typing import NamedTuple
lazy import shutil

from ..settings import (
    INSTRUCTIONS_KEPT_BYTES,
    JOBS_KEPT_BYTES,
    LOG_ZIPS_KEPT_BYTES,
    RETIRED_KEPT_BYTES,
    Home,
)
from .memories import Memories, Traits
from .routes import Routes
lazy from ..instructions import INSTRUCTIONS, Instructions
lazy from ..jobs import JOBS, WAITING


class Compacted(NamedTuple):
    kind: str
    id: str
    change: str


class RetiredKind:
    name = ""
    store = ""
    emptied = {}

    def retired(self):
        return [item for item in Home.store().items(self.store).values() if self.is_retired(item)]

    def is_retired(self, item):
        return item["status"] == "retired"

    def stub(self, item):
        return dict(item, **self.emptied, stub=True, at=self.at(item))

    def at(self, item):
        return item.get("at") or item["history"][-1]["at"]


class RetiredMemories(RetiredKind):
    name = "memory"
    store = Memories.MEMORIES
    emptied = {"text": "", "sources": []}

    def is_retired(self, item):
        return bool(item["retired"])

    def at(self, item):
        return item.get("at") or item["last_seen"]


class RetiredTraits(RetiredKind):
    name = "trait"
    store = Traits.TRAITS
    emptied = {"sources": [], "history": []}


class RetiredRoutes(RetiredKind):
    name = "route"
    store = Routes.ROUTES
    emptied = {"history": []}


KINDS = (RetiredMemories(), RetiredTraits(), RetiredRoutes())


class Retired(NamedTuple):
    kind: RetiredKind
    item: dict

    @property
    def at(self):
        return self.kind.at(self.item)

    @property
    def size(self):
        return len(json.dumps(self.item))

    def compacted(self, change):
        return Compacted(self.kind.name, self.item["id"], change)


class Housekeeping:
    def compact(self):
        retired = sorted(
            (Retired(kind, item) for kind in KINDS for item in kind.retired()), key=lambda one: one.at
        )
        size = sum(one.size for one in retired)
        stubbed, size = self.stubbed(retired, size)
        return (
            stubbed + self.deleted(retired, size) + [change for kept in KEPT for change in kept.compacted()]
        )

    def stubbed(self, retired, size):
        changes = []
        for index, one in enumerate(retired):
            if size <= RETIRED_KEPT_BYTES:
                break
            if one.item.get("stub"):
                continue
            stub = Retired(one.kind, one.kind.stub(one.item))
            Home.store().update(one.kind.store, one.item["id"], lambda item, stub=stub: stub.item)
            retired[index] = stub
            size += stub.size - one.size
            changes.append(one.compacted("stub"))
        return changes, size

    def deleted(self, retired, size):
        changes = []
        for one in retired:
            if size <= RETIRED_KEPT_BYTES:
                break
            Home.store().delete(one.kind.store, one.item["id"])
            size -= one.size
            changes.append(one.compacted("delete"))
        return changes


class KeptSpace:
    name = ""

    def compacted(self):
        entries = sorted(self.entries(), key=self.at)
        size = sum(self.size(entry) for entry in entries)
        changes = []
        for entry in entries:
            if size <= self.budget():
                break
            size -= self.size(entry)
            self.delete(entry)
            changes.append(Compacted(self.name, self.id(entry), "delete"))
        return changes


class KeptJobs(KeptSpace):
    name = "job"

    def budget(self):
        return JOBS_KEPT_BYTES

    def entries(self):
        return [
            job for job in Home.store().items(JOBS.collection).values() if job.get("state") not in WAITING
        ]

    def at(self, job):
        return job.get("updated", "")

    def size(self, job):
        return len(json.dumps(job))

    def delete(self, job):
        JOBS.delete(job["number"])

    def id(self, job):
        return str(job["number"])


class KeptLogZips(KeptSpace):
    name = "log zip"

    def budget(self):
        return LOG_ZIPS_KEPT_BYTES

    def entries(self):
        return list(Home.root.glob(Home.tinker_log_archive("*").name))

    def at(self, path):
        return path.name

    def size(self, path):
        return path.stat().st_size

    def delete(self, path):
        path.unlink(missing_ok=True)

    def id(self, path):
        return path.name


class KeptInstructions(KeptSpace):
    name = "instruction"

    def budget(self):
        return INSTRUCTIONS_KEPT_BYTES

    def entries(self):
        older = INSTRUCTIONS.newest()[1:]
        live = {entry["number"] for entry in Instructions.live()}
        return [entry for entry in older if entry["number"] not in live]

    def at(self, entry):
        return entry["number"]

    def size(self, entry):
        return sum(path.stat().st_size for path in self.folder(entry).rglob("*") if path.is_file())

    def delete(self, entry):
        shutil.rmtree(self.folder(entry), ignore_errors=True)
        INSTRUCTIONS.delete(entry["number"])

    def id(self, entry):
        return str(entry["number"])

    @staticmethod
    def folder(entry):
        return Home.instruction_folder(entry["number"])


KEPT = (KeptJobs(), KeptLogZips(), KeptInstructions())
