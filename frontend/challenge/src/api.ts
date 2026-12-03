import type { Agreement, Creator, DealTerms, Frame, Snapshot } from "./chat-state";

type Action = { conversation_id: string; action_id: string };
type InboxItem = {
  id: string; brand_name: string; state: string;
  amount?: string | null; product_only?: boolean; score?: number;
};
type Outreach = { creator_id: string; brand_name: string; message: string };

export type ApprovalChoice = "approve" | "reject" | "instruct";
export type Approval = {
  id: string;
  revision: number;
  conversation_id: string;
  brand_name: string;
  candidate: { amount: string; terms: DealTerms } | {
    publication_date: string;
    content_language: "es" | "en";
    category: string;
    product: string;
    amount: string;
    payment_days: number;
    organic_only: true;
    no_exclusivity: true;
  };
  source: string;
  reasons: string[];
  created_at?: string;
  expires_at: string;
  action: "offer" | "close";
  guidance_prompt: string | null;
};

type RightsPolicy = { percentage: number; maximum_days: number };

export type Settings = {
  rates: Record<string, [string, string]>;
  paid_usage: RightsPolicy;
  exclusivity: RightsPolicy;
  bundle: { minimum_units: number; maximum_discount_percentage: number } | null;
  maximum_net_days: number;
  content_languages: ("en" | "es")[];
  blocked_categories: string[];
  needs_approval: string[];
  minimum_lead_days: number;
  voice: { tone: "warm" | "direct"; length: "concise" | "standard"; emoji: boolean; note: string };
};
export type SettingsView = {
  creator_id: string;
  version: number;
  settings: Settings;
  blocked_category_options: string[];
  approval_options: string[];
};
export type Outcomes = {
  deals: (Agreement & { brand_name: string })[];
  summary: { contracted_cash: string; comparable_count: number; excluded_count: number; weighted_ratio: string | null };
};
export type Activity = {
  id: number;
  type: "filtered" | "countered" | "escalated" | "closed";
  conversation_id: string;
  brand_name: string;
  created_at: string | null;
};

export type NegotiationApi = {
  creators: () => Promise<Creator[]>;
  inbox: (creator: string, filtered?: boolean) => Promise<InboxItem[]>;
  approvals: (creator: string) => Promise<Approval[]>;
  settings: (creator: string) => Promise<SettingsView>;
  saveSettings: (creator: string, version: number, settings: Settings) => Promise<SettingsView>;
  outcomes: (creator: string) => Promise<Outcomes>;
  activity: (creator: string) => Promise<Activity[]>;
  decide: (creator: string, approval: Approval, action: ApprovalChoice, key: string, instruction?: string) => Promise<Action>;
  snapshot: (id: string) => Promise<Snapshot>;
  start: (outreach: Outreach, key: string) => Promise<Action>;
  reply: (id: string, message: string, key: string) => Promise<Action>;
  retry: (id: string, action: string, key: string) => Promise<Action>;
  confirm: (id: string, offer: string, key: string) => Promise<Action>;
  requestScope: (id: string, offer: string, key: string) => Promise<Action>;
  firmOffer: (id: string, revision: string, key: string) => Promise<Action>;
  watch: (snapshot: Snapshot, publish: (event: Frame) => void, reconnecting: (value: boolean) => void) => () => void;
};

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

async function request<T>(path: string, body?: object, key?: string, actor?: string, method = key ? "POST" : "GET"): Promise<T> {
  const headers = new Headers();
  if (body) headers.set("Content-Type", "application/json");
  if (key) headers.set("Idempotency-Key", key);
  if (actor) headers.set("X-Dealroom-Actor", actor);
  const response = await fetch("/api" + path, { method, headers, body: body ? JSON.stringify(body) : undefined });
  if (!response.ok) {
    const problem = await response.json().catch(() => null);
    throw new ApiError(problem?.error?.message ?? `Request failed (${response.status}).`, response.status);
  }
  return response.json() as Promise<T>;
}

export const api: NegotiationApi = {
  creators: () => request("/creators"),
  inbox: (creator, filtered) => request(`/creators/${creator}/inbox?filtered=${!!filtered}`),
  approvals: (creator) => request(`/creators/${creator}/approvals`, undefined, undefined, creator),
  settings: (creator) => request(`/creators/${creator}/settings`, undefined, undefined, creator),
  saveSettings: (creator, version, settings) =>
    request(`/creators/${creator}/settings`, { version, settings }, undefined, creator, "PUT"),
  outcomes: (creator) => request(`/creators/${creator}/outcomes`, undefined, undefined, creator),
  activity: (creator) => request(`/creators/${creator}/activity`, undefined, undefined, creator),
  decide: (creator, approval, action, key, instruction) => request(
    `/creators/${creator}/approvals/${approval.id}/decision`, { action, revision: approval.revision, instruction }, key, creator,
  ),
  snapshot: (id) => request(`/conversations/${id}`),
  start: (outreach, key) => request("/conversations", outreach, key),
  reply: (id, message, key) => request(`/conversations/${id}/messages`, { message }, key),
  confirm: (id, offer, key) => request(`/conversations/${id}/confirm`, { offer_id: offer }, key, "brand"),
  requestScope: (id, offer, key) => request(`/conversations/${id}/scope-alternative`, { offer_id: offer }, key, "brand"),
  firmOffer: (id, revision, key) => request(`/conversations/${id}/firm-offer`, { revision_id: revision }, key, "brand"),
  retry: (id, action, key) => request(`/conversations/${id}/actions/${action}/retry`, undefined, key),
  watch: (snapshot, publish, reconnecting) => {
    const target = snapshot.pending_action_id;
    const query = new URLSearchParams({ after: String(snapshot.last_event_id) });
    if (target) query.set("action_id", target);
    const source = new EventSource(`/api/conversations/${snapshot.id}/events?${query}`);
    source.onopen = () => reconnecting(false);
    source.onerror = () => reconnecting(true);
    source.onmessage = (message) => {
      const frame = JSON.parse(message.data) as Frame;
      publish(frame);
      if (frame.action_id === target && (frame.type === "reply.done" || frame.type === "failed")) {
        source.close();
        reconnecting(false);
      }
    };
    return () => source.close();
  },
};
