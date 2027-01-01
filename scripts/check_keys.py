#!/usr/bin/env python3
"""Comprueba qué claves de .env funcionan, sin mostrarlas. Uso: python3 scripts/check_keys.py"""

from __future__ import annotations
import urllib.error
import urllib.request
from pathlib import Path

ENV = Path(__file__).resolve().parents[1] / ".env"


def load() -> dict[str, str]:
    out = {}
    for line in ENV.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def get(url: str, headers: dict[str, str] | None = None) -> int:
    req = urllib.request.Request(url, headers={"User-Agent": "abe-check", **(headers or {})})
    try:
        return urllib.request.urlopen(req, timeout=15).status  # noqa: S310
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:  # noqa: BLE001
        return 0


def cloudflare(token: str) -> int:
    # Los tokens de cuenta y de usuario se verifican en endpoints distintos.
    code = get("https://api.cloudflare.com/client/v4/user/tokens/verify",
               {"Authorization": f"Bearer {token}"})
    if code == 200:
        return 200
    acc = load().get("CLOUDFLARE_ACCOUNT_ID", "")
    if acc:
        return get(f"https://api.cloudflare.com/client/v4/accounts/{acc}/tokens/verify",
                   {"Authorization": f"Bearer {token}"})
    return code


CHECKS = {
    "CLOUDFLARE_API_TOKEN": cloudflare,
    "GEMINI_API_KEY": lambda k: get(f"https://generativelanguage.googleapis.com/v1beta/models?key={k}"),
    "OPENROUTER_API_KEY": lambda k: get("https://openrouter.ai/api/v1/auth/key", {"Authorization": f"Bearer {k}"}),
    "GROQ_API_KEY": lambda k: get("https://api.groq.com/openai/v1/models", {"Authorization": f"Bearer {k}"}),
    "OPENAI_API_KEY": lambda k: get("https://api.openai.com/v1/models", {"Authorization": f"Bearer {k}"}),
    "ANTHROPIC_API_KEY": lambda k: get("https://api.anthropic.com/v1/models", {"x-api-key": k, "anthropic-version": "2023-06-01"}),
    "STRIPE_API_KEY": lambda k: get("https://api.stripe.com/v1/products?limit=1", {"Authorization": f"Bearer {k}"}),
    "GUMROAD_ACCESS_TOKEN": lambda k: get("https://api.gumroad.com/v2/user", {"Authorization": f"Bearer {k}"}),
    "GITHUB_TOKEN": lambda k: get("https://api.github.com/rate_limit", {"Authorization": f"Bearer {k}"}),
    "YOUTUBE_API_KEY": lambda k: get(f"https://www.googleapis.com/youtube/v3/videoCategories?part=snippet&regionCode=ES&key={k}"),
}

def stripe_excess(key: str) -> list[str]:
    """Recursos sensibles que la clave puede LEER y no necesitamos (solo lecturas, no cambia nada)."""
    return [r for r in ("balance", "charges?limit=1", "customers?limit=1", "refunds?limit=1",
                        "payouts?limit=1", "checkout/sessions?limit=1")
            if get(f"https://api.stripe.com/v1/{r}", {"Authorization": f"Bearer {key}"}) == 200]


if __name__ == "__main__":
    env = load()
    for name, fn in CHECKS.items():
        v = env.get(name, "")
        if not v:
            print(f"{name:20} vacía")
            continue
        code = fn(v)
        print(f"{name:20} {'OK' if code == 200 else f'ERROR (HTTP {code})'}")
    for name in ("CLOUDFLARE_ACCOUNT_ID", "REDDIT_CLIENT_ID", "PRODUCTHUNT_TOKEN", "LEMONSQUEEZY_WEBHOOK_SECRET"):
        print(f"{name:20} {'definida (sin comprobar)' if env.get(name) else 'vacía'}")
    if env.get("STRIPE_API_KEY"):
        extra = stripe_excess(env["STRIPE_API_KEY"])
        if extra:
            print("AVISO Stripe: la clave tiene permisos de más (lectura de: "
                  + ", ".join(e.split("?")[0] for e in extra) + "). Solo necesita escritura en Products, Prices "
                  "y Payment Links, y lectura de Events.")
        else:
            print("Stripe: permisos mínimos correctos.")
