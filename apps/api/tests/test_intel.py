import pytest

from app.intel import connectors as cn
from app.intel import pipeline as pl
from app.intel.ingest import due_sources, ingest_items, run_source
from app.intel.scoring import Dim, score_opportunity

RSS = """<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Nueva API de vídeo barata</title><link>https://ex.com/a</link><guid>g1</guid>
<description>Genera vídeo por 1 céntimo</description><pubDate>Tue, 30 Dec 2026 10:00:00 GMT</pubDate></item>
<item><title></title><guid>g2</guid></item></channel></rss>"""

ATOM = """<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>x1</id><title>Post</title>
<link href="https://ex.com/p"/><summary>S</summary><updated>2026-12-30T10:00:00Z</updated></entry></feed>"""


def mk_source(conn, sid="t.src", reliability=0.8, **kw):
    conn.execute(
        "INSERT INTO sources (id, kind, reliability, frequency_minutes) VALUES (%s,'rss',%s,%s)",
        (sid, reliability, kw.get("freq", 60)))
    return sid


def test_parse_rss_skips_items_without_title():
    items = cn.parse_feed(RSS)
    assert [i.external_id for i in items] == ["g1"] and items[0].published_at is not None


def test_parse_atom():
    assert cn.parse_feed(ATOM)[0].url == "https://ex.com/p"


def test_parse_hn_and_github():
    hn = cn.parse_hn_item({"id": 1, "title": "T", "time": 1700000000, "score": 5})
    assert hn.url.endswith("id=1") and hn.metadata["score"] == 5
    gh = cn.parse_github_repos({"items": [{"id": 9, "full_name": "a/b", "html_url": "u",
                                           "stargazers_count": 70}]})
    assert gh[0].metadata["stars"] == 70


def test_change_detection(conn):
    sid = mk_source(conn)
    it = cn.Item("1", "Titulo", "u", "cuerpo")
    assert ingest_items(conn, sid, [it]).new == 1
    s = ingest_items(conn, sid, [it])
    assert (s.new, s.changed, s.unchanged) == (0, 0, 1)
    s = ingest_items(conn, sid, [cn.Item("1", "Titulo", "u", "cuerpo cambiado")])
    assert s.changed == 1
    row = conn.execute("SELECT reliability, ai_generated FROM raw_items WHERE source_id=%s", (sid,)).fetchone()
    assert float(row["reliability"]) == 0.8 and row["ai_generated"] is False


def test_due_sources_respects_frequency(conn):
    sid = mk_source(conn, freq=60)
    assert sid in due_sources(conn)
    conn.execute("UPDATE sources SET last_run_at=now() WHERE id=%s", (sid,))
    assert sid not in due_sources(conn)


def test_run_source_with_failing_connector_records_error(conn, monkeypatch):
    sid = mk_source(conn)
    monkeypatch.setitem(cn.CONNECTORS, "rss", lambda cfg, client=None: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        run_source(conn, sid)
    assert conn.execute("SELECT last_status FROM sources WHERE id=%s",
                        (sid,)).fetchone()["last_status"].startswith("error")


def test_scoring_is_weighted_and_confidence_penalizes():
    hi = {"demand": Dim(90, "verified"), "entry_cost": Dim(95, "verified")}
    lo = {"demand": Dim(90, "hypothesis"), "entry_cost": Dim(95, "hypothesis")}
    a, b = score_opportunity(hi), score_opportunity(lo)
    assert a.score == b.score and a.confidence > b.confidence and a.rank_value > b.rank_value
    assert any(x.get("missing") for x in a.breakdown)  # lo que falta se muestra


def test_scoring_validates_input_and_hard_filters():
    with pytest.raises(ValueError):
        score_opportunity({"demand": Dim(120, "verified")})
    with pytest.raises(ValueError):
        score_opportunity({"inventada": Dim(5, "verified")})
    r = score_opportunity({"demand": Dim(99, "verified"), "legal_risk": Dim(5, "verified")})
    assert r.rejected and "legal_risk" in r.rejected


def test_pipeline_dedupe_and_transitions(conn):
    a, new_a = pl.add_opportunity(conn, "Vídeos automáticos para pequeños negocios")
    b, new_b = pl.add_opportunity(conn, "Automáticos vídeos para PEQUEÑOS negocios")
    assert new_a and not new_b and a == b
    with pytest.raises(ValueError):
        pl.transition(conn, a, "approved", actor="t")  # salto no permitido
    pl.transition(conn, a, "research", actor="t")
    with pytest.raises(ValueError):
        pl.transition(conn, a, "discarded", actor="t")  # sin motivo
    pl.transition(conn, a, "discarded", actor="t", reason="mercado saturado")
    with pytest.raises(ValueError):
        pl.transition(conn, a, "research", actor="t")  # estado final


def test_apply_scores_ranks_and_auto_discards(conn):
    good, _ = pl.add_opportunity(conn, "Plantillas Notion para freelancers")
    bad, _ = pl.add_opportunity(conn, "Reventa de producto regulado")
    pl.apply_scores(conn, good, {"demand": Dim(80, "verified"), "entry_cost": Dim(95, "estimate")})
    pl.apply_scores(conn, bad, {"demand": Dim(95, "verified"), "legal_risk": Dim(5, "verified")})
    assert conn.execute("SELECT status FROM opportunities WHERE id=%s", (bad,)
                        ).fetchone()["status"] == "discarded"
    ids = [str(o["id"]) for o in pl.top_opportunities(conn)]
    assert good in ids and bad not in ids


def test_capital_opportunity_needs_human_approval_and_is_not_auto_discarded(conn):
    oid, _ = pl.add_opportunity(conn, "Plataforma de descubrimiento de fármacos con IA")
    conn.execute("UPDATE opportunities SET capital_required_eur=250000 WHERE id=%s", (oid,))
    res = pl.apply_scores(conn, oid, {"demand": Dim(90, "estimate"),
                                      "entry_cost": Dim(2, "verified"),
                                      "margin": Dim(95, "hypothesis")})
    assert res.rejected is None
    for st in ("research", "analysis", "validation"):
        pl.transition(conn, oid, st, actor="ceo")
    with pytest.raises(ValueError, match="solo una persona"):
        pl.transition(conn, oid, "approved", actor="ceo")
    pl.transition(conn, oid, "approved", actor="user")


ALGOLIA = {"hits": [
    {"objectID": "77", "title": "Ask HN: Any alternative to X for invoicing?", "story_text": "too expensive",
     "points": 42, "num_comments": 30, "created_at": "2026-12-20T10:00:00.000Z"},
    {"objectID": "", "title": "sin id"}, {"objectID": "78", "title": None}]}
SE = {"items": [{"question_id": 5, "title": "How do I price &amp; quote freelance work?",
                 "link": "https://x/q/5", "score": 120, "answer_count": 9, "view_count": 50000,
                 "creation_date": 1766000000, "tags": ["pricing"]}]}


def test_parse_algolia_and_stackexchange():
    a = cn.parse_algolia(ALGOLIA)
    assert [i.external_id for i in a] == ["77"] and a[0].metadata["score"] == 42
    s = cn.parse_stackexchange(SE, "pm")
    assert s[0].title == "How do I price & quote freelance work?" and s[0].external_id == "pm:5"
    assert s[0].metadata["views"] == 50000


def test_pain_sources_are_separated_from_trends(conn):
    conn.execute("INSERT INTO sources (id, kind, reliability, config) VALUES "
                 "('p1','rss',0.6,'{\"signal_kind\":\"pain\"}'), ('p2','rss',0.6,'{\"signal_kind\":\"pain\"}'),"
                 "('t1','rss',0.6,'{}')")
    ingest_items(conn, "p1", [cn.Item("1", "Invoicing software too expensive for freelancers")])
    ingest_items(conn, "p2", [cn.Item("2", "Freelancers hate invoicing software pricing")])
    ingest_items(conn, "t1", [cn.Item("3", "Invoicing software roundup"),
                              cn.Item("4", "Another invoicing software review")])
    from app.intel import signals as sg
    trends = sg.detect_signals(conn)
    pain = conn.execute("SELECT topic, evidence FROM signals WHERE kind='pain' "
                        "AND created_at::date=now()::date").fetchall()
    assert any(p["topic"] == "invoicing software" or "freelancers" in p["topic"] for p in pain)
    pain_sources = {r["id"] for r in conn.execute(
        "SELECT id FROM sources WHERE config->>'signal_kind'='pain'").fetchall()}
    assert all(set(p["evidence"]["sources"]) <= pain_sources for p in pain)
    assert all(not set(t["sources"]) & pain_sources for t in trends)  # dolor nunca en tendencias


def test_similar_existing_catches_renamed_duplicates(conn):
    pl.add_opportunity(conn, "PrivaShield zz: Local-First AI Privacy Wrapper for Desktop Apps")
    assert pl.similar_existing(conn, "Privacy wrapper desktop for AI zz tools") is not None
    assert pl.similar_existing(conn, "Meal planning templates for busy parents") is None


def test_generic_words_alone_do_not_trigger(conn):
    pl.add_opportunity(conn, "AI platform tool app zzgen")
    assert pl.similar_existing(conn, "AI app platform for dog walkers") is None


def test_pain_items_are_balanced_across_groups(conn):
    from app.tools.registry import BUILTIN

    conn.execute("INSERT INTO sources (id, kind, reliability, config) VALUES "
                 "('bal1','rss',0.6,'{\"signal_kind\":\"pain\"}'), ('bal2','rss',0.6,'{\"signal_kind\":\"pain\"}')")
    ingest_items(conn, "bal1", [cn.Item(str(i), f"popular zzbal {i}", "u", "", None,
                                        {"score": 100000 + i}) for i in range(10)])
    ingest_items(conn, "bal2", [cn.Item("x", "menos votada zzbal", "u", "", None, {"score": 1})])
    out = BUILTIN["intel.pain_items"].fn(conn, {"limit": 40}, {})
    mine = [r for r in out if "zzbal" in r["title"]]
    assert sum(1 for r in mine if r["source_id"] == "bal1") <= 3
    assert any(r["source_id"] == "bal2" for r in mine)
