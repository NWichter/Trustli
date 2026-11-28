"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, friendlyError } from "./lib";

type Opt = { id: string; label: string };
export type ProfileStep = { id: string; title: string; hint?: string; multi: boolean; options: Opt[]; custom?: "goal" };
export type CustomGoal = { text: string; amount?: number; date?: string };
export type Answers = { [key: string]: string[] | CustomGoal | null | undefined };
export type Profile = {
  status: "new" | "done" | "skipped";
  steps: ProfileStep[];
  answers: Answers;
  entries?: unknown[];
  color: string | null;
  overview: boolean;
  tips: boolean;
  tipsDeclined: boolean;
  seen: string[];
};

const JSON_HDR = { "Content-Type": "application/json" };

function cleanProfile(raw: Partial<Profile> | null | undefined): Profile {
  const r = raw ?? {};
  return {
    status: r.status === "done" || r.status === "skipped" ? r.status : "new",
    steps: Array.isArray(r.steps) ? r.steps.filter((s) => s && s.id && Array.isArray(s.options)) : [],
    answers: r.answers && typeof r.answers === "object" ? r.answers : {},
    entries: r.entries,
    color: typeof r.color === "string" ? r.color : null,
    overview: r.overview === true,
    tips: r.tips === true,
    tipsDeclined: (r as { tips_declined?: boolean }).tips_declined === true,
    seen: Array.isArray(r.seen) ? r.seen.map(String) : [],
  };
}

const ids = (a: Answers, k: string): string[] => {
  const v = a[k];
  return Array.isArray(v) ? v : [];
};
const customGoal = (a: Answers): CustomGoal | null => {
  const v = a.custom_goal;
  return v && !Array.isArray(v) ? v : null;
};

export function useProfile(token: string) {
  const [profile, setProfile] = useState<Profile | null>(null);
  const load = useCallback(() => {
    api<Profile>("/api/profile", token).then((p) => setProfile(cleanProfile(p))).catch(() => setProfile(null));
  }, [token]);
  useEffect(() => { load(); }, [load]);

  const save = async (answers: Answers) => {
    const p = cleanProfile(await api<Profile>("/api/profile", token, { method: "PUT", headers: JSON_HDR, body: JSON.stringify({ answers }) }));
    setProfile(p);
    return p;
  };
  const skip = async () => {
    await api("/api/profile/skip", token, { method: "POST" });
    setProfile((p) => (p ? { ...p, status: "skipped" } : p));
  };
  const reset = async () => {
    await api("/api/profile", token, { method: "DELETE" });
    load();
  };
  const setColor = async (color: string) => {
    setProfile((p) => (p ? { ...p, color } : p));
    await api("/api/profile/color", token, { method: "PUT", headers: JSON_HDR, body: JSON.stringify({ color }) });
  };
  const markSeen = (key: string) => {
    setProfile((p) => (p && !p.seen.includes(key) ? { ...p, seen: [...p.seen, key] } : p));
    api("/api/profile/seen", token, { method: "POST", headers: JSON_HDR, body: JSON.stringify({ key }) }).catch(() => {});
  };
  const overviewOff = async () => {
    await api("/api/profile/overview", token, { method: "DELETE" });
    setProfile((p) => (p ? { ...p, overview: false } : p));
  };
  const setTips = async (on: boolean, declined?: boolean) => {
    setProfile((p) => (p ? { ...p, tips: on, tipsDeclined: declined ?? !on } : p));
    await api("/api/profile/tips", token, { method: "PUT", headers: JSON_HDR, body: JSON.stringify({ on, declined }) });
  };
  return { profile, reload: load, save, skip, reset, setColor, markSeen, overviewOff, setTips };
}

function summaryRows(profile: Profile, a: Answers): { id: string; title: string; labels: string[] }[] {
  return profile.steps.map((s) => {
    const labels = ids(a, s.id).map((id) => s.options.find((o) => o.id === id)?.label ?? id);
    const cg = s.custom === "goal" ? customGoal(a) : null;
    if (cg?.text) {
      const extra = [cg.amount ? `CHF ${cg.amount.toLocaleString("de-CH")}` : "", cg.date ?? ""].filter(Boolean).join(", ");
      labels.push(extra ? `${cg.text} (${extra})` : cg.text);
    }
    return { id: s.id, title: s.title, labels };
  });
}

export function ProfileFlow({ profile, onSave, onSkip, onClose }: {
  profile: Profile;
  onSave: (a: Answers) => Promise<unknown>;
  onSkip: () => Promise<unknown>;
  onClose: () => void;
}) {
  const steps = profile.steps;
  const last = steps.length;
  const [i, setI] = useState(0);
  const [a, setA] = useState<Answers>(() => ({ ...profile.answers }));
  const [own, setOwn] = useState<boolean>(!!customGoal(profile.answers)?.text);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const head = useRef<HTMLHeadingElement>(null);
  const step = steps[i];

  useEffect(() => { head.current?.focus(); }, [i]);
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);

  const toggle = (s: ProfileStep, id: string) => setA((x) => {
    const cur = ids(x, s.id);
    const next = cur.includes(id) ? cur.filter((c) => c !== id) : s.multi ? [...cur, id] : [id];
    return { ...x, [s.id]: next };
  });
  const goal: CustomGoal = customGoal(a) ?? { text: "" };
  const setGoal = (g: Partial<CustomGoal>) => setA((x) => ({ ...x, custom_goal: { ...goal, ...g } }));

  async function run(fn: () => Promise<unknown>) {
    setBusy(true); setErr("");
    try { await fn(); onClose(); } catch (e) { setErr(friendlyError(e)); } finally { setBusy(false); }
  }
  const save = () => {
    const out: Answers = { ...a };
    const g = customGoal(out);
    if (!own || !g?.text?.trim()) delete out.custom_goal;
    else out.custom_goal = { text: g.text.trim(), ...(g.amount && g.amount > 0 ? { amount: g.amount } : {}), ...(g.date ? { date: g.date } : {}) };
    return run(() => onSave(out));
  };

  if (!steps.length) return null;
  return (
    <>
      <div className="scrim" onClick={onClose} />
      <section className="sheet asheet onb" role="dialog" aria-modal="true" aria-label="Set up your profile">
        <div className="sheet-head">
          <div>
            <div className="muted small">Step {i + 1} of {last + 1} - all optional</div>
            <h2 className="atitle" ref={head} tabIndex={-1}>{step ? step.title : "Your profile"}</h2>
            {step?.hint && <div className="muted small">{step.hint}</div>}
            {!step && <div className="muted small">This is what I will use to tailor what I show you. You can change it any time in Settings.</div>}
          </div>
          <button className="ghost" onClick={onClose} aria-label="Close">Close</button>
        </div>

        <div className="onb-dots" aria-hidden="true">
          {Array.from({ length: last + 1 }, (_, n) => <span key={n} className={n === i ? "on" : n < i ? "past" : ""} />)}
        </div>

        {step ? (
          <>
            <div className="onb-chips" role="group" aria-label={step.title}>
              {step.options.map((o) => {
                const on = ids(a, step.id).includes(o.id);
                return (
                  <button key={o.id} type="button" className={`optchip${on ? " on" : ""}`} aria-pressed={on} onClick={() => toggle(step, o.id)}>{o.label}</button>
                );
              })}
            </div>
            {step.custom === "goal" && (
              own ? (
                <fieldset className="onb-goal">
                  <legend className="small muted">Your own goal</legend>
                  <input type="text" value={goal.text} maxLength={80} placeholder="For example: Trip to Japan" aria-label="Goal" onChange={(e) => setGoal({ text: e.target.value })} />
                  <div className="onb-row">
                    <input type="number" inputMode="decimal" min={0} step={50} value={goal.amount ?? ""} placeholder="Amount in CHF" aria-label="Amount in CHF"
                      onChange={(e) => setGoal({ amount: e.target.value ? Number(e.target.value) : undefined })} />
                    <input type="date" value={goal.date ?? ""} aria-label="Target date" onChange={(e) => setGoal({ date: e.target.value || undefined })} />
                  </div>
                  <button type="button" className="linklike small" onClick={() => { setOwn(false); setA((x) => ({ ...x, custom_goal: null })); }}>Remove my own goal</button>
                </fieldset>
              ) : (
                <button type="button" className="ghost mini" onClick={() => setOwn(true)}>Add my own goal</button>
              )
            )}
          </>
        ) : (
          <dl className="onb-sum">
            {summaryRows(profile, a).map((r) => (
              <div key={r.id}>
                <dt className="muted small">{r.title}</dt>
                <dd>{r.labels.length ? r.labels.map((l) => <span key={l} className="optchip on static">{l}</span>) : <span className="muted small">Not set</span>}</dd>
              </div>
            ))}
          </dl>
        )}

        {err && <p className="warn small" role="alert">{err}</p>}
        <div className="abtns onb-nav">
          {i > 0 && <button className="ghost" disabled={busy} onClick={() => setI(i - 1)}>Back</button>}
          {i < last
            ? <button disabled={busy} onClick={() => setI(i + 1)}>Next</button>
            : <button disabled={busy} onClick={save}>{busy ? "Saving..." : "Save"}</button>}
        </div>
        <button className="linklike small onb-skip" disabled={busy} onClick={() => run(onSkip)}>Skip for now</button>
      </section>
    </>
  );
}

export function ProfileSection({ profile, onEdit, onReset }: { profile: Profile | null; onEdit: () => void; onReset: () => Promise<unknown> }) {
  const [step, setStep] = useState<"idle" | "confirm" | "busy">("idle");
  const [err, setErr] = useState("");
  if (!profile || !profile.steps.length) return null;
  const rows = summaryRows(profile, profile.answers).filter((r) => r.labels.length);

  async function reset() {
    setStep("busy"); setErr("");
    try { await onReset(); } catch (e) { setErr(friendlyError(e)); }
    setStep("idle");
  }

  return (
    <section className="memory" aria-label="Your profile">
      <h3>Your profile</h3>
      <p className="muted small">Optional answers that help me tailor my answers. You can change or remove them at any time.</p>
      {rows.length === 0 && <p className="muted small">Not set up yet.</p>}
      {rows.map((r) => (
        <div key={r.id} className="prof-row">
          <div className="muted small">{r.title}</div>
          <div>{r.labels.map((l) => <span key={l} className="optchip on static">{l}</span>)}</div>
        </div>
      ))}
      <div className="abtns">
        <button className="mini" onClick={onEdit}>{rows.length ? "Edit profile" : "Set up profile"}</button>
        {rows.length > 0 && step === "idle" && <button className="mini ghost" onClick={() => setStep("confirm")}>Reset profile</button>}
      </div>
      {step !== "idle" && (
        <div className="memforget">
          <p className="small">Remove your profile answers and the memories created from them?</p>
          <div className="abtns">
            <button disabled={step === "busy"} onClick={reset}>{step === "busy" ? "Resetting..." : "Reset"}</button>
            <button className="ghost" disabled={step === "busy"} onClick={() => setStep("idle")}>Cancel</button>
          </div>
        </div>
      )}
      {err && <p className="warn small">{err}</p>}
    </section>
  );
}
