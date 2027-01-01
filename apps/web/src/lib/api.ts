"use client";
import { useCallback, useEffect, useState } from "react";

export async function post<T = unknown>(path: string, body?: unknown): Promise<T> {
  const r = await fetch(`/api/${path}`, {
    method: "POST",
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (r.status === 401) {
    window.location.replace("/login");
    throw new Error("Sesión caducada");
  }
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json();
}

/** Consulta periódica. Con path = null no consulta. Al cambiar de path descarta los datos
 *  anteriores, para no mostrar la respuesta de otra consulta como si fuera la nueva. */
export function useApi<T>(path: string | null, intervalMs = 3000) {
  const [state, setState] = useState<{ path: string | null; data: T | null }>({ path, data: null });
  const [error, setError] = useState<string | null>(null);
  const data = state.path === path ? state.data : null;
  const load = useCallback(async () => {
    if (!path) return;
    try {
      const r = await fetch(`/api/${path}`, { cache: "no-store" });
      if (r.status === 401) {
        window.location.replace("/login");
        return;
      }
      if (!r.ok) throw new Error(`${r.status}`);
      const json = (await r.json()) as T;
      setState({ path, data: json });
      setError(null);
    } catch (e) {
      setError(String(e));
    }
  }, [path]);
  useEffect(() => {
    if (!path) return;
    const first = setTimeout(load, 0);
    const t = setInterval(load, intervalMs);
    return () => {
      clearTimeout(first);
      clearInterval(t);
    };
  }, [load, intervalMs, path]);
  return { data, error, reload: load };
}

export const eur = (n: number | string | null | undefined) =>
  `${Number(n ?? 0).toFixed(2)} €`;

export const shortTime = (iso: string) =>
  new Date(iso).toLocaleTimeString("es-ES", { hour12: false });
