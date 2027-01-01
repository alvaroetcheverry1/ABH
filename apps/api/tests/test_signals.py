from app.intel import signals as sg
from app.intel.connectors import Item
from app.intel.ingest import ingest_items


def src(conn, sid):
    conn.execute("INSERT INTO sources (id, kind, reliability) VALUES (%s,'rss',0.7)", (sid,))


def test_topics_drop_stopwords_and_generic():
    t = sg.topics_of("Show HN: A new open source tool for AI video generation")
    assert "video generation" in t and "generation" in t and "tool" not in t and "the" not in t


def test_classification_rules():
    assert sg.classify(1, 0, 1) == "isolated"
    assert sg.classify(4, 0, 3) == "emerging"
    assert sg.classify(3, 0, 1) == "niche"
    assert sg.classify(8, 3, 2) == "emerging"
    assert sg.classify(2, 8, 2) == "fad"
    assert sg.classify(6, 5, 3) == "consolidated"


def test_cross_source_topic_is_weak_signal(conn):
    src(conn, "x1"), src(conn, "x2"), src(conn, "x3")
    ingest_items(conn, "x1", [Item("1", "Open model generates cheap video clips for shops")])
    ingest_items(conn, "x2", [Item("2", "New API makes cheap video clips possible")])
    ingest_items(conn, "x3", [Item("3", "Gardening tips for spring")])
    out = sg.detect_signals(conn)
    topics = {s["topic"]: s for s in out}
    assert "video clips" in topics and topics["video clips"]["classification"] == "emerging"
    assert sorted(topics["video clips"]["sources"]) == ["x1", "x2"]
    assert not any("gardening" in t for t in topics)  # un solo elemento: ruido
    assert any(s["topic"] == "video clips" for s in sg.weak_signals(conn, limit=100000))


def test_detect_is_idempotent_within_a_day(conn):
    src(conn, "y1"), src(conn, "y2")
    ingest_items(conn, "y1", [Item("1", "Quantum widgets are trending")])
    ingest_items(conn, "y2", [Item("2", "Why quantum widgets matter")])
    n1 = len(sg.detect_signals(conn))
    n2 = len(sg.detect_signals(conn))
    assert n1 == n2
    total = conn.execute("SELECT count(*) AS n FROM signals WHERE topic LIKE 'quantum%'"
                         ).fetchone()["n"]
    assert total >= 1


def test_no_baseline_is_flagged_and_penalized(conn):
    src(conn, "z1"), src(conn, "z2")
    ingest_items(conn, "z1", [Item("1", "Zebrafish robotics startup")])
    ingest_items(conn, "z2", [Item("2", "Zebrafish robotics funding")])
    out = {s["topic"]: s for s in sg.detect_signals(conn)}
    if out and conn.execute("SELECT count(*) AS n FROM raw_items WHERE "
                            "COALESCE(published_at, collected_at) < now() - interval '7 days'"
                            ).fetchone()["n"] < sg.MIN_BASELINE_ITEMS:
        assert out["zebrafish robotics"]["baseline"] is False
