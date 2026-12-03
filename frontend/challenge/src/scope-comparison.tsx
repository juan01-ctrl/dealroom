import type { Comparison, ScopeValue } from "./chat-state";
import { deliverableNames, usd } from "./terms-display";

const fields: Record<string, string> = {
  deliverables: "Deliverables", publication_date: "Publication date", category: "Category",
  content_language: "Content language", paid_usage_days: "Paid usage", usage_channel: "Usage channel",
  usage_territory: "Usage territory", exclusivity_days: "Exclusivity", payment_days: "Payment terms",
};

const statuses: Record<Comparison["status"], string> = {
  comparable: "Same scope",
  changed_scope: "Scope changed",
  unknown_scope: "Opening scope incomplete",
  missing_baseline: "No recorded opening cash offer",
  pending: "Current cash offer pending",
  product_only: "Product only",
};

function display(field: string, value: ScopeValue) {
  if (value === null) return "Unknown";
  if (Array.isArray(value)) return value.map(({ code, quantity }) => `${quantity} × ${deliverableNames[code] ?? code}`).join(", ");
  if (value === "not_applicable") return "None";
  if (field === "content_language") return value === "es" ? "Spanish" : "English";
  if (field === "payment_days") return `Net ${value}`;
  if (field === "paid_usage_days" && value === 0) return "Organic only";
  if (field === "exclusivity_days" && value === 0) return "None";
  if (typeof value === "number") return `${value} days`;
  return value.replaceAll("_", " ");
}

export function ScopeComparison({ comparison }: { comparison?: Comparison | null }) {
  if (!comparison) return null;
  const { status, first_amount, current_amount, delta, ratio, changes, unknown_fields } = comparison;
  return <details className="scope-comparison">
    <summary>Compare scope and price</summary>
    <p className="comparison-status">{statuses[status]}</p>
    {first_amount && <p>Brand’s first offer · {usd(first_amount)}</p>}
    {current_amount && status !== "product_only" && <p>Current deal · {usd(current_amount)}</p>}
    {delta !== null && ratio !== null && <p className="comparison-cash">
      <strong>{delta.startsWith("-") ? "−" : "+"}{usd(delta.replace(/^-/, ""))}</strong>
      <span>{ratio}× cash</span>
    </p>}
    {changes.length > 0 && <dl>{changes.map(({ field, before, after }) => <div key={field}>
      <dt>{fields[field] ?? field}</dt><dd>{display(field, before)} → {display(field, after)}</dd>
    </div>)}</dl>}
    {unknown_fields.length > 0 && <p>Unknown scope · {unknown_fields.map((field) => fields[field] ?? field).join(", ")}</p>}
    {(status === "changed_scope" || status === "unknown_scope") && <p>Excluded from the same-scope ratio.</p>}
  </details>;
}
