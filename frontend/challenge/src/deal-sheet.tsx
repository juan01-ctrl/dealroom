import type { Deal } from "./chat-state";
import { ScopeComparison } from "./scope-comparison";
import { deliverableNames, usd } from "./terms-display";

const statusNames: Record<string, string> = {
  quoted: "Offer sent", awaiting_review: "Awaiting creator review", clarifying: "Clarifying",
  declined: "Declined", withdrawn: "Withdrawn", filtered: "Filtered",
};

function Term({ label, children }: { label: string; children: React.ReactNode }) {
  return <div><dt>{label}</dt><dd>{children}</dd></div>;
}

export function DealSheet({ deal, onScopeRequest, requestDisabled }: {
  deal?: Deal | null;
  onScopeRequest?: () => void;
  requestDisabled?: boolean;
}) {
  const alternative = deal?.quote && !deal.policy_stale ? deal.scope_alternative : null;
  const scope = alternative?.offer_terms;
  const terms = deal?.quote?.offer_terms ?? deal?.terms;
  return <aside aria-label="Deal sheet" className="deal-sheet">
    <h2>Deal sheet</h2>
    {!deal || !terms ? <p>Terms will appear as the conversation develops.</p> : <div aria-live="polite">
      <p className="deal-status">{deal.policy_stale ? "Creator settings changed. A new offer is required." : statusNames[deal.status] ?? deal.status}</p>
      {deal.quote && <p className="deal-total">{usd(deal.quote.total)}</p>}
      <dl>
        <Term label="Brand offer">{deal.brand.product_only ? "Product only" : deal.brand.latest_amount ? usd(deal.brand.latest_amount) : "Pending"}</Term>
        {terms.deliverables.length > 0 && <Term label="Deliverables">
          <ul>{terms.deliverables.map((line) => <li key={line.code}>{line.quantity} × {deliverableNames[line.code] ?? line.code}</li>)}</ul>
        </Term>}
        {terms.publication_date && <Term label="Publication">{terms.publication_date}</Term>}
        {terms.content_language && <Term label="Content language">{terms.content_language === "es" ? "Spanish" : "English"}</Term>}
        {terms.category && <Term label="Category">{terms.category.replaceAll("_", " ")}</Term>}
        <Term label="Paid usage">
          {terms.paid_usage_days
            ? `${terms.paid_usage_days} days · ${terms.usage_territory ?? "territory pending"} · ${terms.usage_channel ?? "channel pending"}`
            : terms.paid_usage_days === 0 || deal.defaults.includes("paid_usage_days") ? "Organic only" : "Pending"}
          {deal.quote && deal.quote.paid_usage !== "0.00" && <span className="deal-fee">{usd(deal.quote.paid_usage)}</span>}
        </Term>
        <Term label="Exclusivity">
          {terms.exclusivity_days ? `${terms.exclusivity_days} days` : terms.exclusivity_days === 0 || deal.defaults.includes("exclusivity_days") ? "None" : "Pending"}
          {deal.quote && deal.quote.exclusivity !== "0.00" && <span className="deal-fee">{usd(deal.quote.exclusivity)}</span>}
        </Term>
        <Term label="Payment">
          {terms.payment_days !== null && terms.payment_days !== undefined ? `Net ${terms.payment_days}` : deal.defaults.includes("payment_days") ? "Net 30" : "Pending"}
        </Term>
        {deal.quote && <Term label="Content subtotal">{usd(deal.quote.content_subtotal)}</Term>}
        {deal.quote?.bundle_discount_percentage && deal.quote.bundle_discount_percentage !== "0" &&
          <Term label="Bundle discount">{deal.quote.bundle_discount_percentage}%</Term>}
        {deal.quote?.brand_offer_adjustment && <Term label="Brand offer premium">{usd(deal.quote.brand_offer_adjustment)}</Term>}
        {deal.quote?.approval_adjustment && deal.quote.approval_adjustment !== "0.00" &&
          <Term label="Creator adjustment">{usd(deal.quote.approval_adjustment)}</Term>}
      </dl>
      {deal.defaults.length > 0 && <p className="deal-footnote">Unspecified rights and payment terms are proposed defaults.</p>}
      {deal.valid_until && <p className="deal-footnote">Valid until {new Date(deal.valid_until).toLocaleString()}.</p>}
      {alternative && scope && <section aria-label="Alternative scope" className="scope-alternative">
        <h3>Alternative scope</h3>
        <strong>{usd(alternative.total)}</strong>
        <ul>{scope.deliverables.map((line) => <li key={line.code}>
          {line.quantity} × {deliverableNames[line.code] ?? line.code}
        </li>)}</ul>
        <p>{scope.paid_usage_days
          ? `${scope.paid_usage_days} days of ${scope.usage_channel === "whitelisted" ? "whitelisting" : "paid usage"} · ${scope.usage_territory}`
          : "Organic use only"}</p>
        <p>{scope.exclusivity_days ? `${scope.exclusivity_days} days of exclusivity` : "No exclusivity"}</p>
        {onScopeRequest
          ? <button type="button" className="secondary" disabled={requestDisabled} onClick={onScopeRequest}>Request this scope</button>
          : <p className="deal-footnote">Send the revised scope in chat for a new offer.</p>}
      </section>}
      <ScopeComparison comparison={deal.comparison} />
    </div>}
  </aside>;
}
