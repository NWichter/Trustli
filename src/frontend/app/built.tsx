"use client";

import { useEffect, useState } from "react";
import { Icon } from "./components";
import { api, inFrame, movementsPath, navigateEbanking } from "./lib";

type Explain = {
  kind: "recipe" | "alerts";
  title: string;
  question: string | null;
  planned: { call: string; text: string };
  data: {
    accounts: string[];
    period: { text: string } | null;
    bookings: number | null;
    card_purchases: number | null;
    booking_ids: string[];
    movements_path: string | null;
    rules?: string[];
  };
  rule: string;
  result: string;
  model: { name: string; role: string };
  guardrails: string[];
  updated_at: string;
  data_as_of: string;
  refresh: string;
};

export type BuiltTarget = { recipeId: string; title: string };

function Step({ n, label, children }: { n: number; label: string; children: React.ReactNode }) {
  return (
    <li className="chain-step">
      <span className="chain-dot" aria-hidden>{n}</span>
      <div className="chain-body">
        <strong>{label}</strong>
        {children}
      </div>
    </li>
  );
}

export function BuildSheet({ target, token, onClose, onShowBookings }: {
  target: BuiltTarget; token: string; onClose: () => void;
  onShowBookings: (title: string, ids: string[]) => void;
}) {
  const [ex, setEx] = useState<Explain | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    setEx(null); setErr("");
    api<Explain>(`/api/widgets/${encodeURIComponent(target.recipeId)}/explain`, token)
      .then(setEx).catch((e) => setErr(String(e.message ?? e)));
  }, [target.recipeId, token]);

  const d = ex?.data;
  const path = d?.movements_path ?? movementsPath(d?.booking_ids ?? []);
  const when = ex ? new Date(ex.updated_at).toLocaleString("en-CH", { dateStyle: "medium", timeStyle: "short" }) : "";
  return (
    <>
      <div className="scrim" onClick={onClose} />
      <aside className="sheet" role="dialog" aria-label="How it's built">
        <div className="sheet-head">
          <div>
            <div className="muted small">How it&apos;s built</div>
            <strong className="big brk">{target.title}</strong>
          </div>
          <button className="ghost" onClick={onClose} aria-label="Close">Close</button>
        </div>
        {err && <p className="warn">There is nothing to explain for this widget.</p>}
        {!ex && !err && <p className="muted">Loading...</p>}
        {ex && d && (
          <ol className="chain">
            <Step n={1} label="Your question">
              <p className="quote">{ex.question ? `“${ex.question}”` : "Not stored with this widget."}</p>
            </Step>
            <Step n={2} label="Apertus planned">
              <p>{ex.planned.text}</p>
              <code className="brk">{ex.planned.call}</code>
            </Step>
            <Step n={3} label="Data used">
              {ex.kind === "alerts" ? (
                <ul className="plain">
                  {(d.rules?.length ? d.rules : ["No alert rules set yet."]).map((r) => <li key={r}>{r}</li>)}
                </ul>
              ) : (
                <>
                  <p>
                    {d.bookings} {d.bookings === 1 ? "booking" : "bookings"}
                    {d.card_purchases ? `, ${d.card_purchases} of them card purchases` : ""}
                    {d.period ? `, ${d.period.text}` : ""}
                  </p>
                  {d.accounts.length > 0 && <p className="muted small">Accounts: {d.accounts.join(", ")}</p>}
                  <div className="row wrap">
                    {d.booking_ids.length > 0 && (
                      <button className="linklike" onClick={() => onShowBookings(`Based on ${d.bookings} transactions`, d.booking_ids)}>Show bookings</button>
                    )}
                    {path && inFrame() && <button className="linklike" onClick={() => navigateEbanking(path)}>Open in e-banking</button>}
                  </div>
                </>
              )}
            </Step>
            <Step n={4} label="Calculation">
              <p>{ex.rule}</p>
              <p className="muted small">{ex.model.name}: {ex.model.role}</p>
            </Step>
            <Step n={5} label="Result">
              <p>{ex.result}</p>
              <details>
                <summary className="small">Guardrails that apply</summary>
                <ul className="plain small">{ex.guardrails.map((g) => <li key={g}>{g}</li>)}</ul>
              </details>
            </Step>
            <Step n={6} label="Refresh">
              <p>{ex.refresh}</p>
              <p className="muted small">Last updated {when}</p>
            </Step>
          </ol>
        )}
      </aside>
    </>
  );
}

export function BuiltButton({ onClick }: { onClick: () => void }) {
  return (
    <button className="ghost mini ic tip" data-tip="How it's built" aria-label="How it's built" title="How it's built" onClick={onClick}>
      <Icon name="build" size={16} />
    </button>
  );
}
