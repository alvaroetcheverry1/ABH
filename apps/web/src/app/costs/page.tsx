"use client";
import { useState } from "react";
import { Card, Empty, Kpi } from "@/components/ui";
import { eur, post, useApi } from "@/lib/api";

type Costs = {
  by_agent: { agent: string; calls: number; eur: string }[];
  by_model: { model: string; calls: number; tin: number; tout: number; eur: string }[];
};
type Summary = {
  spent_eur: number; cap_eur: number; pct: number; projected_eur: number; will_exceed: boolean;
  by_goal: { id: string; goal: string; eur: string; calls: number }[];
  budget: { base_eur: number; bonus_eur: number; cap_eur: number; pct: number; max_cap_eur: number; net_verified_revenue_30d_eur: number; capped_by_ceiling: boolean };
};

export default function Costs() {
  const { data } = useApi<Costs>("costs", 5000);
  const s = useApi<Summary>("costs/summary", 5000);
  const b = s.data?.budget;
  const [pct, setPct] = useState<string>("");
  const [ceil, setCeil] = useState<string>("");
  const [msg, setMsg] = useState<string | null>(null);

  const save = async () => {
    try {
      await post("budget/reinvestment", {
        pct: Number(pct || (b?.pct ?? 0) * 100) / 100,
        max_cap_eur: Number(ceil || b?.max_cap_eur || 0),
      });
      setMsg("Guardado");
      s.reload();
    } catch (e) {
      setMsg(`Error: ${String(e).slice(0, 80)}`);
    }
  };

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 gap-4 md:grid-cols-5">
        <Kpi label="Gasto del mes" value={eur(s.data?.spent_eur)} hint={`${s.data?.pct ?? 0}% del tope`} />
        <Kpi label="Tope vigente" value={eur(s.data?.cap_eur)} hint={b ? `base ${eur(b.base_eur)} + reinversión ${eur(b.bonus_eur)}` : ""} />
        <Kpi label="Proyección fin de mes" value={eur(s.data?.projected_eur)} tone={s.data?.will_exceed ? "text-red-400" : ""} />
        <Kpi label="Ingresos netos 30 d" value={eur(b?.net_verified_revenue_30d_eur)} hint="solo verificados" />
        <Kpi label="Reinversión" value={`${((b?.pct ?? 0) * 100).toFixed(0)}%`} hint={`techo ${eur(b?.max_cap_eur)}${b?.capped_by_ceiling ? " · alcanzado" : ""}`} />
      </div>

      <Card title="Política de reinversión">
        <p className="mb-3 text-sm text-zinc-400">
          Tope = base + % de los ingresos netos verificados de los últimos 30 días, sin superar el techo.
          Las previsiones y los ingresos sin verificar no cuentan nunca.
        </p>
        <div className="flex flex-wrap items-end gap-3 font-mono text-xs">
          <label>% de reinversión<input value={pct} onChange={(e) => setPct(e.target.value)} placeholder={String((b?.pct ?? 0) * 100)} className="mt-1 block w-28 rounded border border-zinc-700 bg-zinc-950 px-2 py-1.5" /></label>
          <label>Techo mensual (€)<input value={ceil} onChange={(e) => setCeil(e.target.value)} placeholder={String(b?.max_cap_eur ?? "")} className="mt-1 block w-28 rounded border border-zinc-700 bg-zinc-950 px-2 py-1.5" /></label>
          <button onClick={save} className="rounded bg-emerald-600 px-3 py-1.5 font-medium text-black hover:bg-emerald-500">Guardar</button>
          {msg && <span className="text-zinc-500">{msg}</span>}
        </div>
      </Card>

      <div className="grid gap-6 lg:grid-cols-3">
        <Card title="Por agente (mes)">
          {!data?.by_agent.length ? <Empty>Sin llamadas este mes.</Empty> : (
            <table className="w-full font-mono text-xs"><tbody>
              {data.by_agent.map((r) => (
                <tr key={r.agent} className="border-t border-zinc-900"><td className="py-1.5 text-sky-400">{r.agent}</td><td>{r.calls}</td><td className="text-right">{eur(r.eur)}</td></tr>
              ))}
            </tbody></table>
          )}
        </Card>
        <Card title="Por modelo (mes)">
          {!data?.by_model.length ? <Empty>Sin llamadas este mes.</Empty> : (
            <table className="w-full font-mono text-xs"><tbody>
              {data.by_model.map((r) => (
                <tr key={r.model} className="border-t border-zinc-900"><td className="py-1.5">{r.model}</td><td>{r.calls}×</td><td className="text-right">{eur(r.eur)}</td></tr>
              ))}
            </tbody></table>
          )}
        </Card>
        <Card title="Por objetivo (mes)">
          {!s.data?.by_goal.length ? <Empty>Sin datos.</Empty> : (
            <table className="w-full font-mono text-xs"><tbody>
              {s.data.by_goal.map((r) => (
                <tr key={r.id} className="border-t border-zinc-900"><td className="max-w-40 truncate py-1.5">{r.goal}</td><td>{r.calls}</td><td className="text-right">{eur(r.eur)}</td></tr>
              ))}
            </tbody></table>
          )}
        </Card>
      </div>
    </div>
  );
}
