"use client";
import { Card, Empty } from "@/components/ui";
import { post, shortTime, useApi } from "@/lib/api";

type Approval = {
  id: string; requested_by: string; rationale: string; created_at: string;
  action: { tool: string; action: string; effect: string; tier: string; params: Record<string, unknown> };
};

export default function Approvals() {
  const { data, reload } = useApi<Approval[]>("approvals?status=pending", 2000);
  const decide = async (id: string, approve: boolean) => {
    await post(`approvals/${id}/decide`, { approve, note: "" });
    reload();
  };
  return (
    <Card title="Aprobaciones pendientes">
      {!data?.length ? <Empty>Nada pendiente.</Empty> : (
        <ul className="space-y-4">
          {data.map((a) => (
            <li key={a.id} className="rounded border border-zinc-800 p-4">
              <div className="flex items-center justify-between">
                <div className="font-mono text-sm">
                  <span className="text-sky-400">{a.requested_by}</span> quiere usar <span className="text-white">{a.action.tool}</span>
                  <span className={`ml-2 rounded px-1.5 text-xs ${a.action.tier === "restricted" ? "bg-red-900 text-red-200" : "bg-amber-900 text-amber-200"}`}>{a.action.tier}</span>
                </div>
                <span className="font-mono text-xs text-zinc-600">{shortTime(a.created_at)}</span>
              </div>
              <p className="mt-2 text-sm text-zinc-400">{a.rationale}</p>
              <pre className="mt-2 overflow-x-auto rounded bg-zinc-950 p-2 font-mono text-xs text-zinc-400">{JSON.stringify(a.action.params, null, 1)}</pre>
              <div className="mt-3 flex gap-2">
                <button onClick={() => decide(a.id, true)} className="rounded bg-emerald-600 px-3 py-1.5 text-sm font-medium text-black hover:bg-emerald-500">Aprobar</button>
                <button onClick={() => decide(a.id, false)} className="rounded border border-zinc-700 px-3 py-1.5 text-sm hover:bg-zinc-900">Rechazar</button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
