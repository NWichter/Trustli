"use client";

import { useCallback, useEffect, useState } from "react";
import { Icon } from "./components";
import { api, type PendingAction } from "./lib";

type Mem = { id: string; text: string; kind: string; created_at: string };
type Derived = { items: { kind: string; text: string }[]; note?: string };
type Deleted = { deleted: number; at: string };

const KIND: Record<string, string> = { goal: "Goal", circumstance: "Situation", preference: "Preference" };

export function MemorySection({ token, version, onReview, onChanged }: { token: string; version: unknown; onReview: (pa: PendingAction) => void; onChanged?: () => void }) {
  const [items, setItems] = useState<Mem[] | null>(null);
  const [err, setErr] = useState("");
  const [editId, setEditId] = useState("");
  const [draft, setDraft] = useState("");
  const [delId, setDelId] = useState("");
  const [forget, setForget] = useState<"idle" | "confirm" | "busy">("idle");
  const [receipt, setReceipt] = useState("");
  const [busy, setBusy] = useState(false);
  const [derived, setDerived] = useState<Derived | null>(null);

  const load = useCallback(() => {
    api<{ items: Mem[] }>("/api/memory", token)
      .then((r) => { setItems(r.items ?? []); setErr(""); })
      .catch((e) => { setItems((x) => x ?? []); setErr(String(e instanceof Error ? e.message : e)); });
    api<Derived>("/api/calendar", token).then(setDerived).catch(() => setDerived(null));
  }, [token]);
  useEffect(() => { load(); }, [load, version]);

  const stamp = (r: Deleted) => {
    const when = new Date(r.at).toLocaleString("de-CH");
    setReceipt(`Deleted ${r.deleted} ${r.deleted === 1 ? "memory" : "memories"} at ${when}`);
  };

  async function review(m: Mem) {
    setBusy(true); setErr("");
    try {
      const pa = await api<PendingAction>("/api/actions", token, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ kind: "save_memory", memory_id: m.id, text: draft }),
      });
      setEditId("");
      onReview(pa);
    } catch (e) {
      setErr(String(e instanceof Error ? e.message : e));
    } finally { setBusy(false); }
  }

  async function remove(id: string) {
    setBusy(true); setErr("");
    try {
      const r = await api<Deleted>(`/api/memory/${encodeURIComponent(id)}`, token, { method: "DELETE" });
      setDelId(""); stamp(r); load(); onChanged?.();
    } catch (e) {
      setErr(String(e instanceof Error ? e.message : e));
    } finally { setBusy(false); }
  }

  async function forgetAll() {
    setForget("busy"); setErr("");
    try {
      const r = await api<Deleted>("/api/memory", token, { method: "DELETE" });
      stamp(r); load(); onChanged?.();
    } catch (e) {
      setErr(String(e instanceof Error ? e.message : e));
    } finally { setForget("idle"); }
  }

  return (
    <section className="memory" aria-label="Memory">
      <h3>Memory</h3>
      <p className="muted small">What you told me about your goals and situation. I only remember something after you confirm it, and I never take numbers from it.</p>
      <p className="small anote"><Icon name="lock" size={14} /> Stored inside your bank. Never used for training or marketing.</p>
      {items === null && <p className="muted small">Loading...</p>}
      {items?.length === 0 && <p className="muted small">Nothing remembered yet. Say for example: Remember that I am saving for Japan 2027.</p>}
      <ul className="docs memlist">
        {items?.map((m) => (
          <li key={m.id} className="memitem">
            {editId === m.id ? (
              <>
                <input type="text" value={draft} maxLength={140} aria-label="Edit memory" onChange={(e) => setDraft(e.target.value)} />
                <div className="abtns">
                  <button className="mini" disabled={busy || !draft.trim() || draft.trim() === m.text} onClick={() => review(m)}>Review</button>
                  <button className="mini ghost" disabled={busy} onClick={() => setEditId("")}>Cancel</button>
                </div>
              </>
            ) : (
              <>
                <div className="grow">
                  <span className="brk">{m.text}</span>
                  <div className="muted small">{KIND[m.kind] ?? m.kind} - {new Date(m.created_at).toLocaleDateString("de-CH")}</div>
                </div>
                {delId === m.id ? (
                  <div className="abtns">
                    <button className="mini" disabled={busy} onClick={() => remove(m.id)}>Delete</button>
                    <button className="mini ghost" disabled={busy} onClick={() => setDelId("")}>Keep</button>
                  </div>
                ) : (
                  <div className="abtns">
                    <button className="mini ghost" disabled={busy} onClick={() => { setEditId(m.id); setDraft(m.text); setDelId(""); }}>Edit</button>
                    <button className="mini ghost" disabled={busy} onClick={() => { setDelId(m.id); setEditId(""); }}>Delete</button>
                  </div>
                )}
              </>
            )}
          </li>
        ))}
      </ul>
      {!!derived?.items?.length && (
        <>
          <h4>From your bookings</h4>
          {derived.note && <p className="muted small">{derived.note}</p>}
          <ul className="docs memlist">
            {derived.items.map((d, i) => (
              <li key={i} className="memitem"><div className="grow"><span className="brk">{d.text}</span></div></li>
            ))}
          </ul>
        </>
      )}
      {!!items?.length && forget === "idle" && <button className="ghost wide" onClick={() => setForget("confirm")}>Forget everything</button>}
      {forget !== "idle" && (
        <div className="memforget">
          <p className="small">Delete all {items?.length} {items?.length === 1 ? "memory" : "memories"}? This cannot be undone.</p>
          <div className="abtns">
            <button disabled={forget === "busy"} onClick={forgetAll}>{forget === "busy" ? "Deleting..." : "Delete all"}</button>
            <button className="ghost" disabled={forget === "busy"} onClick={() => setForget("idle")}>Cancel</button>
          </div>
        </div>
      )}
      {receipt && <p className="small memreceipt" role="status"><Icon name="check" size={15} /> {receipt}</p>}
      {err && <p className="warn small">{err}</p>}
    </section>
  );
}

export function useFacts(token: string, version: unknown): string[] {
  const [facts, setFacts] = useState<string[]>([]);
  useEffect(() => {
    let live = true;
    api<{ items: Mem[] }>("/api/memory", token)
      .then((r) => { if (live) setFacts((r.items ?? []).map((m) => m.text).filter(Boolean)); })
      .catch(() => { if (live) setFacts([]); });
    return () => { live = false; };
  }, [token, version]);
  return facts;
}
