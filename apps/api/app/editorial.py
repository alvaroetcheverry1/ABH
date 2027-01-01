"""Producción editorial con control de calidad.

Flujo: especificación (arquitecto) -> un capítulo por tarea (redactor) -> revisión con rúbrica
(revisor, modelo más potente). Si no alcanza el nivel, los capítulos vuelven con notas
(máximo 2 rondas). Sin aprobación de calidad el producto no se puede vender.
"""

import json
import re
from typing import Any

import psycopg

from . import orchestrator
from .events import emit

RUBRIC = ["depth", "actionability", "originality", "accuracy", "structure", "presentation",
          "value_for_price"]
MIN_EACH, MIN_AVG = 7.0, 8.0
MAX_ROUNDS = 2
MIN_TOTAL_WORDS = {"guide": 8000, "ebook": 10000, "course": 8000}
CHAPTERS_RANGE = (6, 15)


DEFAULT_PRICE_CAP = 29.0  # sin comparables reales citados, el precio no puede pasar de aquí
SENSITIVE_TOPICS = re.compile(r"\b(ley|legal|judicial|juzgado|abogad|fiscal|impuest|hacienda|"
                              r"iva|irpf|salud|médic|medic|tratamiento|inversi[oó]n|financier)", re.IGNORECASE)
BODY_FORBIDDEN = re.compile(r"(validez legal|legalmente v[aá]lid|garantizad[oa]s?\b|"
                            r"te garantizamos|resultados asegurados)", re.IGNORECASE)
FORBIDDEN_CLAIMS = re.compile(r"(\d+\s?%|garantiz|validez legal|legalmente v[aá]lid|"
                              r"sin riesgo|resultados asegurados)", re.IGNORECASE)


class EditorialError(ValueError):
    pass


def comps_for_task(conn: psycopg.Connection, task_id: str | None) -> dict[str, Any]:
    """Comparables que Gumroad devolvió en esta tarea (no los que diga el agente)."""
    if not task_id:
        return {}
    rows = conn.execute("SELECT provenance->'comps' AS c FROM memories WHERE "
                        "provenance->>'source'='gumroad comps' AND provenance->>'task_id'=%s",
                        (str(task_id),)).fetchall()
    examples, count = [], 0
    for r in rows:
        c = r["c"] or {}
        count += int(c.get("count") or 0)
        examples += c.get("examples") or []
    return {"count": count, "examples": examples}


def words(text: str) -> int:
    return len(re.findall(r"\w+", text or ""))


def validate_spec(spec: dict[str, Any], comps: dict[str, Any] | None) -> dict[str, Any]:
    kind = spec.get("kind")
    if kind not in ("guide", "ebook", "template", "course"):
        raise EditorialError("kind debe ser guide, ebook, template o course")
    for f, n in (("title", 8), ("audience", 40), ("promise", 40), ("price_rationale", 60)):
        if len(str(spec.get(f, "")).strip()) < n:
            raise EditorialError(f"{f} demasiado vago (mínimo {n} caracteres)")
    for f in ("title", "subtitle", "promise"):
        if m := FORBIDDEN_CLAIMS.search(str(spec.get(f, ""))):
            raise EditorialError(f"{f}: no prometas resultados garantizados ni validez legal "
                                 f"('{m.group(0)}'): describe lo que el producto enseña y aporta")
    topic_text = " ".join([str(spec.get("title", ""))] + [str(c.get("title", "")) + " " +
                                                          str(c.get("brief", ""))
                                                          for c in spec.get("chapters", []) or []])
    disclaimer = str(spec.get("disclaimer", "")).strip()
    if SENSITIVE_TOPICS.search(topic_text) and len(disclaimer) < 80:
        raise EditorialError("El producto trata temas legales, fiscales, financieros o de salud: "
                             "incluye un disclaimer claro (información general, no asesoramiento "
                             "profesional; consultar a un profesional para casos concretos)")
    chapters = spec.get("chapters")
    lo, hi = CHAPTERS_RANGE
    if not isinstance(chapters, list) or not lo <= len(chapters) <= hi:
        raise EditorialError(f"El índice necesita entre {lo} y {hi} capítulos")
    clean = []
    for i, c in enumerate(chapters, 1):
        tw = int(c.get("target_words", 0))
        if not 600 <= tw <= 2500:
            raise EditorialError(f"Capítulo {i}: target_words entre 600 y 2500")
        if len(str(c.get("brief", ""))) < 60:
            raise EditorialError(f"Capítulo {i}: brief demasiado vago (qué aprende y qué hace el lector)")
        mi = [str(x)[:200] for x in c.get("must_include", []) if str(x).strip()]
        if len(mi) < 2:
            raise EditorialError(f"Capítulo {i}: must_include necesita al menos 2 elementos concretos "
                                 "(ejemplo, plantilla, caso, checklist, tabla...)")
        clean.append({"title": str(c["title"])[:160], "brief": str(c["brief"])[:1200],
                      "target_words": tw, "must_include": mi[:8]})
    total = sum(c["target_words"] for c in clean)
    if total < MIN_TOTAL_WORDS.get(kind, 0):
        raise EditorialError(f"Extensión total {total} palabras: insuficiente para un {kind} de pago "
                             f"(mínimo {MIN_TOTAL_WORDS[kind]})")
    price = float(spec.get("price_eur", 0))
    if not 1 <= price <= 500:
        raise EditorialError("price_eur fuera de rango")
    known = {str(e.get("name", "")).strip().lower(): e for e in (comps or {}).get("examples", [])}
    refs = [str(r).strip() for r in spec.get("price_refs", []) if str(r).strip()]
    valid = [known[r.lower()] for r in refs if r.lower() in known]
    if len(refs) != len(valid):
        bad = [r for r in refs if r.lower() not in known]
        raise EditorialError(f"price_refs incluye productos que market.price_comps no devolvió: {bad}. "
                             "Cita solo nombres exactos de la consulta o consulta de nuevo")
    prices = []
    for e in valid:
        m = re.search(r"(\d+(?:[.,]\d+)?)", str(e.get("price", "")))
        if m:
            prices.append(float(m.group(1).replace(",", ".")))
    if len(prices) >= 2:
        ceiling = max(prices) * 1.25
    else:
        ceiling = DEFAULT_PRICE_CAP  # sin al menos 2 comparables reales relevantes
    if price > ceiling:
        raise EditorialError(f"Precio {price} € no justificado: con los comparables citados el máximo "
                             f"es {ceiling:.0f} € (cita al menos 2 productos reales similares en "
                             "price_refs para justificar más)")
    deliverables = [d for d in spec.get("deliverables", []) if d.get("type") in ("pdf", "xlsx")]
    for d in deliverables:
        if d["type"] == "xlsx":
            from pathlib import Path
            from tempfile import TemporaryDirectory

            from .product_files import FileError, spec_to_xlsx

            try:
                with TemporaryDirectory() as tmp:
                    spec_to_xlsx(d.get("xlsx_spec") or {}, Path(tmp) / "x.xlsx")
            except FileError as exc:
                raise EditorialError(f"Entregable Excel sin contenido válido (xlsx_spec): {exc}") from exc
    if not any(d["type"] == "pdf" for d in deliverables) and kind != "template":
        raise EditorialError("Falta el entregable principal en PDF")
    return {"kind": kind, "title": str(spec["title"])[:200], "subtitle": str(spec.get("subtitle", ""))[:240],
            "locale": str(spec.get("locale", "es"))[:5], "audience": str(spec["audience"])[:800],
            "promise": str(spec["promise"])[:800], "price_eur": round(price, 2),
            "price_rationale": str(spec["price_rationale"])[:800], "comps": comps or {},
            "price_refs": refs, "disclaimer": disclaimer[:1200], "price_ceiling": round(ceiling, 2),
            "deliverables": deliverables[:6], "chapters": clean, "target_words": total}


def save_spec(conn: psycopg.Connection, spec: dict[str, Any], *, comps: dict[str, Any] | None,
              goal_id: str, opportunity_id: str | None, parent_task_id: str | None) -> dict:
    s = validate_spec(spec, comps)
    biz = conn.execute("SELECT id FROM businesses WHERE opportunity_id=%s",
                       (opportunity_id,)).fetchone() if opportunity_id else None
    prod = conn.execute(
        "INSERT INTO products (opportunity_id, business_id, title, kind, locale, price_eur, "
        "description, spec, quality_status) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'pending') RETURNING id",
        (opportunity_id, biz["id"] if biz else None, s["title"], s["kind"], s["locale"],
         s["price_eur"], s["promise"], json.dumps(s))).fetchone()
    pid = str(prod["id"])
    chapter_tasks = []
    for i, c in enumerate(s["chapters"], 1):
        ch = conn.execute(
            "INSERT INTO product_chapters (product_id, idx, title, brief, target_words, must_include)"
            " VALUES (%s,%s,%s,%s,%s,%s) RETURNING id",
            (pid, i, c["title"], c["brief"], c["target_words"], json.dumps(c["must_include"]))
        ).fetchone()
        tid, _ = orchestrator.create_task(conn, goal_id, "product.chapter",
                                          {"chapter_id": str(ch["id"]), "product_id": pid, "round": 0},
                                          agent_id="product.writer", parent_task_id=parent_task_id)
        chapter_tasks.append(tid)
    orchestrator.create_task(conn, goal_id, "product.review", {"product_id": pid, "round": 0},
                             agent_id="product.reviewer", depends_on=chapter_tasks,
                             parent_task_id=parent_task_id)
    emit(conn, "product.spec_saved", "editorial", product_id=pid, chapters=len(s["chapters"]),
         target_words=s["target_words"])
    return {"product_id": pid, "chapters": len(s["chapters"]), "target_words": s["target_words"]}


def chapter_context(conn: psycopg.Connection, chapter_id: str) -> dict[str, Any]:
    ch = conn.execute("SELECT * FROM product_chapters WHERE id=%s", (chapter_id,)).fetchone()
    if ch is None:
        raise EditorialError("capítulo inexistente")
    p = conn.execute("SELECT spec FROM products WHERE id=%s", (ch["product_id"],)).fetchone()
    spec = p["spec"] or {}
    others = conn.execute("SELECT idx, title, left(coalesce(body,''), 400) AS start FROM "
                          "product_chapters WHERE product_id=%s AND id<>%s ORDER BY idx",
                          (ch["product_id"], chapter_id)).fetchall()
    return {"product": {k: spec.get(k) for k in ("title", "subtitle", "audience", "promise", "locale",
                                                  "kind")},
            "chapter": {"id": str(ch["id"]), "idx": ch["idx"], "title": ch["title"],
                        "brief": ch["brief"], "target_words": ch["target_words"],
                        "must_include": ch["must_include"], "current_body": ch["body"],
                        "revision_notes": ch["revision_notes"]},
            "other_chapters": others}


def write_chapter(conn: psycopg.Connection, chapter_id: str, body: str) -> dict[str, Any]:
    ch = conn.execute("SELECT * FROM product_chapters WHERE id=%s", (chapter_id,)).fetchone()
    if ch is None:
        raise EditorialError("capítulo inexistente")
    n = words(body)
    lo, hi = int(ch["target_words"] * 0.8), int(ch["target_words"] * 1.7)
    if not lo <= n <= hi:
        raise EditorialError(f"El capítulo tiene {n} palabras; debe tener entre {lo} y {hi}. "
                             "Desarrolla con ejemplos, pasos y casos concretos, sin relleno.")
    if len(re.findall(r"^#{2,3}\s+\S", body, re.MULTILINE)) < 2:
        raise EditorialError("Estructura insuficiente: usa al menos 2 subapartados (## o ###)")
    if not re.search(r"^\s*(?:[-*]\s|\d+[.)]\s|\|.+\|)", body, re.MULTILINE):
        raise EditorialError("Incluye al menos una lista de pasos, checklist o tabla")
    body = re.sub(r"^#\s+.*\n", "", body.strip(), count=1)  # el título lo pone el maquetador
    conn.execute("UPDATE product_chapters SET body=%s, words=%s, status='written', updated_at=now() "
                 "WHERE id=%s", (body, n, chapter_id))
    return {"chapter_id": chapter_id, "words": n}


def full_text(conn: psycopg.Connection, product_id: str) -> dict[str, Any]:
    p = conn.execute("SELECT id, title, price_eur, spec, review_rounds, quality FROM products "
                     "WHERE id=%s", (product_id,)).fetchone()
    if p is None:
        raise EditorialError("producto inexistente")
    chs = conn.execute("SELECT id, idx, title, brief, must_include, body, words, status FROM "
                       "product_chapters WHERE product_id=%s ORDER BY idx", (product_id,)).fetchall()
    return {"product": {"id": str(p["id"]), "title": p["title"], "price_eur": float(p["price_eur"]),
                        "spec": p["spec"], "review_round": p["review_rounds"],
                        "previous_review": p["quality"]},
            "chapters": [{**c, "id": str(c["id"])} for c in chs],
            "total_words": sum(c["words"] for c in chs)}


def as_markdown(conn: psycopg.Connection, product_id: str) -> str:
    chs = conn.execute("SELECT idx, title, body FROM product_chapters WHERE product_id=%s "
                       "ORDER BY idx", (product_id,)).fetchall()
    return "\n\n".join(f"# {c['idx']}. {c['title']}\n\n{c['body'] or ''}" for c in chs)


def apply_review(conn: psycopg.Connection, product_id: str, review: dict[str, Any], *,
                 goal_id: str, parent_task_id: str | None) -> dict[str, Any]:
    p = conn.execute("SELECT review_rounds, spec FROM products WHERE id=%s", (product_id,)).fetchone()
    if p is None:
        raise EditorialError("producto inexistente")
    scores = review.get("scores") or {}
    missing = [k for k in RUBRIC if k not in scores]
    if missing:
        raise EditorialError(f"Faltan puntuaciones: {missing}")
    vals = {k: float(scores[k]) for k in RUBRIC}
    if any(not 0 <= v <= 10 for v in vals.values()):
        raise EditorialError("Puntuaciones entre 0 y 10")
    if len(str(review.get("summary", ""))) < 80:
        raise EditorialError("Justifica la valoración en summary (mínimo 80 caracteres)")
    avg = sum(vals.values()) / len(vals)
    passes = min(vals.values()) >= MIN_EACH and avg >= MIN_AVG
    verdict = review.get("verdict")
    if verdict == "approve" and not passes:
        verdict = "revise"  # la rúbrica manda: no se aprueba por debajo del umbral
    notes = {str(n.get("chapter_id")): str(n.get("notes", ""))[:2000]
             for n in review.get("chapter_notes", []) if n.get("notes")}
    # Afirmaciones prohibidas en el texto: no se aprueba aunque el revisor lo pase por alto.
    for ch in conn.execute("SELECT id::text AS id, body FROM product_chapters WHERE product_id=%s",
                           (product_id,)).fetchall():
        if m := BODY_FORBIDDEN.search(ch["body"] or ""):
            notes.setdefault(ch["id"], "")
            notes[ch["id"]] = (notes[ch["id"]] + f" Elimina la afirmación '{m.group(0)}': no "
                               "prometas resultados garantizados ni validez legal.").strip()
            if verdict == "approve":
                verdict = "revise"
    rounds = p["review_rounds"]
    result = {"scores": vals, "average": round(avg, 2), "verdict": verdict,
              "summary": str(review["summary"])[:2000], "round": rounds}
    if verdict == "revise" and rounds >= MAX_ROUNDS:
        verdict = result["verdict"] = "reject"
    if verdict == "approve":
        status = "approved"
    elif verdict == "reject":
        status = "rejected"
    else:
        if not notes:
            raise EditorialError("Para pedir revisión indica chapter_notes con capítulos y notas concretas")
        status = "in_review"
        tasks = []
        for cid, note in notes.items():
            n = conn.execute("UPDATE product_chapters SET status='revise', revision_notes=%s "
                             "WHERE id=%s AND product_id=%s", (note, cid, product_id)).rowcount
            if n:
                tid, _ = orchestrator.create_task(
                    conn, goal_id, "product.chapter",
                    {"chapter_id": cid, "product_id": product_id, "round": rounds + 1},
                    agent_id="product.writer", parent_task_id=parent_task_id)
                tasks.append(tid)
        if not tasks:
            raise EditorialError("chapter_notes no coincide con ningún capítulo del producto")
        orchestrator.create_task(conn, goal_id, "product.review",
                                 {"product_id": product_id, "round": rounds + 1},
                                 agent_id="product.reviewer", depends_on=tasks,
                                 parent_task_id=parent_task_id)
    new_price = review.get("price_eur_recommended")
    if new_price:
        cap = float((p["spec"] or {}).get("price_ceiling") or DEFAULT_PRICE_CAP)
        price = max(1.0, min(float(new_price), cap))  # el revisor tampoco puede saltarse el límite
        conn.execute("UPDATE products SET price_eur=%s WHERE id=%s", (price, product_id))
        result["price_eur"] = price
    conn.execute("UPDATE products SET quality=%s, quality_status=%s, review_rounds=review_rounds + "
                 "CASE WHEN %s='in_review' THEN 1 ELSE 0 END WHERE id=%s",
                 (json.dumps(result), status, status, product_id))
    emit(conn, f"product.quality_{status}", "editorial", product_id=product_id,
         average=result["average"])
    return {**result, "quality_status": status}


def missing_deliverables(product: dict) -> list[str]:
    """Tipos de archivo prometidos en la especificación que aún no se han generado."""
    declared = {d.get("type") for d in (product.get("spec") or {}).get("deliverables", [])}
    built = {str(f).rsplit(".", 1)[-1].lower() for f in (product.get("files") or [])}
    return sorted(t for t in declared if t and t not in built)
