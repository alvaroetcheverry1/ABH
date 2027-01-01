import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";

// Sin cookie de sesión se redirige a /login. La validez real de la sesión la comprueba la API
// en cada petición (una cookie caducada o falsa recibe 401 y la interfaz vuelve a /login).
export function proxy(request: NextRequest) {
  if (!request.cookies.get("abe_session")?.value) {
    if (request.nextUrl.pathname.startsWith("/api/")) {
      return Response.json({ detail: "Sesión requerida" }, { status: 401 });
    }
    return NextResponse.redirect(new URL("/login", request.url));
  }
  return NextResponse.next();
}

export const config = {
  matcher: ["/((?!login|session|_next/static|_next/image|favicon.ico).*)"],
};
