import pytest

from app.intel import pipeline as pl
from app.intel import review as rv
from app.intel.scoring import Dim

DIMS_AGREE = {"demand": {"value": 75, "confidence": "estimate"},
              "margin": {"value": 70, "confidence": "hypothesis"}}
WHY = "Competencia moderada y demanda razonable, aunque sin datos verificados."


def scored(conn, title="Idea revisable unica 1"):
    oid, _ = pl.add_opportunity(conn, title)
    pl.apply_scores(conn, oid, {"demand": Dim(80, "estimate"), "margin": Dim(70, "estimate"),
                                "competition": Dim(60, "estimate")})
    return oid


def test_agreement(conn):
    oid = scored(conn)
    r = rv.save_review(conn, oid, "opportunity.reviewer", "m", DIMS_AGREE, "pursue", WHY)
    assert r["review_status"] == "agreed"


def test_big_disagreement_marks_disputed_and_lowers_confidence(conn):
    oid = scored(conn, "Idea revisable unica 2")
    before = float(conn.execute("SELECT confidence FROM opportunities WHERE id=%s",
                                (oid,)).fetchone()["confidence"])
    r = rv.save_review(conn, oid, "r", "m",
                       {"demand": {"value": 30, "confidence": "estimate"}}, "watch", WHY)
    assert r["review_status"] == "disputed" and r["disputes"][0]["dimension"] == "demand"
    after = float(conn.execute("SELECT confidence FROM opportunities WHERE id=%s",
                               (oid,)).fetchone()["confidence"])
    assert after == pytest.approx(before * 0.7, abs=0.002)


def test_discard_verdict_is_disputed_but_does_not_discard_automatically(conn):
    oid = scored(conn, "Idea revisable unica 3")
    rv.save_review(conn, oid, "r", "m", DIMS_AGREE, "discard", WHY)
    st = conn.execute("SELECT status, review_status FROM opportunities WHERE id=%s", (oid,)).fetchone()
    assert st["status"] == "detected" and st["review_status"] == "disputed"


@pytest.mark.parametrize("dims,verdict,why", [
    ({"inventada": {"value": 5, "confidence": "estimate"}}, "pursue", WHY),
    ({"demand": {"value": 500, "confidence": "estimate"}}, "pursue", WHY),
    (DIMS_AGREE, "quizas", WHY),
    (DIMS_AGREE, "pursue", "corta"),
])
def test_invalid_reviews_are_rejected(conn, dims, verdict, why):
    oid = scored(conn, "Idea revisable unica 4")
    with pytest.raises(ValueError):
        rv.save_review(conn, oid, "r", "m", dims, verdict, why)


def test_pending_reviews_selects_scored_unreviewed_only(conn):
    a = scored(conn, "Idea pendiente unica 5")
    b, _ = pl.add_opportunity(conn, "Idea sin puntuar unica 6")
    ids = rv.pending_reviews(conn, limit=1000)
    assert a in ids and b not in ids


def test_reviewer_tool_does_not_leak_first_scores(conn):
    from app.tools.registry import BUILTIN

    oid = scored(conn, "Idea sin filtrar unica 7")
    out = BUILTIN["opportunity.get"].fn(conn, {"opportunity_id": oid}, {})
    assert "score" not in out["opportunity"] and "scores" not in out
