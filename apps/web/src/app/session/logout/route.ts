import type { NextRequest } from "next/server";

const API = process.env.ABE_API_URL ?? "http://127.0.0.1:8000";
const TOKEN = process.env.ABE_API_TOKEN ?? "";

export async function POST(req: NextRequest) {
  const session = req.cookies.get("abe_session")?.value ?? "";
  if (session) {
    await fetch(`${API}/auth/logout`, {
      method: "POST",
      headers: { "X-ABE-Token": TOKEN, "X-ABE-Session": session },
      cache: "no-store",
    }).catch(() => undefined);
  }
  return new Response(JSON.stringify({ ok: true }), {
    status: 200,
    headers: { "Content-Type": "application/json",
      "Set-Cookie": "abe_session=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0" },
  });
}
