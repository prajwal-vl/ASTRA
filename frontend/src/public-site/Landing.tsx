import Lenis from "lenis";
import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { scrollState } from "./PlanetScene";

const PlanetScene = lazy(() => import("./PlanetScene"));

const NAV = [["Overview", "overview"], ["Landing", "touchdown"], ["Rover", "rover"], ["Custom missions", "technology"],
  ["Results", "research"], ["Get started", "docs"]] as const;

function useReveal() {
  useEffect(() => {
    const els = Array.from(document.querySelectorAll(".reveal"));
    const io = new IntersectionObserver((entries) => entries.forEach((e) => {
      if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target); }
    }), { threshold: 0.15, rootMargin: "0px 0px -8% 0px" });
    els.forEach((el) => io.observe(el));
    return () => io.disconnect();
  }, []);
}

const d = (ms: number) => ({ transitionDelay: `${ms}ms` });

function Section({ id, children, align = "left" }: { id: string; children: React.ReactNode; align?: "left" | "right" | "center" }) {
  const j = align === "right" ? "md:ml-auto" : align === "center" ? "mx-auto text-center" : "";
  return (
    <section id={id} className="relative min-h-screen flex items-center px-4 md:px-12 py-24">
      <div className={`w-full max-w-[560px] ${j}`}>{children}</div>
    </section>
  );
}

export default function Landing() {
  const [scrolled, setScrolled] = useState(false);
  const lenisRef = useRef<Lenis | null>(null);
  useReveal();
  useEffect(() => {
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const lenis = reduce ? null : new Lenis({ lerp: 0.085 });
    lenisRef.current = lenis;
    let raf = 0;
    const onScroll = () => {
      const max = document.documentElement.scrollHeight - window.innerHeight;
      scrollState.progress = max > 0 ? Math.min(1, Math.max(0, window.scrollY / max)) : 0;
      setScrolled(window.scrollY > 40);
    };
    const loop = (t: number) => { lenis?.raf(t); onScroll(); raf = requestAnimationFrame(loop); };
    raf = requestAnimationFrame(loop);
    return () => { cancelAnimationFrame(raf); lenis?.destroy(); };
  }, []);
  const go = (id: string) => {
    const el = document.getElementById(id);
    if (!el) return;
    lenisRef.current ? lenisRef.current.scrollTo(el, { offset: 0 }) : el.scrollIntoView({ behavior: "smooth" });
  };

  return (
    <div className="land relative min-h-screen overflow-x-hidden">
      <div className="fixed inset-0 z-0" aria-hidden><Suspense fallback={null}><PlanetScene /></Suspense></div>
      <div className="fixed inset-0 z-[1] pointer-events-none" style={{ background: "radial-gradient(ellipse at 30% 40%, transparent 30%, rgba(2,4,8,.55) 100%)" }} />

      <header className={`fixed top-0 inset-x-0 z-30 transition-all duration-500 ${scrolled ? "py-3" : "py-6"}`}>
        <div className={`mx-4 md:mx-10 flex items-center justify-between px-4 md:px-6 py-3 ${scrolled ? "glass" : ""}`}>
          <button onClick={() => go("hero")} className="flex items-center gap-3 text-left">
            <img src="/logo.png" alt="ASTRA" className="h-6 md:h-7 w-auto select-none" draggable={false} />
            <span className="hidden lg:inline land-eyebrow !text-[10px] !tracking-[.2em] opacity-70">Touchdown &amp; Rover Autonomy</span>
          </button>
          <nav className="hidden lg:flex items-center gap-6 xl:gap-7 text-[13px] text-white/70">
            {NAV.map(([label, id]) => <button key={id} onClick={() => go(id)} className="hover:text-white transition-colors whitespace-nowrap">{label}</button>)}
          </nav>
          <Link to="/app" className="rounded-full bg-[#dfeedd] text-[#16241b] px-4 py-2 text-[13px] font-medium hover:bg-white transition-colors whitespace-nowrap">Enter ASTRA</Link>
        </div>
      </header>

      <main className="relative z-10">
        <section id="hero" className="min-h-screen flex items-center px-4 md:px-12 pt-28 pb-16">
          <div className="max-w-[760px]">
            <div className="land-eyebrow reveal" style={d(0)}>Planetary landing and rover autonomy</div>
            <h1 className="h-display reveal text-[clamp(44px,8.2vw,112px)] mt-6" style={d(120)}>
              When a sensor lies,<br /><em className="text-[#c7e0bd]">the lander should still land.</em>
            </h1>
            <p className="reveal mt-7 max-w-[560px] text-[15px] md:text-[17px] leading-relaxed text-white/70" style={d(260)}>
              ASTRA is a test lab for planetary lander and rover software. Fly Moon and Mars landings, add sensor faults and
              late hazards, build your own mission from CAD or JSON, and see why ASTRA made each decision. Everything runs in simulation.
            </p>
            <div className="reveal mt-10 flex flex-wrap gap-3" style={d(380)}>
              <button onClick={() => go("overview")} className="rounded-full bg-[#dfeedd] text-[#16241b] px-6 py-3 text-sm font-medium hover:bg-white transition">Explore ASTRA</button>
              <Link to="/app" className="rounded-full glass px-6 py-3 text-sm hover:bg-white/10 transition">Open ASTRA</Link>
            </div>
          </div>
          <div className="absolute bottom-8 left-1/2 -translate-x-1/2 land-eyebrow opacity-60 animate-pulse">Scroll</div>
        </section>

        <Section id="overview">
          <div className="land-eyebrow reveal">01 — Platform</div>
          <h2 className="h-display reveal text-5xl md:text-6xl mt-4" style={d(100)}>One lab for landers and rovers.</h2>
          <p className="reveal mt-6 text-white/70 leading-relaxed" style={d(200)}>
            ASTRA tests how a spacecraft works out where it is, which sensors to trust and where it's safe to land, when the
            ground is unknown and its own sensors may fail. Every number comes from a simulation run, and every decision is
            saved with the evidence behind it.
          </p>
          <div className="reveal grid grid-cols-2 gap-3 mt-8" style={d(300)}>
            {[["6-DOF", "lander physics, Moon and Mars"], ["Sensor groups", "a filter for each, so a faulty sensor can be left out"], ["CAD and JSON", "build and share your own mission"], ["384 tests", "automated software checks passing"]].map(([a, b]) => (
              <div key={a} className="glass p-4"><div className="h-display text-2xl">{a}</div><div className="text-xs text-white/60 mt-1">{b}</div></div>))}
          </div>
        </Section>

        <Section id="touchdown" align="right">
          <div className="land-eyebrow reveal">02 — Landing</div>
          <h2 className="h-display reveal text-5xl md:text-6xl mt-4" style={d(100)}>Find the faulty sensor. Land with the rest.</h2>
          <p className="reveal mt-6 text-white/70 leading-relaxed" style={d(200)}>
            Fly a Vikram-style lander on the Moon, or InSight-class and reference landers on Mars. ASTRA runs a navigation filter
            for every group of sensors, so when a radar, TRN or velocimeter slowly drifts, it can find the faulty one and keep
            landing with the others. Its camera or LiDAR checks the site as it descends and moves to a safer one if a hazard appears.
          </p>
          <ul className="reveal mt-6 space-y-2 text-sm text-white/65" style={d(300)}>
            <li>— One or two drifting sensors found during descent</li><li>— Late hazards found by the landing camera</li><li>— A crash warning before an impossible start</li>
          </ul>
        </Section>

        <Section id="rover">
          <div className="land-eyebrow reveal">03 — Rover</div>
          <h2 className="h-display reveal text-5xl md:text-6xl mt-4" style={d(100)}>When the rover breaks, the plan should bend.</h2>
          <p className="reveal mt-6 text-white/70 leading-relaxed" style={d(200)}>
            Drive Pragyan on Moon-style ground or Perseverance on Mars, at their published main sizes, with six-wheel physics.
            Add sensor dropouts, terrain mistakes, power drains or weak wheels. ASTRA spots each fault, re-plans its route and
            returns to the lander, while a fixed-rule rover faces the same conditions.
          </p>
        </Section>

        <Section id="workflow" align="center">
          <div className="land-eyebrow reveal">04 — Unified autonomy workflow</div>
          <h2 className="h-display reveal text-5xl md:text-6xl mt-4" style={d(100)}>Sense → Estimate → Predict → Decide → Act → Verify → Adapt</h2>
          <div className="reveal mt-10 flex flex-wrap justify-center gap-2" style={d(250)}>
            {["Sense", "Estimate", "Predict", "Decide", "Act", "Verify", "Adapt"].map((s, i) => (
              <span key={s} className="glass px-4 py-2 text-sm" style={{ transitionDelay: `${300 + i * 70}ms` }}>{s}</span>))}
          </div>
          <p className="reveal mt-8 text-white/60 text-sm" style={d(400)}>Each step is a real part of the software, and every decision is saved so you can check it afterwards.</p>
        </Section>

        <Section id="technology" align="right">
          <div className="land-eyebrow reveal">05 — Custom missions</div>
          <h2 className="h-display reveal text-5xl md:text-6xl mt-4" style={d(100)}>Your spacecraft. Your planet.</h2>
          <div className="reveal glass p-6 mt-8 font-mono text-[12px] leading-7 text-white/75" style={d(220)}>
            <div className="flex justify-between gap-4"><span>Spacecraft</span><span className="text-right">CAD, JSON or a built-in lander</span></div>
            <div className="flex justify-between gap-4"><span>Environment</span><span className="text-right">gravity, air, wind, ground, sunlight</span></div>
            <div className="flex justify-between gap-4"><span>Sensors</span><span className="text-right">radar, laser, TRN, velocimeter, cameras</span></div>
            <div className="flex justify-between gap-4"><span>Faults</span><span className="text-right">drift, dropout or extra noise</span></div>
            <div className="flex justify-between gap-4"><span>Checks</span><span className="text-right">missing values, limits, thrust, fuel</span></div>
            <div className="flex justify-between gap-4 text-white/45"><span>Required values</span><span className="text-right">never guessed</span></div>
          </div>
        </Section>

        <Section id="research">
          <div className="land-eyebrow reveal">06 — Results</div>
          <h2 className="h-display reveal text-5xl md:text-6xl mt-4" style={d(100)}>We show what failed, too.</h2>
          <p className="reveal mt-6 text-white/70 leading-relaxed" style={d(200)}>
            In our development tests, the new navigation landed 282 of 284 fault flights, compared with 217 for the old
            version, and never blamed a working sensor. These tests helped us improve ASTRA, so they aren't independent proof,
            and the final test on unseen missions hasn't been run yet. Every result keeps its seed and settings.
          </p>
        </Section>

        <Section id="docs" align="center">
          <div className="land-eyebrow reveal">07 — Get started</div>
          <h2 className="h-display reveal text-6xl md:text-7xl mt-4" style={d(100)}>Take the controls.</h2>
          <p className="reveal mt-6 text-white/70" style={d(200)}>Choose a demo, make a sensor drift, add a hazard or build your own mission, then read why ASTRA did what it did.</p>
          <div className="reveal mt-10 flex flex-wrap justify-center gap-3" style={d(300)}>
            <Link to="/app/landing" className="rounded-full bg-[#dfeedd] text-[#16241b] px-7 py-3 text-sm font-medium hover:bg-white transition">Open the landing simulation</Link>
            <Link to="/app/landing?env=moon&type=apollo" className="rounded-full glass px-7 py-3 text-sm hover:bg-white/10 transition">Watch a Moon landing</Link>
          </div>
        </Section>

        <footer className="relative px-4 md:px-12 py-14 border-t border-white/10 bg-black/40 backdrop-blur-md">
          <div className="flex flex-col md:flex-row justify-between gap-6 text-sm text-white/55">
            <div><img src="/logo.png" alt="ASTRA" className="h-8 w-auto select-none" draggable={false} /><div className="mt-1">AI-Driven System for Touchdown &amp; Rover Autonomy</div></div>
            <div className="flex gap-6 flex-wrap">
              {NAV.map(([label, id]) => <button key={id} onClick={() => go(id)} className="hover:text-white">{label}</button>)}
              <Link to="/app" className="hover:text-white">Application</Link>
            </div>
          </div>
          <div className="mt-8 text-xs text-white/35">A simulation tool, not flight software. Results in the app come from real simulation runs.</div>
        </footer>
      </main>
    </div>
  );
}
