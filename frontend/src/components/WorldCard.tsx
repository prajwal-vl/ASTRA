import { usePoll } from "../hooks/useChannel";
import { api } from "../services/api";
import type { WorldProfile } from "../services/presets";
import { ErrorNote, fmt } from "./ui";

/** Planet physics for this mission, including what isn't simulated. */
export default function WorldCard({ worldId, vehicle, gravity, rho0, mission }: {
  worldId: string; vehicle: "lander" | "rover"; gravity?: number; rho0?: number;
  /** The settings of a mission with its own environment. */
  mission?: any;
}) {
  const { data, error } = usePoll(() => api.get<WorldProfile[]>("/api/worlds"), 0);
  const w = (data || []).find((x) => x.id === worldId);
  if (!w) return <ErrorNote error={error} />;
  if (mission) {
    const p = mission.planet, t = mission.terrain, air = p.rho0 > 0;
    return (
      <div className="text-[11.5px] text-ink2 space-y-1">
        <div><b className="text-ink">Custom environment ({w.name} look)</b> · gravity {fmt(p.gravity, 3)} m/s² · {air
          ? `air density ${fmt(p.rho0, 3)} kg/m³ · wind ${fmt(Math.hypot(p.wind[0], p.wind[1]), 1)} m/s · gusts ${fmt(p.gust_std, 1)} m/s` : "no air"}</div>
        <div><b>Ground:</b> {fmt(t.regional_slope_deg, 1)}° overall slope, {t.n_craters} craters, {fmt(t.rock_density_per_km2, 0)} rocks per km² · sun {fmt(mission.lidar?.sun_elevation_deg, 0)}° high</div>
        <div><b>Not simulated:</b> {w.not_simulated.join(", ")}</div>
      </div>
    );
  }
  const g = gravity ?? w.gravity;
  const air = rho0 ?? w.rho0;
  const custom = Math.abs(g - w.gravity) > 1e-6 || (vehicle === "lander" && Math.abs(air - w.rho0) > 1e-9);
  return (
    <div className="text-[11.5px] text-ink2 space-y-1">
      <div><b className="text-ink">{w.name}{custom ? " (custom physics)" : ""}</b> · gravity {fmt(g, 3)} m/s²{vehicle === "lander" ? (air > 0 ? ` · air density ${fmt(air, 3)} kg/m³` : " · no air") : ""}</div>
      <div><b>Simulated:</b> {w[vehicle].join(", ")}</div>
      <div><b>Not simulated:</b> {w.not_simulated.join(", ")}</div>
    </div>
  );
}
