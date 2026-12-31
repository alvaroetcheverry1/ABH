"use client";
import { Card, Empty } from "@/components/ui";
import { eur, useApi } from "@/lib/api";

type Costs = {
  by_agent: { agent: string; calls: number; eur: string }[];
  by_model: { model: string; calls: number; tin: number; tout: number; eur: string }[];
};

export default function Costs() {
  const { data } = useApi<Costs>("costs", 5000);
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Card title="Por agente (mes)">
        {!data?.by_agent.length ? <Empty>Sin llamadas este mes.</Empty> : (
          <table className="w-full font-mono text-xs"><tbody>
            {data.by_agent.map((r) => (
              <tr key={r.agent} className="border-t border-zinc-900"><td className="py-1.5 text-sky-400">{r.agent}</td><td>{r.calls} llamadas</td><td className="text-right">{eur(r.eur)}</td></tr>
            ))}
          </tbody></table>
        )}
      </Card>
      <Card title="Por modelo (mes)">
        {!data?.by_model.length ? <Empty>Sin llamadas este mes.</Empty> : (
          <table className="w-full font-mono text-xs"><tbody>
            {data.by_model.map((r) => (
              <tr key={r.model} className="border-t border-zinc-900"><td className="py-1.5">{r.model}</td><td>{r.calls}×</td><td>{r.tin}/{r.tout} tok</td><td className="text-right">{eur(r.eur)}</td></tr>
            ))}
          </tbody></table>
        )}
      </Card>
    </div>
  );
}
