"""Duplicados semánticos: la misma idea con otro nombre o en otro idioma.

1) Embeddings: seleccionan las ideas más parecidas (barato, rápido, impreciso).
2) Un modelo juez decide si alguna es realmente la misma idea (preciso).
Con títulos solos, la similitud de embeddings no separa bien "misma idea" de "mismo público"
(medido: duplicados 0,55-0,61; ideas distintas del mismo público hasta 0,58), de ahí el juez.
"""

import json
from collections.abc import Callable
from typing import Any

import psycopg

EMBED_MODEL = "openai/text-embedding-3-small"
EMBED_DIMS = 768
EMBED_USD_PER_MTOK = 0.02
CANDIDATE_MIN_SIM = 0.45
JUDGE_PROMPT = """Decide si la IDEA NUEVA es esencialmente la misma oportunidad de negocio que
alguna de las EXISTENTES: mismo problema, mismo tipo de cliente y solución equivalente, aunque
cambie el nombre, el idioma o algún detalle. Mismo público con otro producto NO es la misma idea.
Responde solo JSON: {"duplicate_of": <número de la existente o null>, "reason": "..."}"""


def embed(conn: psycopg.Connection, text: str) -> list[float] | None:
    """Embedding de 768 dimensiones. None si no hay proveedor disponible (no bloquea)."""
    try:
        import litellm

        r = litellm.embedding(model=EMBED_MODEL, input=[text[:2000]], dimensions=EMBED_DIMS)
    except Exception:  # noqa: BLE001 sin clave o proveedor caído: se omite la parte semántica
        return None
    tokens = int(getattr(r.usage, "prompt_tokens", 0) or 0) if getattr(r, "usage", None) else 0
    conn.execute(
        "INSERT INTO llm_calls (agent_id, provider, model, tokens_in, tokens_out, cost_eur) "
        "VALUES ('dedupe','openai',%s,%s,0,%s)",
        (EMBED_MODEL, tokens, tokens * EMBED_USD_PER_MTOK / 1_000_000 * 0.92))
    return list(r.data[0]["embedding"])


def _vec(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in v) + "]"


def store_embedding(conn: psycopg.Connection, opp_id: str, vec: list[float] | None) -> None:
    if vec:
        conn.execute("UPDATE opportunities SET embedding=%s::vector WHERE id=%s", (_vec(vec), opp_id))


def candidates(conn: psycopg.Connection, vec: list[float], k: int = 5) -> list[dict[str, Any]]:
    return conn.execute(
        "SELECT id::text AS id, title, summary, 1 - (embedding <=> %s::vector) AS sim "
        "FROM opportunities WHERE embedding IS NOT NULL ORDER BY embedding <=> %s::vector LIMIT %s",
        (_vec(vec), _vec(vec), k)).fetchall()


def llm_judge(conn: psycopg.Connection, new: str, existing: list[dict[str, Any]]) -> int | None:
    from ..llm.router import BudgetExceeded, ModelRouter, NoModelAvailable

    listing = "\n".join(f"{i + 1}. {e['title']} — {(e.get('summary') or '')[:200]}"
                        for i, e in enumerate(existing))
    msg = [{"role": "system", "content": JUDGE_PROMPT},
           {"role": "user", "content": f"IDEA NUEVA: {new}\n\nEXISTENTES:\n{listing}"}]
    try:
        res = ModelRouter().complete(conn, msg, ["free", "smart", "cheap"], agent_id="dedupe",
                                     max_tokens=200)
        text = res.text
        obj = json.loads(text[text.find("{"): text.rfind("}") + 1])
    except (BudgetExceeded, NoModelAvailable, ValueError):
        return None
    idx = obj.get("duplicate_of")
    return int(idx) - 1 if isinstance(idx, int) and 1 <= idx <= len(existing) else None


def semantic_duplicate(
    conn: psycopg.Connection, title: str, summary: str = "",
    embed_fn: Callable[..., list[float] | None] = embed,
    judge_fn: Callable[..., int | None] = llm_judge,
) -> tuple[str | None, list[float] | None]:
    """Devuelve (título duplicado o None, embedding calculado para reutilizarlo)."""
    vec = embed_fn(conn, f"{title}. {summary}")
    if vec is None:
        return None, None
    near = [c for c in candidates(conn, vec) if float(c["sim"]) >= CANDIDATE_MIN_SIM]
    if not near:
        return None, vec
    idx = judge_fn(conn, f"{title} — {summary[:300]}", near)
    return (near[idx]["title"] if idx is not None else None), vec
