"use client";
import { useCallback, useEffect, useState } from "react";

export async function post<T = unknown>(path: string, body?: unknown): Promise<T> {
  const r = await fetch(`/api/${path}`, {
    method: "POST",
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json();
}

export function useApi<T>(path: string, intervalMs = 3000) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async () => {
    try {
      const r = await fetch(`/api/${path}`, { cache: "no-store" });
      if (!r.ok) throw new Error(`${r.status}`);
      setData(await r.json());
      setError(null);
    } catch (e) {
      setError(String(e));
    }
  }, [path]);
  useEffect(() => {
    const first = setTimeout(load, 0);
    const t = setInterval(load, intervalMs);
    return () => {
      clearTimeout(first);
      clearInterval(t);
    };
  }, [load, intervalMs]);
  return { data, error, reload: load };
}

export const eur = (n: number | string | null | undefined) =>
  `${Number(n ?? 0).toFixed(2)} €`;

export const shortTime = (iso: string) =>
  new Date(iso).toLocaleTimeString("es-ES", { hour12: false });
