# Retrieval: which ranking finds the right accepted answer

Question: as the stored question → answer pairs grow, how often does recall put the right pair in the top 3
when the person asks the same thing in other words?

## Result
Meaning alone wins by about 35 points over words and the current recall at every size from 20 up. At N ≥ 40,
cosine on `qwen3-embedding:0.6b` finds the right item 87–90% of the time, `nomic-embed-text` 84–87%; BM25 on
words 48–56%, and fusion of both (RRF) 71–80%: words drag fusion down. The current `Memories.hits` logic scores
exactly what words do (53%), because BM25 almost always fills the 6 slots before meaning gets a turn.
Ranking on the question alone or on question + answer is a tie (±2 points); one pair per item adds 1–3 points.

Winner: **meaning, `qwen3-embedding:0.6b`, question only, one per item** (90% at N ≥ 40); question + answer
(89%) is within noise, and nomic is 3 points behind.

## Method
- Data: `experiments/lora_threshold/data` topics facts, style and git; each item has train pairs and one
  held-out question in other words. `lora_threshold.run.sample(topic, n, repeat)` draws N items
  (5, 10, 20, 40, 80, 160, capped at the topic's size; at 160 the whole pool), 3 repeats.
- Each drawn item's held-out question is asked against all the drawn items' pairs; a hit is the right item in
  the top 3.
- Methods: words = `Retriever(None).rank` (BM25); meaning = cosine from `Embeddings(model)`; fusion =
  `Retriever(model).rank`; recall = words first, then meaning ≥ `RECALL_MEANING` 0.6, cut at `RECALL_SHOWN` 6,
  over gist + text. Each on q + a and on q, and again with one pair per item (top 3 distinct items).
- Words and fusion pad with sample order when fewer than 3 match, which gives a few chance hits; recall does
  not pad. Run in a temp Tinker home.

Reproduce (221 s on the 24 GB Mac, both embedders in Ollama):

    uv run python -m experiments.retrieval.run

## Table
| method | 5 | 10 | 20 | 40 | 80 | 160 | ≥40 | git ≥40 | style ≥40 | facts ≥40 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| words q+a | 76% | 70% | 50% | 46% | 50% | 62% | 53% | 63% | 60% | 38% |
| words q | 69% | 58% | 51% | 41% | 43% | 58% | 48% | 50% | 57% | 38% |
| meaning nomic-embed-text q+a | 96% | 95% | 91% | 84% | 83% | 86% | 84% | 84% | 93% | 76% |
| meaning nomic-embed-text q | 93% | 93% | 91% | 81% | 82% | 88% | 84% | 86% | 91% | 74% |
| meaning qwen3-embedding:0.6b q+a | 98% | 98% | 93% | 90% | 84% | 89% | 88% | 86% | 94% | 83% |
| meaning qwen3-embedding:0.6b q | 98% | 99% | 93% | 87% | 85% | 90% | 87% | 79% | 95% | 88% |
| fusion nomic-embed-text q+a | 96% | 86% | 75% | 70% | 72% | 81% | 75% | 79% | 82% | 64% |
| fusion nomic-embed-text q | 93% | 83% | 71% | 66% | 67% | 79% | 71% | 76% | 77% | 61% |
| fusion qwen3-embedding:0.6b q+a | 98% | 87% | 77% | 75% | 76% | 86% | 79% | 83% | 85% | 71% |
| fusion qwen3-embedding:0.6b q | 98% | 90% | 72% | 69% | 71% | 86% | 76% | 73% | 82% | 73% |
| recall nomic-embed-text | 73% | 70% | 50% | 46% | 50% | 62% | 53% | 63% | 60% | 38% |
| recall qwen3-embedding:0.6b | 73% | 70% | 50% | 46% | 50% | 62% | 53% | 63% | 60% | 38% |
| words q+a, one per item | 76% | 71% | 51% | 47% | 51% | 66% | 56% | 66% | 62% | 38% |
| words q, one per item | 69% | 58% | 52% | 42% | 45% | 58% | 49% | 51% | 58% | 38% |
| meaning nomic-embed-text q+a, one per item | 96% | 95% | 91% | 85% | 86% | 89% | 87% | 86% | 96% | 79% |
| meaning nomic-embed-text q, one per item | 93% | 94% | 91% | 83% | 84% | 91% | 86% | 87% | 92% | 79% |
| meaning qwen3-embedding:0.6b q+a, one per item | 98% | 98% | 93% | 91% | 86% | 90% | 89% | 87% | 96% | 84% |
| meaning qwen3-embedding:0.6b q, one per item | 98% | 99% | 95% | 90% | 87% | 93% | 90% | 84% | 97% | 91% |
| fusion nomic-embed-text q+a, one per item | 96% | 86% | 75% | 71% | 74% | 84% | 77% | 81% | 85% | 66% |
| fusion nomic-embed-text q, one per item | 93% | 85% | 71% | 67% | 69% | 80% | 72% | 77% | 78% | 63% |
| fusion qwen3-embedding:0.6b q+a, one per item | 98% | 87% | 77% | 76% | 77% | 87% | 80% | 84% | 86% | 71% |
| fusion qwen3-embedding:0.6b q, one per item | 98% | 92% | 73% | 70% | 73% | 88% | 78% | 76% | 83% | 75% |
| recall nomic-embed-text, one per item | 73% | 71% | 51% | 47% | 51% | 66% | 56% | 66% | 62% | 38% |
| recall qwen3-embedding:0.6b, one per item | 73% | 71% | 51% | 47% | 51% | 66% | 56% | 66% | 62% | 38% |

## Open
- The top-3 meaning arm has no cutoff. Whether `RECALL_MEANING` 0.6 keeps the right item and drops the wrong
  ones is not measured here.

## Cutoff
Question: which cosine cutoff for meaning-only recall keeps the right item and drops recall for questions the
store cannot answer, and does REM-12 (answer without the model at cosine ≥ `ANSWER_SAME_MEANING` 0.9) fire on
questions asked in other words?

- Recall text is gist + text (`recall_text`), ranked by cosine alone, top 3 pairs; a hit counts only when the
  right item is in the top 3 **and** its cosine is ≥ the cutoff. Same grid as above (3 topics × N × 3 repeats),
  pooled over N ≥ 40.
- False recall: the held-out questions of items **not** drawn (so only N below the pool: 40 and 80), asked
  against the drawn store; a false recall is any pair at cosine ≥ the cutoff. These are same-topic questions,
  the hardest negatives; an off-topic message would score lower.
- REM-12: each drawn item's held-out question against the drawn pairs' questions, both as `plain_words`;
  "own" is its own item's question at cosine ≥ 0.9, "every word" adds the rule that every `telling_words`
  word of the message is in that question, "wrong" is the same against any other item.
- Each distinct text is embedded once per embedder. At 0.40 the hit rates equal the uncut meaning q+a rows
  above (84%, 88%).

Reproduce (55 s on the 24 GB Mac, both embedders in Ollama; without `--only` both reports print):

    uv run python -m experiments.retrieval.run --only cutoff

| embedder | cutoff | hit@3 ≥40 | false ≥40 | git hit / false ≥40 | style hit / false ≥40 | facts hit / false ≥40 |
| --- | --- | --- | --- | --- | --- | --- |
| nomic-embed-text | 0.40 | 84% | 100% | 84% / 100% | 93% / 100% | 76% / 100% |
| nomic-embed-text | 0.45 | 84% | 100% | 84% / 100% | 93% / 100% | 76% / 100% |
| nomic-embed-text | 0.50 | 84% | 99% | 84% / 100% | 93% / 100% | 76% / 98% |
| nomic-embed-text | 0.55 | 84% | 92% | 83% / 94% | 93% / 90% | 75% / 93% |
| nomic-embed-text | 0.60 | 77% | 62% | 80% / 70% | 84% / 49% | 66% / 64% |
| nomic-embed-text | 0.65 | 58% | 17% | 58% / 17% | 69% / 15% | 46% / 19% |
| nomic-embed-text | 0.70 | 34% | 7% | 35% / 2% | 48% / 10% | 20% / 10% |
| nomic-embed-text | 0.75 | 13% | 2% | 13% / 0% | 17% / 0% | 8% / 5% |
| nomic-embed-text | 0.80 | 3% | 0% | 1% / 0% | 5% / 0% | 2% / 0% |
| nomic-embed-text | 0.85 | 0% | 0% | 0% / 0% | 0% / 0% | 0% / 0% |
| nomic-embed-text | 0.90 | 0% | 0% | 0% / 0% | 0% / 0% | 0% / 0% |
| qwen3-embedding:0.6b | 0.40 | 88% | 100% | 86% / 100% | 94% / 100% | 83% / 100% |
| qwen3-embedding:0.6b | 0.45 | 88% | 98% | 86% / 98% | 94% / 97% | 83% / 98% |
| qwen3-embedding:0.6b | 0.50 | 85% | 91% | 82% / 91% | 93% / 92% | 79% / 88% |
| qwen3-embedding:0.6b | 0.55 | 78% | 73% | 79% / 83% | 89% / 74% | 68% / 60% |
| qwen3-embedding:0.6b | 0.60 | 66% | 36% | 71% / 38% | 81% / 44% | 46% / 26% |
| qwen3-embedding:0.6b | 0.65 | 47% | 16% | 52% / 26% | 61% / 10% | 27% / 12% |
| qwen3-embedding:0.6b | 0.70 | 31% | 5% | 28% / 6% | 49% / 3% | 14% / 5% |
| qwen3-embedding:0.6b | 0.75 | 14% | 0% | 14% / 0% | 26% / 0% | 1% / 0% |
| qwen3-embedding:0.6b | 0.80 | 5% | 0% | 4% / 0% | 11% / 0% | 0% / 0% |
| qwen3-embedding:0.6b | 0.85 | 0% | 0% | 1% / 0% | 0% / 0% | 0% / 0% |
| qwen3-embedding:0.6b | 0.90 | 0% | 0% | 0% / 0% | 0% / 0% | 0% / 0% |

| embedder | own ≥0.9 | own, every word ≥0.9 | wrong ≥0.9 | wrong, every word ≥0.9 |
| --- | --- | --- | --- | --- |
| nomic-embed-text | 0% | 0% | 0% | 0% |
| qwen3-embedding:0.6b | 0% | 0% | 0% | 0% |

Cutoff to pick: **0.65** if one value serves both embedders. The hit and false-recall curves overlap, so no
cutoff keeps the hits and drops the false recalls. The cut that best separates them (hit − false at N ≥ 40) is
0.65 for nomic (58% − 17% = 41) and 0.60–0.65 for qwen (66% − 36% = 30, 47% − 16% = 31); one shared value
scores 72 summed at 0.65 against 45 at 0.60. At the current `RECALL_MEANING` 0.6, nomic recalls something for
62% of the questions it holds no answer to, qwen for 36%. At 0.65 both drop to 16–17%, at the cost of 26 points
of hits for nomic and 41 for qwen against no cutoff. qwen alone could stay at 0.6. Below 0.55 the cutoff does
nothing: false recall is 90–100%.

REM-12 finding: at 0.9 no held-out paraphrase matches its own item's question on either embedder (0%), with or
without the every-word rule, and none matches a wrong item; even the gist + text hits stop at 0.85. REM-12
never fires on a question asked in other words and answers only near-verbatim repeats: safe (no wrong answer),
but no reuse for paraphrases.
