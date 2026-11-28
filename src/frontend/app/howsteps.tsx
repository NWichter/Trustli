"use client";

import type { AgentReply } from "./lib";

const ANALYSIS: Record<string, string> = {
  afford_amount: "can I afford it",
  afford_payments: "bills and rent",
  bank_products: "what your bank offers",
  budget_plan: "a plan with your amounts",
  cash_until_salary: "money until payday",
  compare_months: "this month against last month",
  credit_check: "expected money in",
  goal_tracker: "your goal",
  income_vs_spending: "money in against money out",
  loan_interest: "mortgage interest",
  loans_overview: "your mortgage",
  money_diagram: "where your money goes",
  mortgage_monthly: "mortgage per month",
  next_salary: "your next salary",
  online_shops: "online shopping",
  pillar3a_paid: "pillar 3a paid in",
  plan_steps: "an action plan",
  price_increases: "price increases",
  rate_scenario: "a rate what-if",
  recurring_payments: "recurring payments",
  rent_check: "your rent",
  savings_goal: "a savings goal",
  savings_ideas: "where you could save",
  spending_by_category: "spending by category",
  spending_by_month: "spending by month",
  spending_filtered: "spending in one category",
  spending_vs_usual: "this month against usual",
  spending_year_over_year: "this year against last year",
  topics_and_goals: "your topics and goals",
  upcoming: "upcoming payments",
  booking_search: "a search in your bookings",
};

const plain = (id: string) => ANALYSIS[id] ?? id.replace(/_/g, " ");

export function plainTool(x: string): string {
  if (x === "run_recipe") return "Ran a calculation";
  const r = /^recipe:([a-z0-9_]+)/.exec(x);
  if (r) return `Ran a calculation: ${plain(r[1])}`;
  const a = /^action:([a-z0-9_]*)/.exec(x);
  if (a) {
    const k: Record<string, string> = { create_watch: "Created a reminder", save_memory: "Saved to memory", pin_widget: "Added to dashboard", pay_bill: "Prepared a payment" };
    return k[a[1]] ?? "Prepared an action";
  }
  if (x === "discussion") return "Talked it through";
  const t = x.replace(/[_:]+/g, " ").trim();
  return t.charAt(0).toUpperCase() + t.slice(1);
}

export function plainStep(s: string): string {
  return s
    .replace(/run_recipe\(([a-z0-9_]+)[^)]*\)/g, (_m, id) => `ran a calculation (${plain(id)})`)
    .replace(/run_recipe/g, "ran a calculation")
    .replace(/action:create_watch/g, "created a reminder");
}

export function modelName(model?: string | null): string {
  const m = /apertus[-_ ]?v?(\d+)[-.](\d+)[-_ ]?(\d+)b/i.exec(model ?? "");
  return m ? `Apertus v${m[1]}.${m[2]} ${m[3]}B` : "Apertus";
}

export type Step = { apertus: boolean; text: string };

export function howSteps(reply: AgentReply): Step[] {
  const t = reply.trust;
  const steps = t.steps ?? [];
  const out: Step[] = [];
  const planned = steps.find((s) => s.by === "apertus" && /^planned/.test(s.what));
  const fromStep = planned && (/run_recipe\(([a-z0-9_]+)/.exec(planned.what) ?? /planned(?: recipe|:) ([a-z0-9_]+)/.exec(planned.what));
  const fromTool = t.tools.map((x) => /^recipe:([a-z0-9_]+)/.exec(x)?.[1]).find(Boolean);
  const analysis = (fromStep && fromStep[1] !== "run_recipe" && fromStep[1] !== "no" ? fromStep[1] : null) ?? fromTool ?? null;
  const talk = t.tools.includes("discussion");
  const doc = t.documents[0];

  if (talk) {
    const n = (t.memory?.length ?? 0) || reply.figures.length;
    const byApertus = steps.some((s) => s.by === "apertus" && /talked through/.test(s.what));
    out.push(byApertus
      ? { apertus: true, text: `Apertus answered using ${n} of your ${n === 1 ? "fact" : "facts"}` }
      : { apertus: false, text: `Answered from ${n} of your facts` });
  } else if (planned) {
    out.push({ apertus: true, text: analysis ? `Apertus understood your question → chose: ${plain(analysis)}` : "Apertus understood your question and picked the data to look at" });
  } else if (analysis) {
    out.push({ apertus: false, text: `Your question was recognised → ${plain(analysis)}` });
  }
  if (doc) out.push({ apertus: false, text: `Used your document ${doc.replace(/\.(pdf|jpe?g|png)$/i, "")}, read inside the bank` });

  const nb = t.booking_ids.length;
  const nf = reply.figures.length;
  if (nf && !talk) {
    const src = nb ? `from ${nb} ${nb === 1 ? "booking" : "bookings"}` : doc ? "from your document" : "from your accounts";
    out.push({ apertus: false, text: `Code calculated ${nf} ${nf === 1 ? "number" : "numbers"} ${src}` });
  }
  const worded = steps.some((s) => s.by === "apertus" && /worded|wrote|wording/.test(s.what));
  if (worded) out.push({ apertus: true, text: "Apertus wrote the answer (numbers inserted by code)" });
  else if (!talk && nf) out.push({ apertus: false, text: "The answer text comes from the analysis; no model writes a number" });

  const fired = reply.guardrails.some((g) => g.triggered);
  if (reply.unverified.length) out.push({ apertus: false, text: `Checked: ${reply.unverified.length} ${reply.unverified.length === 1 ? "number has" : "numbers have"} no source – marked` });
  else if (nf) out.push({ apertus: false, text: `Checked: every number has a source ✓${fired ? " · a safety rule acted" : ""}` });
  else out.push({ apertus: false, text: fired ? "Checked: a safety rule changed or stopped part of this answer" : "Checked: no numbers in this answer ✓" });
  return out.slice(0, 5);
}

export function HowSteps({ reply }: { reply: AgentReply & { ms?: number } }) {
  const steps = howSteps(reply);
  const usedAi = steps.some((s) => s.apertus);
  const secs = reply.ms ? `${(reply.ms / 1000).toFixed(1)} s` : "";
  return (
    <div className="how">
      <p className="how-head small muted">{[usedAi ? `${modelName(reply.trust.model)} · Swiss AI · runs in the bank` : "Room's own checks · runs in the bank", secs].filter(Boolean).join(" · ")}</p>
      <ol className="how-steps small">
        {steps.map((s, i) => (
          <li key={i}>{s.apertus && <span className="how-ai">Apertus</span>}<span>{s.apertus ? s.text.replace(/^Apertus /, "") : s.text}</span></li>
        ))}
      </ol>
    </div>
  );
}
