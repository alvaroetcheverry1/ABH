import { BUSINESS_STATUS } from "@/lib/labels";

export default function StatusBadge({ status }: { status: string }) {
  const s = BUSINESS_STATUS[status] ?? { label: status, tone: "bg-zinc-800 text-zinc-300" };
  return <span className={`rounded px-2 py-0.5 font-mono text-xs ${s.tone}`}>{s.label}</span>;
}
