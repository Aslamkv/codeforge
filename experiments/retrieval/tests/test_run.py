import os

import pytest

from experiments.lora_threshold.data import Item, Pair, Topic
from experiments.retrieval import run
from tinkerkit.settings import Home


class FakeEmbeddings:
    def __init__(self, name, fail=False):
        self.name, self.failed, self.fail = name, "", fail

    def vectors(self, texts, keep=True, prune=False):
        if self.fail:
            self.failed = f"{self.name} is down"
            return None
        return [letters(text) for text in texts]


def letters(text):
    lowered = text.lower()
    return [float(lowered.count(letter)) for letter in "abcdefghijklmnopqrstuvwxyz"]


def item(name, questions, answer, held_out):
    return Item(name, tuple(Pair(question, answer) for question in questions), held_out, ())


def topic():
    return Topic(
        "tiny",
        (
            item(
                "tiny-01",
                ("What is my cat called?", "Name of my cat?"),
                "Your cat is Miso.",
                "Who is my cat?",
            ),
            item(
                "tiny-02", ("Which editor do I use?", "My editor?"), "You use Helix.", "What editor is mine?"
            ),
            item(
                "tiny-03", ("Where do I live?", "My city?"), "You live in Oslo.", "In which city do I live?"
            ),
        ),
        (),
    )


def drawn_of(each_topic):
    return [(each.id, pair) for each in each_topic.items for pair in each.train]


def fake(name):
    return FakeEmbeddings(name)


def test_words_on_question_and_answer_finds_the_item_by_its_answer():
    drawn = drawn_of(topic())
    assert run.Words("q+a").top("Is Helix my editor?", drawn)[0] == "tiny-02"


def test_words_on_question_alone_ignores_the_answer():
    drawn = [("a", Pair("cat", "Helix")), ("b", Pair("Helix", "cat"))]
    assert run.Words("q").top("Helix", drawn)[0] == "b"


def test_top_shows_three_pairs_even_of_one_item():
    drawn = drawn_of(topic())
    shown = run.Words("q+a").top("cat cat cat Miso", drawn)
    assert len(shown) == run.SHOWN
    assert shown[:2] == ["tiny-01", "tiny-01"]


def test_one_per_item_shows_three_distinct_items():
    drawn = drawn_of(topic())
    shown = run.OnePerItem(run.Words("q+a")).top("cat cat cat Miso", drawn)
    assert shown[0] == "tiny-01"
    assert len(set(shown)) == len(shown) == run.SHOWN


def test_one_per_item_is_named_after_its_method():
    assert run.OnePerItem(run.Words("q")).name == "words q, one per item"


def test_meaning_ranks_by_embedding_likeness():
    drawn = [("a", Pair("zzz", "zzz")), ("b", Pair("abc", "abc"))]
    assert run.Meaning("q", fake("m")).top("abcabc", drawn)[0] == "b"


def test_meaning_stops_the_run_when_embeddings_fail():
    drawn = drawn_of(topic())
    with pytest.raises(SystemExit, match="m is down"):
        run.Meaning("q", FakeEmbeddings("m", fail=True)).top("cat", drawn)


def test_fusion_stops_the_run_when_embeddings_fail():
    drawn = drawn_of(topic())
    with pytest.raises(SystemExit, match="m is down"):
        run.Fusion("q+a", FakeEmbeddings("m", fail=True)).top("cat", drawn)


def test_fusion_combines_words_and_meaning():
    drawn = drawn_of(topic())
    assert run.Fusion("q+a", fake("m")).top("Is Helix my editor?", drawn)[0] == "tiny-02"


def test_recall_puts_word_hits_before_meaning_hits():
    drawn = [("near", Pair("hel ix", "hel ix")), ("word", Pair("Helix", "zzzz"))]
    assert run.Recall(fake("m")).ranked("Helix", drawn) == [1, 0]


def test_recall_keeps_meaning_hits_only_from_the_threshold():
    drawn = [("far", Pair("zzzz", "zzzz")), ("near", Pair("qr st", "qr st"))]
    assert run.Recall(fake("m")).ranked("qrst", drawn) == [1]


def test_recall_cuts_at_the_shown_memories():
    drawn = [(f"i{n}", Pair(f"cat {n}", "cat")) for n in range(10)]
    assert len(run.Recall(fake("m")).ranked("cat", drawn)) == run.RECALL_SHOWN


def test_methods_cover_each_ranking_with_and_without_one_per_item():
    names = [method.name for method in run.methods(fake, ("m1", "m2"))]
    assert names[0] == "words q+a"
    assert "meaning m2 q" in names
    assert "fusion m1 q+a" in names
    assert "recall m2" in names
    assert "recall m2, one per item" in names
    assert len(names) == len(set(names)) == 2 * (2 + 5 * 2)


def test_grid_asks_each_sampled_item_its_held_out_question():
    results = run.grid([topic()], [run.Words("q+a")], sizes=(2, 6), repeats=(0,))
    full = results[("words q+a", "tiny", 6)]
    assert full.asked == 3
    assert full.hits == 3
    assert 1 <= results[("words q+a", "tiny", 2)].asked <= 2


def test_grid_caps_sizes_at_the_pool():
    results = run.grid([topic()], [run.Words("q")], sizes=(6, 80), repeats=(0,))
    assert {key[2] for key in results} == {6}


def test_rate_pools_hits_over_sizes_and_topics():
    results = {
        ("m", "a", 40): run.Tally(1, 2),
        ("m", "b", 80): run.Tally(3, 6),
        ("m", "a", 5): run.Tally(0, 10),
    }
    assert run.rate(results, "m", sizes=(40, 80)) == 0.5
    assert run.rate(results, "m", sizes=(40, 80), topic="a") == 0.5
    assert run.rate(results, "m", sizes=(160,)) is None


def test_winner_has_the_best_rate_from_forty_on():
    results = {
        ("simple", "t", 5): run.Tally(9, 10),
        ("simple", "t", 40): run.Tally(5, 10),
        ("fancy", "t", 5): run.Tally(1, 10),
        ("fancy", "t", 40): run.Tally(7, 10),
    }
    assert run.winner(results, ["simple", "fancy"]) == "fancy"


def test_winner_ties_go_to_the_simpler_method():
    results = {("simple", "t", 40): run.Tally(7, 10), ("fancy", "t", 80): run.Tally(7, 10)}
    assert run.winner(results, ["simple", "fancy"]) == "simple"


def test_render_shows_the_table_and_the_winner():
    results = run.grid([topic()], [run.Words("q+a"), run.Words("q")], sizes=(6,), repeats=(0,))
    text = run.render(results, ["words q+a", "words q"], ["tiny"])
    assert "| words q+a | 100% |" in text
    assert "| method | 6 |" in text
    assert "Winner: **words q+a**" in text


def test_temp_home_keeps_the_real_home_untouched():
    before = Home.root
    with run.temp_home() as home:
        assert Home.root == home
        assert os.environ["TINKER_HOME"] == str(home)
        assert run.Embeddings("m").cache["vectors"] == {}
    assert Home.root == before


def test_main_prints_the_report_with_fake_embeddings(capsys, monkeypatch):
    monkeypatch.setattr(run, "load", lambda name: topic())
    monkeypatch.setattr(run, "Embeddings", FakeEmbeddings)
    run.main(["--topics", "tiny", "--sizes", "6", "--repeats", "1", "--embedders", "m"])
    out = capsys.readouterr().out
    assert "| recall m, one per item |" in out
    assert "Winner:" in out
    assert "| m | 0.90 |" in out


class CountingEmbeddings(FakeEmbeddings):
    def __init__(self, name):
        super().__init__(name)
        self.embedded = []

    def vectors(self, texts, keep=True, prune=False):
        self.embedded += texts
        return super().vectors(texts, keep, prune)


def test_vectors_embed_each_text_once():
    embeddings = CountingEmbeddings("m")
    vectors = run.Vectors(embeddings)
    vectors.likeness("cat", ["cat", "dog"])
    vectors.likeness("dog", ["cat", "dog", "cow"])
    assert sorted(embeddings.embedded) == ["cat", "cow", "dog"]


def test_vectors_stop_the_run_when_embeddings_fail():
    with pytest.raises(SystemExit, match="m is down"):
        run.Vectors(FakeEmbeddings("m", fail=True)).likeness("cat", ["dog"])


def test_sweep_counts_hits_only_from_the_cutoff():
    results = run.sweep([topic()], [run.Vectors(fake("m"))], sizes=(6,), repeats=(0,), cutoffs=(0.0, 1.01))
    assert results[("hit m 0.00", "tiny", 6)].hits > 0
    assert results[("hit m 1.01", "tiny", 6)].asked == 3
    assert results[("hit m 1.01", "tiny", 6)].hits == 0


def test_sweep_asks_undrawn_items_for_false_recall_only_below_the_pool():
    results = run.sweep([topic()], [run.Vectors(fake("m"))], sizes=(1, 6), repeats=(0,), cutoffs=(0.0, 1.01))
    assert results[("false m 0.00", "tiny", 1)] == run.Tally(2, 2)
    assert results[("false m 1.01", "tiny", 1)] == run.Tally(0, 2)
    assert ("false m 0.00", "tiny", 6) not in results


def test_answer_matches_need_the_same_meaning_and_for_the_rule_every_telling_word():
    drawn = [("cat", Pair("What is my cat called?", "Miso")), ("bat", Pair("What is my bat called?", "Rex"))]
    vectors = run.Vectors(fake("m"))
    assert run.answer_matches(vectors, "What is my cat called", "cat", drawn) == {
        "own": True,
        "own, every word": True,
        "wrong": True,
        "wrong, every word": False,
    }
    assert not any(run.answer_matches(vectors, "zzz", "cat", drawn).values())


def test_render_sweep_shows_each_cutoff_and_the_answer_matches():
    results = run.sweep([topic()], [run.Vectors(fake("m"))], sizes=(6,), repeats=(0,), cutoffs=(0.5, 0.6))
    text = run.render_sweep(results, ["m"], ["tiny"], cutoffs=(0.5, 0.6))
    assert "| m | 0.50 |" in text
    assert "| m | 0.60 |" in text
    assert "| embedder | own ≥0.9 | own, every word ≥0.9 | wrong ≥0.9 | wrong, every word ≥0.9 |" in text


def test_main_runs_the_cutoff_sweep_alone(capsys, monkeypatch):
    monkeypatch.setattr(run, "load", lambda name: topic())
    monkeypatch.setattr(run, "Embeddings", FakeEmbeddings)
    run.main(["--topics", "tiny", "--sizes", "6", "--repeats", "1", "--embedders", "m", "--only", "cutoff"])
    out = capsys.readouterr().out
    assert "| m | 0.40 |" in out
    assert "Winner:" not in out
