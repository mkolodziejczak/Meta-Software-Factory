import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "@kernel/lib/api";
import type { StudioModule } from "@kernel/modules/types";

function typing(t: EventTarget | null): boolean {
  const el = t as HTMLElement | null;
  return !!el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable);
}

function Hotkeys() {
  const nav = useNavigate();
  const q = useQuery({ queryKey: ["ux-hotkeys"], queryFn: () => api.module<Record<string, string>>("ux-hotkeys", "/bindings"), refetchInterval: 30000 });
  const [help, setHelp] = useState(false);
  const seq = useRef<string[]>([]);
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => {
    const map = q.data ?? {};
    const onKey = (e: KeyboardEvent) => {
      if (typing(e.target) || e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === "Escape") { setHelp(false); seq.current = []; return; }
      seq.current = [...seq.current, e.key].slice(-3);
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => { seq.current = []; }, 1200);
      for (let n = seq.current.length; n >= 1; n--) {
        const keys = seq.current.slice(-n).join(" ");
        const target = map[keys];
        if (target) {
          e.preventDefault();
          seq.current = [];
          if (target === "help") setHelp((h) => !h);
          else nav(target);
          return;
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [q.data, nav]);
  if (!help) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50" onClick={() => setHelp(false)}>
      <div className="panel w-[380px] p-5" onClick={(e) => e.stopPropagation()}>
        <div className="mb-3 text-[14px] font-medium">Keyboard shortcuts</div>
        {Object.entries(q.data ?? {}).map(([k, v]) => (
          <div key={k} className="flex justify-between py-0.5 text-[12.5px]"><span className="mono text-accent">{k}</span><span className="text-ink-2">{v === "help" ? "this help" : v}</span></div>
        ))}
        <div className="mt-3 text-[11px] text-ink-3">Remap in Settings → Hotkeys, or `factory hotkeys --set "g b" /backlog`.</div>
      </div>
    </div>
  );
}

const mod: StudioModule = { id: "ux-hotkeys", shell: [Hotkeys] };
export default mod;
