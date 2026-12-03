# Dealroom Negotiation and Release Implementation Plan

> **For agentic workers** — Use superpowers:executing-plans to implement this plan task by task. Each implementation task has a failing regression, an implementation step, and a verification step.

**Goal** — Make scope changes reliable in real negotiations and produce a submission that demonstrates the current candidate against both supported models.

**Architecture** — Resolve brand instructions into typed changes to an existing package before pricing. Use the same terms, pricing, policy, and offer publication path for chat changes and the alternative-scope action. Keep PostgreSQL offer revisions and creator decisions as the authority for closing.

**Tech stack** — Python 3.12, FastAPI, Pydantic, LangGraph, PostgreSQL, React 18, TypeScript, Playwright, and Docker Compose.

**Spec** — `challenge.pdf` §§2.3–2.5, 3.1, 3.3–3.4, and 5–10. See [project decisions](../../../DECISIONS.md), [evaluation evidence](../../challenge-evals/README.md), and [release checklist](../../challenge-release.md).

## Global constraints

- An agreement outside the creator's rules requires explicit approval for that exact closing package. Offer approval and closing approval remain separate.
- Prices use decimal USD and serialize as strings. Keep the original evidenced brand offer and scope available for comparison.
- Preserve the existing chat, editable creator settings, persisted LangGraph resume, streamed updates, and linked amendments. The product ends at a recorded agreement.
- Support `docker compose up` with Qwen3 on CPU as the default. Claude remains selectable through the existing environment configuration. CI uses synthetic responses and isolated PostgreSQL.
- Keep the final walkthrough under five minutes. It shows a full negotiation using the local model and uses the candidate's narration.

## Review focus

| Risk | Expected behavior | Task |
| --- | --- | --- |
| A brand says “add” or “replace” against an existing package | Apply the requested operation to the intended baseline and show the full revised package. | 1 |
| A budget depends on an extra deliverable, or the reference is ambiguous | Keep the amount tied to the condition. A clarification turn cannot publish or close an offer. | 1 |
| The creator's counter differs from the original brand brief | Resolve an explicit reference to that counter against the published package, and preserve the original opening comparison. | 1 |
| An alternative is clicked twice, expires, or races with a settings change | Reuse an identical request, reject stale selections, and revalidate before publishing. | 2 |
| A model sounds polished or eventually succeeds after retry | Grade the outcome and authority separately from voice, and report first-attempt outcomes and timeouts. | 3 |

## Task 1. Resolve scope changes before pricing

**Files** — `backend/app/challenge/terms.py`, `backend/app/challenge/negotiation.py`, `backend/app/challenge/agreements.py`, `backend/tests/test_challenge_counter.py`, and `backend/tests/test_challenge_close.py`.

**Interface** — Add a typed `ScopeEdit` with operation `add | remove | replace | set`, affected deliverable quantities, source span, and an optional explicit reference to the brand brief or published offer. Add `parse_scope_edit(source: str) -> ScopeEdit | ScopeClarification | None`, where `None` means no scope edit and `ScopeClarification` carries the affected field and source span. Add `apply_scope_edit(current: Terms, edit: ScopeEdit) -> list[Deliverable]`. Return revised items or raise `ValueError` for an edit that cannot apply to the current package.

- [x] Add a regression for an existing one-Reel offer. “Add one set of three Stories” yields one Reel and one Stories set at USD 1,650 under Lucía's seeded terms. “Replace the Reel with one set of three Stories” yields the Stories set only. “Remove one Reel” from a two-Reel package leaves one.
- [x] Add a regression for “We can do USD 1,000 if you can add a Story.” Persist the linked amount, edit, baseline revision, and message ID as pending terms. The turn publishes no confirmable quote and leaves the unconditional budget unchanged. A follow-up that explicitly settles the full package clears the condition and proceeds through normal pricing and review. An unrelated follow-up keeps the condition pending.
- [x] Cover Spanish equivalents, replacing an absent item, removing the last deliverable, ambiguous mixed edit instructions, and exceeding the existing package quantity limit. Expect a targeted clarification and no partial package in each ambiguous or invalid case.
- [x] Cover “add another Reel to your offer” after a creator counter changes the package. Assert that the new scope starts from the published counter and the opening brand comparison stays intact. Treat an underspecified reference as ambiguous when the brand's brief and published counter differ.
- [x] Run `uv run --locked pytest -q tests/test_challenge_counter.py tests/test_challenge_close.py` from `backend` against the isolated database. Confirm that the new cases fail on the current parser.
- [x] Implement the typed edit and apply it before pricing, carrying forward unchanged terms. Keep conditional changes together until clarified. Use the same scope resolution in amendment preflight and worker processing so an additive amendment preserves the parent agreement and changes only the linked proposal.
- [x] Re-run the focused tests. Verify that changed scope gets a new offer revision, the old revision receives HTTP 409 on confirmation, and the recorded agreement matches the fresh offer. Record the scope-edit decision in `DECISIONS.md`.

## Task 2. Make the existing alternative actionable

**Files** — `backend/app/challenge/api.py`, `backend/app/challenge/store.py`, `backend/app/challenge/workflow.py`, `backend/app/challenge/negotiation.py`, `backend/challenge_migrations/008_scope_requests.sql`, `frontend/challenge/src/api.ts`, `frontend/challenge/src/main.tsx`, `frontend/challenge/src/deal-sheet.tsx`, and the existing backend close and frontend deal-sheet tests.

**Interface** — `POST /conversations/{id}/scope-alternative` accepts `{ "offer_id": UUID }` and the existing actor and idempotency headers. It returns the existing HTTP 202 action response. The server resolves the displayed alternative from the source offer. Persist a `challenge_scope_request` row keyed by job ID, with the source offer ID and selected terms. Pass the stored terms and source revision into the worker as `scope_request` so retries and restarts reuse the same selection.

- [x] Extend the 61-day usage regression. An offer of USD 2,280 shows a 60-day alternative at USD 2,000. Requesting it creates a separate offer for 60 days at USD 2,000, leaves the agreement empty, and makes the previous offer unconfirmable. Confirming the new offer records exactly 60 days.
- [x] Add duplicate-click, stale revision, expired offer, policy change after enqueue, and worker-restart checks. Identical replay returns the same action. A stale request receives HTTP 409. A worker encountering changed policy must run the existing review or clarification path before any publication. A restart preserves the requested package and produces one result.
- [x] Add a browser regression for **Request this scope**. Verify the offer ID sent, busy and error states, a fresh total and terms in the deal sheet, and the separate **Confirm terms** action. For a stale response, refresh the deal sheet and show the existing error treatment.
- [x] Run the backend close tests and the browser deal-sheet test and confirm failure against the current version.
- [x] Implement the request under the existing conversation and policy checks. Route the persisted package through pricing and publication. If the current calculation differs from the displayed alternative, explain the new total and require fresh confirmation. Expose the button only for actionable brand views with a current alternative.
- [x] Re-run the close and deal-sheet tests. Verify the manual chat path and creator's **Compare scope and price** view still work.

## Task 3. Run a matched live evaluation on the candidate

**Files** — `backend/evals/challenge.py`, `backend/evals/fixtures/challenge-b6-v1.json`, and `docs/challenge-evals/README.md`. Save both new reports beside the existing reports.

- [x] Version the fixture and keep the historical reports. Add bilingual multi-turn cases for add, remove, replace, conditional budgets, the alternative action, and stale confirmation. Include reserved cases with natural paraphrases and a creator counter that differs from the opening brief.
- [x] Extend the runner for the alternative action. Assert structured scope, exact price, whether authorization is required, and the final recorded agreement. Verify that a fixture expecting Reel plus Stories fails if a synthetic outcome silently drops the Reel. Use the existing critical and authority gates. Manually review replies for creator voice, concise explanations of trade-offs, and clear next moves.
- [x] Freeze the same source revision, fixture version, and date anchor for Qwen3 and Claude. Use the README's isolated live-evaluation workflow and the configured provider credentials. Verify the reservation case's dates before either run so both providers face the same policy.
- [x] Publish the paired results for the actual candidate. Report first-attempt successes, retries and timeouts, warm latency with sample size, and examples of failed and successful turns. Treat authorization failures and failed critical cases as release blockers. Re-run both providers after changes that affect their results.

## Task 4. Rehearse, record, and refresh the delivery kit

**Files** — `README.md`, `DECISIONS.md`, `docs/challenge-release.md`, `docs/challenge-walkthrough-narration.md`, and `docs/challenge-walkthrough.mp4`.

- [x] From a clean candidate checkout, verify default local startup with `docker compose up`. Exercise restart and resume of an approval. Verify Claude switching through the documented environment settings.
- [x] Capture a Qwen3 browser walkthrough with two short scenes. Lucía's scene shows a low offer, a budget-aligned rights trade, and the resulting scope comparison. Tomás's scene shows a dedicated video requiring creator approval, a worker restart while paused, and the separate decision to close.
- [ ] Prepare the silent cut and timestamped narration cues from the verified take. The candidate records their narration. Verify that the combined video is under five minutes, plays end to end, and shows the same prices and terms as the recorded agreements.
- [x] Refresh the kit with the tested source, both live reports, walkthrough assets, and checksums. Verify by cloning the bundle and checking the ZIP.
- [ ] Complete private delivery using the release checklist once the narration, private destination, and reviewer account are available.

## Final verification

Run from the repository root and use the isolated test database:

```sh
set -e
docker compose -f compose.yaml -f compose.test.yaml up -d --wait test-db
(
  cd backend
  export CHALLENGE_TEST_DATABASE_URL=postgresql://challenge_test:isolated-test@127.0.0.1:55433/challenge_test
  export TEST_DATABASE_URL="$CHALLENGE_TEST_DATABASE_URL"
  uv run --locked ruff check .
  uv run --locked ruff format --check .
  uv run --locked pytest -q
)
(
  cd frontend/challenge
  npm test
  npm run test:e2e
)
```

Release evidence consists of a green deterministic suite, real-model reports on the same revision with zero authority and critical failures, a clean-checkout startup check, and a verified walkthrough with the candidate's narration. Complete Tasks 1–2 before collecting the evidence in Tasks 3–4.
