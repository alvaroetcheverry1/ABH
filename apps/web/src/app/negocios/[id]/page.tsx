import { Suspense } from "react";
import NegocioView from "@/components/views/Negocio";
import { Empty } from "@/components/ui";

export default function NegocioPage() {
  return (
    <Suspense fallback={<Empty>Cargando…</Empty>}>
      <NegocioView />
    </Suspense>
  );
}
