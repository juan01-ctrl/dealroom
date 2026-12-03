import { useEffect, useState, type ReactNode } from "react";
import type { Activity, NegotiationApi } from "./api";
import { ScopeComparison } from "./scope-comparison";
import { usd } from "./terms-display";

export function requestError(error: unknown) {
  return error instanceof Error ? error.message : "The request could not be completed.";
}

export function CreatorData<T>({ creator, fetchData, label, children }: {
  creator: string; fetchData: (creator: string) => Promise<T>; label: string;
  children: (data: T, reload: () => void) => ReactNode;
}) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const reload = () => {
    setData(undefined);
    setError("");
    setAttempt((current) => current + 1);
  };
  useEffect(() => {
    let active = true;
    fetchData(creator).then((value) => {
      if (active) setData(value);
    }).catch((failure) => {
      if (active) setError(requestError(failure));
    });
    return () => { active = false; };
  }, [creator, fetchData, attempt]);
  if (error) return <div className="notice" role="alert">{error}<button className="secondary" onClick={reload}>Retry</button></div>;
  if (data === undefined) return <p role="status">Loading {label}…</p>;
  return children(data, reload);
}

type ViewProps = { client: NegotiationApi; creator: string; onOpen: (id: string) => void };

export function CreatorOutcomes({ client, creator, onOpen }: ViewProps) {
  return <>
    <h1>Deal outcomes</h1>
    <CreatorData creator={creator} fetchData={client.outcomes} label="outcomes">
      {({ summary, deals }) => deals.length === 0 ? <p>No closed agreements yet.</p> : <>
        <dl className="outcome-metrics">
          <div><dt>Contracted cash</dt><dd>{usd(summary.contracted_cash)}</dd></div>
          <div><dt>Weighted same-scope ratio</dt><dd>{summary.weighted_ratio ? `${summary.weighted_ratio}×` : "—"}</dd>
            <small>{summary.comparable_count} comparable · <span>{summary.excluded_count} excluded</span></small></div>
        </dl>
        <ul className="outcome-list">
          {deals.map((deal) => <li key={deal.id}>
            <div className="workspace-actions">
              <button className="inbox-link" type="button" onClick={() => onOpen(deal.conversation_id)}>{deal.brand_name}</button>
              <strong>{deal.terms?.noncash_description ? "Product only" : usd(deal.amount)}</strong>
            </div>
            <ScopeComparison comparison={deal.comparison} />
          </li>)}
        </ul>
      </>}
    </CreatorData>
  </>;
}

const activityNames: Record<Activity["type"], string> = {
  filtered: "Filtered", countered: "Countered", escalated: "Escalated", closed: "Closed",
};

export function CreatorActivity({ client, creator, onOpen }: ViewProps) {
  return <>
    <h1>Activity</h1>
    <CreatorData creator={creator} fetchData={client.activity} label="activity">
      {(rows) => rows.length === 0 ? <p>No negotiation activity yet.</p> : <ul className="inbox">
        {rows.map((item) => <li key={item.id}>
          <span><strong>{activityNames[item.type]}</strong> · <button className="inbox-link" type="button"
            onClick={() => onOpen(item.conversation_id)}>{item.brand_name}</button></span>
          {item.created_at && <small><time dateTime={item.created_at}>{new Date(item.created_at).toLocaleString()}</time></small>}
        </li>)}
      </ul>}
    </CreatorData>
  </>;
}
