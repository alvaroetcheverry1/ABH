import pytest

from app import strategy as st
from app.intel import pipeline as pl
from app.intel.scoring import Dim


def test_profit_weights_favor_margin_and_scalability_over_low_entry_cost(conn):
    st.set_strategy(conn, st.PROFIT_STRATEGY)
    a, _ = pl.add_opportunity(conn, "Alto margen escalable zzst")
    b, _ = pl.add_opportunity(conn, "Barato de empezar poco margen zzst")
    ra = pl.apply_scores(conn, a, {"margin": Dim(90, "estimate"), "scalability": Dim(90, "estimate"),
                                   "entry_cost": Dim(40, "estimate")})
    rb = pl.apply_scores(conn, b, {"margin": Dim(40, "estimate"), "scalability": Dim(40, "estimate"),
                                   "entry_cost": Dim(95, "estimate")})
    assert ra.score > rb.score


def test_directives_reach_agents_that_opt_in(conn):
    st.set_strategy(conn, st.PROFIT_STRATEGY)
    assert "maximizar el beneficio" in st.directives_text(conn)


def test_invalid_strategy_rejected_and_audited(conn):
    with pytest.raises(ValueError):
        st.set_strategy(conn, {"weights": {"inventada": 5}})
    with pytest.raises(ValueError):
        st.set_strategy(conn, {"weights": {"margin": -1}})
    st.set_strategy(conn, {"name": "prueba", "directives": ["x"], "weights": {"margin": 20}})
    assert conn.execute("SELECT action FROM audit_log WHERE tool='strategy' ORDER BY id DESC LIMIT 1"
                        ).fetchone()["action"] == "set"
