import type { NavigationStatus } from "../services/types";
import { fmt, Panel } from "./ui";

const ROWS: [string, string, number][] = [
  ["k_low", "Final-descent rate factor", 3], ["hover_scale", "Hover-time multiplier", 2],
  ["uncertainty_k", "Site safety margin", 1], ["max_slope_deg", "Maximum slope [°]", 1],
  ["max_rock_height", "Maximum rock height [m]", 2],
];

/** Before and after values from the backend for each sensor that made guidance more careful. */
const fuelText = (f: any) => `Fuel estimate (with 10% extra): ${f.needed_kg == null ? "can't complete the landing" : `${fmt(f.needed_kg, 1)} kg`} needed, `
  + `${fmt(f.available_kg, 1)} kg left, ${fmt(f.reserve_kg, 0)} kg reserve. ${f.fits ? "Fits" : "Doesn't fit"} (approximate)`;

export default function GuidanceChangesCard({ changes, enabled, navigation }: {
  changes: any[]; enabled?: boolean; navigation?: NavigationStatus | null;
}) {
  return (
    <Panel eyebrow="Guidance" title="Cautious guidance" className="mt-4">
      {navigation && <div className="mb-3 text-[12px] text-ink2" role="status">
        <div><b className="text-ink">Navigation: {navigation.state.replace(/_/g, " ")}</b>
          {navigation.problems.length > 1 ? ` (also: ${navigation.problems.slice(1).map((p) => p.replace(/_/g, " ")).join(", ")})` : ""}</div>
        <div>Response: {navigation.response}</div>
        {navigation.fuel?.available_kg != null && <div>{fuelText(navigation.fuel)}</div>}
        {Object.keys(navigation.disputed_heights_m || {}).length > 0 && <div>Disputed heights: {Object.entries(navigation.disputed_heights_m)
          .map(([k, v]) => `${k.replace(/_/g, " ")} ${fmt(v, 1)} m`).join(", ")}{navigation.braking_for_lower_height ? " · braking for the lower one" : ""}</div>}
        {navigation.holding_sideways && <div>Holding still sideways for touchdown</div>}
        {navigation.missing?.length > 0 && <div>? Not reporting: {navigation.missing.map((c) => c.replace(/_/g, " ")).join(", ")}</div>}
        {navigation.no_safe_option.length > 0 && <div className="text-danger font-semibold">No safe option found ({navigation.no_safe_option.join(", ")})</div>}
      </div>}
      {!changes.length ? <p className="text-[12px] text-ink2">{enabled === false ? "Off for this mission."
        : enabled ? "On, but not triggered. It starts when ASTRA isolates a sensor." : "Not triggered."}</p>
        : changes.map((c) => <div key={`${c.channel}-${c.t}`} className="mb-4 overflow-x-auto">
          <div className="text-[12px] text-ink mb-1">{c.reason
            ? <><b>{String(c.state).replace(/_/g, " ")}</b> at {fmt(c.t, 1)} s · {String(c.channel).replace(/_/g, " ")}: {c.reason}</>
            : <><b>{String(c.channel).replace(/_/g, " ")}</b> isolated at {fmt(c.t, 1)} s</>}</div>
          {c.fuel?.available_kg != null && <div className="text-[11px] text-muted mb-1">{fuelText(c.fuel)}</div>}
          <table className="w-full text-[11.5px] text-ink2"><thead><tr className="text-left"><th>Setting</th><th>Before</th><th>After</th></tr></thead>
            <tbody>{ROWS.map(([k, label, digits]) => <tr key={k}><td>{label}</td><td className="num">{fmt(c.before?.[k], digits)}</td>
              <td className="num"><b>{fmt(c.after?.[k], digits)}</b></td></tr>)}</tbody></table>
        </div>)}
    </Panel>
  );
}
