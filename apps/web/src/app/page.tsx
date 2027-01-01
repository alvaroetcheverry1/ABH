"use client";
import Link from "next/link";
import { useState } from "react";
import StatusBadge from "@/components/StatusBadge";
import { Card, Empty, Kpi } from "@/components/ui";
import { eur, post, shortTime, useApi } from "@/lib/api";
import { decisionLabel } from "@/lib/labels";

type Biz = { id: string; name: string; status: string; sector: string | null; revenue_eur: number; costs_eur: number; profit_eur: number };
type Portfolio = {
  businesses: Biz[];
  kpis: { active: number; building: number; opportunities_open: number; revenue_eur: number; profit_eur: number; tasks_done: number; tasks_pending: number; pending_approvals: number };
  costs: { spent_eur: number; cap_eur: number; pct: number };
  decisions: { created_at: string; actor: string; decision: string; rationale: string; business: string | null }[];
  alerts: { ts: string; kind: string; payload: Record<string, unknown> }[];
};

const ALERT: Record<string, string> = {
  "budget.warning_80": "Gasto al 80 % del tope", "budget.exceeded_100": "Tope de gasto alcanzado",
  "task.failed": "Tarea fallida", "source.error": "Fuente de datos con error",
  "payment.unsupported_currency": "Pago en moneda no soportada",
};

export default function Cartera() {
  const { data, reload } = useApi<Portfolio>("portfolio", 4000);
  const [msg, setMsg] = useState("");
  const [sent, setSent] = useState<string | null>(null);
  const k = data?.kpis;

  const send = async () => {
    if (msg.trim().length < 3) return;
    await post("chat", { message: msg });
    setSent("Directriz enviada al CEO. Puedes seguirla en Actividad.");
    setMsg("");
    reload();
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-medium">Cartera</h1>
        <p className="text-sm text-zinc-500">Negocios creados y operados por el ecosistema. Solo cuentan ingresos verificados.</p>
      </div>

      <div className="grid grid-cols-2 gap-4 md:grid-cols-4 lg:grid-cols-7">
        <Kpi label="Activos" value={k?.active ?? 0} tone="text-emerald-400" />
        <Kpi label="En desarrollo" value={k?.building ?? 0} />
        <Kpi label="Oportunidades" value={k?.opportunities_open ?? 0} />
        <Kpi label="Ingresos" value={eur(k?.revenue_eur)} hint="verificados" />
        <Kpi label="Beneficio" value={eur(k?.profit_eur)} tone={(k?.profit_eur ?? 0) < 0 ? "text-red-400" : "text-emerald-400"} hint="real" />
        <Kpi label="Coste IA mes" value={eur(data?.costs.spent_eur)} hint={`${data?.costs.pct ?? 0}% de ${eur(data?.costs.cap_eur)}`} />
        <Kpi label="Aprobaciones" value={k?.pending_approvals ?? 0} tone={k?.pending_approvals ? "text-amber-400" : ""} />
      </div>

      <Card title="Directriz al CEO">
        <div className="flex gap-2">
          <input value={msg} onChange={(e) => setMsg(e.target.value)} onKeyDown={(e) => e.key === "Enter" && send()}
            placeholder="Ej.: Analiza todos los negocios activos y dime dónde concentrar recursos"
            className="flex-1 rounded border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm outline-none focus:border-emerald-600" />
          <button onClick={send} className="rounded bg-emerald-600 px-4 py-2 text-sm font-medium text-black hover:bg-emerald-500">Enviar</button>
        </div>
        {sent && <p className="mt-2 font-mono text-xs text-zinc-500">{sent}</p>}
      </Card>

      <Card title="Negocios">
        {!data?.businesses.length ? (
          <Empty>
            Aún no hay negocios. Se crean al aprobar una oportunidad en{" "}
            <Link href="/oportunidades" className="text-sky-400 hover:underline">Oportunidades</Link>.
          </Empty>
        ) : (
          <table className="w-full text-left text-sm">
            <thead className="font-mono text-xs text-zinc-600">
              <tr><th className="pb-2 font-normal">Negocio</th><th className="font-normal">Estado</th><th className="font-normal">Sector</th>
                <th className="text-right font-normal">Ingresos</th><th className="text-right font-normal">Costes</th><th className="text-right font-normal">Beneficio</th></tr>
            </thead>
            <tbody>
              {data.businesses.map((b) => (
                <tr key={b.id} className="border-t border-zinc-900 hover:bg-zinc-900/60">
                  <td className="py-2"><Link href={`/negocios/${b.id}`} className="hover:underline">{b.name}</Link></td>
                  <td><StatusBadge status={b.status} /></td>
                  <td className="text-zinc-500">{b.sector ?? "-"}</td>
                  <td className="text-right font-mono">{eur(b.revenue_eur)}</td>
                  <td className="text-right font-mono text-zinc-400">{eur(b.costs_eur)}</td>
                  <td className={`text-right font-mono ${b.profit_eur < 0 ? "text-red-400" : "text-emerald-400"}`}>{eur(b.profit_eur)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Últimas decisiones">
          {!data?.decisions.length ? <Empty>Sin decisiones todavía.</Empty> : (
            <ul className="space-y-2 text-sm">
              {data.decisions.map((d, i) => (
                <li key={i} className="border-t border-zinc-900 pt-2">
                  <div className="font-mono text-xs text-zinc-500">{shortTime(d.created_at)} · <span className="text-sky-400">{d.actor}</span>{d.business ? ` · ${d.business}` : ""}</div>
                  <div className="text-zinc-300">{decisionLabel(d.decision)}</div>
                  <div className="text-xs text-zinc-500">{d.rationale}</div>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card title="Alertas (7 días)">
          {!data?.alerts.length ? <Empty>Sin alertas.</Empty> : (
            <ul className="space-y-1 font-mono text-xs">
              {data.alerts.map((a, i) => (
                <li key={i} className="flex gap-3">
                  <span className="text-zinc-600">{shortTime(a.ts)}</span>
                  <span className={`w-36 shrink-0 ${a.kind.startsWith("budget") ? "text-red-400" : "text-amber-400"}`}>{ALERT[a.kind] ?? a.kind}</span>
                  <span className="truncate text-zinc-600">{String(a.payload.error ?? a.payload.source ?? "")}</span>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </div>
  );
}
