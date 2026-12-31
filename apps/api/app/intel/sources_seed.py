"""Fuentes iniciales (gratuitas, con API/feeds públicos). Se pueden editar en la tabla sources."""

import json

import psycopg

DEFAULT_SOURCES = [
    ("hn.top", "hackernews", {"list": "topstories", "limit": 30}, 120, 0.7,
     "API oficial de Hacker News, sin clave."),
    ("hn.show", "hackernews", {"list": "showstories", "limit": 30}, 240, 0.7,
     "Show HN: lanzamientos de productos."),
    ("github.new", "github_new_repos", {"days": 7, "min_stars": 50}, 720, 0.8,
     "API oficial de GitHub. Sin token: 10 búsquedas/min."),
    ("lobsters", "rss", {"url": "https://lobste.rs/rss", "limit": 40}, 180, 0.6,
     "Feed RSS público de Lobsters."),
    ("producthunt.feed", "rss", {"url": "https://www.producthunt.com/feed", "limit": 40}, 240,
     0.6, "Feed público. Revisar términos antes de uso comercial."),
]


def seed_sources(conn: psycopg.Connection) -> int:
    n = 0
    for sid, kind, cfg, freq, rel, notes in DEFAULT_SOURCES:
        cur = conn.execute(
            "INSERT INTO sources (id, kind, config, frequency_minutes, reliability, terms_notes)"
            " VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING",
            (sid, kind, json.dumps(cfg), freq, rel, notes))
        n += cur.rowcount
    return n
