"use client";

import { useEffect, useId, useRef, useState, type CSSProperties } from "react";

export type BotState = "calm" | "speaking" | "thinking" | "happy" | "surprised" | "wink" | "hint" | "done" | "cursor" | "chart" | "unlock";

export const ASSISTANT_COLORS = [
  { id: "petrol", label: "Petrol", hex: "#2E6B66" },
  { id: "blue", label: "Blue", hex: "#4A6FA5" },
  { id: "teal", label: "Teal", hex: "#3E8E8A" },
  { id: "green", label: "Green", hex: "#5E8A5A" },
  { id: "sand", label: "Sand", hex: "#A8916A" },
  { id: "terracotta", label: "Terracotta", hex: "#B2705A" },
  { id: "rose", label: "Rose", hex: "#B07688" },
  { id: "plum", label: "Plum", hex: "#7B5A7E" },
  { id: "slate", label: "Slate", hex: "#5E6B78" },
] as const;
export type AssistantColor = (typeof ASSISTANT_COLORS)[number]["id"];

export function colorOf(id: string | null | undefined) {
  return ASSISTANT_COLORS.find((c) => c.id === id) ?? ASSISTANT_COLORS[0];
}

export function glowOf(hex: string): string {
  const n = parseInt(hex.slice(1), 16);
  const r = (n >> 16) / 255, g = ((n >> 8) & 255) / 255, b = (n & 255) / 255;
  const max = Math.max(r, g, b), min = Math.min(r, g, b), d = max - min;
  let h = 0;
  if (d) {
    if (max === r) h = ((g - b) / d) % 6;
    else if (max === g) h = (b - r) / d + 2;
    else h = (r - g) / d + 4;
  }
  h = Math.round(((h * 60) + 360) % 360);
  return `hsl(${h} 46% 70%)`;
}

export function assistantVars(id: string | null | undefined): CSSProperties {
  const c = colorOf(id);
  return { ["--assistant" as string]: c.hex, ["--assistant-glow" as string]: glowOf(c.hex) };
}

/**
 * Round porcelain robot head with a classic headset and a navy face screen.
 * Pure SVG and CSS. Colours come from --bot-shell, --bot-headset, --bot-screen and --bot-glow
 * (the headset and glow default to the chosen assistant colour).
 */
export function TrustBot({ state: stateProp = "calm", size = 40, face = true, static: still = false, className = "", title, playful = true }: {
  state?: BotState;
  size?: number;
  face?: boolean;
  static?: boolean;
  className?: string;
  title?: string;
  playful?: boolean;
}) {
  const uid = useId().replace(/[^a-zA-Z0-9]/g, "");
  const root = useRef<HTMLSpanElement>(null);
  const [look, setLook] = useState({ x: 0, y: 0 });
  const [blink, setBlink] = useState(false);
  const [bump, setBump] = useState(0);
  const [move, setMove] = useState<"" | "tb-spin" | "tb-bump">("");
  const [flash, setFlash] = useState<{ text: string; size: number } | null>(null);
  const [mood, setMood] = useState<BotState | null>(null);
  const flashTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const lookTimers = useRef<ReturnType<typeof setTimeout>[]>([]);
  const lastReact = useRef("");
  const streak = useRef({ n: 0, at: 0 });
  const [visible, setVisible] = useState(true);
  const [reduced, setReduced] = useState(false);

  useEffect(() => {
    const mq = window.matchMedia?.("(prefers-reduced-motion: reduce)");
    if (!mq) return;
    setReduced(mq.matches);
    const on = () => setReduced(mq.matches);
    mq.addEventListener?.("change", on);
    return () => mq.removeEventListener?.("change", on);
  }, []);

  useEffect(() => {
    const el = root.current;
    if (!el || typeof IntersectionObserver === "undefined") return;
    const io = new IntersectionObserver((e) => setVisible(e[0]?.isIntersecting !== false));
    io.observe(el);
    return () => io.disconnect();
  }, []);

  const live = visible && !reduced;
  const state: BotState = stateProp === "unlock" && reduced ? "calm" : stateProp;

  useEffect(() => {
    if (!live) return;
    let t: ReturnType<typeof setTimeout>;
    const next = () => {
      t = setTimeout(() => {
        setBlink(true);
        setTimeout(() => setBlink(false), 140);
        next();
      }, 2600 + Math.random() * 3600);
    };
    next();
    return () => clearTimeout(t);
  }, [live]);

  useEffect(() => {
    if (still || !live) return;
    const move = (e: PointerEvent) => {
      const el = root.current;
      if (!el) return;
      const r = el.getBoundingClientRect();
      const dx = e.clientX - (r.left + r.width / 2), dy = e.clientY - (r.top + r.height / 2);
      const len = Math.hypot(dx, dy) || 1;
      const k = Math.min(1, len / 240);
      setLook({ x: (dx / len) * 2.2 * k, y: (dy / len) * 1.6 * k });
    };
    window.addEventListener("pointermove", move, { passive: true });
    return () => window.removeEventListener("pointermove", move);
  }, [still, live]);

  useEffect(() => () => {
    if (flashTimer.current) clearTimeout(flashTimer.current);
    lookTimers.current.forEach(clearTimeout);
  }, []);

  const poke = () => {
    if (!playful) return;
    const now = Date.now();
    streak.current = { n: now - streak.current.at < 2200 ? streak.current.n + 1 : 1, at: now };
    const symbols = ["chf", "franc", "check", "heart"];
    const pool = reduced ? symbols : ["spin", "bump", "wink", "happy", "look", ...symbols];
    let id: string;
    if (streak.current.n >= 5) {
      id = "gruezi";
      streak.current.n = 0;
    } else {
      const options = pool.filter((x) => x !== lastReact.current);
      id = options[Math.floor(Math.random() * options.length)];
    }
    lastReact.current = id;
    if (flashTimer.current) clearTimeout(flashTimer.current);
    lookTimers.current.forEach(clearTimeout);
    lookTimers.current = [];
    setFlash(null); setMood(null); setMove("");
    const glyph: Record<string, { text: string; size: number }> = {
      chf: { text: "CHF", size: 17 }, franc: { text: "₣", size: 24 }, check: { text: "✓", size: 24 }, heart: { text: "♥", size: 22 }, gruezi: { text: "Grüezi!", size: 11 },
    };
    if (glyph[id]) setFlash(glyph[id]);
    else if (id === "wink" || id === "happy") setMood(id);
    else if (id === "spin" || id === "bump") { setBump((b) => b + 1); setMove(id === "spin" ? "tb-spin" : "tb-bump"); }
    else if (id === "look") {
      [[-2.2, -0.6, 0], [2.2, -0.6, 280], [0, 0, 560]].forEach(([x, y, d]) => lookTimers.current.push(setTimeout(() => setLook({ x, y }), d)));
    }
    flashTimer.current = setTimeout(() => { setFlash(null); setMood(null); setMove(""); }, id === "gruezi" ? 1400 : 950);
  };

  const pose = state === "thinking" ? { x: 2.2, y: -3.6 } : look;
  const interactive = !still && live;
  const shown = flash;
  const view: BotState = mood ?? state;
  const g = (id: string) => `${id}-${uid}`;

  const eyes = (
    <g className={`tb-eyes${blink && (state === "calm" || state === "speaking" || state === "hint") ? " blink" : ""}`}>
      <ellipse className="tb-eye" cx="40" cy="46" rx="3.1" ry="4.3" />
      <ellipse className="tb-eye" cx="60" cy="46" rx="3.1" ry="4.3" />
    </g>
  );

  return (
    <span
      ref={root}
      className={`trustbot ${live ? "" : "paused"} ${playful ? "tb-int" : ""} ${className}`}
      data-state={state}
      style={{ width: size, height: size }}
      role={playful ? "button" : "img"}
      tabIndex={playful ? 0 : undefined}
      aria-label={title ?? "Trustli"}
      onClick={poke}
      onKeyDown={playful ? (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); poke(); } } : undefined}
    >
      <svg viewBox="0 0 100 100" width={size} height={size} key={bump} className={move} aria-hidden="true" focusable="false">
        <defs>
          <radialGradient id={g("shell")} cx="38%" cy="28%" r="80%">
            <stop offset="0" stopColor="#ffffff" />
            <stop offset="0.65" stopColor="var(--bot-shell, #F4F7F7)" />
            <stop offset="1" stopColor="#D5DDDF" />
          </radialGradient>
          <radialGradient id={g("cup")} cx="35%" cy="30%" r="80%">
            <stop offset="0" stopColor="#fff" stopOpacity="0.35" />
            <stop offset="1" stopColor="#000" stopOpacity="0.18" />
          </radialGradient>
          <radialGradient id={g("scr")} cx="50%" cy="38%" r="75%">
            <stop offset="0" stopColor="#12303f" />
            <stop offset="1" stopColor="var(--bot-screen, #0B1E2A)" />
          </radialGradient>
          <filter id={g("sh")} x="-20%" y="-20%" width="140%" height="160%">
            <feGaussianBlur stdDeviation="2.6" />
          </filter>
        </defs>

        <ellipse cx="50" cy="90" rx="30" ry="4.2" fill="#0B1E2A" opacity="0.16" filter={`url(#${g("sh")})`} />
        <path className="tb-band" d="M 13 52 C 13 -3, 87 -3, 87 52" fill="none" strokeWidth="4.6" strokeLinecap="round" />
        <rect x="14" y="17" width="72" height="66" rx="27" fill={`url(#${g("shell")})`} stroke="#C9D3D5" strokeWidth="0.8" />
        <path d="M 24 26 Q 34 19 50 19" fill="none" stroke="#fff" strokeOpacity="0.8" strokeWidth="2.2" strokeLinecap="round" />
        <rect x="22" y="29" width="56" height="42" rx="16" fill={`url(#${g("scr")})`} stroke="#183947" strokeWidth="1" />

        {face && (
          <g className="tb-face">
            {shown ? (
              <text x="50" y={shown.size < 20 ? 56 : 58} textAnchor="middle" className="tb-glyph tb-chf" fontSize={shown.size} fontWeight="700">{shown.text}</text>
            ) : view === "unlock" ? (
              <g className="tb-lock">
                <rect className="tb-lockbody" x="40" y="50" width="20" height="14" rx="3" />
                <path className="tb-line tb-shackle" d="M 44.5 50 V 44 a 5.5 5.5 0 0 1 11 0 V 50" strokeWidth="3" />
                <circle cx="50" cy="57" r="1.8" fill="#0b1e2a" />
              </g>
            ) : view === "chart" ? (
              <g>
                <rect className="tb-bar b1" x="35" y="47" width="7" height="14" rx="1.5" />
                <rect className="tb-bar b2" x="46.5" y="38" width="7" height="23" rx="1.5" />
                <rect className="tb-bar b3" x="58" y="43" width="7" height="18" rx="1.5" />
              </g>
            ) : view === "cursor" ? (
              <g>
                <text x="36" y="56" className="tb-glyph" fontSize="19" fontWeight="700">$</text>
                <rect className="tb-cursor" x="48" y="54" width="11" height="3.2" rx="1.4" />
              </g>
            ) : view === "done" ? (
              <path className="tb-line tb-check" d="M 38 50 L 47 59 L 63 41" strokeWidth="4.2" />
            ) : (
              <g style={{ transform: `translate(${pose.x}px, ${pose.y}px)` }} className="tb-look">
                {(view === "calm" || view === "speaking" || view === "thinking" || view === "hint") && eyes}
                {view === "happy" && (
                  <>
                    <path className="tb-line" d="M 35.5 49 Q 40 41 44.5 49" />
                    <path className="tb-line" d="M 55.5 49 Q 60 41 64.5 49" />
                  </>
                )}
                {view === "surprised" && (
                  <>
                    <circle className="tb-ring" cx="40" cy="45" r="4.4" />
                    <circle className="tb-ring" cx="60" cy="45" r="4.4" />
                  </>
                )}
                {view === "wink" && (
                  <>
                    <ellipse className="tb-eye" cx="40" cy="46" rx="3.1" ry="4.3" />
                    <path className="tb-line" d="M 55.5 46.5 H 64.5" />
                  </>
                )}

                {(view === "calm" || view === "wink") && <path className="tb-line" d="M 44.5 58 Q 50 62 55.5 58" />}
                {view === "happy" && <path className="tb-line" d="M 43.5 57 Q 50 64 56.5 57" />}
                {view === "surprised" && <ellipse className="tb-ring" cx="50" cy="59" rx="2.8" ry="3.4" />}
                {view === "speaking" && <ellipse className="tb-mouth" cx="50" cy="59" rx="4.4" ry="2.6" />}
                {view === "hint" && <path className="tb-line" d="M 45 59 H 55" />}
                {view === "thinking" && (
                  <g>
                    <circle className="tb-dot d1" cx="43" cy="60" r="1.9" />
                    <circle className="tb-dot d2" cx="50" cy="60" r="1.9" />
                    <circle className="tb-dot d3" cx="57" cy="60" r="1.9" />
                  </g>
                )}
              </g>
            )}
            {view === "hint" && (
              <g className="tb-warn">
                <path d="M 71 36 V 46" stroke="#F2A33A" strokeWidth="3" strokeLinecap="round" fill="none" />
                <circle cx="71" cy="52" r="1.8" fill="#F2A33A" />
              </g>
            )}
          </g>
        )}

        <ellipse className="tb-cup" cx="11.5" cy="52" rx="7.2" ry="12" />
        <ellipse cx="11.5" cy="52" rx="7.2" ry="12" fill={`url(#${g("cup")})`} />
        <ellipse className="tb-cup" cx="88.5" cy="52" rx="7.2" ry="12" />
        <ellipse cx="88.5" cy="52" rx="7.2" ry="12" fill={`url(#${g("cup")})`} />

        <path className="tb-boom" d="M 9 63 C 9 80, 20 88, 36 88" fill="none" strokeWidth="2.4" strokeLinecap="round" />
        <circle className="tb-mic" cx="38.5" cy="88" r="3.4" />
        <circle className={`tb-led${state === "speaking" ? " on" : state === "thinking" ? " on think" : ""}`} cx="38.5" cy="88" r="1.4" />
      </svg>
    </span>
  );
}
