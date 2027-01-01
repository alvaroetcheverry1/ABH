"use client";
import { useState } from "react";

export default function Login() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const r = await fetch("/session/login", { method: "POST", body: JSON.stringify({ email, password }) });
    setBusy(false);
    if (r.ok) {
      window.location.replace("/");
      return;
    }
    const data = await r.json().catch(() => ({}));
    setError(data.error ?? "No se pudo iniciar sesión");
  };

  return (
    <div className="flex min-h-[70vh] items-center justify-center">
      <form onSubmit={submit} className="w-full max-w-sm space-y-4 rounded-lg border border-zinc-800 bg-zinc-900/40 p-6">
        <div>
          <div className="font-mono text-sm tracking-widest text-emerald-400">● ABE</div>
          <h1 className="mt-2 text-lg">Iniciar sesión</h1>
        </div>
        <label className="block text-sm">Email
          <input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username"
            className="mt-1 block w-full rounded border border-zinc-700 bg-zinc-950 px-3 py-2 outline-none focus:border-emerald-600" />
        </label>
        <label className="block text-sm">Contraseña
          <input type="password" required value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password"
            className="mt-1 block w-full rounded border border-zinc-700 bg-zinc-950 px-3 py-2 outline-none focus:border-emerald-600" />
        </label>
        {error && <p className="text-sm text-red-400">{error}</p>}
        <button disabled={busy} className="w-full rounded bg-emerald-600 py-2 text-sm font-medium text-black hover:bg-emerald-500 disabled:opacity-50">
          {busy ? "Entrando…" : "Entrar"}
        </button>
      </form>
    </div>
  );
}
