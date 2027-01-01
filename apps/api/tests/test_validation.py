import pytest

from app.intel import pipeline as pl
from app.intel import validation as v


def mk(conn, **crit):
    opp, _ = pl.add_opportunity(conn, f"Opp {crit}", category="templates")
    return v.create_experiment(conn, opp, "h", crit)


def feed(conn, e, visits=0, signups=0, orders=0, verified=True):
    v.record_metric(conn, e, "visits", visits)
    v.record_metric(conn, e, "signups", signups)
    v.record_metric(conn, e, "paid_orders", orders, verified=verified)


def test_small_sample_is_inconclusive(conn):
    e = mk(conn)
    feed(conn, e, visits=50, signups=40, orders=5)
    assert v.evaluate(conn, e)["verdict"] == "inconclusive"


def test_interest_without_sales_is_not_validation(conn):
    e = mk(conn)
    feed(conn, e, visits=500, signups=100, orders=0)
    r = v.evaluate(conn, e)
    assert r["verdict"] == "interest_only"
    assert conn.execute("SELECT count(*) AS n FROM learnings WHERE kind='failure'"
                        ).fetchone()["n"] >= 1


def test_unverified_orders_do_not_count(conn):
    e = mk(conn)
    feed(conn, e, visits=500, signups=100, orders=10, verified=False)
    assert v.evaluate(conn, e)["verdict"] == "interest_only"


def test_real_sales_within_cac_validate(conn):
    e = mk(conn)
    conn.execute("UPDATE experiments SET spend_eur=20 WHERE id=%s", (e,))
    feed(conn, e, visits=500, signups=30, orders=4)
    r = v.evaluate(conn, e)
    assert r["verdict"] == "validated" and r["cac_eur"] == pytest.approx(5.0)


def test_sales_with_too_high_cac_fail(conn):
    e = mk(conn)
    conn.execute("UPDATE experiments SET spend_eur=200 WHERE id=%s", (e,))
    feed(conn, e, visits=500, signups=30, orders=4)
    assert v.evaluate(conn, e)["verdict"] == "failed"
