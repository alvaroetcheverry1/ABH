from app.intel import dedupe as dd
from app.intel import pipeline as pl


def unit(*xs):
    v = [0.0] * dd.EMBED_DIMS
    for i, x in enumerate(xs):
        v[i] = x
    return v


def seed(conn, title, vec):
    oid, _ = pl.add_opportunity(conn, title)
    dd.store_embedding(conn, oid, vec)
    return oid


def test_judge_confirms_duplicate_among_near_candidates(conn):
    seed(conn, "Privacy wrapper zzdd", unit(1, 0.1))
    seen = {}

    def judge(c, new, near):
        seen["titles"] = [n["title"] for n in near]
        return next(i for i, n in enumerate(near) if n["title"] == "Privacy wrapper zzdd")

    dup, vec = dd.semantic_duplicate(conn, "Auditor privacidad zzdd", embed_fn=lambda c, t: unit(1, 0.12),
                                     judge_fn=judge)
    assert dup == "Privacy wrapper zzdd" and vec is not None
    assert "Privacy wrapper zzdd" in seen["titles"]


def test_judge_can_reject_same_audience_different_product(conn):
    seed(conn, "Invoice templates zzdd", unit(0, 1, 0.2))
    dup, _ = dd.semantic_duplicate(conn, "Pricing guide zzdd", embed_fn=lambda c, t: unit(0, 1, 0.25),
                                   judge_fn=lambda c, new, near: None)
    assert dup is None


def test_far_ideas_skip_the_judge(conn):
    seed(conn, "Dog walking app zzdd", unit(0, 0, 0, 1))
    called = []
    dup, _ = dd.semantic_duplicate(conn, "Tax tool zzdd",
                                   embed_fn=lambda c, t: unit(0, 0, 0, 0, 1),
                                   judge_fn=lambda *a: called.append(1))
    assert dup is None and not called


def test_without_embedding_provider_it_does_not_block(conn):
    dup, vec = dd.semantic_duplicate(conn, "Cualquier idea zzdd", embed_fn=lambda c, t: None)
    assert dup is None and vec is None
