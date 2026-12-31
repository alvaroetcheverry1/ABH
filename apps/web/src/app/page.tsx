"use client";
import { useEffect, useState } from "react";
import { Card, Empty, Kpi } from "@/components/ui";
import { eur, post, shortTime, useApi } from "@/lib/api";

type Overview = {
  paused: boolean;
  month_spend_eur: number;
  monthly_cap_eur: number;
  tasks: Record<string, number>;
  pending_approvals: number;
  agents: { id: string; department: string; enabled: boolean; running: number }[];
};
type Ev = { id: number; ts: string; kind: string; actor: string; payload: Record<string, unknown> };

function useLiveEvents() {
  const [events, setEvents] = useState<Ev[]>([]);
  useEffect(() => {
    const es = new EventSource("/api/events/stream?after=0");
    es.onmessage = (m) => {
      const ev: Ev = JSON.parse(m.data);
      setEvents((prev) => [ev, ...prev].slice(0, 80));
    };
    return () => es.close();
  }, []);
  return events;
}

export default function Overview() {
  const { data, reload } = useApi<Overview>("overview", 2000);
  const events = useLiveEvents();
  const [msg, setMsg] = useState("");
  const [sent, setSent] = useState<string | null>(null);

  const send = async () => {
    if (!msg.trim()) return;
    const r = await post<{ goal_id: string }>("chat", { message: msg });
    setSent(`Objetivo creado: ${r.goal_id.slice(0, 8)}`);
    setMsg("");
    reload();
  };
  const t = data?.tasks ?? {};
  const pct = data ? Math.min(100, (data.month_spend_eur / data.monthly_cap_eur) * 100) : 0;

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 gap-4 md:grid-cols-5">
        <Kpi label="Coste mes" value={eur(data?.month_spend_eur)} hint={`tope ${eur(data?.monthly_cap_eur)} · ${pct.toFixed(0)}%`} />
        <Kpi label="En ejecución" value={t.running ?? 0} tone="text-emerald-400" />
        <Kpi label="Pendientes" value={(t.ready ?? 0) + (t.pending ?? 0)} />
        <Kpi label="Completadas" value={t.done ?? 0} />
        <Kpi label="Aprobaciones" value={data?.pending_approvals ?? 0} tone={data?.pending_approvals ? "text-amber-400" : ""} />
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        <Card title="Actividad en vivo" className="lg:col-span-2">
          {events.length === 0 ? (
            <Empty>Sin actividad todavía. Escribe una directriz abajo.</Empty>
          ) : (
            <ul className="max-h-96 space-y-1 overflow-y-auto font-mono text-xs">
              {events.map((e) => (
                <li key={e.id} className="flex gap-3">
                  <span className="text-zinc-600">{shortTime(e.ts)}</span>
                  <span className="w-36 shrink-0 truncate text-sky-400">{e.actor}</span>
                  <span className="text-zinc-300">{e.kind}</span>
                  <span className="truncate text-zinc-600">
                    {Object.entries(e.payload).map(([k, v]) => `${k}=${String(v).slice(0, 40)}`).join(" ")}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <Card title="Agentes">
          <ul className="space-y-2">
            {data?.agents.map((a) => (
              <li key={a.id} className="flex items-center justify-between text-sm">
                <div>
                  <span className={a.enabled ? (a.running ? "text-emerald-400" : "text-zinc-300") : "text-zinc-600"}>
                    {a.enabled ? "●" : "○"}
                  </span>{" "}
                  <span className="font-mono">{a.id}</span>
                  <div className="ml-4 text-xs text-zinc-600">
                    {a.enabled ? (a.running ? `${a.running} en curso` : "inactivo") : "desactivado"}
                  </div>
                </div>
                <button
                  className="rounded border border-zinc-700 px-2 py-1 text-xs text-zinc-400 hover:text-white"
                  onClick={async () => {
                    await post(`agents/${a.id}/${a.enabled ? "disable" : "enable"}`);
                    reload();
                  }}
                >
                  {a.enabled ? "Pausar" : "Reanudar"}
                </button>
              </li>
            ))}
            {!data?.agents.length && <Empty>Aún no hay agentes registrados. Arranca el worker.</Empty>}
          </ul>
        </Card>
      </div>

      <Card title="Chat con el CEO">
        <div className="flex gap-2">
          <input
            value={msg}
            onChange={(e) => setMsg(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && send()}
            placeholder="Ej.: Investiga 3 nichos de plantillas digitales sin inversión inicial"
            className="flex-1 rounded border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm outline-none focus:border-emerald-600"
          />
          <button onClick={send} className="rounded bg-emerald-600 px-4 py-2 text-sm font-medium text-black hover:bg-emerald-500">
            Enviar
          </button>
        </div>
        {sent && <p className="mt-2 font-mono text-xs text-zinc-500">{sent}</p>}
      </Card>
    </div>
  );
}
