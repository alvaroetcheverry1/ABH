from types import SimpleNamespace

import pytest

from app.llm.router import BudgetExceeded, ModelRouter, NoModelAvailable

CONFIG = {
    "usd_to_eur": 1.0,
    "tiers": {
        "free": [{"model": "free/m", "free": True}],
        "paid": [{"model": "paid/m", "free": False}],
        "needskey": [{"model": "k/m", "free": True, "requires_env": "NOPE_KEY"}],
    },
}


def fake_resp(text="hola"):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=text))],
        usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5),
    )


def router(cap=1.0, fail=(), cost=0.4):
    calls = []

    def completion(model, **_):
        calls.append(model)
        if model in fail:
            raise RuntimeError("down")
        return fake_resp()

    r = ModelRouter(CONFIG, completion, lambda _r: cost, cap, env={}, policy_fn=FALLBACK)
    return r, calls


MSG = [{"role": "user", "content": "hi"}]
FALLBACK = lambda _c: "fallback"


def test_free_model_costs_nothing_and_is_logged(conn):
    r, _ = router()
    res = r.complete(conn, MSG, ["free"])
    assert res.cost_eur == 0 and res.text == "hola"
    assert conn.execute("SELECT count(*) AS n FROM llm_calls").fetchone()["n"] >= 1


def test_paid_stops_at_monthly_cap(conn):
    r, _ = router(cap=0.5, cost=0.4)
    before = r.month_spend(conn)
    r.monthly_cap_eur = before + 0.5
    r.complete(conn, MSG, ["paid"])  # 0.4 < cap
    r.complete(conn, MSG, ["paid"])  # 0.8 > cap tras esta llamada
    with pytest.raises(BudgetExceeded):
        r.complete(conn, MSG, ["paid"])


def test_cap_falls_back_to_free_model(conn):
    r, calls = router(cap=0.0)
    res = r.complete(conn, MSG, ["paid", "free"])
    assert res.model == "free/m" and "paid/m" not in calls


def test_provider_failure_falls_back(conn):
    r, calls = router(fail={"free/m"})
    res = r.complete(conn, MSG, ["free", "paid"])
    assert res.model == "paid/m" and calls == ["free/m", "paid/m"]


def test_models_without_key_are_skipped(conn):
    r, _ = router()
    with pytest.raises(NoModelAvailable):
        r.complete(conn, MSG, ["needskey"])


def test_agent_daily_cap(conn):
    conn.execute("INSERT INTO agents (id, department) VALUES ('t.agent','test')")
    conn.execute(
        "INSERT INTO budgets (scope, scope_id, period, cap_eur) VALUES ('agent','t.agent','day',0.3)"
    )
    r, _ = router(cap=1000, cost=0.4)
    r.complete(conn, MSG, ["paid"], agent_id="t.agent")
    with pytest.raises(BudgetExceeded):
        r.complete(conn, MSG, ["paid"], agent_id="t.agent")


def test_paid_cost_goes_to_ledger(conn):
    r, _ = router(cap=1000, cost=0.4)
    r.complete(conn, MSG, ["paid"])
    row = conn.execute(
        "SELECT amount_eur FROM ledger_entries WHERE kind='cost_llm' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert float(row["amount_eur"]) == pytest.approx(-0.4)


def test_unknown_price_still_counts_against_cap(conn):
    """Si LiteLLM devuelve coste 0 para un modelo de pago, el tope no puede quedar sin efecto."""
    cfg = {**CONFIG, "fallback_price_usd_per_mtok": [10.0, 40.0]}
    calls = []

    def completion(model, **_):
        calls.append(model)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="x"))],
            usage=SimpleNamespace(prompt_tokens=1_000_000, completion_tokens=0))

    r = ModelRouter(cfg, completion, lambda _r: 0.0, 1000, env={}, policy_fn=FALLBACK)
    res = r.complete(conn, MSG, ["paid"])
    assert res.cost_eur == pytest.approx(10.0)  # 1M tokens de entrada a 10 USD


SENS = {
    "usd_to_eur": 1.0,
    "tiers": {
        "free": [{"model": "free/m", "free": True}],
        "priv": [{"model": "priv/m", "free": False, "private": True}],
    },
}


def test_sensitive_data_never_reaches_non_private_models(conn):
    calls = []

    def completion(model, **_):
        calls.append(model)
        return fake_resp()

    r = ModelRouter(SENS, completion, lambda _r: 0.1, 1000, env={}, policy_fn=FALLBACK)
    res = r.complete(conn, MSG, ["free", "priv"], sensitive=True)
    assert res.model == "priv/m" and calls == ["priv/m"]


def test_sensitive_fails_closed_instead_of_falling_back_to_free(conn):
    from app.llm.router import NoPrivateModel

    r = ModelRouter(SENS, lambda **_: fake_resp(), lambda _r: 0.1, 1000, env={}, policy_fn=FALLBACK)
    with pytest.raises(NoPrivateModel):
        r.complete(conn, MSG, ["free"], sensitive=True)


def test_rate_limited_model_is_skipped_for_a_while(conn):
    class RateLimitError(Exception):
        pass

    calls = []

    def completion(model, **_):
        calls.append(model)
        if model == "free/m":
            raise RateLimitError("429")
        return fake_resp()

    r = ModelRouter(CONFIG, completion, lambda _r: 0.1, 1000, env={}, policy_fn=FALLBACK)
    r.complete(conn, MSG, ["free", "paid"])
    r.complete(conn, MSG, ["free", "paid"])
    assert calls == ["free/m", "paid/m", "paid/m"]  # la 2ª vez ya no reintenta el limitado


def test_free_mode_never_calls_paid_models(conn):
    calls = []

    def completion(model, **_):
        calls.append(model)
        return fake_resp()

    r = ModelRouter(CONFIG, completion, lambda _r: 1.0, 1000, env={}, policy_fn=lambda c: "never")
    assert r.complete(conn, MSG, ["paid", "free"]).model == "free/m"
    assert calls == ["free/m"]
    with pytest.raises(NoModelAvailable):
        r.complete(conn, MSG, ["paid"])


def test_all_free_models_rate_limited_raises_with_provider_delay(conn):
    from app.llm.router import RateLimited

    class RateLimitError(Exception):
        pass

    def completion(model, **_):
        raise RateLimitError('{"retryDelay": "1200s"}')

    r = ModelRouter(CONFIG, completion, lambda _r: 0, 1000, env={}, policy_fn=lambda c: "never")
    with pytest.raises(RateLimited) as e:
        r.complete(conn, MSG, ["free"])
    assert 1200 <= e.value.retry_after <= 1300
    with pytest.raises(RateLimited):  # en enfriamiento: ni lo intenta
        r.complete(conn, MSG, ["free"])


def test_policy_defaults_to_never(conn):
    from app.llm.router import paid_policy

    assert paid_policy(conn) == "never"


def test_transient_provider_errors_defer_instead_of_failing(conn):
    from app.llm.router import RateLimited

    class ServiceUnavailableError(Exception):
        pass

    def completion(model, **_):
        raise ServiceUnavailableError("503 overloaded")

    r = ModelRouter(CONFIG, completion, lambda _r: 0, 1000, env={}, policy_fn=lambda c: "never")
    with pytest.raises(RateLimited):
        r.complete(conn, MSG, ["free"])


def test_timeout_is_passed_to_the_provider(conn):
    seen = {}

    def completion(model, **kw):
        seen.update(kw)
        return fake_resp()

    r = ModelRouter(CONFIG, completion, lambda _r: 0, 1000, env={}, policy_fn=lambda c: "never")
    r.complete(conn, MSG, ["free"], timeout=300)
    assert seen["timeout"] == 300
