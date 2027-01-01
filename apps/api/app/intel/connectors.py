"""Conectores de fuentes. Añadir una fuente = registrar una clase; el motor no cambia."""

import hashlib
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from ..tools.registry import check_public_url

UA = {"User-Agent": "ABE-intel/0.1 (+contact: owner)"}


@dataclass
class Item:
    external_id: str
    title: str
    url: str | None = None
    content: str = ""
    published_at: datetime | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def content_hash(self) -> str:
        body = f"{self.title}\n{self.content}".encode()
        return hashlib.sha256(body).hexdigest()


def _get(url: str, client: httpx.Client | None, **kw: Any) -> httpx.Response:
    check_public_url(url)
    c = client or httpx.Client(timeout=20, headers=UA)
    r = c.get(url, **kw)
    r.raise_for_status()
    return r


# ---- Hacker News (API oficial, sin clave) -------------------------------------------
def hackernews(config: dict[str, Any], client: httpx.Client | None = None) -> list[Item]:
    base = "https://hacker-news.firebaseio.com/v0"
    ids = _get(f"{base}/{config.get('list', 'topstories')}.json", client).json()
    items: list[Item] = []
    for i in ids[: int(config.get("limit", 30))]:
        d = _get(f"{base}/item/{i}.json", client).json() or {}
        if d.get("dead") or d.get("deleted") or not d.get("title"):
            continue
        items.append(parse_hn_item(d))
    return items


def parse_hn_item(d: dict[str, Any]) -> Item:
    return Item(
        external_id=str(d["id"]),
        title=d["title"],
        url=d.get("url") or f"https://news.ycombinator.com/item?id={d['id']}",
        content=d.get("text", "") or "",
        published_at=datetime.fromtimestamp(d["time"], UTC) if d.get("time") else None,
        metadata={"score": d.get("score", 0), "comments": d.get("descendants", 0)},
    )


# ---- RSS / Atom ---------------------------------------------------------------------
def _text(el: ET.Element | None) -> str:
    return (el.text or "").strip() if el is not None else ""


def _parse_date(s: str) -> datetime | None:
    if not s:
        return None
    try:
        return parsedate_to_datetime(s)
    except (TypeError, ValueError):
        pass
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None


def parse_feed(xml_text: str) -> list[Item]:
    root = ET.fromstring(xml_text)
    out: list[Item] = []
    ns = {"a": "http://www.w3.org/2005/Atom"}
    for it in root.iter("item"):  # RSS 2.0
        link = _text(it.find("link"))
        guid = _text(it.find("guid")) or link
        out.append(Item(guid, _text(it.find("title")), link, _text(it.find("description")),
                        _parse_date(_text(it.find("pubDate")))))
    for en in root.findall("a:entry", ns):  # Atom
        le = en.find("a:link", ns)
        link = le.get("href", "") if le is not None else ""
        out.append(Item(_text(en.find("a:id", ns)) or link, _text(en.find("a:title", ns)), link,
                        _text(en.find("a:summary", ns)),
                        _parse_date(_text(en.find("a:updated", ns)))))
    return [i for i in out if i.external_id and i.title]


def rss(config: dict[str, Any], client: httpx.Client | None = None) -> list[Item]:
    return parse_feed(_get(config["url"], client).text)[: int(config.get("limit", 50))]


# ---- GitHub (API oficial; repos nuevos con tracción) --------------------------------
def parse_github_repos(data: dict[str, Any]) -> list[Item]:
    return [
        Item(str(r["id"]), r["full_name"], r["html_url"], r.get("description") or "",
             _parse_date(r.get("created_at", "")),
             {"stars": r.get("stargazers_count", 0), "language": r.get("language"),
              "topics": r.get("topics", [])})
        for r in data.get("items", [])
    ]


def github_new_repos(config: dict[str, Any], client: httpx.Client | None = None) -> list[Item]:
    from datetime import timedelta

    since = (datetime.now(UTC) - timedelta(days=int(config.get("days", 7)))).date().isoformat()
    q = f"created:>{since} stars:>{int(config.get('min_stars', 50))}"
    headers = {"Accept": "application/vnd.github+json"}
    if config.get("token"):
        headers["Authorization"] = f"Bearer {config['token']}"
    r = _get("https://api.github.com/search/repositories", client,
             params={"q": q, "sort": "stars", "order": "desc", "per_page": 30}, headers=headers)
    return parse_github_repos(r.json())


# ---- Hacker News vía Algolia (API pública, sin clave): quejas y peticiones en "Ask HN" ---------
def parse_algolia(data: dict[str, Any]) -> list[Item]:
    out = []
    for h in data.get("hits", []):
        title = h.get("title") or h.get("story_title")
        if not title or not h.get("objectID"):
            continue
        out.append(Item(
            str(h["objectID"]), title, f"https://news.ycombinator.com/item?id={h['objectID']}",
            (h.get("story_text") or "")[:1500], _parse_date(h.get("created_at", "")),
            {"score": h.get("points") or 0, "comments": h.get("num_comments") or 0}))
    return out


def hn_pain(config: dict[str, Any], client: httpx.Client | None = None) -> list[Item]:
    from datetime import timedelta

    since = int((datetime.now(UTC) - timedelta(days=int(config.get("days", 14)))).timestamp())
    seen: dict[str, Item] = {}
    for q in config.get("queries", [])[:10]:
        r = _get("https://hn.algolia.com/api/v1/search", client,
                 params={"query": q, "tags": "ask_hn", "hitsPerPage": 20,
                         "numericFilters": f"created_at_i>{since},points>{int(config.get('min_points', 5))}"})
        for it in parse_algolia(r.json()):
            seen.setdefault(it.external_id, it)
    return list(seen.values())


# ---- Stack Exchange (API pública; sin clave hay un límite diario bajo) ---------------------
def parse_stackexchange(data: dict[str, Any], site: str) -> list[Item]:
    import html as _html

    out = []
    for q in data.get("items", []):
        out.append(Item(
            f"{site}:{q['question_id']}", _html.unescape(q.get("title", "")), q.get("link"),
            "", datetime.fromtimestamp(q["creation_date"], UTC) if q.get("creation_date") else None,
            {"score": q.get("score", 0), "comments": q.get("answer_count", 0),
             "views": q.get("view_count", 0), "tags": q.get("tags", []), "site": site}))
    return [i for i in out if i.title]


def stackexchange(config: dict[str, Any], client: httpx.Client | None = None) -> list[Item]:
    from datetime import timedelta

    since = int((datetime.now(UTC) - timedelta(days=int(config.get("days", 30)))).timestamp())
    items: list[Item] = []
    for site in config.get("sites", [])[:16]:
        params = {"order": "desc", "sort": "votes", "site": site, "fromdate": since,
                  "pagesize": int(config.get("limit", 25))}
        if config.get("key"):
            params["key"] = config["key"]
        items += parse_stackexchange(_get("https://api.stackexchange.com/2.3/questions", client,
                                          params=params).json(), site)
    return items


CONNECTORS: dict[str, Callable[..., list[Item]]] = {
    "hn_pain": hn_pain,
    "stackexchange": stackexchange,
    "hackernews": hackernews,
    "rss": rss,
    "github_new_repos": github_new_repos,
}
