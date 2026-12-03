export type Creator = { id: string; name: string };
type MessageKind = "message" | "holding" | "activity";
export type Message = { id: number; role: "brand" | "agent"; text: string; kind?: MessageKind };

export type DealTerms = {
  deliverables: { code: string; quantity: number }[];
  publication_date: string | null;
  category: string | null;
  content_language: "en" | "es" | null;
  paid_usage_days: number | null;
  usage_territory?: string | null;
  usage_channel?: string | null;
  exclusivity_days: number | null;
  payment_days: number | null;
  noncash_description?: string | null;
};
export type ScopeValue = string | number | DealTerms["deliverables"] | null;
export type Comparison = {
  status: "comparable" | "changed_scope" | "unknown_scope" | "missing_baseline" | "pending" | "product_only";
  first_amount: string | null;
  current_amount: string | null;
  delta: string | null;
  ratio: string | null;
  changes: { field: string; before: ScopeValue; after: ScopeValue }[];
  unknown_fields: string[];
};

export type Deal = {
  policy_stale?: boolean;
  comparison?: Comparison | null;
  status: string;
  offer_id?: string | null;
  revision_id?: string | null;
  unresolved?: string[];
  stage: number;
  terms: DealTerms;
  brand: { first_amount: string | null; latest_amount: string | null; product_only: boolean };
  quote: {
    total: string;
    content_subtotal: string;
    paid_usage: string;
    exclusivity: string;
    bundle_discount_percentage?: string;
    approval_adjustment?: string;
    brand_offer_adjustment?: string;
    offer_terms?: DealTerms | null;
  } | null;
  scope_alternative?: { total: string; offer_terms?: DealTerms | null } | null;
  defaults: string[];
  valid_until: string | null;
};

export type Agreement = {
  comparison?: Comparison | null;
  id: string;
  conversation_id: string;
  lineage_id: string;
  parent_agreement_id: string | null;
  terms: DealTerms;
  amount: string;
  currency: "USD";
  created_at: string;
};
export type Snapshot = {
  id: string;
  creator_id: string;
  brand_name: string;
  messages: Message[];
  last_event_id: number;
  pending_action_id: string | null;
  failed_action_id: string | null;
  waiting_for_creator?: boolean;
  approval_expires_at?: string | null;
  approval_expired?: boolean;
  deal?: Deal | null;
  agreement?: Agreement | null;
  parent_agreement?: Agreement | null;
  current_agreement_id?: string | null;
  current_agreement_conversation_id?: string | null;
  active_amendment_conversation_id?: string | null;
  confirmable?: boolean;
  firm_offer_available?: boolean;
};

export type Frame = { id: number; action_id: string } & (
  | { type: "reply.delta"; data: { message_id: number; offset: number; text: string; kind?: MessageKind } }
  | { type: "agreement.closed"; data: { agreement: Agreement } }
  | { type: "deal.updated"; data: Deal }
  | { type: "reply.done"; data: { message_id: number } }
  | { type: "approval.waiting"; data: { expires_at?: string } }
  | { type: "thinking" | "failed"; data: Record<string, never> }
);

export function applyFrame(state: Snapshot, frame: Frame): Snapshot {
  if (frame.id <= state.last_event_id) return state;
  const next = { ...state, last_event_id: frame.id };
  if (frame.type === "deal.updated") {
    const deal = frame.data;
    next.deal = deal;
    next.confirmable = deal.status === "quoted" && !!deal.offer_id;
    next.firm_offer_available = (next.confirmable || deal.status === "awaiting_review")
      && !!deal.revision_id && !!(deal.brand.latest_amount || deal.brand.product_only)
      && !deal.defaults.length && !deal.unresolved?.length;
  }
  if (frame.type === "agreement.closed") {
    next.agreement = frame.data.agreement;
    next.current_agreement_id = frame.data.agreement.id;
    next.current_agreement_conversation_id = frame.data.agreement.conversation_id;
    next.waiting_for_creator = false;
    next.approval_expires_at = null;
    next.approval_expired = false;
    next.confirmable = false;
    next.firm_offer_available = false;
  }
  if (frame.type === "reply.delta") {
    const { message_id, text, kind } = frame.data;
    const current = state.messages.find((message) => message.id === message_id);
    next.messages = current
      ? state.messages.map((message) => message.id === message_id
        ? { ...message, text: message.text + text }
        : message)
      : [...state.messages, { id: message_id, role: "agent", text, kind }];
  }
  if (frame.type === "thinking") {
    next.pending_action_id = frame.action_id;
    next.failed_action_id = null;
    next.waiting_for_creator = false;
    next.approval_expires_at = null;
    next.approval_expired = false;
    next.confirmable = false;
    next.firm_offer_available = false;
  }
  if (frame.type === "approval.waiting") {
    next.waiting_for_creator = true;
    next.approval_expires_at = frame.data.expires_at;
    next.approval_expired = false;
  }
  if (frame.action_id === state.pending_action_id) {
    if (frame.type === "failed") next.failed_action_id = frame.action_id;
    if (frame.type === "reply.done" || frame.type === "failed") next.pending_action_id = null;
  }
  return next;
}
