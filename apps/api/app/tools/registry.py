"""Registro de herramientas integradas. Cada una declara su efecto para el motor de políticas."""

import ipaddress
import json
import socket
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx
import psycopg

MAX_FETCH_BYTES = 500_000


@dataclass
class Tool:
    id: str
    effect: str  # lectura | escritura_local | escritura_externa | financiero
    description: str
    fn: Callable[[psycopg.Connection, dict[str, Any], dict[str, Any]], Any]
    untrusted_output: bool = False


class ToolError(Exception):
    pass


def check_public_url(url: str) -> None:
    """Bloquea esquemas no web y destinos internos (SSRF)."""
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ToolError("Solo se permiten URLs http/https")
    try:
        infos = socket.getaddrinfo(p.hostname, None)
    except socket.gaierror as exc:
        raise ToolError("No se pudo resolver el dominio") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
                or ip.is_multicast or ip.is_unspecified):
            raise ToolError("Destino no permitido (red interna)")


def web_fetch(conn: psycopg.Connection, args: dict[str, Any], ctx: dict[str, Any]) -> Any:
    url = str(args.get("url", ""))
    check_public_url(url)
    with httpx.Client(timeout=15, follow_redirects=False,
                      headers={"User-Agent": "ABE-research/0.1"}) as c:
        r = c.get(url)
    if 300 <= r.status_code < 400:
        loc = r.headers.get("location", "")
        raise ToolError(f"Redirección a {loc}. Llama de nuevo con esa URL")
    return {"status": r.status_code, "url": url, "text": r.text[:MAX_FETCH_BYTES // 10]}


def memory_write(conn: psycopg.Connection, args: dict[str, Any], ctx: dict[str, Any]) -> Any:
    conf = args.get("confidence", "hypothesis")
    if conf not in ("verified", "estimate", "hypothesis"):
        raise ToolError("confidence debe ser verified, estimate o hypothesis")
    row = conn.execute(
        "INSERT INTO memories (scope, scope_id, content, provenance, confidence) "
        "VALUES ('agent',%s,%s,%s,%s) RETURNING id",
        (ctx["agent_id"], str(args.get("content", ""))[:5000],
         json.dumps({"task_id": ctx.get("task_id"), "source": args.get("source")}), conf),
    ).fetchone()
    return {"memory_id": str(row["id"])}


def report_write(conn: psycopg.Connection, args: dict[str, Any], ctx: dict[str, Any]) -> Any:
    import re

    body = re.sub(r"</?untrusted_data[^>]*>", "", str(args.get("body", "")))
    if args.get("artifact_id"):  # añadir una sección a un documento existente del mismo agente
        row = conn.execute(
            "UPDATE artifacts SET uri = left(coalesce(uri,'') || E'\\n\\n' || %s, 100000), "
            "version = version + 1 WHERE id=%s AND created_by=%s AND kind='report' "
            "RETURNING id, length(uri) AS chars",
            (body, args["artifact_id"], ctx["agent_id"])).fetchone()
        if row is None:
            raise ToolError("artifact_id inexistente o de otro agente")
        return {"artifact_id": str(row["id"]), "chars": row["chars"]}
    row = conn.execute(
        "INSERT INTO artifacts (task_id, kind, title, uri, created_by) "
        "VALUES (%s,'report',%s,%s,%s) RETURNING id",
        (ctx.get("task_id"), str(args.get("title", "Informe"))[:200],
         body[:100_000], ctx["agent_id"]),
    ).fetchone()
    return {"artifact_id": str(row["id"])}


def tasks_create(conn: psycopg.Connection, args: dict[str, Any], ctx: dict[str, Any]) -> Any:
    from ..agents.manifest import load_manifests
    from ..orchestrator import create_task

    manifests = load_manifests()
    agent = args.get("agent_id")
    if agent not in manifests:
        raise ToolError(f"agent_id debe ser uno de {sorted(a for a in manifests if a != 'ceo')}")
    if args.get("type") not in manifests[agent].get("tipos_tarea", []):
        raise ToolError(
            f"{agent} solo acepta tareas de tipo {manifests[agent].get('tipos_tarea', [])}")
    tid, created = create_task(
        conn, ctx["goal_id"], str(args["type"]), args.get("input") or {},
        agent_id=args.get("agent_id"), parent_task_id=ctx.get("task_id"),
    )
    return {"task_id": tid, "created": created}


def sandbox_run(conn: psycopg.Connection, args: dict[str, Any], ctx: dict[str, Any]) -> Any:
    from .. import sandbox

    try:
        r = sandbox.run_python(str(args.get("code", "")), timeout_s=30)
    except sandbox.SandboxUnavailable as exc:
        raise ToolError(f"Sandbox no disponible: {exc}") from exc
    return {"exit_code": r.exit_code, "stdout": r.stdout, "stderr": r.stderr,
            "timed_out": r.timed_out}


def intel_signals(conn: psycopg.Connection, args: dict[str, Any], ctx: dict[str, Any]) -> Any:
    rows = conn.execute(
        "SELECT id, kind, topic, strength, classification, evidence FROM signals "
        "WHERE kind IN ('trend','pain') AND created_at::date = (SELECT max(created_at::date) FROM signals WHERE kind='trend') "
        "ORDER BY strength DESC LIMIT %s", (min(int(args.get("limit", 25)), 50),)).fetchall()
    out = []
    for r in rows:
        titles = conn.execute(
            "SELECT title, url, source_id FROM raw_items WHERE id = ANY(%s) LIMIT 3",
            (r["evidence"].get("items", [])[:3],)).fetchall()
        out.append({"signal_id": r["id"], "kind": r["kind"], "topic": r["topic"], "strength": float(r["strength"]),
                    "class": r["classification"], "sources": r["evidence"].get("sources"),
                    "baseline": r["evidence"].get("baseline"), "examples": titles})
    return out


def intel_pain_items(conn: psycopg.Connection, args: dict[str, Any], ctx: dict[str, Any]) -> Any:
    """Publicaciones en bruto de fuentes de quejas/peticiones, ordenadas por interacción."""
    # Muestra equilibrada: las mejores de cada fuente y de cada sitio (no solo las más votadas,
    # que en público técnico son casi siempre sobre IA) para no sesgar el descubrimiento.
    limit = min(int(args.get("limit", 24)), 40)
    rows = conn.execute(
        "SELECT source_id, title, url, text, score, comments, published_at, grp FROM ("
        " SELECT r.source_id, r.title, r.url, left(r.content, 300) AS text,"
        "  COALESCE((r.metadata->>'score')::int, 0) AS score,"
        "  COALESCE((r.metadata->>'comments')::int, 0) AS comments, r.published_at,"
        "  COALESCE(r.metadata->>'site', r.source_id) AS grp,"
        "  row_number() OVER (PARTITION BY COALESCE(r.metadata->>'site', r.source_id)"
        "   ORDER BY COALESCE((r.metadata->>'score')::int, 0) DESC) AS rn"
        " FROM raw_items r JOIN sources s ON s.id = r.source_id"
        " WHERE s.config->>'signal_kind' = 'pain' AND r.collected_at >= now() - interval '30 days'"
        ") x WHERE rn <= 3 ORDER BY rn, score DESC LIMIT %s", (limit,)).fetchall()
    return rows


def opportunity_list(conn: psycopg.Connection, args: dict[str, Any], ctx: dict[str, Any]) -> Any:
    """Oportunidades ya registradas (también descartadas), para no repetirlas con otro nombre."""
    return conn.execute(
        "SELECT title, category, status, review_verdict, discard_reason FROM opportunities "
        "ORDER BY created_at DESC LIMIT 60").fetchall()


def learnings_read(conn: psycopg.Connection, args: dict[str, Any], ctx: dict[str, Any]) -> Any:
    from ..intel.collective import learnings_for

    return learnings_for(conn, args.get("category"))


def opportunity_create(conn: psycopg.Connection, args: dict[str, Any], ctx: dict[str, Any]) -> Any:
    from ..intel.pipeline import add_opportunity, similar_existing

    title = str(args.get("title", "")).strip()
    if len(title) < 8:
        raise ToolError("title demasiado corto")
    from ..intel.dedupe import semantic_duplicate, store_embedding

    summary = str(args.get("summary", ""))
    dup = similar_existing(conn, title)
    vec = None
    if not dup:
        dup, vec = semantic_duplicate(conn, title, summary)
    if dup:
        raise ToolError(f"Es la misma idea que una oportunidad existente: '{dup}'. No la reformules: "
                        "propón un problema distinto en otro sector.")
    ids = [int(i) for i in args.get("signal_ids", []) if str(i).isdigit()]
    oid, created = add_opportunity(conn, title[:200], summary[:2000], args.get("category"), ids)
    if created:
        store_embedding(conn, oid, vec)
    try:
        capital = max(0.0, float(args.get("capital_required_eur", 0) or 0))
    except (TypeError, ValueError) as exc:
        raise ToolError("capital_required_eur debe ser un número") from exc
    conn.execute("UPDATE opportunities SET capital_required_eur=%s, capital_note=%s WHERE id=%s",
                 (capital, str(args.get("capital_note", ""))[:500] or None, oid))
    return {"opportunity_id": oid, "created": created}


def opportunity_score(conn: psycopg.Connection, args: dict[str, Any], ctx: dict[str, Any]) -> Any:
    from ..intel.pipeline import apply_scores
    from ..intel.scoring import Dim

    downgraded = []
    try:
        dims = {}
        for k, v in args["dimensions"].items():
            evidence = [str(e) for e in v.get("evidence", []) if str(e).startswith("http")]
            conf = v["confidence"]
            if conf == "verified" and not evidence:
                conf = "estimate"  # 'verificado' sin un enlace que lo demuestre no es verificado
                downgraded.append(k)
            dims[k] = Dim(float(v["value"]), conf, evidence)
        res = apply_scores(conn, str(args["opportunity_id"]), dims)
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise ToolError(f"dimensions inválido: {exc}") from exc
    out = {"score": res.score, "confidence": res.confidence, "rank_value": res.rank_value,
           "rejected": res.rejected}
    if downgraded:
        out["warning"] = (f"Rebajadas a 'estimate' por no aportar enlace de evidencia: {downgraded}. "
                          "Para marcar 'verified' incluye en evidence la URL de la fuente.")
    return out


def product_save(conn: psycopg.Connection, args: dict[str, Any], ctx: dict[str, Any]) -> Any:
    kind = args.get("kind")
    if kind not in ("template", "guide", "ebook", "course", "software", "other"):
        raise ToolError("kind debe ser template|guide|ebook|course|software|other")
    try:
        price = float(args.get("price_eur"))
    except (TypeError, ValueError) as exc:
        raise ToolError("price_eur debe ser un número") from exc
    if not 0 <= price <= 10000:
        raise ToolError("price_eur fuera de rango")
    title = str(args.get("title", "")).strip()
    if len(title) < 5:
        raise ToolError("title demasiado corto")
    opp_id = args.get("opportunity_id") or None
    biz = conn.execute("SELECT id FROM businesses WHERE opportunity_id=%s",
                       (opp_id,)).fetchone() if opp_id else None
    row = conn.execute(
        "INSERT INTO products (opportunity_id, business_id, title, kind, locale, price_eur,"
        " description, artifact_ids) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
        (opp_id, biz["id"] if biz else None, title[:200], kind,
         str(args.get("locale", "en"))[:5], price, str(args.get("description", ""))[:4000],
         [a for a in args.get("artifact_ids", []) if a]),
    ).fetchone()
    return {"product_id": str(row["id"])}


def landing_publish(conn: psycopg.Connection, args: dict[str, Any], ctx: dict[str, Any]) -> Any:
    from ..deploy import DeployError, publish_experiment

    try:
        return {"url": publish_experiment(conn, str(args.get("experiment_id")), ctx["agent_id"])}
    except DeployError as exc:
        raise ToolError(str(exc)) from exc


def checkout_create_link(conn: psycopg.Connection, args: dict[str, Any], ctx: dict[str, Any]) -> Any:
    from ..checkout import attach_checkout
    from ..stripe_api import StripeError

    try:
        return attach_checkout(conn, str(args.get("experiment_id")), ctx["agent_id"])
    except (StripeError, ValueError) as exc:
        raise ToolError(str(exc)) from exc


def opportunity_get(conn: psycopg.Connection, args: dict[str, Any], ctx: dict[str, Any]) -> Any:
    """Datos de la oportunidad SIN las puntuaciones del primer modelo (revisión independiente)."""
    o = conn.execute(
        "SELECT id, title, summary, category, capital_required_eur, capital_note, signal_ids "
        "FROM opportunities WHERE id=%s", (args.get("opportunity_id"),)).fetchone()
    if o is None:
        raise ToolError("oportunidad inexistente")
    ev = conn.execute(
        "SELECT title, url, source_id FROM raw_items WHERE id IN ("
        " SELECT (jsonb_array_elements_text(evidence->'items'))::bigint FROM signals "
        " WHERE id = ANY(%s)) LIMIT 8", (o["signal_ids"],)).fetchall()
    return {"opportunity": {k: (str(v) if k == "id" else v) for k, v in o.items()
                            if k != "signal_ids"}, "evidence": ev}


def opportunity_review(conn: psycopg.Connection, args: dict[str, Any], ctx: dict[str, Any]) -> Any:
    from ..intel.review import save_review

    try:
        return save_review(conn, str(args["opportunity_id"]), ctx["agent_id"], args.get("model"),
                           args["dimensions"], str(args["verdict"]), str(args["rationale"]))
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise ToolError(f"revisión inválida: {exc}") from exc


def gumroad_publish(conn: psycopg.Connection, args: dict[str, Any], ctx: dict[str, Any]) -> Any:
    from ..gumroad import GumroadError, publish_product

    try:
        return publish_product(conn, str(args.get("product_id")), ctx["agent_id"])
    except GumroadError as exc:
        raise ToolError(str(exc)) from exc


def business_get(conn: psycopg.Connection, args: dict[str, Any], ctx: dict[str, Any]) -> Any:
    b = conn.execute("SELECT id, name, description, sector, business_model, status, objectives, "
                     "opportunity_id FROM businesses WHERE id=%s", (args.get("business_id"),)).fetchone()
    if b is None:
        raise ToolError("negocio inexistente")
    prods = conn.execute("SELECT title, kind, price_eur, locale, description, files, gumroad_url "
                         "FROM products WHERE business_id=%s", (b["id"],)).fetchall()
    opp = conn.execute("SELECT title, summary, category FROM opportunities WHERE id=%s",
                       (b["opportunity_id"],)).fetchone() if b["opportunity_id"] else None
    return {"business": {k: (str(v) if k in ("id", "opportunity_id") else v) for k, v in b.items()},
            "products": prods, "opportunity": opp}


def channels_catalog(conn: psycopg.Connection, args: dict[str, Any], ctx: dict[str, Any]) -> Any:
    from ..growth import catalog

    return list(catalog().values())


def growth_save_plan(conn: psycopg.Connection, args: dict[str, Any], ctx: dict[str, Any]) -> Any:
    from ..growth import save_plan

    try:
        return save_plan(conn, str(args.get("business_id")), args.get("plan") or {}, ctx["agent_id"])
    except (ValueError, TypeError, AttributeError) as exc:
        raise ToolError(f"plan inválido: {exc}") from exc


def market_price_comps(conn: psycopg.Connection, args: dict[str, Any], ctx: dict[str, Any]) -> Any:
    """Precios reales de productos comparables en Gumroad (lectura; herramienta oficial)."""
    from ..gumroad import GumroadError, run

    query = str(args.get("query", "")).strip()[:120]
    if len(query) < 3:
        raise ToolError("query demasiado corta")
    cmd = ["products", "comps", "--query", query, "--currency", "eur"]
    if args.get("category"):
        cmd += ["--category", str(args["category"])[:120]]
    try:
        data = run(cmd, timeout=60)
    except GumroadError as exc:
        raise ToolError(str(exc)) from exc
    comps = data.get("comps") or {}
    # Se guarda lo que devolvió Gumroad: la especificación solo puede citar estos productos.
    conn.execute("INSERT INTO memories (scope, scope_id, content, provenance, confidence) VALUES "
                 "('agent', %s, %s, %s, 'verified')",
                 (ctx.get("agent_id"), f"Precios Gumroad '{query}': {json.dumps(comps.get('price_cents'))}",
                  json.dumps({"source": "gumroad comps", "query": query,
                              "task_id": ctx.get("task_id"), "comps": comps})))
    return {"query": query, **comps}


def product_save_spec(conn: psycopg.Connection, args: dict[str, Any], ctx: dict[str, Any]) -> Any:
    from ..editorial import EditorialError, save_spec

    try:
        from ..editorial import comps_for_task

        return save_spec(conn, args.get("spec") or {}, comps=comps_for_task(conn, ctx.get("task_id")),
                         goal_id=ctx["goal_id"], opportunity_id=args.get("opportunity_id"),
                         parent_task_id=ctx.get("task_id"))
    except (EditorialError, TypeError, KeyError, ValueError) as exc:
        raise ToolError(f"especificación inválida: {exc}") from exc


def product_chapter_context(conn: psycopg.Connection, args: dict[str, Any], ctx: dict[str, Any]) -> Any:
    from ..editorial import EditorialError, chapter_context

    try:
        return chapter_context(conn, str(args.get("chapter_id")))
    except EditorialError as exc:
        raise ToolError(str(exc)) from exc


def product_write_chapter(conn: psycopg.Connection, args: dict[str, Any], ctx: dict[str, Any]) -> Any:
    from ..editorial import EditorialError, write_chapter

    try:
        return write_chapter(conn, str(args.get("chapter_id")), str(args.get("body", "")))
    except EditorialError as exc:
        raise ToolError(str(exc)) from exc


def product_full_text(conn: psycopg.Connection, args: dict[str, Any], ctx: dict[str, Any]) -> Any:
    from ..editorial import EditorialError, full_text

    try:
        return full_text(conn, str(args.get("product_id")))
    except EditorialError as exc:
        raise ToolError(str(exc)) from exc


def product_review(conn: psycopg.Connection, args: dict[str, Any], ctx: dict[str, Any]) -> Any:
    from ..editorial import EditorialError, apply_review

    try:
        return apply_review(conn, str(args.get("product_id")), args.get("review") or {},
                            goal_id=ctx["goal_id"], parent_task_id=ctx.get("task_id"))
    except (EditorialError, TypeError, KeyError, ValueError) as exc:
        raise ToolError(f"revisión inválida: {exc}") from exc


def _as_text(x: Any) -> str:
    """Modelos pequeños devuelven {'description': ...} en vez de texto: se normaliza."""
    if isinstance(x, dict):
        for k in ("description", "text", "title", "benefit", "name"):
            if isinstance(x.get(k), str):
                return x[k]
    return str(x)


def product_build_files(conn: psycopg.Connection, args: dict[str, Any], ctx: dict[str, Any]) -> Any:
    """Genera el entregable real: PDF desde el texto del producto o Excel desde una especificación."""
    from ..product_files import (
        FileError,
        delivery_dir,
        markdown_to_pdf,
        new_token,
        spec_to_xlsx,
        write_delivery_page,
    )

    prod = conn.execute("SELECT * FROM products WHERE id=%s", (args.get("product_id"),)).fetchone()
    if prod is None:
        raise ToolError("product_id inexistente")
    fmt = args.get("format")
    token = prod["delivery_token"] or new_token()
    folder = delivery_dir(prod["title"], token)
    base = slug_file(prod["title"])
    try:
        chapters = conn.execute("SELECT title, body FROM product_chapters WHERE product_id=%s "
                                "ORDER BY idx", (prod["id"],)).fetchall()
        if fmt == "pdf" and chapters:
            from ..product_files import build_book

            if any(not c["body"] for c in chapters):
                raise ToolError("Hay capítulos sin escribir")
            spec = prod["spec"] or {}
            name = f"{base}.pdf"
            build_book(prod["title"], spec.get("subtitle", ""), spec.get("audience", ""),
                       [(c["title"], c["body"]) for c in chapters], folder / name,
                       bool(prod["ai_disclosure"]), disclaimer=spec.get("disclaimer", ""))
        elif fmt == "pdf":
            art = conn.execute("SELECT uri FROM artifacts WHERE id = ANY(%s) AND kind='report' "
                               "ORDER BY created_at DESC LIMIT 1",
                               (prod["artifact_ids"] or [],)).fetchone()
            body = str(args.get("content") or (art["uri"] if art else ""))
            name = f"{base}.pdf"
            markdown_to_pdf(prod["title"], body, folder / name, bool(prod["ai_disclosure"]))
        elif fmt == "xlsx":
            name = f"{base}.xlsx"
            declared = next((d.get("xlsx_spec") for d in (prod["spec"] or {}).get("deliverables", [])
                             if d.get("type") == "xlsx" and d.get("xlsx_spec")), None)
            spec_to_xlsx(args.get("xlsx_spec") or declared or {}, folder / name)
        else:
            raise ToolError("format debe ser pdf o xlsx")
    except FileError as exc:
        raise ToolError(str(exc)) from exc
    files = sorted({*(prod["files"] or []), name})
    write_delivery_page(folder, prod["title"], files, prod["locale"])
    conn.execute("UPDATE products SET files=%s, delivery_token=%s WHERE id=%s",
                 (json.dumps(files), token, prod["id"]))
    return {"files": files, "size_kb": round((folder / name).stat().st_size / 1024, 1)}


def slug_file(title: str) -> str:
    from ..landing import slugify

    return slugify(title)[:50]


def landing_build(conn: psycopg.Connection, args: dict[str, Any], ctx: dict[str, Any]) -> Any:
    from ..intel.validation import create_experiment
    from ..landing import LandingError, LandingSpec, build

    prod = conn.execute("SELECT * FROM products WHERE id=%s", (args.get("product_id"),)).fetchone()
    if prod is None:
        raise ToolError("product_id inexistente")
    try:
        spec = LandingSpec(
            title=prod["title"], headline=str(args.get("headline", "")),
            subheadline=str(args.get("subheadline", "")),
            benefits=[_as_text(b) for b in args.get("benefits", [])],
            price_eur=float(prod["price_eur"]), locale=prod["locale"],
            cta_label=str(args.get("cta_label", "Get it now")),
            checkout_url=str(args.get("checkout_url", "")),
            faq=[(_as_text(q), _as_text(a)) for q, a in args.get("faq", [])],
            ai_disclosure=bool(prod["ai_disclosure"]))
        path = build(spec)
    except (LandingError, TypeError, ValueError) as exc:
        raise ToolError(f"landing inválida: {exc}") from exc
    import dataclasses

    spec_json = dataclasses.asdict(spec)
    exp_id = None
    if prod["opportunity_id"]:
        exp_id = create_experiment(conn, str(prod["opportunity_id"]),
                                   f"Hay demanda de pago para: {prod['title']}")
        conn.execute("UPDATE experiments SET product_id=%s, landing_path=%s, landing_spec=%s "
                     "WHERE id=%s", (prod["id"], str(path), json.dumps(spec_json), exp_id))
    return {"landing_path": str(path), "experiment_id": exp_id}


BUILTIN: dict[str, Tool] = {
    t.id: t
    for t in [
        Tool("web.fetch", "lectura", "Descarga una URL pública. args: {url}", web_fetch,
             untrusted_output=True),
        Tool("memory.write", "escritura_local",
             "Guarda un hecho. args: {content, confidence, source}", memory_write),
        Tool("report.write", "escritura_local",
             "Guarda un informe. args: {title, body}; para añadir una sección a uno existente "
             "pasa también artifact_id", report_write),
        Tool("sandbox.run", "escritura_local",
             "Ejecuta Python en un sandbox sin red. args: {code}", sandbox_run,
             untrusted_output=True),
        Tool("intel.signals", "lectura",
             "Señales de hoy: kind=trend (tendencias) y kind=pain (quejas y problemas reales de "
             "usuarios; prioriza estas para encontrar dolor por el que se paga). args: {limit}", intel_signals, untrusted_output=True),
        Tool("intel.pain_items", "lectura",
             "Publicaciones reales de personas con problemas o peticiones (Ask HN, Stack Exchange), "
             "ordenadas por interacción. Úsalas como evidencia de dolor real. args: {limit}",
             intel_pain_items, untrusted_output=True),
        Tool("opportunity.list", "lectura",
             "Lista las oportunidades ya registradas (incluidas las descartadas). Consúltala antes "
             "de proponer: no repitas una idea existente con otro nombre. args: {}",
             opportunity_list),
        Tool("learnings.read", "lectura",
             "Aprendizajes de negocios anteriores (fallos y patrones). args: {category}",
             learnings_read),
        Tool("opportunity.get", "lectura",
             "Lee una oportunidad y su evidencia, sin puntuaciones previas. args: {opportunity_id}",
             opportunity_get, untrusted_output=True),
        Tool("opportunity.review", "escritura_local",
             "Guarda tu revisión independiente. args: {opportunity_id, dimensions:{dim:{value:0-100,"
             "confidence:verified|estimate|hypothesis}}, verdict:pursue|watch|discard, rationale}",
             opportunity_review),
        Tool("opportunity.create", "escritura_local",
             "Registra una oportunidad. args: {title, summary, category, signal_ids, "
             "capital_required_eur (0 si no hay inversión), capital_note}",
             opportunity_create),
        Tool("opportunity.score", "escritura_local",
             "Puntúa una oportunidad. args: {opportunity_id, dimensions:{demand:{value:0-100,"
             "confidence:verified|estimate|hypothesis,evidence:[urls]}}}. Dimensiones: "
             "demand demand_trend competition saturation entry_cost operating_cost margin "
             "time_to_first_sale automation scalability legal_risk third_party_dependency "
             "evidence_reliability (100 = más favorable)", opportunity_score),
        Tool("product.save", "escritura_local",
             "Registra un producto. args: {title, kind, price_eur, locale, description, "
             "opportunity_id, artifact_ids}", product_save),
        Tool("product.build_files", "escritura_local",
             "Genera el archivo que recibe el comprador. args: {product_id, format: pdf|xlsx, "
             "content (texto markdown completo para pdf; si se omite usa el informe enlazado), "
             "xlsx_spec: {sheets:[{name, columns:[..], rows:[[..]], widths:[..]}]} para xlsx}",
             product_build_files),
        Tool("landing.build", "escritura_local",
             "Genera una landing de prueba y un experimento. args: {product_id, headline, "
             "subheadline, benefits[2-8], cta_label, faq[[pregunta,respuesta]]}", landing_build),
        Tool("checkout.create_link", "escritura_externa",
             "Crea un enlace de pago de Stripe para un experimento y regenera su landing "
             "(requiere aprobación humana). args: {experiment_id}", checkout_create_link),
        Tool("gumroad.publish", "escritura_externa",
             "Publica el producto (con sus archivos) en Gumroad para venderlo allí (requiere "
             "aprobación humana). args: {product_id}", gumroad_publish),
        Tool("business.get", "lectura",
             "Datos del negocio, sus productos y la oportunidad de origen. args: {business_id}",
             business_get),
        Tool("channels.catalog", "lectura",
             "Catálogo verificado de canales de venta y adquisición (automatización, coste, "
             "requisitos y riesgos). args: {}", channels_catalog),
        Tool("growth.save_plan", "escritura_local",
             "Guarda el plan de distribución del negocio. args: {business_id, plan: {summary, "
             "audience, positioning, channels: [{id, priority: alta|media|baja, why, first_action, "
             "success_metric, cost, risks}]}}. Usa ids del catálogo; uno nuevo queda sin verificar.",
             growth_save_plan),
        Tool("market.price_comps", "lectura",
             "Distribución real de precios (p25, p50, p75 en céntimos de euro) y ejemplos de "
             "productos comparables en Gumroad. args: {query, category}", market_price_comps,
             untrusted_output=True),
        Tool("product.save_spec", "escritura_local",
             "Guarda la especificación editorial y crea las tareas de capítulos y revisión. args: "
             "{opportunity_id, spec: {kind: guide|ebook|template|course, title, subtitle, locale, "
             "audience, promise (sin porcentajes ni garantías), price_eur, price_rationale, "
             "price_refs: [nombres EXACTOS de productos devueltos por market.price_comps], "
             "disclaimer (obligatorio en temas legales, fiscales o de salud), deliverables: "
             "[{type: pdf|xlsx, name, purpose, xlsx_spec (si es xlsx): {sheets: [{name, columns, "
             "rows, widths}]}}], chapters: [{title, brief, target_words (600-2500), "
             "must_include: [..]}]}}",
             product_save_spec),
        Tool("product.chapter_context", "lectura",
             "Brief del capítulo, especificación del producto, notas de revisión y resto de "
             "capítulos. args: {chapter_id}", product_chapter_context),
        Tool("product.write_chapter", "escritura_local",
             "Guarda el texto completo del capítulo en markdown (## subapartados, listas numeradas, "
             "tablas | a | b |, checklists - [ ], recuadros > consejo). args: {chapter_id, body}",
             product_write_chapter),
        Tool("product.full_text", "lectura",
             "Especificación y texto completo de todos los capítulos. args: {product_id}",
             product_full_text),
        Tool("product.review", "escritura_local",
             "Registra la revisión de calidad. args: {product_id, review: {scores: {depth, "
             "actionability, originality, accuracy, structure, presentation, value_for_price} "
             "(0-10), verdict: approve|revise|reject, summary, chapter_notes: [{chapter_id, notes}], "
             "price_eur_recommended}}. Aprobar exige todas >=7 y media >=8.", product_review),
        Tool("landing.publish", "escritura_externa",
             "Publica la landing de un experimento en Cloudflare Pages (requiere aprobación "
             "humana). args: {experiment_id}", landing_publish),
        Tool("tasks.create", "escritura_local",
             "Crea una subtarea. args: {type, input, agent_id}", tasks_create),
    ]
}
