from fastapi import FastAPI, HTTPException, Request

from .api import auth_router, router

app = FastAPI(title="Autonomous Business Ecosystem API", version="0.1.0")
app.include_router(router)
app.include_router(auth_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/webhooks/lemonsqueezy")
async def lemonsqueezy_webhook(request: Request) -> dict:
    """Público, protegido por firma HMAC (no por token). Solo registra pagos verificados."""
    from . import payments
    from .config import settings
    from .db import connect

    raw = await request.body()
    if len(raw) > 200_000:
        raise HTTPException(413, "Cuerpo demasiado grande")
    try:
        with connect() as c:
            return payments.parse_and_handle(
                c, settings.lemonsqueezy_webhook_secret, raw, request.headers.get("X-Signature"))
    except payments.InvalidSignature as exc:
        raise HTTPException(401, "Firma inválida") from exc
    except payments.BadPayload as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/webhooks/stripe")
async def stripe_webhook(request: Request) -> dict:
    """Público, protegido por firma HMAC con tolerancia de 5 min. Solo registra pagos verificados."""
    from . import payments
    from .config import settings
    from .db import connect

    raw = await request.body()
    if len(raw) > 500_000:
        raise HTTPException(413, "Cuerpo demasiado grande")
    try:
        with connect() as c:
            return payments.parse_and_handle_stripe(
                c, settings.stripe_webhook_secret, raw, request.headers.get("Stripe-Signature"))
    except payments.InvalidSignature as exc:
        raise HTTPException(401, "Firma inválida") from exc
    except payments.BadPayload as exc:
        raise HTTPException(400, str(exc)) from exc
