import { ChartLine, FlaskConical, Gauge, Menu, Mountain, PlaneLanding, type LucideIcon } from "lucide-react";
import { Suspense, useState } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import { useChannel } from "../hooks/useChannel";
import { useSim } from "../stores/simulation";

interface Section { label: string; to: string; icon: LucideIcon; pages?: [string, string][] }

/** Five places in the sidebar. Related tools share a section and appear as tabs at the top of the page. */
const SECTIONS: Section[] = [
  { label: "Overview", to: "/app", icon: Gauge },
  { label: "Landing", to: "/app/landing", icon: PlaneLanding },
  { label: "Rover", to: "/app/rover", icon: Mountain },
  { label: "Experiments", to: "/app/mission-control", icon: FlaskConical, pages: [
    ["Mission control", "/app/mission-control"], ["Scenarios", "/app/scenarios"], ["Rover faults", "/app/faults"],
    ["Batch experiments", "/app/experiments"], ["Controller comparison", "/app/comparison"], ["Learning lab", "/app/rl-lab"]] },
  { label: "Results", to: "/app/results", icon: ChartLine, pages: [
    ["Results", "/app/results"], ["Sensor fault evidence", "/app/evidence"], ["Telemetry", "/app/telemetry"]] },
];

/** Single live connection for the whole application: telemetry + events feed the store. */
function LiveBridge() {
  const ingest = useSim((s) => s.ingest);
  const pushEvent = useSim((s) => s.pushEvent);
  const setConnected = useSim((s) => s.setConnected);
  const c1 = useChannel("telemetry", ingest);
  useChannel("events", pushEvent);
  setTimeout(() => setConnected(c1), 0);
  return null;
}

export default function AppShell() {
  const [open, setOpen] = useState(false);
  const loc = useLocation();
  const connected = useSim((s) => s.wsConnected);
  const inSection = (s: Section) => (s.pages ? s.pages.some(([, to]) => loc.pathname === to) : s.to === "/app" ? loc.pathname === "/app" : loc.pathname.startsWith(s.to));
  const section = SECTIONS.find((s) => s.pages && inSection(s));
  return (
    <div className="app-root flex min-h-screen">
      <LiveBridge />
      <aside className={`fixed md:sticky top-0 z-40 h-screen w-[220px] shrink-0 border-r bg-[var(--cream)] flex flex-col md:translate-x-0 transition-transform ${open ? "translate-x-0" : "-translate-x-full"}`}>
        <Link to="/" className="flex items-center px-5 pt-6 pb-6" aria-label="ASTRA home"><img src="/logo.png" alt="ASTRA" className="h-6 w-auto select-none" draggable={false} /></Link>
        <nav className="px-3 flex-1 space-y-0.5" aria-label="Main">
          {SECTIONS.map((s) => {
            const active = inSection(s);
            const Icon = s.icon;
            return (
              <Link key={s.label} to={s.to} onClick={() => setOpen(false)} aria-current={active ? "page" : undefined}
                className={`flex items-center gap-3 rounded-[6px] px-3 py-2 text-[14px] transition-colors ${active ? "bg-[var(--sage)] text-ink font-medium" : "text-ink2 hover:bg-[var(--sage-soft)] hover:text-ink"}`}>
                <Icon size={16} strokeWidth={1.75} className={active ? "text-[var(--primary)]" : "text-muted"} aria-hidden />{s.label}
              </Link>);
          })}
        </nav>
        <div className="px-5 py-4 border-t text-[12px] text-ink2 flex items-center gap-2" role="status">
          <span className="dot" style={{ background: connected ? "var(--success)" : "var(--danger)" }} />{connected ? "Connected to the simulator" : "Not connected"}
        </div>
      </aside>
      {open && <div className="fixed inset-0 z-30 bg-black/20 md:hidden" onClick={() => setOpen(false)} />}
      <div className="flex-1 min-w-0">
        <div className="md:hidden sticky top-0 z-20 flex items-center justify-between px-4 py-3 border-b bg-[var(--cream)]">
          <button className="btn btn-ghost !px-2.5" onClick={() => setOpen(true)} aria-label="Open the menu"><Menu size={18} aria-hidden /></button>
          <img src="/logo.png" alt="ASTRA" className="h-5 w-auto" /><span className="w-10" />
        </div>
        {section && <div className="border-b bg-[var(--surface)]">
          <nav className="flex gap-1 overflow-x-auto px-4 md:px-9 max-w-[1680px] mx-auto" aria-label={section.label}>
            {section.pages!.map(([label, to]) => (
              <NavLink key={to} to={to} className={({ isActive }) => `px-3 py-3 text-[13px] whitespace-nowrap border-b-2 -mb-px transition-colors ${isActive
                ? "border-[var(--primary)] text-ink font-medium" : "border-transparent text-ink2 hover:text-ink"}`}>{label}</NavLink>))}
          </nav>
        </div>}
        <main key={loc.pathname} className="px-4 md:px-9 py-8 max-w-[1680px] mx-auto">
          <Suspense fallback={<div className="eyebrow">Loading…</div>}><Outlet /></Suspense>
        </main>
      </div>
    </div>
  );
}
