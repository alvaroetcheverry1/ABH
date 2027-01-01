export const BUSINESS_STATUS: Record<string, { label: string; tone: string }> = {
  research: { label: "Investigación", tone: "bg-zinc-800 text-zinc-300" },
  validation: { label: "Validación", tone: "bg-sky-950 text-sky-300" },
  development: { label: "Desarrollo", tone: "bg-indigo-950 text-indigo-300" },
  ready_to_launch: { label: "Listo para lanzar", tone: "bg-violet-950 text-violet-300" },
  operating: { label: "Operativo", tone: "bg-emerald-950 text-emerald-300" },
  optimizing: { label: "En optimización", tone: "bg-teal-950 text-teal-300" },
  scaling: { label: "Escalando", tone: "bg-lime-950 text-lime-300" },
  paused: { label: "Pausado", tone: "bg-amber-950 text-amber-300" },
  closed: { label: "Cerrado", tone: "bg-zinc-900 text-zinc-500" },
};

export const BUSINESS_NEXT: Record<string, string[]> = {
  research: ["validation", "paused", "closed"],
  validation: ["development", "research", "paused", "closed"],
  development: ["ready_to_launch", "paused", "closed"],
  ready_to_launch: ["operating", "development", "paused", "closed"],
  operating: ["optimizing", "scaling", "paused", "closed"],
  optimizing: ["operating", "scaling", "paused", "closed"],
  scaling: ["operating", "optimizing", "paused", "closed"],
  paused: ["research", "validation", "development", "operating", "closed"],
  closed: [],
};

export const OPP_STATUS: Record<string, string> = {
  detected: "Detectada", research: "Investigación", analysis: "Análisis",
  validation: "Validación", approved: "Aprobada", development: "En desarrollo",
  launch: "Lanzamiento", operating: "Operativa", scaled: "Escalado", discarded: "Descartada",
};

export const OPP_NEXT: Record<string, string[]> = {
  detected: ["research"], research: ["analysis"], analysis: ["validation"], validation: ["approved"],
};

/** Convierte el código interno de una decisión en texto legible. */
export function decisionLabel(code: string): string {
  if (code === "create_business") return "Negocio creado";
  const m = code.match(/^status:(\w+)->(\w+)$/);
  if (m) {
    const name = (s: string) => BUSINESS_STATUS[s]?.label ?? s;
    return `Estado: ${name(m[1])} → ${name(m[2])}`;
  }
  return code;
}
