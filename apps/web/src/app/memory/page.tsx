"use client";
import { Card, Empty } from "@/components/ui";
import { useApi } from "@/lib/api";

type Mem = { id: string; scope: string; scope_id: string | null; content: string; confidence: string; provenance: Record<string, unknown> };
const TONE: Record<string, string> = { verified: "text-emerald-400", estimate: "text-amber-400", hypothesis: "text-zinc-500" };

export default function Memory() {
  const { data } = useApi<Mem[]>("memories", 5000);
  return (
    <Card title="Memoria">
      {!data?.length ? <Empty>La memoria está vacía.</Empty> : (
        <ul className="space-y-3">
          {data.map((m) => (
            <li key={m.id} className="border-t border-zinc-900 pt-3 text-sm">
              <div className="font-mono text-xs"><span className="text-zinc-600">{m.scope}:{m.scope_id ?? "-"}</span> <span className={TONE[m.confidence]}>{m.confidence}</span></div>
              <p className="mt-1 text-zinc-300">{m.content}</p>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
