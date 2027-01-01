import type { NextRequest } from "next/server";

const API = process.env.ABE_API_URL ?? "http://127.0.0.1:8000";
const TOKEN = process.env.ABE_API_TOKEN ?? "";

export async function POST(req: NextRequest) {
  const body = await req.text();
  const r = await fetch(`${API}/auth/login`, {
    method: "POST",
    headers: { "X-ABE-Token": TOKEN, "Content-Type": "application/json" },
    body,
    cache: "no-store",
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    return Response.json({ error: data.detail ?? "No se pudo iniciar sesión" }, { status: r.status });
  }
  const secure = req.nextUrl.protocol === "https:";
  const cookie = [
    `abe_session=${encodeURIComponent(data.token)}`, "Path=/", "HttpOnly", "SameSite=Lax",
    `Max-Age=${14 * 24 * 3600}`, secure ? "Secure" : "",
  ].filter(Boolean).join("; ");
  return new Response(JSON.stringify({ ok: true }), {
    status: 200,
    headers: { "Content-Type": "application/json", "Set-Cookie": cookie },
  });
}
