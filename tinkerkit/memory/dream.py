import datetime
import itertools
import json
import secrets
import shutil
import sys
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from ..build.project import Subsystem
from ..jobs import Jobs
from ..knowledge.graph import Graph, GraphPage
from ..knowledge.principles import Principles
from ..messages import say
from ..model.models import Models, Ollama, OllamaError
from ..prompts import Prompts
from ..settings import (
    ANSWER_LASTS_DAYS,
    DREAM_BATCH_EPISODES,
    DREAM_FORGET_DAYS,
    DREAM_KEEP_STRENGTH,
    EPISODE_GIST_CHARS,
    REFLECT_THOUGHTS,
    SELF_FAILED_SHOWN,
    SIMILAR_LESSON_MEANING,
    SIMILAR_LESSON_WORDS,
    Config,
    Home,
)
from ..store import Log
from ..text import one_line
from . import memories, routes
from .housekeeping import Housekeeping
from .memories import (
    DREAM,
    Memories,
    Notes,
    Questions,
    Scratchpad,
    Traits,
    counted,
    lasts_found,
    likeness_text,
    recall_text,
    stamp,
    trait_said,
)
from .reflection import (
    Reflection,
    cited_only,
    gaps,
    listed,
    own_traits,
    own_words,
    replied,
    said,
    self_facts,
    shown,
    shown_memory,
    trait_added,
)
lazy from ..build.project import ending
lazy from ..ranking import Embeddings, Retriever

TRAIT_KEYS = ("id", "about", "when", "do", "status")
EPISODE_PLACE_KEYS = ("id", "chat", "time", "dreamt")
PERSON_SAID_KEYS = ("message", "request", "task")
DIGEST_WRAPPER_CHARS = len(json.dumps({"text": ""}))


def by_speaker(episode):
    told = {key: value for key, value in episode.items() if key not in EPISODE_PLACE_KEYS}
    return {key: episode[key] for key in EPISODE_PLACE_KEYS if key in episode} | {
        "person": {key: value for key, value in told.items() if key in PERSON_SAID_KEYS},
        "tinker": {key: value for key, value in told.items() if key not in PERSON_SAID_KEYS},
    }


def consolidate_room():
    return Models.quick_prompt_chars(Prompts.DREAM_CONSOLIDATE_SYSTEM)


def lasts_room():
    return Models.quick_prompt_chars(Prompts.DREAM_LASTS_SYSTEM)


def digest_room():
    return Models.quick_prompt_chars(
        max(Prompts.DREAM_CONSOLIDATE_SYSTEM, Prompts.DREAM_LASTS_SYSTEM, key=len)
    )


def lasts_asked(questions):
    reply = replied(
        Prompts.DREAM_LASTS_SYSTEM,
        json.dumps(
            {
                "episodes": [by_speaker(episode) for episode in questions],
                "questions": [episode["id"] for episode in questions],
            },
            ensure_ascii=False,
        ),
    )
    return mapped(reply.get("lasts")) if isinstance(reply, dict) else {}


def episode_chars(episode):
    return len(json.dumps(by_speaker(episode), ensure_ascii=False))


def over(chars, room):
    return room is not None and chars > room


def fitting_batches(episodes, room):
    batches, used = [], 0
    for episode in episodes:
        size = episode_chars(episode)
        if not batches or len(batches[-1]) == DREAM_BATCH_EPISODES or over(used + size, room):
            batches.append([])
            used = 0
        batches[-1].append(episode)
        used += size
    return batches


def fitting_memories(episodes, memories, room):
    chosen = []
    for memory in memories:
        whole = shown_memory(memory)
        for candidate in (whole, gist_alone(whole)):
            if not over(len(batch_json(episodes, [*chosen, candidate])), room):
                chosen.append(candidate)
                break
    return chosen


def gist_alone(shown_whole):
    return {key: value for key, value in shown_whole.items() if key != "text"}


def batch_json(episodes, shown_memories):
    return json.dumps({"episodes": episodes, "memories": shown_memories}, ensure_ascii=False)


def digested(episode, room):
    if not over(episode_chars(episode), room):
        return episode
    shares = cut_shares(episode, room)
    return fitted(episode | {key: digest(episode[key], share) for key, share in shares.items()}, room)


def fitted(episode, room):
    if not over(episode_chars(episode), room):
        return episode
    return episode | {
        key: sent_prefix(episode[key], share) for key, share in cut_shares(episode, room).items()
    }


def cut_keys(episode):
    return [key for key, value in episode.items() if key not in EPISODE_PLACE_KEYS and isinstance(value, str)]


def cut_shares(episode, room):
    keys = sorted(cut_keys(episode), key=lambda key: sent_chars(episode[key]))
    left = max(0, room - episode_chars(episode | dict.fromkeys(keys, "")))
    shares = {}
    for place, key in enumerate(keys):
        shares[key] = min(sent_chars(episode[key]), left // (len(keys) - place))
        left -= shares[key]
    return shares


def digest(text, share):
    segment = Models.quick_prompt_chars(Prompts.DREAM_DIGEST_SYSTEM) - DIGEST_WRAPPER_CHARS
    while 0 < share < sent_chars(text) and segment > 0:
        shorter = summaries_joined(text, segment)
        if shorter is None or sent_chars(shorter) >= sent_chars(text):
            return text
        text = shorter
    return text


def summaries_joined(text, segment):
    summaries = []
    for piece in segments(text, segment):
        said = summary(piece)
        if said is None:
            return None
        summaries.append(said)
    return "\n".join(summaries)


def segments(text, room):
    while text:
        piece = sent_prefix(text, room) or text[:1]
        yield piece
        text = text[len(piece) :]


def summary(segment):
    reply = replied(Prompts.DREAM_DIGEST_SYSTEM, json.dumps({"text": segment}, ensure_ascii=False))
    said = reply.get("summary") if isinstance(reply, dict) else None
    return said if isinstance(said, str) else None


def sent_prefix(text, room):
    used = 0
    for place, char in enumerate(text[:room]):
        used += sent_chars(char)
        if used > room:
            return text[:place]
    return text[:room]


def sent_chars(text):
    return len(json.dumps(text, ensure_ascii=False)) - 2


class Dream:
    STATE = "state"
    EVENTS = "dream events"
    STEPS = (
        "consolidate",
        "revise",
        "decay",
        "traits",
        "merge_traits",
        "merge_principles",
        "gists",
        "reflect",
        "compact",
    )
    PRINCIPLE_RUN = "dream"

    def __init__(self, retriever, phase=lambda step: None):
        self.memories = Memories(retriever)
        self.phase = phase
        self.events = Log(Home.store(), self.EVENTS)
        self.changed = []
        self.count = 0
        self.state = new_state()
        self.digests = {}

    def run(self, now=None):
        if not Models.quick():
            return ending("blocked", "No model is in use yet: `tinker model NAME` picks one")
        if Ollama.installed_models() is None:
            return ending("blocked", f"Ollama is out of reach at {Config.ollama_url()}")
        try:
            self.walked(now)
        except OllamaError as problem:
            return ending("blocked", f"Ollama failed mid-dream: {problem}")
        return ending("done", f"Dreamt: {step_counts(self.state)}")

    def walked(self, now):
        began = stamp(now)
        state = self.state = new_state() | (Home.store().get(DREAM, self.STATE) or {})
        for step in self.STEPS:
            if step in state["done"]:
                continue
            self.phase(step)
            self.changed = []
            self.count = 0
            try:
                getattr(self, step)(now)
                state["done"].append(step)
                state["counts"][step] = self.count
            finally:
                state["changed"] += [
                    memory_id for memory_id in self.changed if memory_id not in state["changed"]
                ]
                Home.store().put(DREAM, self.STATE, state)
        Home.store().put(DREAM, self.STATE, dict(state, done=[], changed=[], dreamt=[], last=began))

    def consolidate(self, now=None):
        for batch in self.batches():
            self.consolidated(batch, now)

    def batches(self):
        room = consolidate_room()
        by_chat = {}
        for episode in sorted(Scratchpad.fresh(), key=lambda episode: int(episode["id"][1:])):
            by_chat.setdefault(episode.get("chat", ""), []).append(episode)
        return [batch for episodes in by_chat.values() for batch in fitting_batches(episodes, room)]

    def consolidated(self, batch, now):
        reply = replied(Prompts.DREAM_CONSOLIDATE_SYSTEM, self.batch_text(batch))
        if not isinstance(reply, dict):
            return
        ids = {episode["id"] for episode in batch}
        unsound = {episode["id"] for episode in batch if no_source(episode)}
        for name, change in CHANGE_OF.items():
            for item in listed(reply.get(name)):
                if cited(item.get("sources"), ids) and not answer_touched(name, item):
                    self.logged(
                        "consolidate", *change(self.memories, unsound).made(item, item["sources"], now)
                    )
        self.answers(batch, now)
        Scratchpad.dreamt(ids, now, self.episode_gists(reply, ids))
        self.state["dreamt"] += [episode["id"] for episode in batch]

    def answers(self, batch, now):
        questions = {episode["id"]: episode for episode in answered_in_words(batch)}
        shown = [self.shown(episode) for episode in questions.values()]
        for group in fitting_batches(shown, lasts_room()):
            for episode_id, lasts in lasts_asked(group).items():
                episode = questions.get(episode_id)
                if episode and lasts_found("answer", lasts):
                    self.logged("consolidate", *self.answered(episode, lasts, now))

    def answered(self, episode, lasts, now):
        asked = episode.get("corrects") or episode["message"]
        same = self.memories.same_answer(asked)
        if not same:
            return "add", self.memories.add("answer", asked, episode["reply"], [episode["id"]], now, lasts)
        return "update", self.memories.update(
            same["id"],
            {
                "text": episode["reply"],
                "lasts": lasts,
                "sources": merged(same["sources"], [episode["id"]]),
                "last_seen": stamp(now),
            },
        )

    def episode_gists(self, reply, ids):
        return {
            episode_id: gist
            for episode_id, gist in mapped(reply.get("gists")).items()
            if episode_id in ids and isinstance(gist, str) and gist
        }

    def batch_text(self, batch):
        living = [memory for memory in self.memories.living() if memory["kind"] != "answer"]
        related = self.memories.hits(
            " ".join(recall_text(episode) for episode in batch), [recall_text(memory) for memory in living]
        )
        episodes = [by_speaker(self.shown(episode)) for episode in batch]
        return batch_json(
            episodes, fitting_memories(episodes, [living[index] for index in related], consolidate_room())
        )

    def shown(self, episode):
        if episode["id"] not in self.digests:
            self.digests[episode["id"]] = digested(episode, digest_room())
        return self.digests[episode["id"]]

    def revise(self, now=None):
        changed = self.changed_in_dream()
        revisable = [memory for memory in self.memories.living() if memory["kind"] != "answer"]
        for group in self.similar_groups(revisable, [recall_text(memory) for memory in revisable]):
            if len(group) > 1 and any(memory["id"] in changed for memory in group):
                self.revised(group, now)

    def changed_in_dream(self):
        return set(self.state["changed"]) | set(self.changed)

    def similar_groups(self, living, texts):
        alike = self.alike(texts)
        group_of = {index: {index} for index in range(len(living))}
        for first, second in itertools.combinations(range(len(living)), 2):
            if group_of[first] is not group_of[second] and alike(first, second):
                joined = group_of[first] | group_of[second]
                for index in joined:
                    group_of[index] = joined
        groups = {id(group): group for group in group_of.values()}.values()
        return [[living[index] for index in sorted(group)] for group in groups]

    def alike(self, texts):
        return self.memories.retriever.likeness().among(texts, SIMILAR_LESSON_WORDS, SIMILAR_LESSON_MEANING)

    def revised(self, group, now):
        reply = replied(Prompts.DREAM_REVISE_SYSTEM, revise_text(group))
        if not isinstance(reply, dict):
            return
        by_id = {memory["id"]: memory for memory in group}
        for item in listed(reply.get("merge")):
            ids = group_ids(item.get("ids"), by_id)
            if len(ids) > 1 and self.merged(item, [by_id[memory_id] for memory_id in ids], now):
                for memory_id in ids:
                    del by_id[memory_id]
        for item in listed(reply.get("retire")):
            if item.get("id") in by_id:
                retired = by_id.pop(item["id"])
                self.logged(
                    "revise", "retire", self.memories.retire(retired["id"], item.get("why") or "revised")
                )

    def merged(self, item, merged, now):
        kind, gist, text = item.get("kind"), item.get("gist"), item.get("text")
        if not all(isinstance(value, str) and value for value in (kind, gist, text)):
            return None
        if not lasts_found(kind, item.get("lasts")):
            return None
        if any(old["kind"] == "person" for old in merged):
            kind = "person"
        sources = list(dict.fromkeys(source for memory in merged for source in memory["sources"]))
        memory = self.memories.add(kind, gist, text, sources, now, item.get("lasts"))
        memory = self.memories.update(
            memory["id"],
            {
                "first_seen": min(old["first_seen"] for old in merged),
                "strength": sum(old["strength"] for old in merged),
            },
        )
        self.logged("revise", "merge", memory)
        for old in merged:
            self.logged("revise", "retire", self.memories.retire(old["id"], f"merged into {memory['id']}"))
        return memory

    def decay(self, now=None):
        now = now or datetime.datetime.now()
        oldest = now - datetime.timedelta(days=DREAM_FORGET_DAYS)
        for memory in self.memories.living():
            if faded(memory, oldest):
                self.logged("decay", "retire", self.memories.retire(memory["id"], "faded"))
            elif expired(memory, now):
                self.logged("decay", "retire", self.memories.retire(memory["id"], "expired"))
        Scratchpad.prune()

    def traits(self, now=None):
        words, people = own_words(self.dreamt_episodes()), self.changed_people()
        if not words and not people:
            return
        living = Traits().living()
        reply = replied(Prompts.DREAM_TRAITS_SYSTEM, traits_text(words, people, living))
        if not isinstance(reply, dict):
            return
        given = {item["id"] for item in words + people + living}
        for item in listed(reply.get("add")):
            trait_added(item, given, now, self.noting("traits"))
        for item in listed(reply.get("support")):
            self.trait_supported(item, given, now)
        own = {item["id"] for item in words + people}
        for item in listed(reply.get("change")):
            self.trait_changed(item, own, now)

    def dreamt_episodes(self):
        kept = (Home.store().get(Scratchpad.EPISODES, episode_id) for episode_id in self.state["dreamt"])
        return [episode for episode in kept if episode]

    def changed_people(self):
        changed = (Home.store().get(Memories.MEMORIES, memory_id) for memory_id in self.changed_in_dream())
        return sorted(
            (memory for memory in changed if memory and memory["kind"] == "person" and not memory["retired"]),
            key=lambda memory: int(memory["id"][1:]),
        )

    def trait_supported(self, item, given, now):
        if item.get("id") not in given:
            return
        delta = {"op": "support", "id": item["id"], "sources": cited_only(item.get("sources"), given)}
        for trait in Traits().apply([delta], now):
            self.trait_logged("traits", "support", trait)

    def trait_changed(self, item, own, now):
        trait_id, do = item.get("id"), item.get("do")
        if not isinstance(trait_id, str) or not isinstance(do, str) or not do.strip():
            return
        if not cited_only(item.get("sources"), own):
            return
        delta = {"op": "amend", "id": trait_id, "do": do}
        if isinstance(item.get("when"), str):
            delta["when"] = item["when"]
        for trait in Traits().apply([delta], now):
            self.trait_logged("traits", "amend", trait)

    def trait_logged(self, step, name, trait):
        self.recorded(step, name, dict(trait, gist=trait["gist"] or trait["do"]))

    def merge_traits(self, now=None):
        living = Traits().living()
        texts = [likeness_text(trait["when"], trait["do"]) for trait in living]
        for group in self.similar_groups(living, texts):
            if len(group) > 1 and any(changed_since(trait["history"], self.state["last"]) for trait in group):
                self.traits_merged(group, now)

    def traits_merged(self, group, now):
        reply = replied(Prompts.DREAM_MERGE_TRAITS_SYSTEM, merge_traits_text(group))
        if not isinstance(reply, dict):
            return
        by_id = {trait["id"]: trait for trait in group}
        for item in listed(reply.get("merge")):
            ids = group_ids(item.get("ids"), by_id)
            if len(ids) > 1 and said(item, "do"):
                delta = {"op": "merge", "ids": ids, "when": said(item, "when"), "do": item["do"]}
                for trait in Traits().apply([delta], now):
                    self.trait_logged("merge_traits", "merge", trait)
                    for trait_id in ids:
                        self.trait_logged("merge_traits", "retire", by_id.pop(trait_id))

    def merge_principles(self, now=None):
        principles = Principles(self.memories.retriever.embeddings)
        for living in by_scope(principles.live()):
            texts = [likeness_text(principle.when, principle.do) for principle in living]
            for group in self.similar_groups(living, texts):
                if len(group) > 1 and any(changed_since(old.history, self.state["last"]) for old in group):
                    self.principles_merged(principles, group)

    def principles_merged(self, principles, group):
        reply = replied(Prompts.DREAM_MERGE_PRINCIPLES_SYSTEM, merge_principles_text(group))
        if not isinstance(reply, dict):
            return
        by_id = {principle.id: principle for principle in group}
        for item in listed(reply.get("merge")):
            ids = group_ids(item.get("ids"), by_id)
            delta = {
                "kind": "merge",
                "ids": ids,
                "when": said(item, "when"),
                "do": said(item, "do"),
                "because": said(item, "because"),
            }
            for merged in principles.apply([delta], self.PRINCIPLE_RUN):
                self.principle_logged("merge", merged)
                for principle_id in ids:
                    self.principle_logged("retire", by_id.pop(principle_id))

    def principle_logged(self, name, principle):
        self.recorded("merge_principles", name, {"id": principle.id, "gist": principle.do})

    def gists(self, now=None):
        ungisted = {trait["id"]: trait for trait in Traits().confirmed() if not trait["gist"]}
        if not ungisted:
            return
        reply = replied(Prompts.DREAM_GISTS_SYSTEM, gists_text(ungisted.values()))
        if not isinstance(reply, dict):
            return
        for trait_id, gist in mapped(reply.get("gists")).items():
            trait = ungisted.get(trait_id)
            if trait and isinstance(gist, str) and gist and len(gist) < len(trait["do"]):
                self.logged("gists", "gist", Traits().gisted(trait_id, gist))

    def reflect(self, now=None):
        reflection = Reflection(self.state["thoughts"], self.noting("reflect"), ask=replied)
        for done in reflection.run(now):
            if done["thought"]:
                self.recorded("reflect", "thought", {"id": "", "gist": done["thought"]})
            for retired in done["retired"]:
                self.recorded("reflect", "retire", {"id": retired["id"], "gist": retired["why"]})
            if done["learn"]:
                self.recorded("reflect", "learn", {"id": "", "gist": done["learn"]})
            for kept in done["notes"]:
                self.recorded("reflect", "note", {"id": "", "gist": kept})
        self.state["thoughts"] = (self.state["thoughts"] + reflection.thoughts)[-REFLECT_THOUGHTS:]

    def compact(self, now=None):
        for compacted in Housekeeping().compact():
            self.recorded("compact", compacted.change, {"id": compacted.id, "gist": compacted.kind})

    def noting(self, step):
        def logged(name, record):
            if name == "question":
                self.logged(step, "question", dict(record, gist=record["text"]))
            else:
                self.trait_logged(step, name, record)

        return logged

    def logged(self, step, name, memory):
        if memory:
            self.changed.append(memory["id"])
            self.recorded(step, name, memory)

    def recorded(self, step, name, item):
        self.count += 1
        self.events.add({"step": step, "change": name, "id": item["id"], "gist": item["gist"]})


class MemoryGraph(Graph):
    EPISODE_LABELS = ("message", "task", "request", "line")

    def __init__(self):
        super().__init__()
        self.similar_by = None

    @classmethod
    def build(cls, embeddings=None):
        graph = cls()
        graph.add_episodes()
        graph.add_memories()
        return graph

    def add_episodes(self):
        for episode_id, episode in Home.store().items(Scratchpad.EPISODES).items():
            label = next((episode[key] for key in self.EPISODE_LABELS if episode.get(key)), episode_id)
            details = [(key, value) for key, value in episode.items() if key != "id"]
            self.node(
                episode_id,
                "episode",
                str(label),
                json.dumps(episode, ensure_ascii=False),
                "",
                "episode",
                details,
            )

    def add_memories(self):
        memories = Home.store().items(Memories.MEMORIES)
        for memory_id, memory in memories.items():
            status = "retired" if memory["retired"] else ""
            details = [
                (key, memory[key]) for key in ("first_seen", "last_seen", "strength", "recalled", "retired")
            ]
            self.node(memory_id, "memory", memory["gist"], memory["text"], status, memory["kind"], details)
        for memory_id, memory in memories.items():
            for source in memory["sources"]:
                self.link(memory_id, source, "source")
            if memory["retired"].startswith("merged into "):
                self.link(memory_id, memory["retired"].removeprefix("merged into "), "merged into")

    def summary(self):
        counts = self.counts()
        shown = [
            counted(counts[kind], kind, many)
            for kind, many in (("episode", "episodes"), ("memory", "memories"))
            if counts.get(kind)
        ]
        if counts.get("retired"):
            shown.append(f"{counts['retired']} retired")
        return (", ".join(shown) or "nothing remembered yet") + f"; {len(self.links)} links"


class Change:
    name = None

    def __init__(self, memories, unsound=frozenset()):
        self.memories = memories
        self.unsound = unsound

    def made(self, item, sources, now):
        target = Home.store().get(Memories.MEMORIES, item.get("id")) if "id" in item else None
        if target and target["retired"]:
            target = None
        change, target = self.chosen(item, target)
        return change.name, change.applied(item, target, sources, now)

    def chosen(self, item, target):
        return self, target

    def applied(self, item, target, sources, now):
        raise NotImplementedError


class Add(Change):
    name = "add"

    def chosen(self, item, target):
        alike = self.alike(item)
        if alike:
            return Confirm(self.memories, self.unsound), alike
        return self, target

    def alike(self, item):
        if not sound_add(item):
            return None
        return self.memories.most_alike(item["kind"], item["gist"], item["text"])

    def applied(self, item, target, sources, now):
        if not sound_add(item):
            return None
        return self.memories.add(item["kind"], item["gist"], item["text"], sources, now, item.get("lasts"))


def sound_add(item):
    kind, gist, text = item.get("kind"), item.get("gist"), item.get("text")
    return (
        all(isinstance(value, str) and value for value in (kind, gist, text))
        and kind in Memories.KINDS
        and tool_found(kind, item)
        and lasts_found(kind, item.get("lasts"))
    )


class Update(Change):
    name = "update"

    def applied(self, item, target, sources, now):
        if not target or not tool_found(target["kind"], item):
            return None
        return self.memories.update(
            target["id"],
            {
                "gist": item.get("gist") or target["gist"],
                "text": item.get("text") or target["text"],
                "sources": merged(target["sources"], sources),
            },
        )


class Confirm(Change):
    name = "confirm"

    def applied(self, item, target, sources, now):
        sources = [source for source in sources if source not in self.unsound]
        if not target or not sources:
            return None
        return self.memories.update(
            target["id"],
            {
                "strength": target["strength"] + 1,
                "last_seen": stamp(now),
                "sources": merged(target["sources"], sources),
            },
        )


def merged(kept, sources):
    return kept + [source for source in sources if source not in kept]


class Retire(Change):
    name = "retire"

    def applied(self, item, target, sources, now):
        if not target:
            return None
        return self.memories.retire(target["id"], item.get("why") or "a dream found it no longer holds")


def new_state():
    return {"done": [], "changed": [], "dreamt": [], "counts": {}, "last": "", "thoughts": []}


def traits_text(words, people, living):
    return json.dumps(
        {
            "episodes": words,
            "memories": shown(people),
            "traits": [{key: trait[key] for key in TRAIT_KEYS} for trait in living],
        },
        ensure_ascii=False,
    )


def merge_traits_text(group):
    return json.dumps(
        [
            {
                "id": trait["id"],
                "about": trait["about"],
                "when": trait["when"],
                "do": trait["do"],
                "changed": last_changed(trait["history"]),
            }
            for trait in sorted(group, key=lambda trait: last_changed(trait["history"]), reverse=True)
        ],
        ensure_ascii=False,
    )


def by_scope(principles):
    scopes = {}
    for principle in principles:
        scopes.setdefault(principle.scope, []).append(principle)
    return list(scopes.values())


def merge_principles_text(group):
    return json.dumps(
        [
            {
                "id": principle.id,
                "when": principle.when,
                "do": principle.do,
                "because": principle.because,
                "changed": last_changed(principle.history),
            }
            for principle in sorted(
                group, key=lambda principle: last_changed(principle.history), reverse=True
            )
        ],
        ensure_ascii=False,
    )


def changed_since(history, last):
    return not last or as_time(last_changed(history)) >= as_time(last)


def as_time(text):
    return datetime.datetime.fromisoformat(text)


def last_changed(history):
    return max(entry["at"] for entry in history)


def gists_text(traits):
    return json.dumps(
        [
            {"id": trait["id"], "do": trait["do"]}
            for trait in sorted(traits, key=lambda trait: int(trait["id"][1:]))
        ],
        ensure_ascii=False,
    )


def revise_text(group):
    return json.dumps(
        [dict(shown_memory(memory), last_seen=memory["last_seen"]) for memory in group], ensure_ascii=False
    )


def group_ids(ids, by_id):
    if not isinstance(ids, list) or not all(
        isinstance(memory_id, str) and memory_id in by_id for memory_id in ids
    ):
        return []
    return list(dict.fromkeys(ids))


def faded(memory, oldest):
    newest = max(memory["last_seen"], memory["last_recalled"])
    return datetime.datetime.fromisoformat(newest) < oldest and memory["strength"] < DREAM_KEEP_STRENGTH


def expired(memory, now):
    days = ANSWER_LASTS_DAYS.get(memory.get("lasts")) if memory["kind"] == "answer" else None
    if days is None:
        return False
    return datetime.datetime.fromisoformat(memory["last_seen"]) + datetime.timedelta(days=days) < now


def answer_touched(name, item):
    if name == "add":
        return item.get("kind") == "answer"
    if name in ("update", "retire") and "id" in item:
        target = Home.store().get(Memories.MEMORIES, item["id"])
        return bool(target) and target["kind"] == "answer"
    return False


def no_source(episode):
    return episode.get("status") == "failed" or episode.get("code", 0) != 0


def answered_in_words(batch):
    return [
        episode
        for episode in batch
        if "message" in episode
        and "reply" in episode
        and "commands" not in episode
        and "routed" not in episode
        and "instruction" not in episode
        and episode.get("status") not in ("remembered", "failed")
    ]


def cited(sources, ids):
    if not isinstance(sources, list) or not sources:
        return False
    return all(isinstance(source, str) and source in ids for source in sources)


def tool_found(kind, item):
    if kind != "tool":
        return True
    tool = item.get("tool")
    return isinstance(tool, str) and bool(tool) and bool(shutil.which(tool))


def mapped(value):
    return value if isinstance(value, dict) else {}


CHANGE_OF = {"add": Add, "update": Update, "confirm": Confirm, "retire": Retire}


def show_dream():
    state = Home.store().get(DREAM, Dream.STATE) or new_state()
    with say.part("Dream", "💤"):
        say.item(last_dream(state))
        say.item(f"{waiting(len(Scratchpad.fresh()), 'fresh episode')} for a dream")
        say.item(f"{waiting(len(Questions().pending()), 'question')} for tinker interact")
        say.item(dream_job())


def show_self():
    with say.part("Myself", "🪞"):
        for line in measured_lines(self_facts()) or ["Nothing measured yet"]:
            say.item(line)
    with say.part("Notes", "📝"):
        for note in Notes.listed() or [{"text": "No notes yet"}]:
            say.item(note["text"])
    with say.part("Traits of my own", "🧭"):
        for line in own_trait_lines() or ["No traits of my own yet"]:
            say.item(line)


def measured_lines(facts):
    return [
        *route_lines(facts),
        *failure_lines(facts["failed"]),
        *newest_failure_lines(),
        *build_lines(facts["builds done"]),
    ]


def newest_failure_lines():
    return [
        one_line(failure["gist"])[:EPISODE_GIST_CHARS] for failure in gaps()["failed"][:SELF_FAILED_SHOWN]
    ]


def route_lines(facts):
    used = [
        f"{counted(facts['routes living'], 'route')} I use: {facts['routes started with']} I started with, "
        f"{facts['routes taught']} you taught me, used {counted(facts['route uses'], 'time')}"
    ]
    turned_down = [f"{counted(facts['routes turned down'], 'route')} you turned down"]
    return used * bool(facts["routes living"]) + turned_down * bool(facts["routes turned down"])


def failure_lines(failed):
    return [
        f"{count['failed']} of {counted(count['all'], kind)} went wrong"
        for kind, count in failed.items()
        if count["all"]
    ]


def build_lines(builds):
    return [f"{builds['done']} of {counted(builds['all'], 'build')} done"] * bool(builds["all"])


def own_trait_lines():
    own = own_traits(Traits().all(), "tinker")
    return [trait_said(trait) for trait in own if trait["status"] == "confirmed"]


def waiting(number, one):
    return f"{counted(number, one)} {'waits' if number == 1 else 'wait'}"


def last_dream(state):
    if not state["last"]:
        return "No dream yet"
    return f"Last dream {state['last']}: {step_counts(state)}"


def step_counts(state):
    return " · ".join(f"{step} {state['counts'].get(step, 0)}" for step in Dream.STEPS)


def dream_job():
    job = next(
        (job for job in Jobs.listed() if job["arguments"] == ["dream", "run"] and job["state"] != "stopped"),
        None,
    )
    if job is None:
        return "No dream queued: tinker dream run dreams now"
    return f"A dream is {job['state']} (job #{job['number']})"


def show_memory_graph():
    graph = MemoryGraph.build()
    Home.memory_page().write_text(GraphPage.html(graph))
    say.text(f"Tinker's episodes and memories: {graph.summary()}")
    say.text(f"Page: {Home.memory_page()}")
    if sys.stdout.isatty():
        webbrowser.open(Home.memory_page().as_uri())
        say.done("Opened in your browser.")


class LiveGraph:
    POLL_SECONDS = 1
    RELOADING = '<script>new EventSource("events").onmessage = () => location.reload()</script>'

    def __init__(self):
        self.token = secrets.token_urlsafe(16)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self.handler())
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/{self.token}/"

    def handler(self):
        live = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                match self.path:
                    case path if path == f"/{live.token}/":
                        self.send_page()
                    case path if path == f"/{live.token}/events":
                        self.send_events()
                    case _:
                        self.send_error(403)

            def send_page(self):
                body = live.page().encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def send_events(self):
                after = live.newest_event()
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                try:
                    live.stream(self.wfile, after)
                except BrokenPipeError, ConnectionResetError:
                    return

            def log_message(self, format, *args):
                pass

        return Handler

    def page(self):
        return GraphPage.html(MemoryGraph.build()).replace("</body>", f"{self.RELOADING}</body>", 1)

    @staticmethod
    def newest_event():
        return max((logged.id for logged in Home.store().entries(Dream.EVENTS)), default=0)

    def stream(self, out, after):
        while True:
            events = Home.store().entries(Dream.EVENTS, after)
            for logged in events:
                out.write(f"data: {logged.id}\n\n".encode())
                after = logged.id
            if not events:
                out.write(b": keepalive\n\n")
            out.flush()
            time.sleep(self.POLL_SECONDS)


def serve_dream_graph():
    live = LiveGraph()
    say.text(f"Tinker's episodes and memories, live: {live.url}")
    webbrowser.open(live.url)
    try:
        live.server.serve_forever()
    except KeyboardInterrupt:
        live.server.server_close()
        say.done("Stopped.")


class Mind(Subsystem):
    COMMANDS = ("memory", "dream")

    def handle(self, words, voice):
        if words[0] == "memory":
            return self.memory(words[1:])
        return self.dream(words[1:], voice)

    def memory(self, words):
        match words:
            case ["show", item_id]:
                memories.show_remembered(item_id)
            case ["forget", route_id] if route_id.startswith("r"):
                routes.forget_route(route_id)
            case ["forget", item_id]:
                memories.forget(item_id, self.yes)
            case ["traits"]:
                memories.show_traits()
            case ["routes"]:
                routes.show_routes()
            case ["graph"]:
                show_memory_graph()
            case [page]:
                memories.show_memories(int(page))
            case _:
                memories.show_memories(1)

    def dream(self, words, voice):
        if words == ["graph"] and sys.stdout.isatty():
            return serve_dream_graph()
        if words == ["graph"]:
            return show_memory_graph()
        if words == ["self"]:
            return show_self()
        if words != ["run"]:
            return show_dream()
        self.tracked(
            voice,
            "Dreaming",
            lambda tracker: (),
            lambda tracker: said_when_done(
                Dream(Retriever(Embeddings.configured()), tracker.phase).run(), voice
            ),
        )


def said_when_done(ended, voice):
    if ended["status"] == "done":
        voice.title(ended["headline"], "✅")
    return ended
