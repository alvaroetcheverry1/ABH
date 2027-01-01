"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import StatusBadge from "@/components/StatusBadge";
import { Card, Empty, Kpi, Status } from "@/components/ui";
import { eur, post, shortTime, useApi } from "@/lib/api";
import { BUSINESS_NEXT, BUSINESS_STATUS, decisionLabel } from "@/lib/labels";

type Detail = {
  business: { id: string; name: string; description: string; status: string; sector: string | null; budget_eur: string; objectives: string[]; closed_reason: string | null;
    channels: { id: string; name: string; priority: string; why: string; first_action: string; success_metric: string; cost: string; risks: string; automation: string; in_catalog: boolean; needs: string[] }[] };
  pnl: { revenue_eur: number; fees_eur: number; refunds_eur: number; ai_cost_eur: number; costs_eur: number; profit_eur: number };
  products: { id: string; title: string; kind: string; price_eur: string; status: string; locale: string; files: string[]; gumroad_url: string | null }[];
  experiments: { id: string; status: string; hypothesis: string; published_url: string | null; checkout_url: string | null; totals: Record<string, number> | null }[];
  decisions: { id: number; created_at: string; actor: string; decision: string; rationale: string }[];
  tasks: { id: string; type: string; agent_id: string | null; status: string; created_at: string }[];
};

const AUTOMATION: Record<string, string> = {
  integrated: "automático", api: "integrable", manual: "manual", closed: "no recomendado", unknown: "desconocido",
};

export default function NegocioView() {
  const { id } = useParams<{ id: string }>();
  const { data, error, reload } = useApi<Detail>(`businesses/${id}`, 4000);
  const [msg, setMsg] = useState("");
  const [info, setInfo] = useState<string | null>(null);

  if (error && !data) return <Empty>No se encontró el negocio.</Empty>;
  if (!data) return <Empty>Cargando…</Empty>;
  const b = data.business;

  const move = async (status: string) => {
    const reason = window.prompt(`Motivo para pasar a "${BUSINESS_STATUS[status]?.label ?? status}":`);
    if (!reason || reason.trim().length < 5) return;
    try {
      await post(`businesses/${id}/transition`, { status, reason });
      setInfo(null);
    } catch (e) {
      setInfo(String(e).slice(0, 160));
    }
    reload();
  };
  const publishGumroad = async (pid: string, title: string) => {
    if (!window.confirm(`¿Publicar "${title}" en Gumroad? Quedará a la venta públicamente.`)) return;
    try {
      const r = await post<{ url: string; warning?: string }>(`products/${pid}/gumroad`);
      setInfo(r.warning ? `Publicado con aviso: ${r.warning}` : `Publicado: ${r.url}`);
    } catch (e) {
      setInfo(String(e).slice(0, 200));
    }
    reload();
  };
  const instruct = async () => {
    if (msg.trim().length < 3) return;
    await post(`businesses/${id}/instruct`, { message: msg });
    setMsg("");
    setInfo("Instrucción enviada al CEO.");
    reload();
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <Link href="/" className="font-mono text-xs text-zinc-500 hover:text-white">← Cartera</Link>
          <h1 className="mt-1 text-xl font-medium">{b.name}</h1>
          <div className="mt-1 flex items-center gap-2 text-sm text-zinc-500"><StatusBadge status={b.status} />{b.sector && <span>{b.sector}</span>}</div>
          {b.closed_reason && <p className="mt-1 text-xs text-zinc-500">Cerrado: {b.closed_reason}</p>}
        </div>
        <div className="flex flex-wrap gap-2">
          {BUSINESS_NEXT[b.status]?.map((s) => (
            <button key={s} onClick={() => move(s)}
              className={`rounded border px-3 py-1.5 text-xs ${s === "closed" ? "border-red-800 text-red-400 hover:bg-red-950" : s === "paused" ? "border-amber-800 text-amber-400 hover:bg-amber-950" : "border-zinc-700 hover:bg-zinc-900"}`}>
              {BUSINESS_STATUS[s]?.label ?? s}
            </button>
          ))}
        </div>
      </div>
      {info && <p className="font-mono text-xs text-amber-400">{info}</p>}
      {b.description && <p className="max-w-3xl text-sm text-zinc-400">{b.description}</p>}

      <div className="grid grid-cols-2 gap-4 md:grid-cols-5">
        <Kpi label="Ingresos" value={eur(data.pnl.revenue_eur)} hint="verificados" />
        <Kpi label="Comisiones y reembolsos" value={eur(data.pnl.fees_eur + data.pnl.refunds_eur)} />
        <Kpi label="Coste IA" value={eur(data.pnl.ai_cost_eur)} />
        <Kpi label="Beneficio" value={eur(data.pnl.profit_eur)} tone={data.pnl.profit_eur < 0 ? "text-red-400" : "text-emerald-400"} />
        <Kpi label="Presupuesto" value={eur(b.budget_eur)} />
      </div>

      <Card title="Instrucción al CEO sobre este negocio">
        <div className="flex gap-2">
          <input value={msg} onChange={(e) => setMsg(e.target.value)} onKeyDown={(e) => e.key === "Enter" && instruct()}
            placeholder="Ej.: Crea una segunda versión del producto para empresas"
            className="flex-1 rounded border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm outline-none focus:border-emerald-600" />
          <button onClick={instruct} className="rounded bg-emerald-600 px-4 py-2 text-sm font-medium text-black hover:bg-emerald-500">Enviar</button>
        </div>
      </Card>

      <Card title="Estrategia de distribución">
        {!b.channels?.length ? <Empty>Sin plan de canales todavía. El estratega lo prepara al lanzar el negocio.</Empty> : (
          <div className="space-y-3">
            {b.channels.map((c) => (
              <div key={c.id} className="border-t border-zinc-900 pt-3 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <span className={`rounded px-1.5 font-mono text-xs ${c.priority === "alta" ? "bg-emerald-950 text-emerald-300" : c.priority === "media" ? "bg-sky-950 text-sky-300" : "bg-zinc-800 text-zinc-400"}`}>{c.priority}</span>
                  <span className="font-medium">{c.name}</span>
                  <span className="font-mono text-xs text-zinc-500">{AUTOMATION[c.automation] ?? c.automation}</span>
                  {!c.in_catalog && <span className="font-mono text-xs text-amber-400">sin verificar</span>}
                </div>
                <p className="mt-1 text-zinc-400">{c.why}</p>
                <p className="mt-1 text-xs"><span className="text-zinc-500">Primera acción:</span> {c.first_action}</p>
                <p className="text-xs"><span className="text-zinc-500">Métrica:</span> {c.success_metric}{c.cost ? ` · Coste: ${c.cost}` : ""}</p>
                {c.needs?.length > 0 && <p className="text-xs text-amber-400/80">Necesita: {c.needs.join(", ")}</p>}
                {c.risks && <p className="text-xs text-zinc-500">Riesgos: {c.risks}</p>}
              </div>
            ))}
          </div>
        )}
      </Card>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Productos">
          {!data.products.length ? <Empty>Sin productos todavía.</Empty> : (
            <ul className="space-y-2 text-sm">
              {data.products.map((p) => (
                <li key={p.id} className="border-t border-zinc-900 pt-2">
                  <div className="flex justify-between">
                    <span>{p.title} <span className="font-mono text-xs text-zinc-600">{p.kind} · {p.locale}</span></span>
                    <span className="font-mono">{eur(p.price_eur)}</span>
                  </div>
                  <div className="mt-1 flex items-center justify-between font-mono text-xs text-zinc-500">
                    <span>{p.files?.length ? `Archivos: ${p.files.join(", ")}` : "Sin archivo entregable"}</span>
                    {p.gumroad_url ? (
                      <a href={p.gumroad_url} target="_blank" rel="noreferrer" className="text-emerald-400 hover:underline">En venta en Gumroad ↗</a>
                    ) : p.files?.length ? (
                      <button onClick={() => publishGumroad(p.id, p.title)} className="rounded border border-emerald-700 px-2 py-1 text-emerald-400 hover:bg-emerald-950">Publicar en Gumroad</button>
                    ) : null}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card title="Validación (experimentos)">
          {!data.experiments.length ? <Empty>Sin experimentos.</Empty> : (
            <ul className="space-y-3 text-sm">
              {data.experiments.map((e) => (
                <li key={e.id} className="border-t border-zinc-900 pt-2">
                  <div className="flex justify-between"><span className="text-zinc-300">{e.hypothesis}</span><span className="font-mono text-xs text-sky-400">{e.status}</span></div>
                  <div className="font-mono text-xs text-zinc-500">
                    visitas {e.totals?.visits ?? 0} · registros {e.totals?.signups ?? 0} · ventas {e.totals?.paid_orders ?? 0} · {eur(e.totals?.revenue_eur ?? 0)}
                  </div>
                  {e.published_url && <a href={e.published_url} target="_blank" rel="noreferrer" className="font-mono text-xs text-sky-400 hover:underline">{e.published_url}</a>}
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card title="Tareas del negocio">
          {!data.tasks.length ? <Empty>Sin tareas.</Empty> : (
            <table className="w-full font-mono text-xs"><tbody>
              {data.tasks.map((t) => (
                <tr key={t.id} className="border-t border-zinc-900">
                  <td className="py-1.5 text-zinc-600">{shortTime(t.created_at)}</td><td>{t.type}</td>
                  <td className="text-sky-400">{t.agent_id ?? "-"}</td><td><Status value={t.status} /></td>
                </tr>
              ))}
            </tbody></table>
          )}
        </Card>
        <Card title="Historial de decisiones">
          {!data.decisions.length ? <Empty>Sin decisiones.</Empty> : (
            <ul className="space-y-2 text-sm">
              {data.decisions.map((d) => (
                <li key={d.id} className="border-t border-zinc-900 pt-2">
                  <div className="font-mono text-xs text-zinc-500">{shortTime(d.created_at)} · <span className="text-sky-400">{d.actor}</span> · {decisionLabel(d.decision)}</div>
                  <div className="text-xs text-zinc-400">{d.rationale}</div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </div>
  );
}
