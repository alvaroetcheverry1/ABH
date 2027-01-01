"use client";
import { useState } from "react";
import { Card, Empty, Kpi } from "@/components/ui";
import { post, shortTime, useApi } from "@/lib/api";

type Source = { id: string; kind: string; enabled: boolean; reliability: string; last_run_at: string | null; last_status: string | null; items: number; frequency_minutes: number };
type Signal = { id: number; topic: string; strength: string; classification: string; evidence: { sources: string[]; baseline?: boolean; current: number; previous: number } };
type Opp = { id: string; title: string; status: string; category: string | null; score: string | null; confidence: string | null; rank_value: string | null; review_status: string; review_verdict: string | null; capital_required_eur: string };
type Intel = { sources: Source[]; signals: Signal[]; classes: { classification: string; n: number }[]; opportunities: Opp[]; by_status: { status: string; n: number }[] };
type Report = {
  opportunity: Opp & { summary: string; discard_reason: string | null };
  scores: { dimension: string; value: string; confidence: string; evidence: string[] }[];
  evidence: { title: string; url: string; source_id: string; ai_generated: boolean }[];
};

const CLS: Record<string, string> = { emerging: "text-emerald-400", niche: "text-sky-400", consolidated: "text-zinc-300", fad: "text-red-400", isolated: "text-zinc-600", saturated: "text-orange-400", structural: "text-violet-400" };
const CONF: Record<string, string> = { verified: "text-emerald-400", estimate: "text-amber-400", hypothesis: "text-zinc-500" };
const NEXT: Record<string, string[]> = { detected: ["research"], research: ["analysis"], analysis: ["validation"], validation: ["approved"] };

export default function Intelligence() {
  const { data, reload } = useApi<Intel>("intel/overview", 5000);
  const [open, setOpen] = useState<string | null>(null);
  const rep = useApi<Report>(open ? `intel/opportunities/${open}` : "intel/overview", 5000);
  const report = open ? (rep.data as unknown as Report | null) : null;
  const count = (c: string) => data?.classes.find((x) => x.classification === c)?.n ?? 0;
  const st = (s: string) => data?.by_status.find((x) => x.status === s)?.n ?? 0;
  const move = async (id: string, status: string) => {
    await post(`intel/opportunities/${id}/transition`, { status, reason: status === "discarded" ? "descartada manualmente" : "" });
    reload();
  };

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 gap-4 md:grid-cols-5">
        <Kpi label="Señales emergentes" value={count("emerging")} tone="text-emerald-400" />
        <Kpi label="Nichos" value={count("niche")} />
        <Kpi label="Pasajeras" value={count("fad")} tone="text-red-400" />
        <Kpi label="En validación" value={st("validation")} />
        <Kpi label="Aprobadas" value={st("approved")} tone="text-emerald-400" />
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Oportunidades (por valor ajustado a la confianza)">
          {!data?.opportunities.length ? <Empty>Aún no hay oportunidades. El descubrimiento corre una vez al día.</Empty> : (
            <table className="w-full text-left font-mono text-xs">
              <thead className="text-zinc-600"><tr><th className="pb-2 font-normal">Título</th><th className="font-normal">Estado</th><th className="font-normal">Score</th><th className="font-normal">Conf.</th><th className="font-normal">2ª opinión</th></tr></thead>
              <tbody>
                {data.opportunities.map((o) => (
                  <tr key={o.id} onClick={() => setOpen(o.id)} className={`cursor-pointer border-t border-zinc-900 hover:bg-zinc-900 ${open === o.id ? "bg-zinc-900" : ""}`}>
                    <td className="max-w-64 truncate py-1.5">{o.title}</td>
                    <td className={o.status === "discarded" ? "text-zinc-600" : "text-sky-400"}>{o.status}</td>
                    <td>{o.score ?? "-"}</td>
                    <td>{o.confidence ? `${(Number(o.confidence) * 100).toFixed(0)}%` : "-"}</td>
                    <td className={o.review_status === "disputed" ? "text-amber-400" : o.review_status === "agreed" ? "text-emerald-400" : "text-zinc-600"}>
                      {o.review_status === "unreviewed" ? "-" : `${o.review_status === "agreed" ? "coincide" : "discrepa"} · ${o.review_verdict}`}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>

        <Card title="Informe de la oportunidad">
          {!report ? <Empty>Selecciona una oportunidad.</Empty> : (
            <div className="space-y-4 text-sm">
              <div>
                <div className="text-base">{report.opportunity.title}</div>
                <p className="mt-1 text-zinc-400">{report.opportunity.summary || "Sin resumen."}</p>
                {report.opportunity.discard_reason && <p className="mt-1 font-mono text-xs text-red-400">Descartada: {report.opportunity.discard_reason}</p>}
              </div>
              <div className="font-mono text-xs">
                <div className="mb-1 text-zinc-600">PUNTUACIÓN POR DIMENSIÓN</div>
                {report.scores.length === 0 && <span className="text-zinc-600">Sin puntuar.</span>}
                {report.scores.map((s) => (
                  <div key={s.dimension} className="flex justify-between border-t border-zinc-900 py-0.5">
                    <span>{s.dimension}</span><span>{s.value} <span className={CONF[s.confidence]}>{s.confidence}</span></span>
                  </div>
                ))}
              </div>
              <div className="font-mono text-xs">
                <div className="mb-1 text-zinc-600">EVIDENCIAS</div>
                {report.evidence.length === 0 && <span className="text-zinc-600">Sin evidencias enlazadas.</span>}
                {report.evidence.map((e, i) => (
                  <div key={i} className="truncate"><span className="text-zinc-600">{e.source_id}</span> <a className="text-sky-400 hover:underline" href={e.url} target="_blank" rel="noreferrer">{e.title}</a></div>
                ))}
              </div>
              {NEXT[report.opportunity.status] && (
                <div className="flex gap-2">
                  {NEXT[report.opportunity.status].map((n) => (
                    <button key={n} onClick={() => move(report.opportunity.id, n)} className="rounded bg-emerald-600 px-3 py-1.5 text-xs font-medium text-black hover:bg-emerald-500">Pasar a {n}</button>
                  ))}
                  <button onClick={() => move(report.opportunity.id, "discarded")} className="rounded border border-zinc-700 px-3 py-1.5 text-xs hover:bg-zinc-900">Descartar</button>
                </div>
              )}
            </div>
          )}
        </Card>
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        <Card title="Señales de hoy" className="lg:col-span-2">
          {!data?.signals.length ? <Empty>Sin señales todavía.</Empty> : (
            <ul className="max-h-80 space-y-1 overflow-y-auto font-mono text-xs">
              {data.signals.map((s) => (
                <li key={s.id} className="flex gap-3">
                  <span className="w-10 text-right text-zinc-400">{Number(s.strength).toFixed(0)}</span>
                  <span className={`w-24 ${CLS[s.classification]}`}>{s.classification}</span>
                  <span className="w-48 truncate">{s.topic}</span>
                  <span className="truncate text-zinc-600">{s.evidence.sources.join(", ")}{s.evidence.baseline === false ? " · sin base histórica" : ""}</span>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card title="Fuentes">
          <ul className="space-y-2 font-mono text-xs">
            {data?.sources.map((s) => (
              <li key={s.id}>
                <span className={s.last_status === "ok" ? "text-emerald-400" : s.last_status ? "text-red-400" : "text-zinc-600"}>●</span> {s.id}
                <div className="ml-4 text-zinc-600">{s.items} items · cada {s.frequency_minutes} min{s.last_run_at ? ` · ${shortTime(s.last_run_at)}` : ""}</div>
              </li>
            ))}
          </ul>
        </Card>
      </div>
    </div>
  );
}
