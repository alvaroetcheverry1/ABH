import type { NextRequest } from "next/server";

// Proxy hacia la API: añade el token en el servidor para que el navegador nunca lo vea.
const API = process.env.ABE_API_URL ?? "http://127.0.0.1:8000";
const TOKEN = process.env.ABE_API_TOKEN ?? "";

async function proxy(req: NextRequest, ctx: RouteContext<"/api/[...path]">) {
  const { path } = await ctx.params;
  const url = `${API}/api/${path.join("/")}${req.nextUrl.search}`;
  const hasBody = !["GET", "HEAD"].includes(req.method);
  const session = req.cookies.get("abe_session")?.value ?? "";
  const upstream = await fetch(url, {
    method: req.method,
    headers: { "X-ABE-Token": TOKEN, "X-ABE-Session": session, "Content-Type": "application/json" },
    body: hasBody ? await req.text() : undefined,
    cache: "no-store",
    signal: req.signal,
  });
  return new Response(upstream.body, {
    status: upstream.status,
    headers: {
      "Content-Type": upstream.headers.get("content-type") ?? "application/json",
      "Cache-Control": "no-cache",
    },
  });
}

export { proxy as GET, proxy as POST };
