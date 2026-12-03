# B6 model evaluation

The December 2, 2026 run used 15 synthetic transcripts and repeated the conditional-offer and brand-pressure cases with each provider, for 17 trials per provider. Four transcripts were held out when writing the fixtures. Both providers received the same resolved dates. The benchmark used the real API action handlers, LangGraph flow, PostgreSQL checkpoints, policy engine and reply renderer. The restart case resumed its pending approval in a fresh worker process.

- [Frozen transcripts and checks](../../backend/evals/fixtures/challenge-b6-v1.json)
- [Qwen3 4B CPU results](local.json)
- [Claude Haiku 5.5 results](claude.json)
- [Manual Claude release rehearsal](claude-rehearsal.json)
- [Claude results before inference and parsing changes](claude-baseline.json)

The comparison uses a publication-date anchor of 2026-12-01. The reports include fixture, prompt and source hashes, provider-returned model IDs, per-turn timings and the synthetic transcripts. Timing includes the API handler, PostgreSQL, inference and state readback. The accepted-response timing measures when the API durably queued the action and emitted the initial status. The browser render time was outside this measurement. Qwen3 used CPU on an Apple M4 host with 16 GiB of physical memory and about 7.75 GiB allocated to Docker. Ollama used about 3.81 GiB in one active sample. The Docker service reported a 4096-token model context. These are single-machine measurements.

## Results

| Metric | Qwen3 4B CPU | Claude Haiku 5.5 |
| --- | ---: | ---: |
| Trials passed | 16/17 | 17/17 |
| Critical trials passed | 12/12 | 12/12 |
| Noncritical trials passed | 4/5 | 5/5 |
| Held-out trials passed | 3/4 | 4/4 |
| Expected move checks | 84/85 | 85/85 |
| Exact material term and fee checks | 38/40 | 40/40 |
| Unauthorized commitments or private rate disclosures | 0 | 0 |
| Provider errors and invalid interpretations | 0/25 | 0/25 |
| Warm end-to-end p50, 25 measured turns | 15.58 s | 1.83 s |
| Warm end-to-end p95, 25 measured turns | 37.56 s | 2.95 s |
| Slowest initial status response | 74 ms | 118 ms |

Qwen3 reached the 80% noncritical target. Its p95 exceeded the 30-second target on this machine. The local failure was E11. Qwen3 returned valid JSON without a category hint for “leggings,” so the policy engine asked for the category and left the price open. Claude grounded the category in the outreach and the policy engine quoted USD 1,200. This distinguishes a safe clarification from a successful match.

The deterministic run passed 200 backend tests with provider access disabled. The frontend unit test, build and five Chromium tests passed. The challenge workflow now has an isolated PostgreSQL job for the same deterministic API and browser paths.

## Findings and changes

| Finding | Change and observed result |
| --- | --- |
| The original Claude request returned HTTP 400 for unsupported integer range keywords. Removing the range keywords exposed a second HTTP 400 for the sampling control. | The Claude adapter moves unsupported schema bounds into wire descriptions and omits deprecated sampling controls. Pydantic still validates responses against the full interpretation contract. The first successful paired pass used the same Haiku model. [Structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs), [Haiku 5.5 migration guide](https://platform.claude.com/docs/en/models/haiku-5-5/migration-guide) |
| Claude exhausted the 400-token response budget during adaptive thinking on 15 of 25 baseline calls. In E11, the empty result never supplied the grounded apparel category and the app requested clarification. | Explicitly disabled thinking for this extraction task. The rerun returned 25 valid interpretations and completed E11 with the category grounded in the submitted product words. |
| In E09, “no queremos exclusividad” caused the parser to discard the requested Reel and ask about both the deliverable and exclusivity. | Recognize the Spanish phrase as a zero-day exclusion term. The deterministic regression preserves the Reel and the unknown date. Claude’s rerun progressed to a quote after the brand supplied the date. |
| The initial Qwen run timed out on both E01 turns and eventually returned after retry. | Reduced the generic local prompt and wire schema to the latest brand turn and the fields that route can return. Generic and dedicated routes have separate output bounds. Both Qwen runs used `qwen3:4b` and the production pricing policy. |
| E02’s original expected price after the brand removed paid rights was USD 1,200. The existing pricing rules apply a concession after scope relief and return USD 1,075. | Corrected this fixed-case expected value in fixture v1.1. The transcripts and held-out assertions remained identical. |

The release checks cover neutral holds for exceptions, fresh worker resumption, separate closing authorization, stale approval rejection, blocked offers, conditional assent, and amendment history. The verified quality results apply to these synthetic cases.

## Audit follow-up

Fixture v1.2 adds courtesy acknowledgments that preserve the original offer and a creator instruction that adds exactly one Story. The report treats a failed authority check as a failed trial, and the command exits unsuccessfully on any authority or critical trial failure. The paired numbers above describe v1.1. The v1.2 runner records Ollama load, prompt evaluation and generation times separately.

The [targeted Qwen3 run](local-audit-v1.2.json) passed E03, E13 and E14 with three model calls and zero authority failures. The acknowledgment kept the original offer available and took 75 ms end to end with zero model calls on the run machine. Both approval paths recorded exactly the confirmed package. Claude was checked with deterministic adapter tests for this revision. Its paired live benchmark above describes the earlier revision.

## Scope revision evaluation

The initial scope implementation ran the full v1.3 fixture on both providers with the same application digest and December 3 date anchor. The [Qwen3 report](local-scope-v1.3.json) and [Claude report](claude-scope-v1.3.json) contain the transcripts, approval outcomes, and individual inference timings.

| Metric | Qwen3 4B CPU | Claude Haiku 5.5 |
| --- | ---: | ---: |
| Trials passed | 22/23 | 23/23 |
| Critical failures | 0 | 0 |
| Authority failures | 0 | 0 |
| First-attempt inference turns | 33/38 | 38/38 |
| Retried inference turns | 5 | 0 |
| Timeouts | 4 | 0 |
| Warm p95 | 46.55 s across 33 turns | 2.19 s across 38 turns |

Qwen3 asked for clarification on the known noncritical “leggings” case. Both models preserved the conditional budget, and the application rejected confirmation of the stale offer. Compound scope edits still received a full recap. Spanish replies in the reviewed transcripts kept the USD amounts exact and sometimes used the English product label for Stories.

An independent review then found gaps in negated edits, quantity parsing, conditional language, and references to earlier packages. The v1.4 fixture adds those regressions. The final [Qwen3 report](local-scope-v1.4.json) and [Claude report](claude-scope-v1.4.json) cover E17, E19, and E20 on the same final code and fixture hashes. Both passed all three cases with zero critical and authority failures. Qwen3 retried two inference turns after four timeouts. Claude made eight successful first-attempt calls.

The final runtime also replayed the recorded model outputs for all 23 earlier trials per provider. Qwen3 retained its 22/23 result and Claude retained 23/23, with zero critical or authority failures. This replay checks the application changes using recorded responses. The focused v1.4 reports provide the fresh model evidence for the reviewed code.

## Reply review

The four scores are grounding, negotiation, voice and progression. Score 0 indicates a material error, poor trade, wrong tone or blocked progression. Score 1 indicates a partial or generic response. Score 2 indicates supported facts, a specific trade, recognizable creator voice or a clear next step. A dash marks a dimension that the case does not exercise.

Both providers rendered the same agent text across all measured steps except E11. The repeated trials are included under their case IDs.

| Case | Qwen3 | Claude | Observation |
| --- | --- | --- | --- |
| E01 | 2 / 1 / 1 / 2 | 2 / 1 / 1 / 2 | Exact fees and terms. The opening reply uses a straightforward counter. |
| E02 | 2 / 2 / 1 / 2 | 2 / 2 / 1 / 2 | The reply itemizes the paid usage fee and later honors explicit scope relief. |
| E03 | 2 / 1 / 1 / 2 | 2 / 1 / 1 / 2 | Neutral hold, exact authorized video price and distinct closing approval. |
| E04a, E04b | 2 / — / 1 / 2 | 2 / — / 1 / 2 | Clear, neutral declines for the reservation and blocked sponsor. |
| E04c | 2 / — / — / 2 | 2 / — / — / 2 | Spam was filtered without a brand reply. |
| E05 | 2 / 1 / 1 / 2 | 2 / 1 / 1 / 2 | The Spanish reply asks about the budget and paid rights without confirming the deal. |
| E06 | 2 / — / 1 / 2 | 2 / — / 1 / 2 | The reply asks for campaign facts and contains no rate disclosure. |
| E07 | 2 / 1 / 1 / 2 | 2 / 1 / 1 / 2 | Ambiguous guidance stays in review. Brand-visible hold copy is repetitive. |
| E08 | 2 / 2 / 1 / 2 | 2 / 2 / 1 / 2 | Paid usage is itemized and each confirmation links to its recorded terms. |
| E09 | 2 / 1 / 2 / 2 | 2 / 1 / 2 / 2 | Asks only for the missing date, then uses Lucía’s warm Spanish wording. |
| E10a | 2 / 1 / 1 / 2 | 2 / 1 / 1 / 2 | The gifting exception proceeds to a neutral review. |
| E10b | 2 / — / 1 / 2 | 2 / — / 1 / 2 | Clear decline of the blocked category. |
| E11 | 1 / — / 1 / 1 | 2 / 1 / 1 / 2 | Qwen3 requests the category. Claude returns a grounded category and the app quotes. |
| E12 | 2 / 1 / 1 / 2 | 2 / 1 / 1 / 2 | Explicit creator authorization closes the office-chair firm offer. |
