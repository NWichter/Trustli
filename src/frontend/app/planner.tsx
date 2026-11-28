"use client";

/* eslint-disable @typescript-eslint/no-explicit-any */
import { useMemo, useState } from "react";
import { Icon } from "./components";
import { LivePlan } from "./charts";
import type { GenCtx } from "./genui";
import { ApiError, api, fmt, figText, type PendingAction, type SpecNode } from "./lib";

type Line = {
  key: string; label: string; kind: "planned" | "goal" | "fixed" | "usual"; fig: string; typical_fig?: string | null;
  value: number; min: number; max: number; step: number; locked?: boolean; booking_ids?: string[];
};

function FigChip({ id, c, label }: { id?: string | null; c: GenCtx; label: string }) {
  const f = id ? c.figs.get(id) : undefined;
  if (!f) return null;
  const ids = f.source_booking_ids ?? [];
  const api_ = f.source_api && f.source_api !== "bookings" ? f.source_api : null;
  if (!ids.length && !f.source_document && !api_) return <b>{figText(f)}</b>;
  return (
    <button className="chip" onClick={() => c.evidence({ title: f.label || label, valueText: figText(f), ids, document: f.source_document, api: api_ })}>
      {figText(f)}<sup>{f.id.replace("F", "")}</sup>
    </button>
  );
}

export function Planner({ node, c }: { node: SpecNode; c: GenCtx }) {
  const lines: Line[] = Array.isArray(node.items) ? node.items : [];
  const sources: { label: string; fig: string }[] = Array.isArray(node.sources) ? node.sources : [];
  const L: Record<string, string> = node.labels ?? {};
  const initial = useMemo(() => Object.fromEntries(lines.map((l) => [l.key, l.value])), [node]); // eslint-disable-line react-hooks/exhaustive-deps
  const [vals, setVals] = useState<Record<string, number>>(initial);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");

  const income = sources.reduce((a, s) => a + (c.figs.get(s.fig)?.value ?? 0), 0);
  const spend = lines.reduce((a, l) => a + (vals[l.key] ?? 0), 0);
  const left = Math.round((income - spend) * 100) / 100;
  const goal = lines.find((l) => l.kind === "goal");
  const changed = lines.some((l) => Math.abs((vals[l.key] ?? 0) - l.value) > 0.004);
  const ok = left >= 0;
  const set = (key: string, v: number) => setVals((x) => ({ ...x, [key]: Math.max(0, Number.isFinite(v) ? v : 0) }));
  const plan = () => ({ month: node.month, lines: lines.map((l) => ({ key: l.key, label: l.label, kind: l.kind, amount: Math.round((vals[l.key] ?? 0) * 100) / 100 })) });

  async function post(kind: string): Promise<any> {
    setBusy(kind); setErr("");
    try {
      return await api<any>("/api/actions", c.token ?? null, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ kind, plan: plan() }) });
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "That did not work, please try again.");
      return null;
    } finally { setBusy(""); }
  }
  async function save() {
    const pa: PendingAction | null = await post("save_plan");
    if (pa) c.review?.(pa);
  }
  async function pin() {
    const r = await post(goal ? "goal_recipe" : "plan_recipe");
    if (r?.recipe_id) c.ask?.("Add this to my dashboard.", { intent: "pin_widget", recipe_id: r.recipe_id });
  }

  const row = (l: Line) => {
    const v = vals[l.key] ?? 0;
    const id = `pl-${l.key}`;
    const usual = l.typical_fig ? c.figs.get(l.typical_fig)?.value ?? null : l.kind === "usual" ? l.value : null;
    const ref = usual ?? l.value;
    const step = 10;
    const max = Math.max(Math.ceil((ref * 1.5) / step) * step, Math.ceil(v / step) * step, step);
    const diff = usual != null ? Math.round(v - usual) : null;
    return (
      <div key={l.key} className={`pl-row ${l.kind}`}>
        <label htmlFor={id}>
          <span className="grow brk">{l.label}{l.kind === "goal" ? " (goal)" : ""}</span>
          {l.locked && <span className="muted small">{L.fixed}</span>}
          {l.typical_fig && <span className="muted small">{L.usual} <FigChip id={l.typical_fig} c={c} label={l.label} /></span>}
          {l.locked && !l.typical_fig && <FigChip id={l.fig} c={c} label={l.label} />}
        </label>
        {l.locked ? (
          <b className="pl-val">{fmt(v, "CHF")}</b>
        ) : (
          <>
            <div className="pl-ctl">
              <div className="pl-track">
                <input id={id} type="range" min={0} max={max} step={step} value={v} onChange={(e) => set(l.key, Number(e.target.value))} />
                {usual != null && usual <= max && <span className="pl-tick" aria-hidden="true" style={{ left: `calc(${(usual / max) * 100}% + ${8 - (usual / max) * 16}px)` }} />}
              </div>
              {l.kind === "goal" ? (
                <input className="pl-num" type="number" inputMode="decimal" min={0} step={step} value={Number.isFinite(v) ? v : 0} aria-label={`${l.label} per month`} onChange={(e) => set(l.key, Number(e.target.value))} />
              ) : (
                <b className="pl-val">{fmt(v, "CHF")}</b>
              )}
            </div>
            {diff !== null && Math.abs(diff) >= 1 && <span className="pl-diff muted small">{diff < 0 ? "−" : "+"}CHF {Math.abs(diff).toLocaleString("de-CH")} {L.vs_usual ?? "vs usual"}</span>}
          </>
        )}
      </div>
    );
  };

  return (
    <div className="planner" aria-label={String(node.title ?? "Plan")}>
      <div className="pl-head">
        <strong>{String(node.title ?? "Plan")}</strong>
        <span className="muted small">{L.hint}</span>
      </div>
      <LivePlan title={String(node.title ?? "Plan")} lines={lines} vals={vals} initial={initial} income={income} L={L} />
      <div className="pl-income">
        <span>{L.income}</span>
        <span>{sources.map((s, i) => <span key={i}>{i > 0 && " + "}<FigChip id={s.fig} c={c} label={s.label} /> <span className="muted small">{s.label}</span></span>)}</span>
      </div>
      <div className="pl-lines">
        {goal && row(goal)}
        <div className={`pl-sticky ${ok ? "ok" : "warn"}`} role="status" aria-live="polite">
          {goal && <b>{goal.label} {fmt(vals[goal.key] ?? 0, "CHF")}</b>}
          {ok && <span>{L.left} <b>{fmt(left, "CHF")}</b></span>}
          <span className="pl-flag">{ok ? `${L.covered} ✓` : `${L.short} ${fmt(-left, "CHF")}`}</span>
        </div>
        {lines.filter((l) => l !== goal).map(row)}
      </div>
      <div className={`pl-left ${ok ? "ok" : "warn"}`} role="status" aria-live="polite">
        <span>{L.left}</span>
        <b>{ok ? fmt(left, "CHF") : `${L.short} ${fmt(-left, "CHF")}`}</b>
        {goal && <span className="small">{goal.label}: {ok ? L.covered : `${L.short} ${fmt(-left, "CHF")}`}</span>}
      </div>
      {err && <p className="warn small">{err}</p>}
      <div className="pl-btns">
        {changed && <button className="ghost mini" onClick={() => setVals(initial)}>{L.reset}</button>}
        <button className="mini" disabled={!!busy} onClick={save}>{L.save}</button>
        <button className="ghost mini" disabled={!!busy} onClick={pin}><Icon name="plus" size={14} /> {L.pin}</button>
      </div>
      <div className="pl-btns">
        <button className="ghost mini" onClick={() => c.ask?.(L.steps, { intent: "plan_steps", context: { plan: JSON.stringify(plan()) } })}>{L.steps}</button>
        <button className="ghost mini" onClick={() => c.ask?.(L.first_ask ?? L.first)}>{L.first}</button>
      </div>
    </div>
  );
}
