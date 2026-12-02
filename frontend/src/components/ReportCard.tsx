import { useEffect, useState } from "react";
import { usePoll } from "../hooks/useChannel";
import { api } from "../services/api";
import { downloadJson } from "../services/landerImport";
import { ErrorNote, Field, fmt } from "./ui";

interface Row {
  case: string; label: string; seed: number; passed: boolean; outcome?: string; abort?: boolean; error?: string;
  isolated?: Record<string, number>; landing_error_m?: number | null; fuel_kg?: number | null; site_changes?: number; failed_checks?: string[];
}
interface Card {
  id: string; preset: string; name: string; unchecked: boolean; created: number; total: number; rows: Row[];
  status: "starting" | "running" | "completed" | "failed" | "interrupted"; error?: string | null; notice?: string;
  groups: { case: string; label: string; passed: number; runs: number }[];
  seeds?: number[]; controller?: string; hazard_sensor?: string; code_fingerprint?: string; settings_fingerprint?: string;
}

/** Runs the saved preset, not changes made in the mission form. Always shows the number of runs and every failure. */
export default function ReportCard({ presetId }: { presetId: string }) {
  const [seeds, setSeeds] = useState(1);
  const [active, setActive] = useState(false);
  const [working, setWorking] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const latest = usePoll(() => api.get<Card | null>(`/api/report-card/latest?preset=${encodeURIComponent(presetId)}`), active ? 2000 : 0, [presetId, active]);
  const card = latest.data?.preset === presetId ? latest.data : null;
  const running = card?.status === "starting" || card?.status === "running";
  useEffect(() => { setActive(running); }, [running]);

  const act = async (path: string, body?: unknown) => {
    setWorking(true); setErr(null);
    try { await api.post(path, body); latest.refresh(); } catch (e: any) { setErr(e.message); } finally { setWorking(false); }
  };
  const done = card?.rows.length ?? 0;
  const passed = card?.rows.filter((r) => r.passed).length ?? 0;
  const failures = card?.rows.filter((r) => !r.passed) ?? [];
  const why = (r: Row) => r.error ? `error: ${r.error}` : [r.outcome !== "landed" && `outcome: ${r.outcome}`, r.abort && "used ABORT",
    `isolated: ${Object.entries(r.isolated ?? {}).map(([c, t]) => `${c} at ${fmt(t, 1)} s`).join(", ") || "none"}`,
    r.failed_checks?.length && `landing limits: ${r.failed_checks.join(", ")}`,
    r.case === "late_hazard" && `site changes: ${r.site_changes ?? 0}`].filter(Boolean).join("; ");

  return (
    <details className="rounded-[12px] border px-3 py-2.5 text-[13px] text-ink2">
      <summary className="cursor-pointer font-semibold text-ink">Report card (fixed simulation checks)</summary>
      <p className="mt-2">Tests the <b>saved vehicle</b> with PID and its own hazard sensor: a normal landing, a late hazard and each available drifting sensor. It ignores unsaved form changes and uses several CPU cores, so don't run it during a live demo.</p>
      <div className="flex flex-wrap items-end gap-2 mt-2">
        <Field label="Runs for each check"><select className="select" value={seeds} disabled={running || working} onChange={(e) => setSeeds(+e.target.value)}>
          <option value={1}>1 (quick)</option><option value={2}>2</option><option value={3}>3 (takes longest)</option></select></Field>
        {running ? <button className="btn btn-ghost" disabled={working} onClick={() => card && act(`/api/report-card/${card.id}/stop`)}>Stop</button>
          : <button className="btn btn-sage" disabled={working} onClick={() => act("/api/report-card", { preset: presetId, seeds })}>Run report card</button>}
      </div>
      <ErrorNote error={err || latest.error} />

      {card && <div className="mt-3" role="status">
        <div className="font-semibold text-ink">{card.name}{card.unchecked ? " · ! UNCHECKED vehicle" : ""}</div>
        <div>{running ? `Running: ${done}${card.total ? ` of ${card.total}` : ""} missions finished`
          : card.status === "completed" ? <>Passed <b>{passed} of {card.total}</b> simulation checks</>
            : <span className="text-danger">{card.status === "failed" ? "The report card failed to finish" : "The report card was stopped early"}: {done}{card.total ? ` of ${card.total}` : ""} missions finished. This isn't a full result.</span>}</div>
        {card.error && <div className="text-danger">{card.error}</div>}
        {card.groups.length > 0 && <ul className="mt-2 space-y-0.5">{card.groups.map((g) => <li key={g.case} className={g.passed === g.runs ? "" : "text-danger"}>
          {g.label}: {g.passed} of {g.runs} passed</li>)}</ul>}
        {failures.length > 0 && <div className="mt-2 text-danger"><b>Failures</b><ul className="list-disc pl-4">{failures.map((r) =>
          <li key={`${r.case}-${r.seed}`}>{r.label}, seed {r.seed}: {why(r)}</li>)}</ul></div>}
        {card.seeds && <p className="mt-2 text-muted">Run on {new Date(card.created * 1000).toLocaleString()} · seeds {card.seeds.join(", ")} · {card.controller?.toUpperCase()} · {card.hazard_sensor === "lidar" ? "LiDAR" : card.hazard_sensor}
          {" "}· code {card.code_fingerprint?.slice(0, 8)} · settings {card.settings_fingerprint?.slice(0, 8)}</p>}
        {card.notice && <p className="mt-1 text-muted">{card.notice}</p>}
        {!running && <button className="btn btn-ghost !py-1.5 mt-2" onClick={() => downloadJson(`astra_report_card_${card.preset}.json`, card)}>Download the full report card (JSON)</button>}
      </div>}
    </details>
  );
}
