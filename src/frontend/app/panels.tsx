"use client";

import { useEffect, useState } from "react";
import { Icon, type Evidence } from "./components";
import { type LogEntry } from "./actions";
import { api, figText, type Figure } from "./lib";
import { GoalSummary } from "./goal";

function Head({ title, onBack, onClose }: { title: string; onBack: () => void; onClose: () => void }) {
  return (
    <div className="row">
      <button className="ghost ic" aria-label="Back to My room" title="Back" onClick={onBack}><Icon name="back" size={20} /></button>
      <h2 className="grow">{title}</h2>
      <button className="ghost ic" aria-label="Close" title="Close" onClick={onClose}><Icon name="cross" size={20} /></button>
    </div>
  );
}

export function WatchesPanel({ watches, onRemove, onNew, onBack, onClose }: {
  watches: LogEntry[]; onRemove: (id: string) => void; onNew: () => void; onBack: () => void; onClose: () => void;
}) {
  const [confirm, setConfirm] = useState("");
  const active = watches.filter((w) => w.status === "confirmed");
  return (
    <>
      <Head title="Alerts" onBack={onBack} onClose={onClose} />
      <p className="muted small">Notifications you set up &ndash; for example when your balance gets low or a payment arrives. Remove them anytime.</p>
      {active.length === 0 ? (
        <p className="panel-hint">No alerts yet. Ask me, e.g. &ldquo;Tell me when my balance is below CHF 500.&rdquo;</p>
      ) : (
        <ul className="docs">
          {active.map((w) => (
            <li key={w.id}>
              <div className="grow"><span className="brk" title={w.title}>{w.title}</span><div className="muted small">{w.at ? new Date(w.at).toLocaleDateString("de-CH") : ""}</div></div>
              {confirm === w.id ? (
                <span className="abtns">
                  <button className="mini" onClick={() => { setConfirm(""); onRemove(w.id); }}>Remove</button>
                  <button className="mini ghost" onClick={() => setConfirm("")}>Keep</button>
                </span>
              ) : (
                <button className="mini ghost" aria-label={`Remove alert: ${w.title}`} onClick={() => setConfirm(w.id)}>Remove</button>
              )}
            </li>
          ))}
        </ul>
      )}
      <button className="wide" onClick={onNew}><Icon name="plus" /> New alert</button>
    </>
  );
}

type Goal = { name: string; source: string; account: string; deadline: string | null; target_fig: string; saved_fig: string | null; status: string; monthly_fig?: string; plan?: string | null };
type GoalsReply = { items: Goal[]; no_amount: string[]; figures: Figure[]; plan?: { title: string; recipe_id?: string; left_fig: string; short: boolean } | null };

function evidenceOf(f: Figure | undefined, title: string): Evidence | null {
  if (!f) return null;
  const api_ = f.source_api && f.source_api !== "bookings" ? f.source_api : null;
  if (!f.source_booking_ids?.length && !f.source_document && !api_) return null;
  return { title: f.label || title, valueText: figText(f), ids: f.source_booking_ids ?? [], document: f.source_document, quote: f.source_quote, api: api_, parts: f.parts };
}

function Amount({ f, title, onEvidence }: { f: Figure | undefined; title: string; onEvidence: (e: Evidence) => void }) {
  if (!f) return null;
  const ev = evidenceOf(f, title);
  return ev ? <button className="chip" onClick={() => onEvidence(ev)}>{figText(f)}<sup>{f.id.replace("F", "")}</sup></button> : <b>{figText(f)}</b>;
}


export function GoalsPanel({ token, version, onEvidence, onPrefill, onBack, onClose }: {
  token: string; version: unknown; onEvidence: (e: Evidence) => void; onPrefill: (text: string) => void; onBack: () => void; onClose: () => void;
}) {
  const [data, setData] = useState<GoalsReply | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    let live = true;
    setData(null); setErr("");
    api<GoalsReply>("/api/goals", token).then((d) => { if (live) setData(d); }).catch((e: Error) => { if (live) setErr(e.message); });
    return () => { live = false; };
  }, [token, version]);
  const figs = new Map((data?.figures ?? []).map((f) => [f.id, f]));
  const empty = !!data && data.items.length === 0 && data.no_amount.length === 0 && !data.plan;
  const removeGoal = (name: string) => {
    api(`/api/goals/${encodeURIComponent(name)}`, token, { method: "DELETE" })
      .then(() => api<GoalsReply>("/api/goals", token).then(setData)).catch(() => {});
  };
  return (
    <>
      <Head title="My goals" onBack={onBack} onClose={onClose} />
      {!data && !err && <p className="muted small">Loading...</p>}
      {err && <p className="warn small">I could not load your goals right now.</p>}
      {empty && <p className="panel-hint">Tell me what you&rsquo;re saving for &ndash; e.g. &ldquo;I want to save CHF 3&rsquo;000 for an emergency fund&rdquo;.</p>}
      {data?.plan && (
        <div className="goal-plan">
          <strong className="brk">{data.plan.title}</strong>
          <p className="small">{data.plan.short ? "Short per month" : "Left per month"}: <Amount f={figs.get(data.plan.left_fig)} title={data.plan.title} onEvidence={onEvidence} /></p>
          <button className="ghost mini" onClick={() => onPrefill("Help me make a plan to pay for childcare, where can I save")}>Open the planner</button>
        </div>
      )}
      <ul className="goals">
        {data?.items.map((g, i) => {
          const t = figs.get(g.target_fig), s = g.saved_fig ? figs.get(g.saved_fig) : undefined, m = g.monthly_fig ? figs.get(g.monthly_fig) : undefined;
          return (
            <li key={i} className="goalc goalc-list">
              <GoalSummary onEvidence={onEvidence} g={{
                name: g.name, target: t?.value ?? 0, saved: s?.value ?? 0, by: g.deadline, monthly: m?.value ?? null, plan: g.plan,
                account: g.account, targetFig: t, savedFig: s, monthlyFig: m,
              }} />
              {g.source === "saved" && <button className="linklike small" onClick={() => removeGoal(g.name)}>Remove goal</button>}
            </li>
          );
        })}
        {data?.no_amount.map((n) => (
          <li key={n}>
            <strong className="brk">{n}</strong>
            <p className="small muted">No amount set yet &ndash; tell me the amount.</p>
            <button className="ghost mini" onClick={() => onPrefill(`My goal ${n} is CHF `)}>Add the amount</button>
          </li>
        ))}
      </ul>
      <button className="wide ghost" onClick={() => onPrefill("I want to save CHF ")}><Icon name="plus" /> New goal</button>
    </>
  );
}
