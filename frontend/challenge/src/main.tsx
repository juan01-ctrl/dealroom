import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { AgreementSummary } from "./agreement-summary";
import { DealSheet } from "./deal-sheet";
import { usd } from "./terms-display";
import { ApprovalQueue } from "./approval-queue";
import { CreatorSettings } from "./creator-settings";
import { CreatorActivity, CreatorOutcomes } from "./creator-views";
import { api, ApiError, type NegotiationApi } from "./api";
import { applyFrame, type Creator, type Snapshot } from "./chat-state";
import "./styles.css";

function messageOf(error: unknown) {
  return error instanceof Error ? error.message : "The request could not be completed.";
}

type Inbox = Awaited<ReturnType<NegotiationApi["inbox"]>>;
const sections = ["Inbox", "Settings", "Outcomes", "Activity"] as const;
const states: Record<string, string> = { queued: "Queued", running: "Thinking", waiting: "Needs a decision", done: "Replied", failed: "Needs attention", quoted: "Offer sent", clarifying: "Clarifying", declined: "Declined", withdrawn: "Withdrawn", filtered: "Filtered", closed: "Closed" };

function App({ client }: { client: NegotiationApi }) {
  const [creators, setCreators] = useState<Creator[]>([]);
  const [load, setLoad] = useState(0);
  const [loadingCreators, setLoadingCreators] = useState(true);
  const [role, setRole] = useState("brand");
  const [creator, setCreator] = useState("");
  const [brand, setBrand] = useState("");
  const [message, setMessage] = useState("");
  const [chat, setChat] = useState<Snapshot | null>(null);
  const [filtered, setFiltered] = useState(false);
  const [section, setSection] = useState<(typeof sections)[number]>("Inbox");
  const [creatorViewing, setCreatorViewing] = useState(false);
  const [inbox, setInbox] = useState<Inbox | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [reconnecting, setReconnecting] = useState(false);
  const pendingWrite = useRef<{ fingerprint: string; key: string }>();
  const requestId = useRef(0);
  const stream = useRef<Snapshot | null>(null);

  useEffect(() => {
    let active = true;
    client.creators().then((people) => {
      if (!active) return;
      setCreators(people);
      setCreator((previous) => previous || people[0]?.id || "");
    }).catch((failure) => {
      if (active) setError(messageOf(failure));
    }).finally(() => {
      if (active) setLoadingCreators(false);
    });
    return () => { active = false; };
  }, [client, load]);

  useEffect(() => {
    let active = true;
    if (role !== "brand" && section === "Inbox") client.inbox(role, filtered).then((rows) => {
      if (active) setInbox(rows);
    }).catch((failure) => {
      if (active) setError(messageOf(failure));
    });
    return () => { active = false; };
  }, [client, load, role, filtered, section]);

  useEffect(() => {
    const saved = new URLSearchParams(location.search).get("conversation");
    if (!saved) return;
    let active = true;
    const id = ++requestId.current;
    client.snapshot(saved).then((snapshot) => {
      if (active && requestId.current === id) setChat(snapshot);
    }).catch((failure) => {
      if (active && requestId.current === id) setError(messageOf(failure));
    });
    return () => { active = false; };
  }, [client, load]);

  const action = chat?.pending_action_id;
  const previousAgreement = !!(chat?.agreement && chat.current_agreement_id
    && chat.agreement.id !== chat.current_agreement_id);
  const ended = !!chat?.active_amendment_conversation_id || previousAgreement || chat?.deal?.status === "declined" || chat?.deal?.status === "withdrawn";
  const chatId = chat?.id;
  const subscription = action || (chat?.waiting_for_creator ? "waiting" : null);
  stream.current = chat;
  useEffect(() => {
    if (!stream.current || !chatId || !subscription) return;
    return client.watch(stream.current, (frame) => {
      setChat((current) => current?.id === chatId ? applyFrame(current, frame) : current);
    }, setReconnecting);
  }, [subscription, chatId, client]);

  const approvalDeadline = chat?.waiting_for_creator ? chat.approval_expires_at : null;
  useEffect(() => {
    if (!chatId || !approvalDeadline) return;
    const deadline = Date.parse(approvalDeadline);
    if (!Number.isFinite(deadline)) return;
    const timer = window.setTimeout(() => {
      setChat((current) => current?.id === chatId && current.waiting_for_creator
        && current.approval_expires_at === approvalDeadline
        ? { ...current, waiting_for_creator: false, approval_expired: true, firm_offer_available: false }
        : current);
    }, Math.max(0, deadline - Date.now()));
    return () => window.clearTimeout(timer);
  }, [chatId, approvalDeadline]);

  function open(snapshot: Snapshot) {
    setChat(snapshot);
    const url = new URL(location.href);
    url.searchParams.set("conversation", snapshot.id);
    history.replaceState(null, "", url);
  }

  async function write(operation: (key: string) => Promise<{ conversation_id: string }>, fingerprint: string, refreshOnConflict?: string) {
    if (busy) return;
    setBusy(true);
    setError("");
    const id = ++requestId.current;
    if (pendingWrite.current?.fingerprint !== fingerprint) {
      pendingWrite.current = { fingerprint, key: crypto.randomUUID() };
    }
    try {
      const result = await operation(pendingWrite.current.key);
      const snapshot = await client.snapshot(result.conversation_id);
      pendingWrite.current = undefined;
      if (requestId.current === id) {
        setMessage("");
        open(snapshot);
      }
    } catch (failure) {
      if (refreshOnConflict && failure instanceof ApiError && failure.status === 409 && requestId.current === id) {
        pendingWrite.current = undefined;
        const latest = await client.snapshot(refreshOnConflict).catch(() => null);
        if (latest && requestId.current === id) open(latest);
      }
      if (requestId.current === id) setError(messageOf(failure));
    } finally {
      if (requestId.current === id) setBusy(false);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    const text = message.trim();
    if (!text || action || ended) return;
    if (chat) {
      void write((key) => client.reply(chat.id, text, key), JSON.stringify([chat.id, text]));
    } else if (creator && brand.trim()) {
      const outreach = { creator_id: creator, brand_name: brand.trim(), message: text };
      void write((key) => client.start(outreach, key), JSON.stringify(outreach));
    }
  }

  function changeRole(next: string) {
    ++requestId.current;
    setRole(next);
    setSection("Inbox");
    setBusy(false);
    setCreatorViewing(false);
    setFiltered(false);
    setInbox(null);
    setError("");
  }

  async function viewConversation(id: string) {
    const read = ++requestId.current;
    setError("");
    try {
      const snapshot = await client.snapshot(id);
      if (requestId.current === read && (role === "brand" || snapshot.creator_id === role)) {
        open(snapshot);
        setCreatorViewing(role !== "brand");
      }
    } catch (failure) {
      if (requestId.current === read) setError(messageOf(failure));
    }
  }

  function newChat() {
    ++requestId.current;
    setChat(null);
    setMessage("");
    setBrand("");
    setError("");
    setReconnecting(false);
    history.replaceState(null, "", location.pathname);
  }

  let content: ReactNode;
  if (role !== "brand" && !creatorViewing && section === "Settings") {
    content = <CreatorSettings key={role} client={client} creator={role} />;
  } else if (role !== "brand" && !creatorViewing && section === "Outcomes") {
    content = <CreatorOutcomes key={role} client={client} creator={role} onOpen={viewConversation} />;
  } else if (role !== "brand" && !creatorViewing && section === "Activity") {
    content = <CreatorActivity key={role} client={client} creator={role} onOpen={viewConversation} />;
  } else if (role !== "brand" && !creatorViewing) {
    content = <>
      <h1>Creator inbox</h1>
      <ApprovalQueue key={role} client={client} creator={role} onOpen={viewConversation} />
      <div className="inbox-tabs" aria-label="Inbox filter">
        <button className="secondary" type="button" aria-pressed={!filtered} onClick={() => {
          if (filtered) { setInbox(null); setFiltered(false); }
        }}>Active</button>
        <button className="secondary" type="button" aria-pressed={filtered} onClick={() => {
          if (!filtered) { setInbox(null); setFiltered(true); }
        }}>Filtered</button>
      </div>
      {!inbox && !error && <p role="status">Loading inbox…</p>}
      {inbox?.length === 0 && <p>{filtered ? "No filtered conversations." : "No brand conversations yet."}</p>}
      <ul className="inbox">
        {inbox?.map((item) => <li key={item.id}><span><button className="inbox-link" type="button" onClick={() => void viewConversation(item.id)}>{item.brand_name}</button>{item.amount && <small> · {usd(item.amount)}</small>}{item.product_only && <small> · Product only</small>}</span><small>{states[item.state] ?? item.state}</small></li>)}
      </ul>
    </>;
  } else if (chat) {
    const creatorName = creators.find((person) => person.id === chat.creator_id)?.name ?? "creator";
    content = <>
      <div className="chat-heading" id="conversation-top" tabIndex={-1}>
        <div className="chat-identity">
          <span className="avatar brand-avatar" aria-hidden="true">{chat.brand_name.trim().slice(0, 1).toUpperCase()}</span>
          <div>
            <h1>{chat.brand_name}</h1>
            <p>To {creatorName}</p>
          </div>
        </div>
        <div className="chat-actions">
          <a className="mobile-terms secondary-link" href="#conversation-terms">{chat.agreement ? "Agreement" : "Deal sheet"}</a>
          {creatorViewing
            ? <button className="secondary" type="button" onClick={() => setCreatorViewing(false)}>{section === "Inbox" ? "Back to inbox" : `Back to ${section.toLowerCase()}`}</button>
            : <button className="secondary" type="button" disabled={busy} onClick={newChat}>New chat</button>}
        </div>
      </div>
      <div className="chat-body">
        {chat.parent_agreement && <div className="notice">
          <span>Amendment to a recorded agreement</span>
          <button className="secondary" type="button" onClick={() => void viewConversation(chat.parent_agreement!.conversation_id)}>
            {chat.parent_agreement.parent_agreement_id ? "Open previous agreement" : "Open original agreement"}
          </button>
        </div>}
        {previousAgreement && !!chat.current_agreement_conversation_id && <div className="notice">
          <span>This agreement has a newer recorded revision.</span>
          <button className="secondary" type="button" onClick={() => void viewConversation(chat.current_agreement_conversation_id!)}>
            Open current agreement
          </button>
        </div>}
        {chat.active_amendment_conversation_id && <div className="notice">
          <span>An amendment is open.</span>
          <button className="secondary" type="button" onClick={() => void viewConversation(chat.active_amendment_conversation_id!)}>
            Continue amendment
          </button>
        </div>}
        <ol className="messages" aria-label="Conversation">
          {chat.messages.map((item) => item.kind === "activity"
            ? <li key={item.id} className="activity">{item.text}</li>
            : <li key={item.id} className={item.role}>
              {item.role === "agent" && <span className="avatar agent-avatar" aria-hidden="true"><span className="message-mark" /></span>}
              <div className="message-content">
                <span className="message-author">{item.role === "brand" ? "Brand" : "Talent agent"}</span>
                <p>{item.text}</p>
              </div>
            </li>)}
        </ol>
        {!action && chat.waiting_for_creator && <p className="chat-status" role="status">Waiting for creator review.</p>}
        {!action && chat.approval_expired && <p className="chat-status" role="status">Creator review expired. Send a message to request a fresh offer.</p>}
        {action && <p className="chat-status" role="status">{reconnecting ? "Reconnecting…" : "Thinking…"}</p>}
        {role === "brand" && chat.failed_action_id && <div className="notice">
          <span>Reply couldn’t be generated.</span>
          <button type="button" className="secondary" disabled={busy} onClick={() => {
            const id = chat.failed_action_id;
            if (id) void write((key) => client.retry(chat.id, id, key), JSON.stringify([chat.id, id]));
          }}>Retry reply</button>
        </div>}
        {role === "brand" && !action && !ended && !chat.agreement && (chat.confirmable || chat.firm_offer_available) && <div className="confirmation-controls">
          {chat.confirmable && <button type="button" disabled={busy || !!message.trim()} onClick={() => {
            const offer = chat.deal?.offer_id;
            if (offer) void write((key) => client.confirm(chat.id, offer, key), JSON.stringify([chat.id, "confirm", offer]));
          }}>Confirm terms</button>}
          {chat.firm_offer_available && <button type="button" className="secondary" disabled={busy || !!message.trim()} onClick={() => {
            const revision = chat.deal?.revision_id;
            if (revision) void write((key) => client.firmOffer(chat.id, revision, key), JSON.stringify([chat.id, "firm", revision]));
          }}>Send firm offer</button>}
        </div>}
      </div>
      {role === "brand" && !ended && <form className="composer" onSubmit={submit}>
        <label>{chat.agreement ? "Proposed change" : "Message"}
          <textarea value={message} maxLength={4000} onChange={(event) => setMessage(event.target.value)} rows={2}
            placeholder={chat.agreement ? "Describe what you’d like to change…" : "Write a message…"} required />
        </label>
        <button disabled={busy || !!action || !message.trim()}>{chat.agreement ? "Request amendment" : "Send message"}</button>
      </form>}
    </>;
  } else {
    content = <>
      <div className="start-heading">
        <span className="avatar agent-avatar" aria-hidden="true"><span className="message-mark" /></span>
        <h1>Start a conversation</h1>
        <p>Write to a creator’s talent agent about a brand collaboration.</p>
      </div>
      {!creators.length && !error && <p role="status">{loadingCreators ? "Loading creators…" : "No creators available."}</p>}
      <form className="start-form" onSubmit={submit}>
        <div className="start-fields">
          <label>Creator<select value={creator} onChange={(event) => setCreator(event.target.value)} required>
            <option value="" disabled>Select a creator</option>
            {creators.map((person) => <option key={person.id} value={person.id}>{person.name}</option>)}
          </select></label>
          <label>Brand name<input value={brand} onChange={(event) => setBrand(event.target.value)} maxLength={100} required /></label>
        </div>
        <label>Outreach<textarea value={message} onChange={(event) => setMessage(event.target.value)} maxLength={4000}
          placeholder="Share what you have in mind, including deliverables, timing, and budget." required /></label>
        <button disabled={busy || !creator || !brand.trim() || !message.trim()}>Start conversation</button>
      </form>
    </>;
  }

  const showSheet = chat && (role === "brand" || creatorViewing);
  const workspaceMode = showSheet ? "workspace-chat" : role === "brand" ? "workspace-start" : "workspace-creator";
  return <div className={`workspace ${workspaceMode}`}>
    <header className="app-header">
      <div className="app-identity">
        <span className="app-mark" aria-hidden="true"><span className="message-mark" /></span>
        <strong>Dealroom</strong>
        <span className="workspace-context">{role === "brand" ? "Brand workspace" : "Creator workspace"}</span>
      </div>
      <label>View as<select value={role} onChange={(event) => changeRole(event.target.value)}>
        <option value="brand">Brand</option>
        {creators.map((person) => <option key={person.id} value={person.id}>{person.name}</option>)}
      </select></label>
    </header>
    <div className="workspace-grid">
      <main>
        {role !== "brand" && !creatorViewing && <nav aria-label="Creator workspace" className="inbox-tabs workspace-nav">
          {sections.map((name) => <button key={name} type="button" className="secondary" aria-pressed={section === name}
            onClick={() => {
              if (section === name) return;
              ++requestId.current;
              setError("");
              setSection(name);
            }}>{name}</button>)}
        </nav>}
        {error && <div className="notice" role="alert"><span>{error}</span><button className="secondary" onClick={() => {
          setError("");
          setLoadingCreators(true);
          setLoad((current) => current + 1);
        }}>Refresh</button></div>}
        {content}
      </main>
      {showSheet && <div className="terms-panel" id="conversation-terms" tabIndex={-1}>
        <a className="mobile-terms secondary-link" href="#conversation-top">Back to conversation</a>
        {chat.agreement ? <AgreementSummary agreement={chat.agreement} /> : <DealSheet
          deal={chat.deal}
          requestDisabled={busy || !!message.trim()}
          onScopeRequest={role === "brand" && chat.confirmable && !ended && !action && chat.deal?.offer_id
            ? () => {
              const offer = chat.deal?.offer_id;
              if (offer) void write(
                (key) => client.requestScope(chat.id, offer, key),
                JSON.stringify([chat.id, "scope-alternative", offer]),
                chat.id,
              );
            } : undefined}
        />}
      </div>}
    </div>
  </div>;
}
const root = document.getElementById("root");
if (root) createRoot(root).render(<App client={api} />);
