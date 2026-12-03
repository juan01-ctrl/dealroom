# Dealroom

Dealroom is a local AI negotiation sandbox for creator brand deals. The challenge app qualifies inbound chats, prices the stated terms under a creator’s policy, and records agreements after exact brand confirmation and any required creator approval.

[Challenge walkthrough rehearsal](docs/challenge-walkthrough.mp4) · [Design decisions](DECISIONS.md) · [Model comparison](docs/challenge-evals/README.md)

## Run the challenge chat

```sh
docker compose up
```

Open [Dealroom at localhost:3000](http://localhost:3000). Select a creator, enter a brand name, and send a short outreach. Docker Compose is the only prerequisite for the app. The first startup downloads Qwen3 4B and may take a few minutes. Startup checks its digest against the evaluated model. Later starts reuse the model and the database volumes. The default uses your CPU and requires no API key. The challenge chat qualifies inquiries, prices supported packages and updates the live deal sheet. The creator inbox ranks actionable offers and separates clear spam.

To try approval, choose Tomás in the brand view and send a request for one dedicated YouTube video in Spanish. Include an ISO publication date at least a week away, a product such as headphones, a USD budget, organic-only use, no exclusivity and net payment days. Switch to Tomás to review the exact offer, reject it or give private guidance such as `Offer USD 8500`. The brand chat receives the result when the worker processes the decision.

To try a live counter, send Lucía a fitness apparel inquiry for one Instagram Reel in Spanish on a future date, with a USD 800 budget, organic use, no exclusivity and net 30. Then add 31 days of worldwide paid usage. The deal sheet should show USD 1,920 and a separate USD 720 usage fee. To try a budget trade in a new chat, offer USD 2,000 for the same Reel with 61 days of worldwide paid usage. The deal sheet shows the USD 2,280 full package and a 60-day alternative at USD 2,000. Ask for 60 days in chat to get the revised offer.

To close a deal, use **Confirm terms** on a current offer or **Send firm offer** when the brand package is complete. In-policy confirmations are recorded immediately. A deal outside the creator’s policy waits for a separate closing approval. Once closed, use **Request amendment** to propose changed terms in a linked conversation. The original agreement stays available alongside the current revision.

In chat, specify whether a deliverable is being added, removed, or replaced. When a creator's counter differs from the original brief, say which package you want to change. If the deal sheet shows an alternative, **Request this scope** asks for a new quote on that package. Review the updated terms and use **Confirm terms** to proceed.

In **Guidance**, a creator can enter an exact instruction such as “Offer them 1,000 if they add a Story.” Review the new package in the decision queue if it needs approval. The brand sees the approved fee and deliverables together.

In the creator workspace, use **Settings** to edit rates, rules and quote voice. A saved policy gets its own version. **Outcomes** counts the current agreement in each amendment chain. Open **Compare scope and price** beside a quote or agreement to see what the first brand budget covered. The weighted ratio uses deals with matching, fully evidenced scope. **Activity** links to recent negotiation events.

### Switch models

From the repository root, create `.env` from [the example](.env.example) if you are setting up the project for the first time. Set `MODEL_PROVIDER=claude` and add your Anthropic API key to the `ANTHROPIC_API_KEY` entry in that local file. Run `docker compose up -d` to apply the new configuration. To return to Qwen3, set `MODEL_PROVIDER=local` and rerun the same command. [The readiness endpoint](http://localhost:3000/api/ready) displays the selected provider.

Use a future ISO publication date at least two weeks away for examples. The app accepts publication dates up to 730 days ahead. The seeded exclusivity cases use fixed end dates documented in the [release rehearsal](docs/challenge-release.md).

### Compare the configured models

The opt-in challenge evaluation runs synthetic cases through the API, production graph and PostgreSQL checkpoints. It uses an isolated schema in the challenge test database. Qwen3 runs locally. Claude sends the synthetic outreach to Anthropic from the configured worker.

With the challenge stack built from this checkout, run:

```sh
docker compose -f compose.yaml -f compose.test.yaml up -d --wait test-db

docker compose exec -T \
  -e CHALLENGE_EVAL_DATABASE_URL=postgresql://challenge_test:isolated-test@test-db:5432/challenge_test \
  worker python -m evals.challenge --provider local > challenge-local.json
```

Repeat with `--provider claude` for the configured Claude worker. Give both runs the same `--anchor-date YYYY-MM-DD` to render identical publication dates. The reservation case uses Lucía’s seeded January 2027 reservation. Use the recorded anchor to reproduce the transcripts and run while their publication dates are still eligible under the seeded policy. Review the [B6 comparison and results](docs/challenge-evals/README.md).

### Verify the challenge chat

The development tests use Node.js 22 or later, Python 3.12 and uv. Run the isolated PostgreSQL test service from the repository root.

```sh
docker compose -f compose.yaml -f compose.test.yaml up -d --wait test-db
cd backend
CHALLENGE_TEST_DATABASE_URL=postgresql://challenge_test:isolated-test@127.0.0.1:55433/challenge_test \
  uv run --locked pytest tests/test_challenge_chat.py tests/test_challenge_models.py tests/test_challenge_approval.py \
  tests/test_challenge_pricing.py tests/test_challenge_qualification.py tests/test_challenge_counter.py \
  tests/test_challenge_close.py tests/test_challenge_creator.py -q
```

From `frontend/challenge`, run `npm ci`, `npm test` and `npm run build`. For the browser suite, run `npx playwright install chromium` and `npm run test:e2e`. Adapter and browser tests use synthetic responses.

## Run the simulated mail workspace locally

The mail workspace extracts terms from simulated brand emails and delivers a draft to a simulated inbox after exact creator approval. [Mail walkthrough](docs/dealroom-walkthrough.mp4) · [Mail architecture](docs/architecture.md)

You need Docker Compose, Node.js 22, Python 3.12, and uv. The quickstart uses the scripted model and needs no API key. Start each terminal block from the repository root.

### Terminal 1 — Database and API

```sh
docker compose up -d --wait db
cd backend
uv sync --locked --python 3.12
export DATABASE_URL=postgresql://sandbox:sandbox-local@127.0.0.1:55432/negotiation
uv run --locked python -m app.migrate
uv run --locked uvicorn app.api:app --host 127.0.0.1 --port 8000
```

### Terminal 2 — Worker

```sh
cd backend
export DATABASE_URL=postgresql://sandbox:sandbox-local@127.0.0.1:55432/negotiation
uv run --locked python -m app.worker
```

### Terminal 3 — Web app

```sh
cd frontend
npm ci
npm run dev
```

Open the workspace, select **Load example offer**, then **Add to thread**. The agent reads the linked Northstar brief and counters the USD 1,200 Reel offer with USD 2,600 before paid usage. The inspector shows which brief revision and sections informed the draft. Approve the draft to see one receipt in the simulated inbox. [Open the local workspace](http://localhost:3000)

If port `55432` is in use, set `DEALROOM_DB_PORT` before starting Compose and use that same port in both `DATABASE_URL` exports.

## Configure a live model locally

From the repository root, run this in an interactive terminal.

```sh
cd backend
uv run --locked --python 3.12 python -m app.configure_live
```

Choose `openai` or `anthropic`, enter a model ID available to your provider project, and paste the API key and PostgreSQL connection URI when prompted. The two secrets are entered without terminal echo. The command creates a git-ignored `backend/.env.live` with owner-only access and preserves any existing file.

For a local PostgreSQL instance, run `docker compose up -d --wait db` from the repository root and enter `postgresql://sandbox:sandbox-local@127.0.0.1:55432/negotiation` at the database prompt. For hosted PostgreSQL, use the provider's direct connection URI and its recommended TLS settings. The worker uses session-level PostgreSQL advisory locks, which require a direct connection or session pooling.

Apply migrations to the selected database. Run preflight to validate configuration and schema. The optional provider smoke test makes one billable extraction call with synthetic data.

```sh
uv run --locked --env-file .env.live python -m app.migrate
uv run --locked --env-file .env.live python -m app.preflight
uv run --locked --env-file .env.live python -m app.preflight --check-model
```

If the scripted API and worker are running, stop those processes first. Start the live API and worker in separate terminals in `backend/`.

```sh
uv run --locked --env-file .env.live uvicorn app.api:app --host 127.0.0.1 --port 8000
uv run --locked --env-file .env.live python -m app.worker
```

With the frontend running, reload the workspace. The header displays **Live model · simulated delivery**. The API and worker use the same `MODEL_PROVIDER` and `MODEL_NAME`, and the worker uses the provider key. Keep provider keys server-side. [Open the local workspace](http://localhost:3000)

A regular live turn makes one extraction call. Dealroom applies policy and renders the draft locally. The worker caps each model call at 1,000 output tokens and uses bounded job retries. Set `LIVE_DAILY_MODEL_CALLS` for a shared call cap across workers that resets at midnight UTC. Live evaluations call the model across the suite and require `ALLOW_LIVE_EVALUATIONS=1` on the API. Set `PRICE_AS_OF`, `PRICE_INPUT_USD_PER_MILLION`, and `PRICE_OUTPUT_USD_PER_MILLION` on the worker to display cost estimates. `ENABLE_LANGSMITH=1` and LangSmith project credentials enable optional sanitized turn summaries.

## Verify

Run the backend suite against a dedicated PostgreSQL database. Each test run creates and removes a fresh schema.

```sh
cd backend
TEST_DATABASE_URL=postgresql://sandbox:sandbox-local@127.0.0.1:55432/negotiation uv run --locked pytest -q
uv run --locked ruff check app tests
```

Keep the local web app, API, and worker running in the quickstart configuration. The browser suite expects `MODEL_MODE=scripted` on the API and worker because it checks exact draft text and runs the scripted evaluation suite. From the repository root, run the following commands.

```sh
cd frontend
npm run build
npx playwright install chromium
npm test
```

To regenerate the evaluation artifact from `backend/`, migrate the chosen database first and set `DATABASE_URL`. The command uses isolated synthetic tenants and the same worker and pricing rules as the dashboard.

```sh
uv run --locked python -m app.evaluations --output ../docs/evaluation-results.json
```

The dashboard shows observed outcomes and fixture version. Suite v4 contains 33 cases and reports linked-evidence recall and precision, sender evidence, negotiation moves, and average reply length. Scripted scores measure workflow behavior. Latency varies by machine, and live model quality and estimated cost vary by provider. [Recorded evaluation run](docs/evaluation-results.json) · [Held-out live review guide](docs/live-negotiation-review.md)

## Langfuse observability

Set `ENABLE_LANGFUSE=1` and the Langfuse project keys on the worker to export job, model, and evaluation observations. The inspector shows the trace ID under **Turn evidence**. CI runs the synthetic evals and tracing tests without external credentials. Follow the [Langfuse configuration and verification guide](docs/langfuse.md).

## Deploy to staging

1. In Railway staging, connect the API and the analysis and delivery workers to the staging PostgreSQL database. Use `/backend` as the service root, set `REAL_MAIL_ENABLED=0`, and give the API an HTTPS domain. Confirm that `/ready` returns HTTP 200.
2. In Vercel, set the project root to `frontend` and configure a protected Preview. Set `BACKEND_URL` to the Railway staging API’s HTTPS origin and set `API_PROXY_SECRET` as a sensitive Preview variable using the same value as the Railway API. Deploy a new Preview after saving the variables.
3. Open the protected Preview and submit a synthetic offer. In live mode, confirm **Live model · simulated delivery**, review and approve the draft, then reload. The thread should still show exactly one receipt in the simulated inbox.

The core smoke test uses the analysis and delivery workers. The full deployment adds a separate evaluation worker. Run the isolated local release drill with `bash scripts/release-smoke.sh`. [Operations runbook](docs/operations.md) · [Capacity assumptions and launch gates](docs/superpowers/plans/2026-11-25-production-mail-readiness.md)

The default workspace uses simulated mail. The [real-mail integration guide](docs/real-mail-integration.md) specifies the opt-in identity gateway and mail relay, including workspace membership, authenticated inbound events, sender and recipient binding, and receipt reconciliation. Verify the chosen gateway, provider account, workspace access, and data retention policy in staging before onboarding creators.

[Production audit and remediation status](docs/production-readiness-audit.md)
