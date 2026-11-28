"use client";

import { Fragment, useState } from "react";
import { Icon, type Evidence } from "./components";
import { cleanText, humanDates, type DocResult } from "./lib";
import { docLabel } from "./actions";

export type Upload = {
  name: string; preview?: string; progress: number; result?: DocResult; error?: string;
};

const FIELD_LABELS: Record<string, string> = {
  policy_number: "Policy number", valid_from: "Valid from", valid_to: "Valid until",
  qr_reference: "QR reference", iban: "IBAN", premium_current: "Premium now", premium_next: "Premium from January",
};

function fieldLabel(name: string): string {
  const k = name.trim().toLowerCase().replace(/[\s-]+/g, "_");
  if (FIELD_LABELS[k]) return FIELD_LABELS[k];
  if (!/^[a-z0-9_]+$/.test(k)) return name;
  const t = k.replace(/_+/g, " ").trim();
  return t.charAt(0).toUpperCase() + t.slice(1);
}

type St = "done" | "active" | "skip" | "wait";

export function stagesOf(u: Upload): { label: string; st: St }[] {
  const r = u.result;
  const reading: St = r ? "done" : u.progress >= 100 && !u.error ? "active" : "wait";
  const after = (has: boolean): St => (!r ? "wait" : has ? "done" : "skip");
  return [
    { label: "Upload", st: u.progress >= 100 ? "done" : "active" },
    { label: "Reading", st: reading },
    { label: "Type", st: after(!!(r?.docType || r?.title)) },
    { label: "Fields", st: after(!!r?.fields.length) },
    { label: "Checking", st: after(!!r?.fields.some((f) => f.verified !== null)) },
    { label: "Matching", st: after(!!r?.match) },
    { label: "Suggestions", st: after(!!r?.suggestions.length) },
  ];
}

export function Pipeline({ u }: { u: Upload }) {
  return (
    <ol className="pipe" aria-label="Document pipeline">
      {stagesOf(u).map((s) => (
        <li key={s.label} className={s.st}>
          <span className="dot" aria-hidden="true">{s.st === "done" ? <Icon name="check" size={12} /> : null}</span>
          <span>{s.label}</span>
          <span className="sr">{s.st === "skip" ? " (not reported)" : s.st === "done" ? " (done)" : s.st === "active" ? " (running)" : ""}</span>
        </li>
      ))}
    </ol>
  );
}

const NOT_FOUND = /^(none|no_match|not_found|unmatched|missing|no_booking)/i;
const OK = /^(match|matched|ok|verified|consistent|confirmed|found)/i;

export function matchKind(status?: string): "ok" | "none" | "diff" | "sched" {
  if (!status) return "none";
  if (/^scheduled/i.test(status)) return "sched";
  if (OK.test(status)) return "ok";
  if (NOT_FOUND.test(status)) return "none";
  return "diff";
}

export function docTitle(r: DocResult | undefined, fallback: string): string {
  if (!r) return fallback;
  if (r.title) return r.title;
  const get = (re: RegExp) => r.fields.find((f) => re.test(f.name))?.display ?? r.fields.find((f) => re.test(f.name))?.value;
  const parts = [r.docType?.replace(/_/g, " "), get(/issuer|sender|creditor|employer|aussteller/i), get(/^date|issue|datum/i)].filter(Boolean);
  return parts.length ? humanDates(parts.join(" - ")) : fallback;
}

export function DocCard({ u, onAsk, evidence, busy = false }: {
  u: Upload;
  onAsk: (id: string | undefined, name: string, question?: string) => void;
  evidence: (ev: Evidence) => void;
  busy?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const r = u.result;
  const nice = docLabel(u.name);
  const raw = docTitle(r, u.name);
  const title = raw === u.name && !nice.startsWith("Your ") ? nice : raw;
  const mk = r?.match ? matchKind(r.match.status) : null;
  const ready = !!r || !!u.error;
  const due = r?.match?.scheduled_due_date ? humanDates(r.match.scheduled_due_date) : "";
  return (
    <div className={`card doccard${open ? " open" : ""}`}>
      <div className="row">
        {u.preview && (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={u.preview} alt="Preview" className="thumb" />
        )}
        <div className="grow">
          <strong className="brk">{title}</strong>
          {r?.match && (
            <div className={`dstatus small ${mk}`}>
              <Icon name={mk === "ok" ? "check" : mk === "diff" ? "cross" : "warn"} size={14} />{" "}
              {humanDates(mk === "ok" ? "Matches your bookings" : mk === "diff" ? "Does not match your bookings" : mk === "sched" ? `Scheduled, not paid yet${due ? ` (due ${due})` : ""}` : "No matching booking found")}
            </div>
          )}
          {!r && !u.error && <div className="muted small">Reading the document...</div>}
          {u.progress < 100 && <div className="bar"><i style={{ width: `${u.progress}%` }} /></div>}
        </div>
        {ready && <button type="button" className="ghost mini" aria-expanded={open} onClick={() => setOpen((o) => !o)}>{open ? "Hide details" : "Details"}</button>}
      </div>
      {!r && !u.error && <Pipeline u={u} />}
      {u.error && <p className="warn">{u.error}</p>}
      {r?.duplicateOf && <p className="g-callout warn"><Icon name="warn" size={16} /><span>Looks like a duplicate of a document you already uploaded.</span></p>}

      {!!r?.suggestions.length && (
        <div className="suggest">
          {r.suggestions.map((s) => <button key={s} className="ghost mini" disabled={busy} onClick={() => onAsk(r.id, u.name, s)}>{s}</button>)}
        </div>
      )}

      {open && (
        <div className="ddetails">
          {title !== u.name && <div className="muted small brk">{u.name}</div>}
          {r?.confidence != null && <div className="muted small">Type confidence {Math.round(r.confidence * 100)} %</div>}
          {r?.note && <p className="warn small">{r.note}</p>}
          {!!r?.fields.length && (
            <dl className="dfields">
              {r.fields.map((f, i) => (
                <Fragment key={i}>
                  <dt>{fieldLabel(f.name)}</dt>
                  <dd>
                    <span className="brk">{humanDates(String(f.display ?? f.value ?? ""))}</span>
                    {f.verified === true && <span className="badge ok"><Icon name="check" size={12} /> verified</span>}
                    {f.verified === false && <span className="badge warn"><Icon name="warn" size={12} /> unverified</span>}
                    {f.evidence && <q className="small muted">{f.evidence}</q>}
                  </dd>
                </Fragment>
              ))}
            </dl>
          )}
          {r?.match && (r.match.difference != null && r.match.difference !== "" || !!r.match.booking_ids?.length) && (
            <div className={`dmatch ${mk}`}>
              {r.match.difference != null && r.match.difference !== "" && <div className="small">Difference: {String(r.match.difference)}</div>}
              {!!r.match.booking_ids?.length && (
                <button className="ghost mini" onClick={() => evidence({ title: `Bookings matched to ${title}`, ids: r.match!.booking_ids! })}>
                  {r.match.booking_ids.length} {r.match.booking_ids.length === 1 ? "booking" : "bookings"}
                </button>
              )}
            </div>
          )}
          {r?.text && <details><summary>Recognised text</summary><pre>{cleanText(r.text)}</pre></details>}
          {r?.id && <button className="ghost" onClick={() => onAsk(r.id, u.name)}>Ask about this document</button>}
        </div>
      )}
    </div>
  );
}

