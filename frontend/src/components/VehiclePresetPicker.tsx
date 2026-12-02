import { usePoll } from "../hooks/useChannel";
import { api } from "../services/api";
import type { PresetSummary, VehicleModule } from "../services/presets";
import { ErrorNote, Field, fmt } from "./ui";

/** Vehicle picker. The parent applies the choice; this component only shows presets and the settings in use. */
export default function VehiclePresetPicker({ module, activeId, resolved, busy, onChoose, refresh = 0 }: {
  module: VehicleModule; activeId: string | null; resolved: any; busy: boolean; onChoose: (id: string | null) => void; refresh?: number;
}) {
  const { data, error } = usePoll(() => api.get<PresetSummary[]>(`/api/presets?module=${module}`), 0, [module, refresh]);
  const presets = data || [];
  const active = presets.find((p) => p.id === activeId);
  const L = resolved?.lander;
  const sensor = resolved?.lidar?.sensor === "camera" ? "camera" : "LiDAR";
  return (
    <div>
      <Field label="Vehicle">
        <select className="select" value={activeId ?? ""} disabled={busy} onChange={(e) => onChoose(e.target.value || null)}>
          <option value="">Custom (no preset)</option>
          {activeId && !active && <option value={activeId}>{activeId}</option>}
          {presets.map((p) => <option key={p.id} value={p.id}>{p.name}{p.simplified ? " (simplified)" : ""}{p.custom ? " (yours, unchecked)" : ""}</option>)}
        </select>
      </Field>
      {busy && <p className="text-[11.5px] text-muted mt-2">Setting up the mission…</p>}
      <ErrorNote error={error} />
      {activeId && resolved && <div className="mt-2 text-[11.5px] text-ink2">
        <b>Starting settings:</b>{" "}
        {module === "touchdown" && L
          ? <>{fmt(L.dry_mass, 0)} kg dry + {fmt(L.fuel_mass, 0)} kg fuel · {fmt(L.max_thrust, 0)} N · gravity {fmt(resolved.planet?.gravity, 3)} m/s² · hazard sensor: {sensor}</>
          : <>{resolved.rover_mass ? `${fmt(resolved.rover_mass, 0)} kg` : "standard mass"} · gravity {fmt(resolved.gravity, 3)} m/s² · {fmt(resolved.wheel_torque, 2)} N·m per wheel{resolved.vehicle ? ` · ${fmt(resolved.vehicle.length, 2)} × ${fmt(resolved.vehicle.width, 2)} m, ${fmt(resolved.vehicle.wheel_radius * 2, 3)} m wheels` : ""} · {fmt(resolved.battery_capacity_wh, 0)} Wh battery{resolved.power_source_w ? ` + ${fmt(resolved.power_source_w, 0)} W power source` : ""}</>}
      </div>}
      {activeId === "vikram" && resolved?.lidar && <p className="text-[11.5px] text-warning mt-2">
        {sensor === "LiDAR" ? "LiDAR replaces Vikram's real landing camera in this setup."
          : "Camera mode needs sunlight. It labels each site SAFE, UNSAFE or UNCERTAIN, and never calls a shadowed site safe."}</p>}
      {active?.simplified && <p className="text-[11.5px] text-warning mt-2">
        Simplified: it uses the standard ASTRA rover's size, wheels and 3D model.</p>}
      {active?.custom && <p className="text-[11.5px] text-warning mt-2">
        Unchecked vehicle: ASTRA hasn't compared its values with real hardware.{module === "touchdown" ? " The 3D view uses ASTRA's standard model." : ""}</p>}
      {active && active.assumptions.length > 0 && <details className="mt-2 text-[11.5px] text-ink2">
        <summary className="cursor-pointer">Assumptions ({active.assumptions.length})</summary>
        <ul className="list-disc pl-4 mt-1 space-y-1">{active.assumptions.map((a) => <li key={a}>{a}</li>)}</ul>
      </details>}
    </div>
  );
}
