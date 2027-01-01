"""Enlaces de pago de Stripe (Payment Links). Usa una clave RESTRINGIDA con permisos de escritura
solo sobre Products, Prices y Payment Links. Crear un enlace no mueve dinero, pero abre un canal
de cobro público: es una acción condicionada que exige aprobación humana."""

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .config import settings  # noqa: F401  (carga .env al entorno)


class StripeError(Exception):
    pass


def key_mode(key: str) -> str:
    if key.startswith(("sk_live_", "rk_live_")):
        return "live"
    if key.startswith(("sk_test_", "rk_test_")):
        return "test"
    raise StripeError("STRIPE_API_KEY no parece una clave de Stripe (rk_/sk_ test o live)")


def _post(path: str, data: dict[str, Any], key: str) -> dict[str, Any]:
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(
        f"https://api.stripe.com/v1/{path}", data=body, method="POST",
        headers={"Authorization": f"Bearer {key}",
                 "Content-Type": "application/x-www-form-urlencoded"})
    try:
        return json.load(urllib.request.urlopen(req, timeout=30))
    except urllib.error.HTTPError as e:
        try:
            msg = json.load(e).get("error", {}).get("message", "")
        except Exception:  # noqa: BLE001
            msg = ""
        raise StripeError(f"Stripe {e.code}: {msg[:150]}") from e


def create_payment_link(title: str, price_eur: float, experiment_id: str,
                        poster=_post, success_url: str | None = None) -> dict[str, Any]:
    key = os.environ.get("STRIPE_API_KEY", "")
    if not key:
        raise StripeError("Falta STRIPE_API_KEY")
    mode = key_mode(key)
    if not 0.5 <= price_eur <= 10_000:  # mínimo de cobro de Stripe ~0,50 €
        raise StripeError("price_eur fuera de rango (0,50 a 10.000)")
    product = poster("products", {"name": title[:250], "metadata[experiment_id]": experiment_id},
                     key)
    price = poster("prices", {"product": product["id"], "currency": "eur",
                              "unit_amount": round(price_eur * 100)}, key)
    data = {"line_items[0][price]": price["id"], "line_items[0][quantity]": 1,
            "metadata[experiment_id]": experiment_id, "metadata[source]": "abe"}
    if success_url:  # tras pagar, el comprador va directo a su descarga
        if not success_url.startswith("https://"):
            raise StripeError("La URL de entrega debe ser https")
        data["after_completion[type]"] = "redirect"
        data["after_completion[redirect][url]"] = success_url
    link = poster("payment_links", data, key)
    # client_reference_id llega en el evento y permite atribuir la venta al experimento
    url = f"{link['url']}?client_reference_id={urllib.parse.quote(experiment_id)}"
    return {"url": url, "live": mode == "live", "payment_link_id": link["id"]}
