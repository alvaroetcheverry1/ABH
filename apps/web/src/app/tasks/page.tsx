"use client";
import { useState } from "react";
import { Card, Empty, Status } from "@/components/ui";
import { eur, shortTime, useApi } from "@/lib/api";

type Task = { id: string; goal_id: string; type: string; agent_id: string | null; status: string; attempts: number; created_at: string };
type Detail = {
  task: Task & { input: unknown; output: unknown };
  events: { id: number; ts: string; kind: string; actor: string; payload: Record<string, unknown> }[];
  llm_calls: { id: number; model: string; tokens_in: number; tokens_out: number; cost_eur: string }[];
};

export default function Tasks() {
  const { data } = useApi<Task[]>("tasks", 3000);
  const [open, setOpen] = useState<string | null>(null);
  const detail = useApi<Detail>(open ? `tasks/${open}` : "overview", 3000);
  const d = open ? (detail.data as unknown as Detail | null) : null;

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Card title="Tareas">
        {!data?.length ? <Empty>No hay tareas.</Empty> : (
          <table className="w-full text-left font-mono text-xs">
            <thead className="text-zinc-600"><tr><th className="pb-2 font-normal">Hora</th><th className="font-normal">Tipo</th><th className="font-normal">Agente</th><th className="font-normal">Estado</th></tr></thead>
            <tbody>
              {data.map((t) => (
                <tr key={t.id} onClick={() => setOpen(t.id)} className={`cursor-pointer border-t border-zinc-900 hover:bg-zinc-900 ${open === t.id ? "bg-zinc-900" : ""}`}>
                  <td className="py-1.5 text-zinc-600">{shortTime(t.created_at)}</td>
                  <td>{t.type}</td>
                  <td className="text-sky-400">{t.agent_id ?? "-"}</td>
                  <td><Status value={t.status} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      <Card title="Traza">
        {!d ? <Empty>Selecciona una tarea.</Empty> : (
          <div className="space-y-4 font-mono text-xs">
            <div><div className="text-zinc-600">entrada</div><pre className="overflow-x-auto whitespace-pre-wrap">{JSON.stringify(d.task.input, null, 1)}</pre></div>
            {d.task.output != null && <div><div className="text-zinc-600">salida</div><pre className="overflow-x-auto whitespace-pre-wrap">{JSON.stringify(d.task.output, null, 1)}</pre></div>}
            <div>
              <div className="text-zinc-600">eventos</div>
              {d.events.map((e) => <div key={e.id}>{shortTime(e.ts)} {e.actor} {e.kind}</div>)}
            </div>
            <div>
              <div className="text-zinc-600">llamadas a modelos</div>
              {d.llm_calls.map((c) => <div key={c.id}>{c.model} · {c.tokens_in}/{c.tokens_out} tok · {eur(c.cost_eur)}</div>)}
            </div>
          </div>
        )}
      </Card>
    </div>
  );
}
