"""Extracción de temas y correlación de señales débiles entre fuentes.

Un tema es una palabra o bigrama que aparece en varios elementos. Una señal débil es un tema que
aparece en fuentes independientes dentro de la misma ventana. La clasificación compara la ventana
actual con la anterior. Sin modelos de IA: determinista y barato; los agentes interpretan después.
"""

import itertools
import json
import math
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field

import psycopg

WINDOW_DAYS = 7
MIN_BASELINE_ITEMS = 20
STOP = set(["a", "about", "after", "all", "also", "an", "and", "any", "are", "as", "at", "be", "been", "but", "by", "can", "com", "could", "do", "does", "for", "from", "get", "has", "have", "how", "if", "in", "into", "is", "it", "its", "just", "like", "make", "more", "most", "new", "not", "now", "of", "on", "one", "only", "or", "our", "out", "over", "show", "so", "than", "that", "the", "their", "them", "then", "there", "these", "they", "this", "to", "up", "us", "use", "using", "via", "was", "we", "what", "when", "where", "which", "who", "why", "will", "with", "without", "would", "you", "your", "hn", "ask", "tell", "el", "la", "los", "las", "un", "una", "unos", "unas", "de", "del", "y", "o", "en", "con", "para", "por", "que", "se", "su", "sus", "al", "lo", "como", "mas", "pero", "es", "son", "ser", "esta", "este", "estos", "estas", "hay", "muy", "sin", "sobre", "entre", "http", "https", "www", "github", "org", "net", "html", "amp"])
GENERIC = set(["app", "apps", "tool", "tools", "open", "source", "project", "free", "online", "simple", "fast", "best", "first", "built", "build", "using", "introducing", "launch", "released", "release", "version", "update", "announcing", "code"])
TOKEN = re.compile(r"[a-z0-9][a-z0-9+#.\-]{2,}")


def tokens(text: str) -> list[str]:
    t = unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()
    return [w.strip(".-") for w in TOKEN.findall(t)
            if w not in STOP and not w.strip(".-").isdigit() and len(w.strip(".-")) >= 3]


def topics_of(title: str) -> set[str]:
    toks = tokens(title)
    out = {t for t in toks if t not in GENERIC and len(t) >= 5}  # palabras sueltas: solo largas
    out |= {f"{a} {b}" for a, b in itertools.pairwise(toks)
            if a not in GENERIC and b not in GENERIC}
    return out


@dataclass
class TopicStat:
    topic: str
    items: set[int] = field(default_factory=set)
    sources: set[str] = field(default_factory=set)
    engagement: float = 0.0
    prev_items: int = 0


def _engagement(meta: dict) -> float:
    return float(meta.get("score", 0) or 0) + float(meta.get("stars", 0) or 0) \
        + float(meta.get("comments", 0) or 0)


def classify(cur: int, prev: int, n_sources: int) -> str:
    if cur < 2 or n_sources < 1:
        return "isolated"
    if prev == 0:
        return "emerging" if n_sources >= 2 else "niche"
    ratio = cur / prev
    if ratio >= 2:
        return "emerging"
    if ratio < 0.5:
        return "fad"  # perdió fuerza: no seguir invirtiendo recursos
    return "consolidated" if n_sources >= 2 else "niche"


def strength(st: TopicStat) -> float:
    s = 20 * min(len(st.sources), 4) + 6 * min(len(st.items), 10)
    s += min(20.0, math.log10(1 + st.engagement) * 6)
    return round(min(100.0, s), 2)


def detect_signals(conn: psycopg.Connection, min_items: int = 2) -> list[dict]:
    """Recalcula las señales del día (tendencias y dolores). Devuelve las de tendencia."""
    trends = _detect(conn, "trend", min_items)
    _detect(conn, "pain", min_items)
    return trends


def _detect(conn: psycopg.Connection, kind: str, min_items: int = 2) -> list[dict]:
    """Señales de un tipo. 'pain' usa solo las fuentes marcadas signal_kind=pain en su config."""
    pain_filter = "=" if kind == "pain" else "IS DISTINCT FROM"
    rows = conn.execute(
        f"""
        SELECT r.id, r.source_id, r.title, r.metadata, r.reliability, r.ai_generated,
               COALESCE(r.published_at, r.collected_at) AS ts
        FROM raw_items r JOIN sources s ON s.id = r.source_id
        WHERE COALESCE(r.published_at, r.collected_at) >= now() - make_interval(days => %s)
          AND (s.config->>'signal_kind') {pain_filter} 'pain'
        """, (WINDOW_DAYS * 2,)).fetchall()
    cutoff = conn.execute("SELECT now() - make_interval(days => %s) AS c",
                          (WINDOW_DAYS,)).fetchone()["c"]
    stats: dict[str, TopicStat] = {}
    for r in rows:
        for tp in topics_of(r["title"]):
            st = stats.setdefault(tp, TopicStat(tp))
            if r["ts"] >= cutoff:
                st.items.add(r["id"])
                st.sources.add(r["source_id"])
                st.engagement += _engagement(r["metadata"] or {})
            else:
                st.prev_items += 1

    conn.execute("DELETE FROM signals WHERE kind=%s AND item_id IS NULL "
                 "AND created_at::date = now()::date", (kind,))
    # Sin historial previo no se puede afirmar crecimiento: se marca y se penaliza la fuerza.
    n_prev = sum(1 for r in rows if r["ts"] < cutoff)
    baseline = n_prev >= MIN_BASELINE_ITEMS
    kept = [s for s in stats.values() if len(s.items) >= min_items and
            (len(s.sources) >= 2 or len(s.items) >= 3)]
    # un bigrama absorbe a sus palabras sueltas si tienen casi los mismos elementos
    bigrams = [s for s in kept if " " in s.topic]
    def absorbed(s: TopicStat) -> bool:
        return " " not in s.topic and any(
            s.topic in b.topic.split() and len(s.items - b.items) <= 1 for b in bigrams)
    kept = [s for s in kept if not absorbed(s)]

    created = []
    for st in kept:
        cls = classify(len(st.items), st.prev_items, len(st.sources))
        sg = strength(st) if baseline else round(strength(st) * 0.6, 2)
        ev = {"baseline": baseline, "items": sorted(st.items)[:20], "sources": sorted(st.sources),
              "current": len(st.items), "previous": st.prev_items,
              "engagement": st.engagement}
        row = conn.execute(
            "INSERT INTO signals (kind, topic, strength, classification, evidence) "
            "VALUES (%s,%s,%s,%s,%s) RETURNING id",
            (kind, st.topic, sg, cls, json.dumps(ev))).fetchone()
        created.append({"id": row["id"], "topic": st.topic, "strength": sg,
                        "classification": cls, **ev})
    return sorted(created, key=lambda x: -x["strength"])


def weak_signals(conn: psycopg.Connection, limit: int = 30) -> list[dict]:
    """Temas emergentes confirmados por ≥2 fuentes independientes, hoy."""
    limit = max(1, limit)
    return conn.execute(
        "SELECT * FROM signals WHERE kind='trend' AND classification='emerging' "
        "AND jsonb_array_length(evidence->'sources') >= 2 AND created_at::date = (SELECT max(created_at::date) FROM signals WHERE kind='trend') "
        "ORDER BY strength DESC LIMIT %s", (limit,)).fetchall()


def by_class(signals: list[dict]) -> dict[str, int]:
    out: dict[str, int] = defaultdict(int)
    for s in signals:
        out[s["classification"]] += 1
    return dict(out)
