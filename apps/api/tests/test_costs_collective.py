from app import costs
from app.intel import collective as col
from app.intel import pipeline as pl


def add_call(conn, eur):
    conn.execute("INSERT INTO llm_calls (model, cost_eur) VALUES ('m', %s)", (eur,))


def test_alerts_fire_once_per_threshold(conn):
    base = costs.summary(conn, 1000)["spent_eur"]
    add_call(conn, 9)
    cap = base + 10
    first = costs.check_alerts(conn, cap)
    assert "budget.warning_80" in first and "budget.exceeded_100" not in first
    assert costs.check_alerts(conn, cap) == []  # no se repite
    add_call(conn, 5)
    assert costs.check_alerts(conn, cap) == ["budget.exceeded_100"]


def test_projection_extrapolates_month(conn):
    add_call(conn, 3)
    s = costs.summary(conn, 1000)
    assert s["projected_eur"] >= s["spent_eur"] and "daily" in s


def test_pattern_needs_repeated_reason(conn):
    cat = "zz-test-cat"
    for i in range(3):
        oid, _ = pl.add_opportunity(conn, f"Idea saturada numero {i} unica{i}", category=cat)
        pl.transition(conn, oid, "research", actor="t")
        pl.transition(conn, oid, "discarded", actor="t", reason=f"mercado saturado ({70 + i}% de cuota)")
    oid, _ = pl.add_opportunity(conn, "Otra idea distinta unicaX", category=cat)
    pl.transition(conn, oid, "discarded", actor="t", reason="riesgo legal")
    assert col.extract_patterns(conn) >= 1
    rows = [r for r in col.learnings_for(conn, cat) if r["kind"] == "pattern" and r["category"] == cat]
    assert len(rows) == 1 and rows[0]["supporting_count"] == 3  # 'riesgo legal' aparece una vez
    assert col.extract_patterns(conn) == 0  # idempotente: actualiza, no duplica
