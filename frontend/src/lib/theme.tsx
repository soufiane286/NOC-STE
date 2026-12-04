import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

export const THEMES = [
  { id: "nebula", name: "Nebula", hint: "Violet → cyan", from: "#976bff", to: "#22d3ee" },
  { id: "neon", name: "Neon Ops", hint: "Emerald → electric blue", from: "#10e0a6", to: "#00b8ff" },
  { id: "ocean", name: "Ocean", hint: "Classic blue → teal", from: "#488cff", to: "#2dd4bf" },
  { id: "sunset", name: "Sunset", hint: "Orange → magenta", from: "#ff8036", to: "#f448a0" },
  { id: "forest", name: "Forest", hint: "Green → lime", from: "#22d38c", to: "#bef264" },
] as const;
export type ThemeId = (typeof THEMES)[number]["id"];
export type Mode = "dark" | "light" | "system";

interface ThemeState {
  theme: ThemeId; mode: Mode; ambient: boolean; resolved: "dark" | "light";
  setTheme: (t: ThemeId) => void; setMode: (m: Mode) => void; setAmbient: (a: boolean) => void;
}

const Ctx = createContext<ThemeState>(null as unknown as ThemeState);

function read<T>(key: string, fallback: T): T {
  try { const v = localStorage.getItem(key); return v === null ? fallback : (JSON.parse(v) as T); } catch { return fallback; }
}
function write(key: string, v: unknown) {
  try { localStorage.setItem(key, JSON.stringify(v)); } catch { /* storage unavailable */ }
}
const systemDark = () => typeof window !== "undefined" && window.matchMedia?.("(prefers-color-scheme: dark)").matches;

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setTheme] = useState<ThemeId>(() => read("noc-ste.palette", "nebula"));
  const [mode, setMode] = useState<Mode>(() => read("noc-ste.mode", "dark"));
  const [ambient, setAmbient] = useState<boolean>(() => read("noc-ste.ambient", true));
  const [sys, setSys] = useState(systemDark());

  useEffect(() => {
    const mq = window.matchMedia?.("(prefers-color-scheme: dark)");
    const h = () => setSys(mq.matches);
    mq?.addEventListener("change", h);
    return () => mq?.removeEventListener("change", h);
  }, []);

  const resolved: "dark" | "light" = mode === "system" ? (sys ? "dark" : "light") : mode;
  useEffect(() => {
    const el = document.documentElement;
    el.dataset.theme = theme;
    el.classList.toggle("dark", resolved === "dark");
    el.classList.toggle("ambient", ambient);
    write("noc-ste.palette", theme); write("noc-ste.mode", mode); write("noc-ste.ambient", ambient);
  }, [theme, mode, ambient, resolved]);

  return <Ctx.Provider value={{ theme, mode, ambient, resolved, setTheme, setMode, setAmbient }}>{children}</Ctx.Provider>;
}

export const useThemeSettings = () => useContext(Ctx);
