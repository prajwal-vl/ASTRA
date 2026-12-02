import { Field } from "./ui";

export interface StartValues { alt: number; vx: number; vy: number; vz: number }

/** Start height and speed. The simulation uses negative vz for falling, so the form shows it as downward speed. */
export default function StartConditionsCard({ value, onChange }: { value: StartValues; onChange: (v: Partial<StartValues>) => void }) {
  const input = (v: number, set: (n: number) => void) => (
    <input className="input num" type="number" step="any" value={Number.isFinite(v) ? v : ""}
      onChange={(e) => set(e.target.value === "" ? NaN : Number(e.target.value))} />);
  return (
    <div className="mt-3">
      <div className="eyebrow !text-[9.5px] mb-2">Start height and speed</div>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Start height [m]">{input(value.alt, (n) => onChange({ alt: n }))}</Field>
        <Field label="Downward speed [m/s]">{input(value.vz === 0 ? 0 : -value.vz, (n) => onChange({ vz: n === 0 ? 0 : -n }))}</Field>
        <Field label="Sideways speed, east [m/s]">{input(value.vx, (n) => onChange({ vx: n }))}</Field>
        <Field label="Sideways speed, north [m/s]">{input(value.vy, (n) => onChange({ vy: n }))}</Field>
      </div>
    </div>
  );
}
