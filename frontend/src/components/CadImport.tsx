import { OrbitControls } from "@react-three/drei";
import { Canvas } from "@react-three/fiber";
import { useEffect, useMemo, useState } from "react";
import { BufferAttribute, BufferGeometry } from "three";
import { api } from "../services/api";
import { blankLander } from "../services/landerImport";
import { ErrorNote, Field, fmt } from "./ui";

const MAX_BYTES = 60_000_000;
const NEEDS_UNITS = /\.(stl|obj|ply)$/i;

interface Cad {
  file: string; size_m: number[]; triangles: number; solid: boolean; parts: number | null; volume_m3: number | null;
  centre_of_mass_m: number[] | null; footprint_radius_m: number; ref_area_m2: number; leg_height_m: number | null;
  inertia_kg_m2: number[] | null; density_kg_m3: number | null; warnings: string[]; notes: string[];
  preview: { points: number[]; faces: number[] };
}

function Shape({ cad }: { cad: Cad }) {
  const geometry = useMemo(() => {
    const g = new BufferGeometry();
    g.setAttribute("position", new BufferAttribute(new Float32Array(cad.preview.points), 3));
    g.setIndex(cad.preview.faces);
    return g;
  }, [cad]);
  useEffect(() => () => geometry.dispose(), [geometry]);
  const scale = 2 / Math.max(...cad.size_m);
  return (
    <group rotation={[-Math.PI / 2, 0, 0]} position={[0, -cad.size_m[2] * scale / 2, 0]} scale={scale}>
      {/* the model uses z as up, but this view uses y */}
      <mesh geometry={geometry}><meshStandardMaterial color="#B9BEC9" metalness={0.35} roughness={0.55} side={2} flatShading /></mesh>
    </group>
  );
}

/** Measures a CAD file in the backend, then starts a lander with only the measured values filled in. */
export default function CadImport({ disabled, onUse }: { disabled: boolean; onUse: (lander: Record<string, any>, file: string) => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [units, setUnits] = useState("");
  const [up, setUp] = useState("z");
  const [mass, setMass] = useState("");
  const [name, setName] = useState("");
  const [body, setBody] = useState("moon");
  const [cad, setCad] = useState<{ result: Cad; mass: number | null } | null>(null);
  const [working, setWorking] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const needsUnits = !!file && NEEDS_UNITS.test(file.name);
  const change = (set: (v: string) => void) => (e: { target: { value: string } }) => { set(e.target.value); setCad(null); };

  const measure = async () => {
    if (!file) return;
    setErr(null); setCad(null); setWorking(true);
    try {
      if (file.size > MAX_BYTES) throw new Error("This file is too large. The limit is 60 MB.");
      const kg = mass.trim() ? Number(mass) : null;
      if (kg !== null && !(kg > 0)) throw new Error("Enter a mass above 0, or leave it empty.");
      const q = new URLSearchParams({ filename: file.name, up });
      if (needsUnits) q.set("units", units);
      if (kg !== null) q.set("mass", String(kg));
      setCad({ result: await api.upload<Cad>(`/api/cad/inspect?${q}`, file), mass: kg });
    } catch (e: any) { setErr(e.message); } finally { setWorking(false); }
  };
  const use = () => {
    if (!cad) return;
    const c = cad.result, round = (v: number) => Number(v.toPrecision(5));
    const id = name.trim().toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 40);
    if (id.length < 2) { setErr("Enter a lander name with at least 2 letters or numbers."); return; }
    const lander: Record<string, any> = { ...blankLander(), id, name: name.trim(), body };
    const L = lander.config.lander;
    L.footprint_radius = round(c.footprint_radius_m);
    L.ref_area = round(c.ref_area_m2);
    if (c.leg_height_m !== null) L.leg_height = round(c.leg_height_m);
    if (c.inertia_kg_m2) L.inertia_full = c.inertia_kg_m2.map(round);
    if (c.inertia_kg_m2 && cad.mass) lander.specs = { cad_total_mass_kg: cad.mass };
    lander.assumptions = [`Size, footprint, drag area${c.leg_height_m !== null ? ", centre-of-mass height" : ""}${c.inertia_kg_m2 ? " and inertia" : ""} `
      + `were measured from ${c.file}.${c.solid ? " These values assume the mass is spread evenly." : ""}`];
    onUse(lander, c.file);
  };

  const c = cad?.result;
  const v3 = (a: number[], d = 2) => a.map((x) => fmt(x, d)).join(" × ");
  return (
    <div className="mt-2">
      <p>Choose a STEP, IGES, STL, OBJ, PLY or GLB file. ASTRA measures its <b>shape only</b>. A shape doesn't show fuel, thrust or Isp, so you'll enter those next. The file isn't saved.</p>
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2 mt-2 items-end">
        <label className="block sm:col-span-2 lg:col-span-1"><span className="label">CAD file</span>
          <input className="input" type="file" accept=".step,.stp,.iges,.igs,.stl,.obj,.ply,.glb" disabled={disabled || working}
            onChange={(e) => { setFile(e.target.files?.[0] ?? null); setCad(null); setErr(null); }} /></label>
        {needsUnits && <Field label="Units (not stored in this file)"><select className="select" value={units} disabled={working} onChange={change(setUnits)}>
          <option value="">Choose…</option>{["mm", "cm", "m", "in", "ft"].map((u) => <option key={u} value={u}>{u}</option>)}</select></Field>}
        <Field label="Which way is up?"><select className="select" value={up} disabled={working} onChange={change(setUp)}>
          <option value="z">Z (most CAD files)</option><option value="y">Y (most GLB files)</option><option value="x">X</option></select></Field>
        <Field label="Total mass with full fuel [kg]"><input className="input num" inputMode="decimal" placeholder="needed for inertia" value={mass} disabled={working} onChange={change(setMass)} /></Field>
      </div>
      <button className="btn btn-sage mt-2" disabled={disabled || working || !file || (needsUnits && !units)} onClick={measure}>{working ? "Measuring…" : "Measure this model"}</button>
      <ErrorNote error={err} />
      {c && <div className="mt-3" role="status">
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          <div className="rounded-[12px] border overflow-hidden" style={{ height: 260 }} role="img" aria-label={`3D preview of ${c.file}`}>
            <Canvas camera={{ position: [2.4, 1.8, 2.4], fov: 45 }}>
              <ambientLight intensity={0.8} /><directionalLight position={[4, 6, 5]} intensity={1.6} />
              <Shape cad={c} /><OrbitControls enablePan={false} />
            </Canvas>
          </div>
          <div>
            <b className="text-ink">{c.file}</b>
            <ul className="mt-1 space-y-0.5">
              <li>Size: <b>{v3(c.size_m)} m</b> (length × width × height)</li>
              <li>{c.solid ? `Closed solid: ${fmt(c.volume_m3, 3)} m³` : "Not a closed solid"} · {c.triangles.toLocaleString()} triangles{c.parts !== null ? ` · ${c.parts} part${c.parts === 1 ? "" : "s"}` : ""}</li>
              <li>Footprint radius: {fmt(c.footprint_radius_m, 3)} m · drag area: {fmt(c.ref_area_m2, 3)} m²</li>
              <li>Centre-of-mass height above feet: {c.leg_height_m === null ? "can't be measured" : `${fmt(c.leg_height_m, 3)} m`}</li>
              <li>Inertia: {c.inertia_kg_m2 ? `${c.inertia_kg_m2.map((x) => fmt(x, 1)).join(", ")} kg m² (about x, y and z)` : c.solid ? "enter the mass, then measure again" : "can't be measured"}</li>
              {c.density_kg_m3 !== null && <li>Average density: {fmt(c.density_kg_m3, 0)} kg/m³ (check that this is realistic)</li>}
            </ul>
            {c.warnings.map((w) => <p key={w} className="text-warning mt-1">{w}</p>)}
            {c.notes.map((n) => <p key={n} className="text-muted mt-1">{n}</p>)}
          </div>
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 mt-3 items-end">
          <Field label="Lander name"><input className="input" maxLength={60} value={name} onChange={(e) => setName(e.target.value)} /></Field>
          <Field label="Where it lands"><select className="select" value={body} onChange={(e) => setBody(e.target.value)}><option value="moon">Moon</option><option value="mars">Mars</option></select></Field>
          <button className="btn btn-sage" disabled={disabled || !name.trim()} onClick={use}>Continue</button>
        </div>
      </div>}
    </div>
  );
}
