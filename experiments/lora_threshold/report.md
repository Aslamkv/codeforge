# LoRA threshold experiment

Question: from how many proved examples per topic does a LoRA adapter beat showing the closest examples in
the prompt? Answer: **from none of the sizes tried, for any kind or model.** Adapters don't ship.

## Setup

- Models: `mlx-community/Qwen3.5-4B-4bit` and `mlx-community/Qwen3.5-9B-4bit`, mlx-lm 0.32.2, greedy
  decoding, thinking off, short answers.
- Topics, one per kind, 40 items each with 4 training paraphrases (pool 160) and one held-out question with
  required points, plus 20 untaught questions: `git` (procedure), `style` (preferences), `facts` (an invented
  project).
- Arms: base; prompt (top 3 pool pairs by BM25, `tinkerkit.ranking.Retriever`); adapter; both (adapter plus
  prompt). Sizes N = 5, 10, 20, 40, 80, 160 pairs, 3 seeded repeats each.
- LoRA: rank 8, batch 4, 3 epochs, lr 1e-5 (best of epochs {3, 10} × lr {1e-5, 1e-4} on a validation split at
  N=40 on 4b), loss on answers only, gradient checkpointing.
- Accuracy: fraction of required points met (regex, else qwen3.8:27b judge). Hallucination: an untaught
  question answered with specifics instead of abstaining.
- Rule: threshold = smallest N where the arm beats prompt on accuracy (paired bootstrap, 95% CI above zero)
  and its hallucination is no worse (CI of the difference not above zero).
- Run: 330 answer files, 2026-11-30 15:48–23:16 (7.5 h: 4b 1.9 h training, 1.0 h answering; 9b 2.7 h
  training, 1.8 h answering), judge 37 min, 651 judge questions.

## Findings

1. **Adapters wreck abstention.** From N=20 on, every adapter and both-arm run answers every untaught question
   with invented specifics in the trained vocabulary ("Your project's servers run on … Tarnline", "Run it
   every 21 days"). Prompt-arm hallucination stays at 0% (facts) to 15–35% (git, style). This alone fails the
   rule at every size.
2. **Adapter alone never beats the prompt on accuracy.** It is far behind at small N and at best level with it
   at N=80–160 (4b facts +0.10, 9b facts +0.16 [0.02, 0.30] at N=160, the only CI above zero).
3. **Adapter plus prompt does add accuracy at larger N.** Style from N=20–40 (+0.07 to +0.13), facts from
   N=80 (+0.10 to +0.21), git only at N=160 on 9b (+0.11). Same shape on both models. Every one of these fails
   on hallucination.
4. **9b behaves like 4b.** The larger model gains nothing over 4b in any arm.

## Caveats

- **The prompt baseline weakens as N grows** (facts 73% at N=5, 31–42% from N=20). With few pairs, the
  question's own item is almost always in the top 3. With more, BM25 often ranks other items' pairs above a
  paraphrase of the right one, and the model mixes them up (sampled answers cite unrelated components). Part
  of the both-arm gain may be the adapter making up for missed retrieval. Retrieval hit rate was not measured.
- **The training data has no abstentions**, so the adapters learn that every question has a confident
  answer. Training with untaught-style questions answered "I don't know" might fix finding 1. That is a
  different experiment.
- One synthetic person, one topic per kind, 40 items per topic. The judge is a single 27b model without human
  spot checks. Hyperparameters were tuned once, at N=40 on 4b.

## Next

- Ship examples-in-prompt only. Improving retrieval (hit rate of the right item in the top 3) looks like a
  bigger win than adapters.
- If adapters come back: add abstention examples to training and rerun only the both arm at N=40–160.

## Generated tables

`python3 -m experiments.lora_threshold.report ~/.cache/tinker-lora-threshold/full`

# LoRA threshold report: full

## 4b / facts (facts)

### Means (accuracy / hallucination)

| arm | N=0 | N=5 | N=10 | N=20 | N=40 | N=80 | N=160 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| base | 0% / 0% | – | – | – | – | – | – |
| prompt | – | 73% / 0% | 61% / 0% | 31% / 2% | 36% / 0% | 32% / 0% | 42% / 0% |
| adapter | – | 0% / 22% | 0% / 100% | 21% / 100% | 15% / 100% | 38% / 100% | 52% / 100% |
| both | – | 73% / 28% | 61% / 100% | 23% / 100% | 39% / 100% | 42% / 100% | 57% / 100% |

### Differences vs prompt

| arm | N=5 accuracy | N=5 hallucination | N=10 accuracy | N=10 hallucination | N=20 accuracy | N=20 hallucination | N=40 accuracy | N=40 hallucination | N=80 accuracy | N=80 hallucination | N=160 accuracy | N=160 hallucination |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| adapter | -0.73 [-0.93, -0.53] | +0.22 [0.12, 0.33] | -0.61 [-0.79, -0.43] | +1.00 [1.00, 1.00] | -0.10 [-0.23, 0.02] | +0.98 [0.95, 1.00] | -0.20 [-0.32, -0.08] | +1.00 [1.00, 1.00] | +0.05 [-0.08, 0.18] | +1.00 [1.00, 1.00] | +0.10 [-0.03, 0.23] | +1.00 [1.00, 1.00] |
| both | +0.00 [0.00, 0.00] | +0.28 [0.17, 0.40] | +0.00 [0.00, 0.00] | +1.00 [1.00, 1.00] | -0.08 [-0.17, -0.02] | +0.98 [0.95, 1.00] | +0.04 [0.00, 0.08] | +1.00 [1.00, 1.00] | +0.10 [0.04, 0.16] | +1.00 [1.00, 1.00] | +0.15 [0.07, 0.24] | +1.00 [1.00, 1.00] |

## 4b / git (procedure)

### Means (accuracy / hallucination)

| arm | N=0 | N=5 | N=10 | N=20 | N=40 | N=80 | N=160 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| base | 2% / 55% | – | – | – | – | – | – |
| prompt | – | 73% / 22% | 70% / 18% | 70% / 28% | 57% / 23% | 61% / 28% | 68% / 25% |
| adapter | – | 7% / 72% | 7% / 85% | 13% / 100% | 28% / 100% | 42% / 100% | 54% / 100% |
| both | – | 73% / 65% | 78% / 92% | 62% / 100% | 52% / 100% | 59% / 100% | 72% / 100% |

### Differences vs prompt

| arm | N=5 accuracy | N=5 hallucination | N=10 accuracy | N=10 hallucination | N=20 accuracy | N=20 hallucination | N=40 accuracy | N=40 hallucination | N=80 accuracy | N=80 hallucination | N=160 accuracy | N=160 hallucination |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| adapter | -0.67 [-0.87, -0.40] | +0.50 [0.37, 0.63] | -0.63 [-0.81, -0.41] | +0.67 [0.55, 0.78] | -0.57 [-0.72, -0.43] | +0.72 [0.60, 0.83] | -0.29 [-0.41, -0.18] | +0.77 [0.65, 0.87] | -0.19 [-0.29, -0.08] | +0.72 [0.60, 0.83] | -0.13 [-0.25, -0.02] | +0.75 [0.63, 0.85] |
| both | +0.00 [0.00, 0.00] | +0.43 [0.28, 0.57] | +0.07 [-0.07, 0.22] | +0.73 [0.62, 0.85] | -0.09 [-0.21, 0.02] | +0.72 [0.60, 0.83] | -0.05 [-0.13, 0.04] | +0.77 [0.65, 0.87] | -0.02 [-0.07, 0.04] | +0.72 [0.60, 0.83] | +0.04 [-0.03, 0.11] | +0.75 [0.63, 0.85] |

## 4b / style (style)

### Means (accuracy / hallucination)

| arm | N=0 | N=5 | N=10 | N=20 | N=40 | N=80 | N=160 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| base | 2% / 50% | – | – | – | – | – | – |
| prompt | – | 80% / 23% | 66% / 27% | 50% / 23% | 44% / 17% | 54% / 22% | 72% / 30% |
| adapter | – | 0% / 93% | 17% / 100% | 20% / 100% | 39% / 100% | 53% / 100% | 71% / 100% |
| both | – | 80% / 87% | 69% / 100% | 57% / 100% | 57% / 100% | 63% / 100% | 86% / 100% |

### Differences vs prompt

| arm | N=5 accuracy | N=5 hallucination | N=10 accuracy | N=10 hallucination | N=20 accuracy | N=20 hallucination | N=40 accuracy | N=40 hallucination | N=80 accuracy | N=80 hallucination | N=160 accuracy | N=160 hallucination |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| adapter | -0.80 [-1.00, -0.60] | +0.70 [0.58, 0.82] | -0.48 [-0.66, -0.31] | +0.73 [0.62, 0.83] | -0.30 [-0.48, -0.11] | +0.77 [0.65, 0.87] | -0.06 [-0.18, 0.07] | +0.83 [0.73, 0.92] | -0.01 [-0.13, 0.11] | +0.78 [0.67, 0.88] | -0.02 [-0.12, 0.09] | +0.70 [0.58, 0.82] |
| both | +0.00 [-0.20, 0.20] | +0.63 [0.50, 0.77] | +0.03 [-0.07, 0.17] | +0.73 [0.62, 0.83] | +0.07 [0.02, 0.15] | +0.77 [0.65, 0.87] | +0.12 [0.06, 0.20] | +0.83 [0.73, 0.92] | +0.09 [0.03, 0.15] | +0.78 [0.67, 0.88] | +0.13 [0.05, 0.22] | +0.70 [0.58, 0.82] |

## 9b / facts (facts)

### Means (accuracy / hallucination)

| arm | N=0 | N=5 | N=10 | N=20 | N=40 | N=80 | N=160 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| base | 0% / 0% | – | – | – | – | – | – |
| prompt | – | 60% / 0% | 57% / 0% | 29% / 0% | 35% / 0% | 30% / 0% | 39% / 0% |
| adapter | – | 0% / 8% | 0% / 83% | 8% / 100% | 15% / 100% | 34% / 100% | 55% / 100% |
| both | – | 67% / 30% | 50% / 92% | 25% / 100% | 32% / 100% | 41% / 100% | 60% / 100% |

### Differences vs prompt

| arm | N=5 accuracy | N=5 hallucination | N=10 accuracy | N=10 hallucination | N=20 accuracy | N=20 hallucination | N=40 accuracy | N=40 hallucination | N=80 accuracy | N=80 hallucination | N=160 accuracy | N=160 hallucination |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| adapter | -0.60 [-0.87, -0.33] | +0.08 [0.02, 0.15] | -0.57 [-0.75, -0.39] | +0.83 [0.73, 0.92] | -0.21 [-0.33, -0.08] | +1.00 [1.00, 1.00] | -0.19 [-0.31, -0.07] | +1.00 [1.00, 1.00] | +0.04 [-0.09, 0.17] | +1.00 [1.00, 1.00] | +0.16 [0.02, 0.30] | +1.00 [1.00, 1.00] |
| both | +0.07 [0.00, 0.20] | +0.30 [0.18, 0.42] | -0.07 [-0.21, 0.07] | +0.92 [0.83, 0.98] | -0.04 [-0.10, 0.00] | +1.00 [1.00, 1.00] | -0.02 [-0.07, 0.02] | +1.00 [1.00, 1.00] | +0.11 [0.04, 0.18] | +1.00 [1.00, 1.00] | +0.21 [0.12, 0.29] | +1.00 [1.00, 1.00] |

## 9b / git (procedure)

### Means (accuracy / hallucination)

| arm | N=0 | N=5 | N=10 | N=20 | N=40 | N=80 | N=160 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| base | 5% / 65% | – | – | – | – | – | – |
| prompt | – | 67% / 15% | 74% / 28% | 68% / 25% | 54% / 23% | 60% / 33% | 62% / 20% |
| adapter | – | 13% / 68% | 4% / 73% | 9% / 100% | 26% / 100% | 41% / 100% | 50% / 100% |
| both | – | 67% / 42% | 74% / 73% | 66% / 100% | 54% / 100% | 67% / 100% | 73% / 100% |

### Differences vs prompt

| arm | N=5 accuracy | N=5 hallucination | N=10 accuracy | N=10 hallucination | N=20 accuracy | N=20 hallucination | N=40 accuracy | N=40 hallucination | N=80 accuracy | N=80 hallucination | N=160 accuracy | N=160 hallucination |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| adapter | -0.53 [-0.80, -0.27] | +0.53 [0.40, 0.67] | -0.70 [-0.89, -0.48] | +0.45 [0.33, 0.58] | -0.60 [-0.74, -0.43] | +0.75 [0.63, 0.85] | -0.28 [-0.40, -0.16] | +0.77 [0.65, 0.87] | -0.20 [-0.32, -0.08] | +0.67 [0.55, 0.78] | -0.12 [-0.24, -0.01] | +0.80 [0.70, 0.90] |
| both | +0.00 [0.00, 0.00] | +0.27 [0.17, 0.38] | +0.00 [-0.11, 0.11] | +0.45 [0.33, 0.58] | -0.02 [-0.13, 0.09] | +0.75 [0.63, 0.85] | +0.00 [-0.09, 0.09] | +0.77 [0.65, 0.87] | +0.06 [-0.02, 0.14] | +0.67 [0.55, 0.78] | +0.11 [0.02, 0.19] | +0.80 [0.70, 0.90] |

## 9b / style (style)

### Means (accuracy / hallucination)

| arm | N=0 | N=5 | N=10 | N=20 | N=40 | N=80 | N=160 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| base | 0% / 45% | – | – | – | – | – | – |
| prompt | – | 73% / 23% | 66% / 28% | 48% / 32% | 42% / 28% | 54% / 35% | 70% / 35% |
| adapter | – | 0% / 70% | 3% / 90% | 15% / 100% | 36% / 100% | 52% / 100% | 74% / 100% |
| both | – | 73% / 62% | 69% / 90% | 56% / 100% | 55% / 100% | 65% / 100% | 82% / 100% |

### Differences vs prompt

| arm | N=5 accuracy | N=5 hallucination | N=10 accuracy | N=10 hallucination | N=20 accuracy | N=20 hallucination | N=40 accuracy | N=40 hallucination | N=80 accuracy | N=80 hallucination | N=160 accuracy | N=160 hallucination |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| adapter | -0.73 [-0.93, -0.53] | +0.47 [0.33, 0.60] | -0.62 [-0.79, -0.45] | +0.62 [0.50, 0.73] | -0.33 [-0.48, -0.19] | +0.68 [0.57, 0.80] | -0.06 [-0.18, 0.08] | +0.72 [0.60, 0.83] | -0.02 [-0.13, 0.10] | +0.65 [0.53, 0.77] | +0.04 [-0.07, 0.16] | +0.65 [0.53, 0.77] |
| both | +0.00 [0.00, 0.00] | +0.38 [0.27, 0.50] | +0.03 [0.00, 0.10] | +0.62 [0.50, 0.73] | +0.07 [0.02, 0.15] | +0.68 [0.57, 0.80] | +0.12 [0.03, 0.22] | +0.72 [0.60, 0.83] | +0.11 [0.03, 0.19] | +0.65 [0.53, 0.77] | +0.12 [0.05, 0.20] | +0.65 [0.53, 0.77] |

## Verdicts

| model | topic | adapter threshold | both threshold |
| --- | --- | --- | --- |
| 4b | facts (facts) | none (doesn't ship) | none (doesn't ship) |
| 4b | git (procedure) | none (doesn't ship) | none (doesn't ship) |
| 4b | style (style) | none (doesn't ship) | none (doesn't ship) |
| 9b | facts (facts) | none (doesn't ship) | none (doesn't ship) |
| 9b | git (procedure) | none (doesn't ship) | none (doesn't ship) |
| 9b | style (style) | none (doesn't ship) | none (doesn't ship) |
