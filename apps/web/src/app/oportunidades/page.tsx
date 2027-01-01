"use client";
import Link from "next/link";
import { useState } from "react";
import { Card, Empty } from "@/components/ui";
import { post, useApi } from "@/lib/api";
import { OPP_NEXT, OPP_STATUS } from "@/lib/labels";

type Opp = { id: string; title: string; status: string; category: string | null; score: string | null; confidence: string | null; review_status: string; review_verdict: string | null; capital_required_eur: string };
type Intel = { opportunities: Opp[] };
type Report = {
  opportunity: Opp & { summary: string; discard_reason: string | null; capital_note: string | null };
  scores: { dimension: string; value: string; confidence: string }[];
  evidence: { title: string; url: string; source_id: string }[];
};

const COLUMNS = ["detected", "research", "analysis", "validation", "approved"];
const CONF: Record<string, string> = { verified: "text-emerald-400", estimate: "text-amber-400", hypothesis: "text-zinc-500" };

export default function Oportunidades() {
  const { data, reload } = useApi<Intel>("intel/overview", 5000);
  const [open, setOpen] = useState<string | null>(null);
  const { data: report } = useApi<Report>(open ? `intel/opportunities/${open}` : null, 5000);
  const [info, setInfo] = useState<string | null>(null);
  const opps = data?.opportunities ?? [];
  const discarded = opps.filter((o) => o.status === "discarded").length;

  const move = async (id: string, status: string) => {
    let reason = "";
    if (status === "discarded" || status === "approved") {
      reason = window.prompt(status === "approved" ? "Motivo de la aprobación (se creará el negocio):" : "Motivo del descarte:") ?? "";
      if (reason.trim().length < 3) return;
    }
    try {
      await post(`intel/opportunities/${id}/transition`, { status, reason });
      setInfo(status === "approved" ? "Aprobada: se ha creado el negocio y el CEO prepara su plan." : null);
    } catch (e) {
      setInfo(String(e).slice(0, 160));
    }
    reload();
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-medium">Oportunidades</h1>
        <p className="text-sm text-zinc-500">Pipeline continuo. Al aprobar una oportunidad se crea su negocio. Descartadas: {discarded}.</p>
        {info && <p className="mt-1 font-mono text-xs text-amber-400">{info}</p>}
      </div>

      <div className="grid gap-3 md:grid-cols-5">
        {COLUMNS.map((col) => {
          const items = opps.filter((o) => o.status === col);
          return (
            <div key={col} className="min-h-40 rounded-lg border border-zinc-800 bg-zinc-900/30 p-3">
              <div className="mb-2 flex justify-between font-mono text-xs uppercase tracking-widest text-zinc-500"><span>{OPP_STATUS[col]}</span><span>{items.length}</span></div>
              <div className="max-h-[55vh] space-y-2 overflow-y-auto pr-1">
                {items.map((o) => (
                  <button key={o.id} onClick={() => setOpen(o.id)}
                    className={`w-full rounded border p-2 text-left text-xs hover:border-zinc-600 ${open === o.id ? "border-emerald-700 bg-zinc-900" : "border-zinc-800 bg-zinc-950"}`}>
                    <div className="line-clamp-2 text-zinc-200">{o.title}</div>
                    <div className="mt-1 flex justify-between font-mono text-[11px] text-zinc-500">
                      <span>{o.score ?? "-"} · {o.confidence ? `${(Number(o.confidence) * 100).toFixed(0)}%` : "-"}</span>
                      <span className={o.review_status === "disputed" ? "text-amber-400" : o.review_status === "agreed" ? "text-emerald-400" : ""}>
                        {o.review_verdict ?? ""}{Number(o.capital_required_eur) > 0 ? " · €" : ""}
                      </span>
                    </div>
                  </button>
                ))}
              </div>
            </div>
          );
        })}
      </div>

      <Card title="Informe">
        {!report ? <Empty>Selecciona una oportunidad.</Empty> : (
          <div className="grid gap-6 lg:grid-cols-3">
            <div className="space-y-2 text-sm lg:col-span-1">
              <div className="text-base">{report.opportunity.title}</div>
              <p className="text-zinc-400">{report.opportunity.summary || "Sin resumen."}</p>
              {Number(report.opportunity.capital_required_eur) > 0 && (
                <p className="font-mono text-xs text-amber-400">Requiere {report.opportunity.capital_required_eur} € · {report.opportunity.capital_note ?? ""}</p>
              )}
              {report.opportunity.discard_reason && <p className="font-mono text-xs text-red-400">Descartada: {report.opportunity.discard_reason}</p>}
              <div className="flex flex-wrap gap-2 pt-2">
                {OPP_NEXT[report.opportunity.status]?.map((n) => (
                  <button key={n} onClick={() => move(report.opportunity.id, n)} className="rounded bg-emerald-600 px-3 py-1.5 text-xs font-medium text-black hover:bg-emerald-500">
                    {n === "approved" ? "Aprobar y crear negocio" : `Pasar a ${OPP_STATUS[n]}`}
                  </button>
                ))}
                {report.opportunity.status !== "discarded" && (
                  <button onClick={() => move(report.opportunity.id, "discarded")} className="rounded border border-zinc-700 px-3 py-1.5 text-xs hover:bg-zinc-900">Descartar</button>
                )}
              </div>
            </div>
            <div className="font-mono text-xs">
              <div className="mb-1 text-zinc-600">PUNTUACIÓN</div>
              {report.scores.map((s) => (
                <div key={s.dimension} className="flex justify-between border-t border-zinc-900 py-0.5"><span>{s.dimension}</span><span>{s.value} <span className={CONF[s.confidence]}>{s.confidence}</span></span></div>
              ))}
            </div>
            <div className="font-mono text-xs">
              <div className="mb-1 text-zinc-600">EVIDENCIAS</div>
              {!report.evidence.length && <span className="text-zinc-600">Sin evidencias enlazadas.</span>}
              {report.evidence.map((e, i) => (
                <div key={i} className="truncate"><span className="text-zinc-600">{e.source_id}</span> <a className="text-sky-400 hover:underline" href={e.url} target="_blank" rel="noreferrer">{e.title}</a></div>
              ))}
              <div className="mt-3"><Link href="/intelligence" className="text-zinc-500 hover:text-white">Ver señales y fuentes →</Link></div>
            </div>
          </div>
        )}
      </Card>
    </div>
  );
}
