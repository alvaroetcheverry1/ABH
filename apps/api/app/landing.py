"""Generador de landing pages estáticas para pruebas de demanda.

HTML sin JavaScript de terceros. Todo texto se escapa (el contenido lo redactan modelos, que
pueden recibir instrucciones maliciosas de páginas externas). El botón de compra solo acepta URLs
https. La declaración de contenido generado con IA se incluye por transparencia.
"""

import html
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from .config import ROOT

SITES_DIR = ROOT / "sites"


class LandingError(ValueError):
    pass


@dataclass
class LandingSpec:
    title: str
    headline: str
    subheadline: str
    benefits: list[str]
    price_eur: float
    cta_label: str = "Get it now"
    checkout_url: str = ""  # https del procesador de pagos; vacío = lista de espera
    form_action: str = ""  # https del endpoint que recoge emails; vacío = formulario desactivado
    faq: list[tuple[str, str]] = field(default_factory=list)
    locale: str = "en"
    ai_disclosure: bool = True
    show_cta: bool = True  # False: página informativa o de prueba, sin formulario ni botón


def slugify(text: str) -> str:
    import unicodedata

    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:60] or "landing"


def validate(spec: LandingSpec) -> None:
    if not 3 <= len(spec.headline) <= 140:
        raise LandingError("headline debe tener entre 3 y 140 caracteres")
    if not 2 <= len(spec.benefits) <= 8:
        raise LandingError("se requieren entre 2 y 8 beneficios")
    for b in spec.benefits:
        if not 5 <= len(b) <= 200 or b.lstrip()[:1] in "{[":
            raise LandingError(f"beneficio inválido (debe ser una frase de texto): {b[:40]!r}")
    for q, a in spec.faq:
        if len(q) < 8 or len(a) < 8 or q.strip().lower() in {"question", "pregunta"}:
            raise LandingError("faq inválida: usa preguntas y respuestas reales o ninguna")
    if spec.price_eur < 0 or spec.price_eur > 10000:
        raise LandingError("precio fuera de rango")
    if spec.checkout_url:
        u = urlparse(spec.checkout_url)
        if u.scheme != "https" or not u.netloc:
            raise LandingError("checkout_url debe ser https")


def render(spec: LandingSpec) -> str:
    validate(spec)
    e = html.escape
    es = spec.locale.lower().startswith("es")
    price = "Free" if spec.price_eur == 0 else f"€{spec.price_eur:.2f}"
    benefits = "".join(f"<li>{e(b)}</li>" for b in spec.benefits)
    faq = "".join(f"<details><summary>{e(q)}</summary><p>{e(a)}</p></details>"
                  for q, a in spec.faq[:8])
    if not spec.show_cta:
        cta = ""
    elif spec.checkout_url:
        cta = (f'<a class="cta" href="{e(spec.checkout_url, quote=True)}" rel="noopener">'
               f"{e(spec.cta_label)} · {price}</a>")
    else:
        # Sin pago real no se puede decir "comprar": es una lista de espera con precio previsto.
        label = "Unirme a la lista de espera" if es else "Join the waitlist"
        planned = "Precio previsto" if es else "Planned price"
        if spec.form_action:
            u = urlparse(spec.form_action)
            if u.scheme != "https" or not u.netloc:
                raise LandingError("form_action debe ser https")
        action = e(spec.form_action, quote=True)
        off = "" if spec.form_action else " disabled title='Vista previa: formulario sin conectar'"
        cta = (f'<form class="wait" method="post" action="{action}"><input type="email" required '
               f'placeholder="you@example.com" aria-label="Email"{off}><button{off}>{label}'
               f'</button></form><p class="ai">{planned}: {price}. '
               f"{'No se realiza ningún cobro ahora.' if es else 'You will not be charged now.'}"
               "</p>")
    ai = ""
    if spec.ai_disclosure:
        msg = ("Parte de este producto se ha creado con la ayuda de IA." if es
               else "Parts of this product were created with the assistance of AI.")
        ai = f"<p class='ai'>{msg}</p>"
    return f"""<!doctype html>
<html lang="{e(spec.locale, quote=True)}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex">
<title>{e(spec.title)}</title>
<style>
body{{font:16px/1.6 system-ui,sans-serif;margin:0;color:#111;background:#fafafa}}
main{{max-width:680px;margin:0 auto;padding:48px 20px}}
h1{{font-size:2rem;line-height:1.2;margin:0 0 12px}}
.sub{{color:#555;font-size:1.15rem;margin-bottom:28px}}
ul{{padding-left:20px}} li{{margin:8px 0}}
.cta,button{{display:inline-block;background:#111;color:#fff;padding:14px 22px;border-radius:8px;
text-decoration:none;border:0;font:inherit;cursor:pointer}}
.wait{{display:flex;gap:8px;flex-wrap:wrap}} input{{flex:1;min-width:200px;padding:12px;
border:1px solid #bbb;border-radius:8px;font:inherit}}
details{{border-top:1px solid #ddd;padding:10px 0}} .ai{{color:#777;font-size:.85rem;margin-top:32px}}
</style></head><body><main>
<h1>{e(spec.headline)}</h1><p class="sub">{e(spec.subheadline)}</p>
<ul>{benefits}</ul><p>{cta}</p>{faq}{ai}
</main></body></html>"""


def build(spec: LandingSpec, base_dir: Path | None = None) -> Path:
    page = render(spec)
    folder = (base_dir or SITES_DIR) / slugify(spec.title)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "index.html"
    path.write_text(page, encoding="utf-8")
    return path
