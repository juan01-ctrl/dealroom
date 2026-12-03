import { useState, type FormEvent } from "react";
import type { NegotiationApi, Settings, SettingsView } from "./api";
import { CreatorData, requestError } from "./creator-views";
import { deliverableNames } from "./terms-display";

type Policy = Settings["paid_usage"];
const rightsLabels = { paid_usage: "Paid usage", exclusivity: "Exclusivity" } as const;
const approvalLabels: Record<string, string> = {
  youtube_dedicated_video: "Dedicated YouTube video", dietary_supplement: "Dietary supplements",
  product_only: "Product-only deals", short_lead_time: "Short lead time", english_content: "English content",
};
const languageLabels = { en: "English", es: "Spanish" };
const moneyPattern = "[0-9]{1,8}([.][0-9]{1,2})?";

function Count({ label, value, min = 0, max, onChange }: {
  label: string; value: number; min?: number; max: number; onChange: (value: number) => void;
}) {
  return <label>{label}<input type="number" required min={min} max={max} value={Number.isNaN(value) ? "" : value}
    onChange={(event) => onChange(event.currentTarget.valueAsNumber)} /></label>;
}

function Options<T extends string>({ choices, selected, label, onChange }: {
  choices: readonly T[]; selected: T[]; label: (choice: T) => string; onChange: (values: T[]) => void;
}) {
  return <div className="settings-grid">{choices.map((choice) => <label className="checkbox" key={choice}>
    <input type="checkbox" checked={selected.includes(choice)} onChange={(event) =>
      onChange(event.currentTarget.checked ? [...selected, choice] : selected.filter((value) => value !== choice))} />
    {label(choice)}
  </label>)}</div>;
}

function SettingsForm({ client, creator, initial, reload }: {
  client: NegotiationApi; creator: string; initial: SettingsView; reload: () => void;
}) {
  const [view, setView] = useState(initial);
  const [draft, setDraft] = useState(initial.settings);
  const [saving, setSaving] = useState(false);
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const change = <K extends keyof Settings>(key: K, value: Settings[K]) => {
    setDraft((current) => ({ ...current, [key]: value }));
    setStatus("");
  };

  async function save(event: FormEvent) {
    event.preventDefault();
    const validRates = Object.values(draft.rates).every(([listed, floor]) => Number(listed) > 0 && Number(floor) <= Number(listed));
    if (!validRates || !draft.content_languages.length) {
      setError("Each list price must be positive and at least its floor. Select at least one content language.");
      return;
    }
    setSaving(true);
    setError("");
    setStatus("");
    try {
      const updated = await client.saveSettings(creator, view.version, draft);
      setView(updated);
      setDraft(updated.settings);
      setStatus("Settings saved.");
    } catch (failure) {
      setError(requestError(failure));
    } finally {
      setSaving(false);
    }
  }

  const bundle = draft.bundle;
  const voice = draft.voice;
  return <form className="settings-form" onSubmit={save}>
    <fieldset disabled={saving} className="settings-content">
      <fieldset>
        <legend>Rate card</legend>
        {Object.entries(draft.rates).map(([code, [listed, floor]]) => {
          const name = deliverableNames[code] ?? code;
          return <div key={code} className="rate-row">
            <strong>{name}</strong>
            <label>List price (USD)<input aria-label={`${name} list price`} inputMode="decimal" pattern={moneyPattern} required value={listed}
              onChange={(event) => change("rates", { ...draft.rates, [code]: [event.currentTarget.value, floor] })} /></label>
            <label>Floor (USD)<input aria-label={`${name} floor`} inputMode="decimal" pattern={moneyPattern} required value={floor}
              onChange={(event) => change("rates", { ...draft.rates, [code]: [listed, event.currentTarget.value] })} /></label>
          </div>;
        })}
      </fieldset>
      <fieldset>
        <legend>Bundles</legend>
        <label className="checkbox"><input type="checkbox" checked={!!bundle} onChange={(event) =>
          change("bundle", event.currentTarget.checked ? { minimum_units: 2, maximum_discount_percentage: 0 } : null)} />
          Allow bundle discounts</label>
        {bundle && <div className="settings-grid">
          <Count label="Minimum units" value={bundle.minimum_units} min={2} max={20}
            onChange={(value) => change("bundle", { ...bundle, minimum_units: value })} />
          <Count label="Maximum discount (%)" value={bundle.maximum_discount_percentage} max={100}
            onChange={(value) => change("bundle", { ...bundle, maximum_discount_percentage: value })} />
        </div>}
      </fieldset>
      {Object.entries(rightsLabels).map(([key, label]) => {
        const name = key as keyof typeof rightsLabels;
        const rule: Policy = draft[name];
        return <fieldset key={key}>
          <legend>{label}</legend>
          <div className="settings-grid">
            <Count label="Surcharge (%)" value={rule.percentage} max={100} onChange={(value) => change(name, { ...rule, percentage: value })} />
            <Count label="Maximum days" value={rule.maximum_days} max={3650} onChange={(value) => change(name, { ...rule, maximum_days: value })} />
          </div>
        </fieldset>;
      })}
      <fieldset>
        <legend>Payment and lead time</legend>
        <div className="settings-grid">
          <Count label="Maximum payment term (days)" value={draft.maximum_net_days} max={365}
            onChange={(value) => change("maximum_net_days", value)} />
          <Count label="Minimum lead time (days)" value={draft.minimum_lead_days} max={365}
            onChange={(value) => change("minimum_lead_days", value)} />
        </div>
      </fieldset>
      <fieldset>
        <legend>Content languages</legend>
        <Options choices={["en", "es"] as const} selected={draft.content_languages} label={(code) => languageLabels[code]}
          onChange={(values) => change("content_languages", values)} />
      </fieldset>
      <fieldset>
        <legend>Blocked categories</legend>
        <Options choices={view.blocked_category_options} selected={draft.blocked_categories}
          label={(code) => code.replaceAll("_", " ")} onChange={(values) => change("blocked_categories", values)} />
      </fieldset>
      <fieldset>
        <legend>Creator approval required</legend>
        <Options choices={view.approval_options} selected={draft.needs_approval}
          label={(code) => approvalLabels[code] ?? code} onChange={(values) => change("needs_approval", [
            ...draft.needs_approval.filter((code) => !view.approval_options.includes(code)), ...values,
          ])} />
        <small>Product-only deals require approval. The payment, language, rights, and lead-time limits above also trigger review.</small>
      </fieldset>
      <fieldset>
        <legend>Agent voice</legend>
        <div className="settings-grid">
          <label>Tone<select value={voice.tone} onChange={(event) => change("voice", { ...voice, tone: event.currentTarget.value as Settings["voice"]["tone"] })}>
            <option value="warm">Warm</option><option value="direct">Direct</option>
          </select></label>
          <label>Reply length<select value={voice.length} onChange={(event) => change("voice", { ...voice, length: event.currentTarget.value as Settings["voice"]["length"] })}>
            <option value="standard">Standard</option><option value="concise">Concise</option>
          </select></label>
        </div>
        <label className="checkbox"><input type="checkbox" checked={voice.emoji}
          onChange={(event) => change("voice", { ...voice, emoji: event.currentTarget.checked })} />Allow an emoji</label>
        <label>Private voice note<textarea rows={2} maxLength={200} value={voice.note}
          onChange={(event) => change("voice", { ...voice, note: event.currentTarget.value })} /></label>
      </fieldset>
    </fieldset>
    <div className="workspace-actions">
      <button disabled={saving}>{saving ? "Saving…" : "Save settings"}</button>
      <small>Policy version {view.version}</small>
    </div>
    {status && <p role="status">{status}</p>}
    {error && <div className="notice" role="alert">{error}
      <button className="secondary" type="button" onClick={reload}>Reload settings</button>
    </div>}
  </form>;
}

export function CreatorSettings({ client, creator }: { client: NegotiationApi; creator: string }) {
  return <>
    <h1>Creator settings</h1>
    <CreatorData creator={creator} fetchData={client.settings} label="settings">
      {(data, reload) => <SettingsForm client={client} creator={creator} initial={data} reload={reload} />}
    </CreatorData>
  </>;
}
