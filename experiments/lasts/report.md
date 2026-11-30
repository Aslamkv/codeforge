# How well the quick model judges `lasts`

Reproduce: `uv run python -m experiments.lasts.run` (about 260s on a 24GB Mac).

## Method

- Model: qwen3.5:4b through `asked` (the dream's quick call: temperature 0, think off), in a temp home.
- Data (`data.py`): 40 hand-written question/reply pairs, 10 per true label (always, month, day, never).
- Batches of 4, one item per label, in the dream's batch JSON (`by_speaker` episodes, every id in
  `questions`, `memories` empty); 2 orderings, so 80 judgements per arm.
- Arms: A the current `DREAM_CONSOLIDATE_SYSTEM` (as tested, kept in `tested_prompt.py`; Tinker now asks
  lasts with B's prompt, `DREAM_LASTS_SYSTEM`); B a lasts-only call (the prompt's lasts sentence and
  `{"lasts":{"e1":...}}`); C the current prompt with the schema line reading
  `"how long the answer stays true: always|month|day|never"`. C barely helped, so the live and noisy
  runs use A and B only.
- Kept: answers that last (always/month/day) given a lasts other than never. Wrongly kept: never items
  given a lasts other than never (they would become stale `answer` memories).
- Live batch: the user content of the live dream call where qwen3.5:4b said never to every episode
  (`LIVE_BATCH` in `data.py`, byte-identical to the log; its system prompt equals today's). Questions e5 and
  e6 (both truly always) beside e7 (failed) and e8 (routed) and 6 tool memories. Asked once per arm in four
  fixed forms: as logged, without the memories, without e7 and e8, and with only e5 and e6.
- Noisy batches: each batch of 4 again, with the live episode keys (`dreamt`, `route`, `corrects`), replies
  in markdown with an emoji (`**reply** 🌟`), then the live e7 and e8 renumbered e5 and e6 (not in
  `questions`, not scored) and the 6 tool memories; same 2 orderings, 80 judgements per arm.
- Clean rerun note: temperature 0 is not fully repeatable here; arm A moved from 75% to 72% accuracy
  between two runs of the same clean batches.

## Summary

| arm | accuracy | kept | wrongly kept | unread | time |
|---|---|---|---|---|---|
| A current prompt | 72% | 97% | 80% | 0 | 59s |
| B lasts-only call | 95% | 100% | 20% | 0 | 9s |
| C current prompt, lasts schema line explained | 80% | 100% | 70% | 0 | 56s |

## Arm A: current prompt

accuracy 72%, kept 97%, wrongly kept 80%, unread 0, time 59s

| true \ given | always | month | day | never | unread |
|---|---|---|---|---|---|
| always | 16 | 0 | 2 | 2 | 0 |
| month | 2 | 18 | 0 | 0 | 0 |
| day | 0 | 0 | 20 | 0 | 0 |
| never | 4 | 2 | 10 | 4 | 0 |

## Arm B: lasts-only call

accuracy 95%, kept 100%, wrongly kept 20%, unread 0, time 9s

| true \ given | always | month | day | never | unread |
|---|---|---|---|---|---|
| always | 20 | 0 | 0 | 0 | 0 |
| month | 0 | 20 | 0 | 0 | 0 |
| day | 0 | 0 | 20 | 0 | 0 |
| never | 0 | 2 | 2 | 16 | 0 |

## Arm C: current prompt, lasts schema line explained

accuracy 80%, kept 100%, wrongly kept 70%, unread 0, time 56s

| true \ given | always | month | day | never | unread |
|---|---|---|---|---|---|
| always | 20 | 0 | 0 | 0 | 0 |
| month | 2 | 18 | 0 | 0 | 0 |
| day | 0 | 0 | 20 | 0 | 0 |
| never | 2 | 2 | 10 | 6 | 0 |

## Live batch

| form | arm | e5 (true always) | e6 (true always) |
|---|---|---|---|
| as logged | A | never | never |
| no memories | A | always | always |
| no e7, e8 | A | never | never |
| only e5, e6 | A | never | never |
| as logged | B | always | always |
| no memories | B | always | always |
| no e7, e8 | B | always | always |
| only e5, e6 | B | always | always |

## Noisy batches

| arm | accuracy | kept | wrongly kept | unread | time |
|---|---|---|---|---|---|
| A current prompt | 66% | 93% | 85% | 0 | 101s |
| B lasts-only call | 96% | 100% | 15% | 0 | 20s |

### Arm A: current prompt

accuracy 66%, kept 93%, wrongly kept 85%, unread 0, time 101s

| true \ given | always | month | day | never | unread |
|---|---|---|---|---|---|
| always | 20 | 0 | 0 | 0 | 0 |
| month | 6 | 12 | 0 | 2 | 0 |
| day | 0 | 0 | 18 | 2 | 0 |
| never | 0 | 4 | 13 | 3 | 0 |

### Arm B: lasts-only call

accuracy 96%, kept 100%, wrongly kept 15%, unread 0, time 20s

| true \ given | always | month | day | never | unread |
|---|---|---|---|---|---|
| always | 20 | 0 | 0 | 0 | 0 |
| month | 0 | 20 | 0 | 0 | 0 |
| day | 0 | 0 | 20 | 0 | 0 |
| never | 0 | 0 | 3 | 17 | 0 |

## Conclusion

The live "never to everything" reproduces: given the logged batch, the current prompt (A) says never to
both sky answers, and still does with e7 and e8 removed or with only e5 and e6 left; only dropping the
memories while keeping e7 and e8 flips it to always. So it is not one batch element but the full prompt
being fragile on this content. The lasts-only call (B) answers always/always in all four forms.

On noisy batches built like the live one, A gets worse (66% accuracy, 7% of lasting answers lost to
never, 85% of read-off-now answers wrongly kept), while B holds up (96% accuracy, 100% kept, 15% wrongly
kept) and stays about five times faster (20s against 101s for 20 batches). B beats A on clean, live and
noisy batches alike: a separate lasts-only call is the better design.
