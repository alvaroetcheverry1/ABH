import type { ReactNode } from "react";

export function Card({ title, children, className = "" }: { title?: string; children: ReactNode; className?: string }) {
  return (
    <section className={`rounded-lg border border-zinc-800 bg-zinc-900/40 p-4 ${className}`}>
      {title && <h2 className="mb-3 font-mono text-xs uppercase tracking-widest text-zinc-500">{title}</h2>}
      {children}
    </section>
  );
}

export function Kpi({ label, value, hint, tone = "" }: { label: string; value: ReactNode; hint?: string; tone?: string }) {
  return (
    <div className="rounded-lg border border-zinc-800 bg-zinc-900/40 p-4">
      <div className="font-mono text-xs uppercase tracking-widest text-zinc-500">{label}</div>
      <div className={`mt-1 font-mono text-2xl ${tone}`}>{value}</div>
      {hint && <div className="mt-1 text-xs text-zinc-500">{hint}</div>}
    </div>
  );
}

const STATUS: Record<string, string> = {
  running: "text-emerald-400",
  done: "text-zinc-400",
  ready: "text-sky-400",
  pending: "text-zinc-500",
  failed: "text-red-400",
  cancelled: "text-zinc-600",
  awaiting_approval: "text-amber-400",
};

export function Status({ value }: { value: string }) {
  return <span className={`font-mono text-xs ${STATUS[value] ?? "text-zinc-400"}`}>{value}</span>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="py-6 text-center text-sm text-zinc-600">{children}</p>;
}
