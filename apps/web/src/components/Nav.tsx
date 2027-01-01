"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { post, useApi } from "@/lib/api";

type Overview = { paused: boolean; pending_approvals: number };
type Me = { name: string; role: string };

const MAIN = [
  ["/", "Cartera"],
  ["/oportunidades", "Oportunidades"],
  ["/intelligence", "Inteligencia"],
  ["/actividad", "Actividad"],
  ["/approvals", "Aprobaciones"],
  ["/costs", "Costes"],
] as const;
const SYSTEM = [
  ["/tasks", "Tareas"],
  ["/memory", "Memoria"],
  ["/audit", "Auditoría"],
] as const;

export default function Nav() {
  const path = usePathname();
  const onLogin = path === "/login";
  const { data, reload } = useApi<Overview>(onLogin ? null : "overview", 3000);
  const { data: me } = useApi<Me>(onLogin ? null : "me", 60000);
  const isActive = (href: string) =>
    href === "/" ? path === "/" || path.startsWith("/negocios") : path.startsWith(href);
  const logout = async () => {
    await fetch("/session/logout", { method: "POST" });
    window.location.replace("/login");
  };
  if (onLogin) return null;
  const toggle = async () => {
    await post(data?.paused ? "control/resume" : "control/pause");
    reload();
  };
  return (
    <header className="sticky top-0 z-10 border-b border-zinc-800 bg-zinc-950/90 backdrop-blur">
      <div className="mx-auto flex max-w-7xl items-center gap-4 px-6 py-3">
        <Link href="/" className="font-mono text-sm tracking-widest text-emerald-400">● ABE</Link>
        <nav className="flex flex-wrap items-center gap-1 text-sm">
          {MAIN.map(([href, label]) => (
            <Link key={href} href={href}
              className={`rounded px-3 py-1.5 ${isActive(href) ? "bg-zinc-800 text-white" : "text-zinc-400 hover:text-white"}`}>
              {label}
              {href === "/approvals" && data && data.pending_approvals > 0 && (
                <span className="ml-2 rounded-full bg-amber-500 px-1.5 text-xs text-black">{data.pending_approvals}</span>
              )}
            </Link>
          ))}
          <span className="mx-2 h-4 w-px bg-zinc-800" />
          {SYSTEM.map(([href, label]) => (
            <Link key={href} href={href}
              className={`rounded px-2 py-1.5 text-xs ${isActive(href) ? "bg-zinc-800 text-white" : "text-zinc-500 hover:text-white"}`}>
              {label}
            </Link>
          ))}
        </nav>
        <span className="ml-auto text-xs text-zinc-500">
          {me?.name}{me?.role === "admin" ? " · admin" : ""}
          <button onClick={logout} className="ml-3 text-zinc-400 hover:text-white">Salir</button>
        </span>
        {me?.role === "admin" && <button onClick={toggle}
          className={`rounded border px-3 py-1.5 font-mono text-xs ${data?.paused ? "border-emerald-600 text-emerald-400 hover:bg-emerald-950" : "border-red-700 text-red-400 hover:bg-red-950"}`}>
          {data?.paused ? "REANUDAR TODO" : "PAUSAR TODO"}
        </button>}
      </div>
      {data?.paused && (
        <div className="bg-red-950 py-1 text-center font-mono text-xs text-red-300">
          SISTEMA EN PAUSA: ningún agente ejecuta tareas
        </div>
      )}
    </header>
  );
}
