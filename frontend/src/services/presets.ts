// Vehicle presets, worlds and pre-flight: shared types and helpers. The backend is the source of truth.
import { api } from "./api";

export type VehicleModule = "touchdown" | "rover";

export interface PresetSummary {
  id: string; module: VehicleModule; body: string | null; name: string; description: string | null;
  custom: boolean; simplified: boolean; assumptions: string[]; thrust_to_weight?: number; time_scale?: number;
  terrain_warnings?: Record<string, string>;
}

/** GET /api/{touchdown|rover}/config. `active` was requested; `resolved` is every setting the mission started with. */
export interface SessionConfig {
  active: Record<string, any> | null; resolved: Record<string, any> | null; preset: string | null;
  run_uid: string | null; status: string | null;
}

export interface WorldProfile {
  id: string; name: string; version: number; gravity: number; rho0: number; airless: boolean;
  lander: string[]; rover: string[]; not_simulated: string[];
}

export type Verdict = "impossible" | "risky" | "no_problem_found";

export interface PreflightResult {
  overall: "green" | "amber" | "red"; verdict: Verdict;
  checks: { name: string; status: "green" | "amber" | "red"; value: number | null; threshold: string; message: string }[];
  landing_envelope: {
    verdict: Verdict | "unknown"; reasons: string[]; start_height_m: number; down_speed_mps: number; side_speed_mps: number;
    touchdown_limit_mps: number; best_case_impact_mps: number | null; planning_stop_height_m: number | null;
    planning_impact_mps: number | null; assumptions: string[];
  };
}

/** First settings for a preset. None are needed now: Vikram starts with its own landing camera. */
export const DEMO_OVERRIDES: Record<string, Record<string, any>> = {};

export interface Demo { id: string; name: string; what: string; tested: string; hazard?: boolean; preset?: string; overrides: Record<string, any> }

/** Heights for adding the late hazard. It was tested at about 120 m and 60 m, but not in between. */
export const HAZARD_WINDOW = { min: 60, max: 120 };

/** Exact setups from our tests (BUILD_PLAN.md and FINAL_STATUS_REPORT.md). They use Vikram unless `preset` is set. Only change them if you test them again. */
export const DEMOS: Demo[] = [
  { id: "normal", name: "Normal landing", what: "Vikram lands with its own camera. No faults or added hazards.",
    tested: "it landed 0.20 m from the target with 70.6 kg of fuel left (seed 101).", overrides: { seed: 101 } },
  { id: "velocimeter", name: "Speed sensor fault", what: "From 20 s, the velocimeter's vertical speed slowly drifts, but its readings still look normal.",
    tested: "ASTRA isolated only the velocimeter after 6.0 s and landed 0.18 m from the target (seed 402).",
    overrides: { seed: 402, fault_schedule: [{ channel: "velocimeter", kind: "drift", trigger: "time", at: 20, value: 0.15, axis: 2 }] } },
  { id: "two-faults", name: "Two faults", what: "The velocimeter starts drifting at 20 s and the radar at 30 s. ASTRA doesn't know which sensors are faulty.",
    tested: "ASTRA found both without isolating a working sensor: the velocimeter after 6.0 s and the radar after 18.5 s. It landed 1.15 m from the target (seed 403).",
    overrides: { seed: 403, fault_schedule: [{ channel: "velocimeter", kind: "drift", trigger: "time", at: 20, value: 0.15, axis: 2 },
      { channel: "altimeter", kind: "drift", trigger: "time", at: 30, value: 0.5 }] } },
  { id: "radar", name: "Radar fault", what: "The radar slowly drifts by 1 m/s from 20 s, but its readings still look normal.",
    tested: "ASTRA isolated only the radar after 2.0 s and landed with 43.5 kg of fuel left (seed 401).",
    overrides: { seed: 401, fault_schedule: [{ channel: "altimeter", kind: "drift", trigger: "time", at: 20, value: 1 }] } },
  { id: "hazard", name: "Late hazard", what: "Start the mission, then add a hazard at the landing site near the ground. Vikram's camera has to find it.", hazard: true,
    tested: "with the hazard added at about 120 m or 60 m, it changed landing site once and landed safely (seed 301). Heights in between weren't tested.",
    overrides: { seed: 301 } },
  { id: "impossible", name: "Impossible start", what: "Starts at 1500 m, falling at 82.4 m/s. Check the crash warning before starting.",
    tested: "the warning said impossible, and it crashed after about 23 s of mission time (seed 101).",
    overrides: { seed: 101, initial_position: [0, 0, 1500], initial_velocity: [0, 0, -82.4] } },
  { id: "ai-guard", name: "AI guard", preset: "astra_default_mars",
    what: "On Mars, a neural network that copies PID starts too high for its training (2900 m; trained for 400-1500 m). The guard is set to switch to PID. This isn't Vikram or reinforcement learning.",
    tested: "the guard noticed an unusual speed and switched to PID, which landed 0.69 m from the target (seed 777). This doesn't show that the network would have crashed without the guard.",
    overrides: { seed: 777, controller: "ppo", ppo_guard: "fallback" } },
];

/** The normal /config request drops the active preset, so ask first. Returns true if it's OK to continue. */
export async function confirmReplacePreset(module: VehicleModule): Promise<boolean> {
  const c = await api.get<SessionConfig>(`/api/${module}/config`);
  return !c.preset || window.confirm(`This replaces the "${c.preset}" vehicle preset with a custom setup and resets the mission. Continue?`);
}
