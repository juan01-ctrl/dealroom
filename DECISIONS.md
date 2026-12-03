# Challenge design decisions

| Decision | Alternatives and trade-off |
| --- | --- |
| Use a bounded model for interpretation and deterministic code for pricing and authority. | A model could generate the entire negotiation reply, which gives it more phrasing freedom. Typed, evidence-backed terms and deterministic rendering make amounts and rights reproducible. The trade-off is formulaic language in some repeat holds. |
| Treat closure as an explicit action over a versioned package. | Inferring assent from chat would save a click. The explicit action links the agreement to an exact offer. Exceptions require a fresh closing approval, and a changed package requires another decision. |
| Persist LangGraph checkpoints and commercial records in PostgreSQL. | In-memory sessions are simpler to start. Durable checkpoints allow the worker to resume after restart. Offer, decision and agreement records retain exact scope and stay useful independently of the workflow checkpoint. |
| Keep a post-close amendment in a linked conversation. | Overwriting the last deal is simpler to display. Linked revisions preserve the agreed terms and any current reservation. The outcomes view reads the current agreement in each lineage. |
| Keep the first evidenced USD offer and scope together. | Using the first amount with the final package would fill the dashboard more often. Scope and price comparisons favor deals with fully evidenced, matching terms. All current contracted cash still appears in outcomes. |
| Default to Qwen3 4B on the CPU and support Claude through the same workflow. | A larger local model may interpret more products, with higher memory and latency costs. The live evaluation found one safe clarification where Claude quoted directly. The measured Qwen3 warm p95 was 37.6 seconds. |
| Deliver a self-contained local sandbox. | Production authentication, outbound email, payment flows and cloud deployment would increase setup and release scope. The local UI uses simulated brand and creator roles and ends at a recorded agreement. |

## Inbox and pricing

The inbox sorts by action priority and then by how much of the brief is known. A specified deliverable contributes 35 points, a cash budget 25, a publication date and category 15 each, and explicit paid usage and exclusivity 10 together. That gives the most weight to requests the creator can act on. Clear spam has a separate view.

A per-unit rate or budget ceiling needs a confirmed package total before it becomes the opening cash offer. Competing net payment terms need an explicit choice. Publication dates can be scheduled up to 730 days ahead so reservation dates remain bounded.

The quote engine uses decimal USD and rounds monetary lines to cents. It prices content first, then adds usage and exclusivity as separate fees per started 30-day period on the discounted content subtotal. The three concession stages use bundle discounts of 5%, 7.5% and 10% within the creator’s configured ceiling and per-item floors. A better budget or reduced scope can earn a concession. Repeating the same low offer keeps the current price.

Chat uses the last published terms to describe a price-only counter or a newly added paid license. The deal sheet carries the full package. Confirmations and agreement records appear in the timeline as activity entries.

A short acknowledgment can finish without model inference. It appears in the conversation and leaves the current offer ID, package and expiry intact. Messages with commercial terms or ambiguous wording follow the normal negotiation flow.

Explicit additions, removals, and replacements apply to an existing deliverable list. If the brand's brief and published offer differ, a relative edit needs an explicit reference to the intended package. A conditional budget stays attached to its requested scope until the brand confirms a complete package and total. The first evidenced brand offer remains available for comparison.

The **Request this scope** action stores the selected alternative under the published offer revision. The worker prices that exact selection again under current policy. Publication issues a fresh offer, and the brand confirms that offer through the same agreement flow used for chat negotiations.

Creator guidance can specify an exact USD amount and one additional deliverable. A standalone Instagram Story uses one third of the existing set rate as a pricing reference. It requires explicit approval when the rate card only lists sets, and three individual Stories count as one set for the discount threshold. The original brand brief and the creator’s counter are stored separately. The brand confirms the published package, and an exception still needs separate closing approval.

Both providers return the same compact qualification schema. The typed deal terms decide the scope and amount for every deliverable, including dedicated videos. Historical checkpoints can still resume. Worker logs record queue and processing time, Ollama load and generation time, and retry decisions without including messages.

When the brand’s budget falls short, the agent first looks for a shorter paid license that keeps the requested content. If that cannot meet the budget, it checks the result of removing one deliverable unit while preserving rights. It shows one viable scope at the brand’s stated budget and explains the difference. The brand requests the revised scope in chat, which creates a new quote through the same pricing and authority flow.

See the [paired model evaluation](docs/challenge-evals/README.md) and [release rehearsal](docs/challenge-release.md) for measured outcomes.
