"use client";
import { Card, Empty } from "@/components/ui";
import { shortTime, useApi } from "@/lib/api";

type Row = { id: number; ts: string; actor: string; tool: string; action: string; decision: string };
const TONE: Record<string, string> = { allowed: "text-emerald-400", denied: "text-red-400", needs_approval: "text-amber-400" };

export default function Audit() {
  const { data } = useApi<Row[]>("audit?limit=200", 4000);
  return (
    <Card title="Registro de auditoría (solo inserción)">
      {!data?.length ? <Empty>Sin registros.</Empty> : (
        <table className="w-full text-left font-mono text-xs">
          <thead className="text-zinc-600"><tr><th className="pb-2 font-normal">#</th><th className="font-normal">Hora</th><th className="font-normal">Actor</th><th className="font-normal">Herramienta</th><th className="font-normal">Decisión</th></tr></thead>
          <tbody>
            {data.map((r) => (
              <tr key={r.id} className="border-t border-zinc-900">
                <td className="py-1.5 text-zinc-600">{r.id}</td><td>{shortTime(r.ts)}</td>
                <td className="text-sky-400">{r.actor}</td><td>{r.tool}</td>
                <td className={TONE[r.decision]}>{r.decision}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  );
}
