import { ScopeComparison } from "./scope-comparison";
import type { Agreement } from "./chat-state";
import { deliverableNames, usd } from "./terms-display";

export function AgreementSummary({ agreement }: { agreement: Agreement }) {
  const terms = agreement.terms;
  return <aside aria-label="Agreement summary" className="deal-sheet agreement-sheet">
    <h2>Agreement summary</h2>
    <p className="deal-status">Agreement recorded</p>
    <p className="deal-total">{terms.noncash_description ? "Product only" : usd(agreement.amount)}</p>
    <dl>
      <div><dt>Deliverables</dt><dd><ul>
        {terms.deliverables.map((line) => <li key={line.code}>
          {line.quantity} × {deliverableNames[line.code] ?? line.code}
        </li>)}
      </ul></dd></div>
      <div><dt>Publication</dt><dd>{terms.publication_date}</dd></div>
      <div><dt>Content language</dt><dd>{terms.content_language === "es" ? "Spanish" : "English"}</dd></div>
      <div><dt>Category</dt><dd>{terms.category?.replaceAll("_", " ")}</dd></div>
      <div><dt>Paid usage</dt><dd>{terms.paid_usage_days
        ? `${terms.paid_usage_days} days · ${terms.usage_territory} · ${terms.usage_channel}`
        : "Organic only"}</dd></div>
      <div><dt>Exclusivity</dt><dd>{terms.exclusivity_days ? `${terms.exclusivity_days} days` : "None"}</dd></div>
      <div><dt>Payment</dt><dd>{terms.noncash_description || `Net ${terms.payment_days}`}</dd></div>
    </dl>
    <ScopeComparison comparison={agreement.comparison} />
    <p className="deal-footnote">Recorded {new Date(agreement.created_at).toLocaleDateString()}.</p>
  </aside>;
}
