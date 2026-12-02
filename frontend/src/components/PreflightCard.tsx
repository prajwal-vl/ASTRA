import { useEffect, useState } from "react";
import { api } from "../services/api";
import type { PreflightResult, Verdict } from "../services/presets";
import { ErrorNote, fmt } from "./ui";

const VIEW: Record<Verdict, { icon: string; title: string; color: string }> = {
  impossible: { icon: "✕", title: "Impossible in this model", color: "var(--danger)" },
  risky: { icon: "!", title: "Risky", color: "var(--warning)" },
  no_problem_found: { icon: "✓", title: "No problem found in this check", color: "var(--success)" },
};
const COLOR = { green: "var(--success)", amber: "var(--warning)", red: "var(--danger)" };

/** Checks the values on the form before they are applied. Ignores replies for older values. `request` null = not valid. */
export default function PreflightCard({ request }: { request: Record<string, any> | null }) {
  const [result, setResult] = useState<PreflightResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const key = request ? JSON.stringify(request) : "";
  useEffect(() => {
    let current = true;
    setResult(null); setError(null);
    if (!key) return;
    const timer = window.setTimeout(() => {
      api.post<PreflightResult>("/api/touchdown/preflight", JSON.parse(key))
        .then((r) => { if (!current) return; if (VIEW[r.verdict] && r.landing_envelope) setResult(r); else setError("The backend is out of date. Restart it, then refresh this page."); })
        .catch((e) => { if (current) setError(e.message); });
    }, 400);
    return () => { current = false; window.clearTimeout(timer); };
  }, [key]);

  if (!key) return <p className="text-[11.5px] text-warning mt-3">Enter a number in every start field to run the check.</p>;
  if (error) return <div className="mt-3"><ErrorNote error={error} /></div>;
  if (!result) return <p className="text-[11.5px] text-muted mt-3">Checking these values…</p>;
  return <PreflightView result={result} />;
}

export function PreflightView({ result }: { result: PreflightResult }) {
  const v = VIEW[result.verdict];
  const e = result.landing_envelope;
  const problems = result.checks.filter((c) => c.status !== "green");
  return (
    <div className="mt-3 rounded-[12px] px-3 py-2.5 text-[11.5px] text-ink2" style={{ border: `1px solid ${v.color}` }} role="status">
      <div className="font-semibold text-[12.5px]" style={{ color: v.color }}>{v.title}</div>
      <div className="mt-1">Best-case impact: <b>{fmt(e.best_case_impact_mps, 1)} m/s</b> (limit {fmt(e.touchdown_limit_mps, 1)} m/s)</div>
      <div>Planning estimate: {e.planning_stop_height_m != null ? <>can stop about <b>{fmt(e.planning_stop_height_m, 0)} m</b> above ground</>
        : e.planning_impact_mps != null ? <>hits at about <b>{fmt(e.planning_impact_mps, 1)} m/s</b></> : "not available"}</div>
      {problems.length > 0 && <ul className="mt-2 space-y-1">{problems.map((c) => <li key={c.name}>
        <b style={{ color: COLOR[c.status] }}>{c.status === "red" ? "Problem" : "Warning"} · {c.name.replace(/_/g, " ")}:</b> {c.message}</li>)}</ul>}
      <details className="mt-2"><summary className="cursor-pointer">How this check works</summary>
        <ul className="list-disc pl-4 mt-1 space-y-1">{e.assumptions.map((a) => <li key={a}>{a}</li>)}</ul></details>
      <p className="mt-2 text-muted">Approximate check. It doesn't guarantee a safe landing.</p>
    </div>
  );
}
