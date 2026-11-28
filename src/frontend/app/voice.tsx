"use client";

import { useEffect, useRef, useState } from "react";
import { apiHeaders } from "./lib";

const MAX_SECONDS = 60;

type Props = {
  token: string;
  disabled?: boolean;
  onText: (text: string) => void;
};

function MicIcon({ stop }: { stop?: boolean }) {
  return stop ? (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true" className="icon"><rect x="6" y="6" width="12" height="12" rx="2" /></svg>
  ) : (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className="icon">
      <rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 11a7 7 0 0014 0M12 18v3" />
    </svg>
  );
}

export function MicButton({ token, disabled, onText }: Props) {
  const [state, setState] = useState<"idle" | "rec" | "busy">("idle");
  const [secs, setSecs] = useState(0);
  const [level, setLevel] = useState(0);
  const [msg, setMsg] = useState("");
  const rec = useRef<MediaRecorder | null>(null);
  const chunks = useRef<Blob[]>([]);
  const stream = useRef<MediaStream | null>(null);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);
  const raf = useRef(0);
  const ctx = useRef<AudioContext | null>(null);
  const touch = useRef(false);
  const started = useRef(0);
  const wantStop = useRef(false);

  const supported = typeof window !== "undefined" && !!navigator.mediaDevices?.getUserMedia && typeof MediaRecorder !== "undefined";

  function cleanup() {
    if (timer.current) clearInterval(timer.current);
    cancelAnimationFrame(raf.current);
    stream.current?.getTracks().forEach((t) => t.stop());
    ctx.current?.close().catch(() => {});
    stream.current = null; ctx.current = null; timer.current = null;
    setLevel(0);
  }
  useEffect(() => () => { wantStop.current = true; cleanup(); }, []);

  async function start() {
    if (state !== "idle" || disabled) return;
    setMsg(""); wantStop.current = false;
    try {
      const s = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (wantStop.current) { s.getTracks().forEach((t) => t.stop()); return; }
      stream.current = s;
      const mime = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"].find((m) => MediaRecorder.isTypeSupported(m));
      const r = new MediaRecorder(s, mime ? { mimeType: mime } : undefined);
      chunks.current = [];
      r.ondataavailable = (e) => { if (e.data.size) chunks.current.push(e.data); };
      r.onstop = () => send(r.mimeType || mime || "audio/webm");
      rec.current = r;
      try {
        const AC = window.AudioContext ?? (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
        const c = new AC(); ctx.current = c;
        const an = c.createAnalyser(); an.fftSize = 256;
        c.createMediaStreamSource(s).connect(an);
        const buf = new Uint8Array(an.fftSize);
        const tick = () => {
          an.getByteTimeDomainData(buf);
          let peak = 0;
          for (const v of buf) peak = Math.max(peak, Math.abs(v - 128));
          setLevel(Math.min(1, peak / 64));
          raf.current = requestAnimationFrame(tick);
        };
        tick();
      } catch { /* meter is optional */ }
      r.start();
      started.current = Date.now();
      setSecs(0); setState("rec");
      timer.current = setInterval(() => {
        const t = Math.floor((Date.now() - started.current) / 1000);
        setSecs(t);
        if (t >= MAX_SECONDS) stop();
      }, 250);
    } catch (e) {
      cleanup(); setState("idle");
      setMsg(e instanceof DOMException && e.name === "NotAllowedError"
        ? "Microphone access was blocked. Allow it in the browser to use voice."
        : "Voice is not available right now.");
    }
  }

  function stop() {
    wantStop.current = true;
    const r = rec.current;
    if (r && r.state !== "inactive") r.stop();
    else { cleanup(); setState("idle"); }
  }

  async function send(mime: string) {
    cleanup();
    const blob = new Blob(chunks.current, { type: mime });
    if (blob.size < 800 || Date.now() - started.current < 400) { setState("idle"); return; }
    setState("busy");
    const ext = mime.includes("mp4") ? "m4a" : mime.includes("wav") ? "wav" : "webm";
    const fd = new FormData();
    fd.append("file", blob, `voice.${ext}`);
    try {
      const res = await fetch("/api/transcribe", { method: "POST", headers: apiHeaders(token), body: fd });
      if (res.status === 404 || res.status === 501 || res.status === 503) throw new Error("unavailable");
      const d = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error("failed");
      const text = String((d as { text?: string }).text ?? "").trim();
      if (text) onText(text); else setMsg("Nothing was recognised. Try again or type your question.");
    } catch {
      setMsg("Voice is not available right now.");
    } finally { setState("idle"); }
  }

  if (!supported) return null;
  const mm = `${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, "0")}`;
  const label = state === "rec" ? "Stop recording" : state === "busy" ? "Transcribing" : "Record a voice question";
  return (
    <>
      {state === "rec" && (
        <span className="rec" role="status" aria-label={`Recording ${mm}`}>
          <i className="meter"><b style={{ transform: `scaleX(${0.08 + level * 0.92})` }} /></i>
          <span>{mm} / 1:00</span>
        </span>
      )}
      <button
        type="button" className={`ghost ic mic${state === "rec" ? " on" : ""}`} aria-label={label} title={label}
        disabled={disabled || state === "busy"}
        onPointerDown={(e) => { touch.current = e.pointerType === "touch"; if (touch.current && state === "idle") start(); }}
        onPointerUp={() => { if (touch.current && state === "rec") stop(); }}
        onPointerCancel={() => { if (touch.current && state === "rec") stop(); }}
        onContextMenu={(e) => { if (touch.current) e.preventDefault(); }}
        onClick={() => { if (touch.current) return; if (state === "idle") start(); else if (state === "rec") stop(); }}
      >
        {state === "busy" ? <span className="muted small">...</span> : <MicIcon stop={state === "rec"} />}
      </button>
      {msg && <span className="warn small voicemsg" role="status">{msg}</span>}
    </>
  );
}
