"""Conecta un experimento con un enlace de pago de Stripe y regenera su landing."""

import json

import psycopg

from . import landing as ld
from .audit import write_audit
from .events import emit
from .stripe_api import create_payment_link


def attach_checkout(conn: psycopg.Connection, experiment_id: str, actor: str) -> dict:
    exp = conn.execute(
        "SELECT e.id, e.owner_id, e.landing_spec, p.title, p.price_eur, p.files, p.delivery_token, "
        "p.quality_status, p.spec "
        "FROM experiments e "
        "JOIN products p ON p.id=e.product_id WHERE e.id=%s", (experiment_id,)).fetchone()
    if exp is None or not exp["landing_spec"]:
        raise ValueError("Experimento sin producto o sin landing")
    from .owners import FOUNDER_ID

    if str(exp["owner_id"]) != FOUNDER_ID:
        # Los cobros irían a la cuenta de Stripe del fundador: para otros usuarios hace falta
        # Stripe Connect (cada uno cobra en su cuenta y la comisión se descuenta sola).
        raise ValueError("Cobros para otros usuarios pendientes de Stripe Connect")
    if exp["quality_status"] != "approved":
        raise ValueError("El producto no ha superado la revisión de calidad: no se puede vender")
    if not exp["files"] or not exp["delivery_token"]:
        raise ValueError("El producto no tiene archivos entregables: genera primero el PDF o Excel")
    from .editorial import missing_deliverables

    if missing := missing_deliverables(exp):
        raise ValueError(f"Faltan entregables prometidos: {missing}")
    from .deploy import pages_project_for

    success = (f"https://{pages_project_for(str(exp['owner_id']))}.pages.dev/"
               f"{ld.slugify(exp['title'])}/d/{exp['delivery_token']}/")
    link = create_payment_link(exp["title"], float(exp["price_eur"]), experiment_id,
                               success_url=success)
    spec = ld.LandingSpec(**{**exp["landing_spec"], "checkout_url": link["url"],
                             "cta_label": exp["landing_spec"].get("cta_label") or "Get it now",
                             "faq": [tuple(x) for x in exp["landing_spec"].get("faq", [])]})
    path = ld.build(spec)
    conn.execute("UPDATE experiments SET checkout_url=%s, checkout_live=%s, landing_path=%s, "
                 "landing_spec=%s WHERE id=%s",
                 (link["url"], link["live"], str(path),
                  json.dumps({**exp["landing_spec"], "checkout_url": link["url"]}), experiment_id))
    write_audit(conn, actor=actor, tool="checkout.create_link", action="create", decision="allowed",
                input_={"experiment_id": experiment_id, "live": link["live"]})
    emit(conn, "checkout.link_created", actor, experiment_id=experiment_id, live=link["live"])
    return {"live": link["live"], "url": link["url"]}
