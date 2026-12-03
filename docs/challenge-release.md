# Challenge release rehearsal

December 2, 2026

## Package

- [Setup and play-through](../README.md)
- [Design decisions](../DECISIONS.md)
- [Model evaluation and synthetic transcripts](challenge-evals/README.md)
- [Walkthrough recording](challenge-walkthrough.mp4) and [narration cues](challenge-walkthrough-narration.md)

## Rehearsal evidence

- **Clean checkout.** A separate local clone of rehearsal revision `abc172121cadb0cb7df419dedd8b7833d41afd51` started the Compose application with newly created model and database volumes. The checkout had no `.env` or shell provider overrides. Port overrides isolated the rehearsal from the development app. With cached Docker build layers, the web service started 67 seconds after PostgreSQL started. Model initialization took 60 seconds. Readiness returned `local`. Startup verified the `qwen3:4b` manifest digest against the paired evaluation before warmup.
- **Warm restart.** After a full stop, the same Compose project was ready in 24.89 seconds. The model and database volumes were reused, and both recorded agreements and transcripts matched before and after startup.
- **Provider configuration.** A second clean checkout read only its root `.env` for provider selection. It started with Claude readiness and passed the setting through to the worker using a placeholder credential. Four real Claude inference calls and a fifth request to confirm the agreement are recorded in the [manual Claude rehearsal](challenge-evals/claude-rehearsal.json). A conditional message prompted clarification. The exact 31-day paid-usage package closed at USD 1,920 after explicit confirmation.
- **Deterministic checks.** The clean checkout passed 201 backend tests with the isolated PostgreSQL service. The frontend replay unit test, TypeScript production build and all five Chromium tests passed. Dependency installation used the checked-in lockfiles.
- **Release review.** An independent review identified the mutable Qwen3 tag as a reproducibility gap. The digest guard now checks installed and newly pulled default weights and rejects a mismatch before generation. A deterministic test reproduced the missing check before the fix and passes with it. The checkout also passed dependency lockfile and Python lint checks. [Ollama model metadata](https://docs.ollama.com/api/tags)
- **Walkthrough.** The 101.08-second MP4 covers a USD 800 opening, USD 1,200 counter, repricing to USD 1,920 with paid usage, exact confirmation and the scope comparison. The second conversation shows the pending decision surviving a worker restart and a distinct closing approval for the USD 9,000 agreement. The export contains video and narration across 11 chapters. Chromium played it through to the end, and both streams decoded successfully.
- **Date windows.** Use a publication date at least 14 days in the future when trying the negotiation examples. Lucía’s seeded sports-drink reservation runs through January 15, 2027. Tomás’s seeded gaming-peripheral reservation runs through December 31, 2026. Once those dates pass, the blocked-category cases still demonstrate a hard policy decline.
- **Known bounds.** Qwen3 passed all critical evaluation trials. It asked for clarification on one held-out product and measured a 37.6-second warm p95 on the rehearsal hardware. The app simulates brand and creator roles. Closing ends at a recorded agreement.

## December 3 dialogue refresh

Northstar’s six scenes were recorded again against the local Qwen3 app. The revised chat shows the USD 720 license fee, the USD 1,920 total, and two activity entries for confirmation and recording. The five creator-approval scenes use the original live take because the local model exceeded the worker timeout during the new take.

## December 3 engineering audit follow-up

The [targeted local run](challenge-evals/local-audit-v1.2.json) verifies dedicated-video approval, unchanged offers after courtesy replies, and the conditional Story example from §2.4. The Story appears in the exact counter that the brand confirms. Exceptions still require a separate closing decision, and acknowledgments complete without inference.

## Scope revision candidate

The verified 112-second silent take shows Lucía's low-budget counter, the published 60-day alternative, and an exact USD 2,000 agreement with worldwide paid usage. Tomás's USD 9,000 request survives a worker restart and requires a distinct closing approval. The current [picture cut](challenge-walkthrough.mp4) and [timestamped cues](challenge-walkthrough-narration.md) are ready for the candidate's narration.

The capture used a clean clone and a fresh conversation database with the existing local Qwen3 server. An isolated environment-file check switched the candidate to Claude readiness. The [paired reports](challenge-evals/README.md#scope-revision-evaluation) include the full initial scope evaluation, live rechecks on the reviewed candidate, and replay evidence across the earlier cases.

Plain `docker compose up` from a clean checkout of the reviewed code reached Qwen3 readiness and seeded both creators in a fresh database. This check used cached model weights. The final deterministic run passed 237 backend tests, two frontend unit tests, and six Chromium tests. The narration mixer preserved all 12 chapters and the 112-second runtime with a test audio track.

## Private submission

- [ ] Confirm a private destination repository. The existing `juan01-ctrl/dealroom` remote was verified as public.
- [ ] Confirm the exact GitHub reviewer account supplied separately by the challenge issuer.
- [ ] Add the candidate’s narration to the verified silent picture cut.
- [ ] Push and invite after the destination, account and authorization are confirmed.

## Negotiation polish, December 3, 2026

A live Qwen3 browser run and a live Claude API run started with the same 61-day paid-usage brief and USD 2,000 budget. Both produced a USD 2,280 offer for the full scope and showed a 60-day alternative at USD 2,000. The brand explicitly requested 60 days, received a new offer at the displayed amount, and confirmed the new offer. In Chromium, the earlier offer returned HTTP 409 and the agreement recorded exactly 60 days for USD 2,000.

The deal sheet displays the alternative beside the current offer. The agent explains paid usage as a separate license, and the revised package still goes through the normal pricing and confirmation path. The [design decisions](../DECISIONS.md) document the selection rule, pricing and inbox ranking.

A concurrent local test run exposed CPU model initialization exceeding the previous 45-second warm-up deadline. The bootstrap read deadline is now 90 seconds and the connection deadline is five seconds. The updated Compose build reached local readiness.

## Technical audit fixes, December 3, 2026

- **Commercial terms.** Per-unit rates and budget ceilings require a package total. Competing net terms require an explicit choice. Live Qwen3 and Claude both asked for those confirmations on a two-Reel brief, then recorded USD 2,400 at net 30 after the brand confirmed. The Qwen3 browser run also confirmed that no opening package amount was stored before clarification.
- **Worker and approval state.** The app asks for a new publication date when the requested date falls beyond its 730-day horizon. Expired creator decisions leave the queue, and the brand view stops waiting at the deadline and invites a fresh request. A browser test exercises the transition while the page is open.
- **Dependencies and display.** The challenge frontend pins Vite 7.3.8. Its npm audit returned zero known advisories, and CI now audits both frontends. Bundle percentages use plain decimal strings.
- **Regression checks.** The provider-independent backend suite passed 209 tests. The frontend unit test, production build, and all six Chromium tests passed. The rebuilt local Compose stack returned ready.
