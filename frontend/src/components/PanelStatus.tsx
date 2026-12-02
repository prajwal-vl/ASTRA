import { usePoll } from "../hooks/useChannel";
import { api } from "../services/api";
import { fmt } from "./ui";

interface Device {
  device_id: string; seconds_since_seen: number; packets: number; ignored: number; stale: boolean; message: string;
  active_faults: Record<string, { kind: string; value: number | boolean | null }>;
}

/** Fault panels that have sent messages to ASTRA. ASTRA can't tell a real board from Wokwi or the virtual panel. */
export default function PanelStatus({ names }: { names: Record<string, string> }) {
  const { data, error } = usePoll(() => api.get<{ timeout_s: number; devices: Device[] }>("/api/hardware/status"), 2000);
  return (
    <section className="panel p-5 mt-4 text-[12px] text-ink2">
      <div className="eyebrow">Fault panel · ESP32, Wokwi or virtual panel</div>
      {error && <p className="text-danger mt-1">{error}</p>}
      {!error && !data?.devices.length && <p className="mt-1">No panel has connected since ASTRA started. Follow <span className="num">hardware/README.md</span> to connect one.</p>}
      {data?.devices.map((d) => {
        const faults = Object.entries(d.active_faults);
        return (
          <div key={d.device_id} className="mt-2" role="status">
            <b className={d.stale ? "text-warning" : "text-ink"}>{d.stale ? "Not responding" : "Connected"}: {d.device_id}</b>
            {" "}· last message {fmt(d.seconds_since_seen, 1)} s ago · {d.packets} accepted{d.ignored > 0 ? ` · ${d.ignored} repeated or old messages ignored` : ""}
            <div>{faults.length ? <>Faults from this panel: <b>{faults.map(([c, f]) => `${names[c] ?? c} ${f.kind}${typeof f.value === "number" ? ` ${f.value}` : ""}`).join(", ")}</b></>
              : d.stale ? `No faults from this panel. ASTRA clears them after ${data.timeout_s} s without a message.` : "No faults from this panel."}</div>
            {d.message && d.message !== "ok" && <div className="text-warning">{d.message}</div>}
          </div>);
      })}
      <p className="text-muted mt-2">ASTRA can't tell if this is a real board, Wokwi or the virtual panel.</p>
    </section>
  );
}
