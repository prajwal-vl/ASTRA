import { useState } from "react";
import { DEMOS, HAZARD_WINDOW, type Demo } from "../services/presets";
import { fmt } from "./ui";

/** One-click setups copied from our tests. They load a mission but don't start it. */
export default function DemoScenarios({ activeId, busy, onLoad }: { activeId: string | null; busy: boolean; onLoad: (d: Demo) => void }) {
  return (
    <div>
      <div className="flex flex-wrap gap-2">{DEMOS.map((d) => (
        <button key={d.id} className={`btn ${activeId === d.id ? "btn-primary" : "btn-ghost"}`} disabled={busy} title={d.tested}
          aria-pressed={activeId === d.id} onClick={() => onLoad(d)}>{d.name}</button>))}</div>
      <p className="text-[12.5px] text-muted mt-2">Hover over a demo to see its earlier test result. Results can change with other settings or speeds.</p>
    </div>
  );
}

/** Explains the loaded demo. The late hazard has to be added live, at the heights we tested. */
export function DemoBanner({ demo, live, onHazard }: { demo: Demo; live: any; onHazard: (x: number, y: number) => Promise<void> }) {
  const [sending, setSending] = useState(false);
  const agl: number | undefined = live?.frame?.truth?.agl;
  const target = live?.frame?.target;
  const added = (live?.obstacles || []).length > 0;
  const running = live?.status === "running";
  const inRange = agl != null && agl >= HAZARD_WINDOW.min && agl <= HAZARD_WINDOW.max;
  const missed = running && !added && agl != null && agl < HAZARD_WINDOW.min;
  return (
    <div className="panel px-5 py-3 mb-3 text-[12.5px] text-ink2" role="status">
      <div><b className="text-ink">Demo: {demo.name}.</b> {demo.what}</div>
      <div className="text-[11.5px] mt-0.5">In our test: {demo.tested} Other settings or speeds can change the result. Applying new settings below ends this demo.</div>
      {demo.hazard && <div className="flex flex-wrap items-center gap-2 mt-2">
        <button className="btn btn-sage !py-1.5" disabled={!running || !inRange || added || sending || !target}
          onClick={async () => { setSending(true); try { await onHazard(target[0], target[1]); } finally { setSending(false); } }}>Add the hazard now</button>
        <span className="text-[11.5px]">{added ? "A hazard has been added." : missed ? "Too low: press Reset and try again."
          : `Available from ${HAZARD_WINDOW.max} m down to ${HAZARD_WINDOW.min} m (now ${fmt(agl, 0)} m). Use 1x or 2x speed.`}</span>
      </div>}
    </div>
  );
}
