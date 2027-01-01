"""Router multiproveedor con tope duro de gasto.

- Prueba los niveles pedidos en orden y los modelos de cada nivel en orden.
- Omite modelos sin clave configurada.
- Los modelos de pago se bloquean al alcanzar el tope mensual global o el diario del agente.
- Registra cada llamada en llm_calls y los costes en ledger_entries.
"""

import os
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg
import yaml

from ..config import settings
from ..events import emit

CONFIG_PATH = Path(__file__).with_name("models.yaml")


class BudgetExceeded(Exception):
    pass


class NoModelAvailable(Exception):
    pass


class RateLimited(NoModelAvailable):
    """Todos los modelos permitidos están en su límite de uso: reintentar más tarde."""

    def __init__(self, msg: str, retry_after: int) -> None:
        super().__init__(msg)
        self.retry_after = retry_after


PAID_POLICIES = ("never", "fallback")
TRANSIENT = {"Timeout", "ServiceUnavailableError", "APIConnectionError", "InternalServerError",
             "BadGatewayError"}


def paid_policy(conn: psycopg.Connection) -> str:
    row = conn.execute("SELECT value FROM system_flags WHERE key='model_policy'").fetchone()
    value = (row["value"] or {}).get("paid") if row else "never"
    return value if value in PAID_POLICIES else "never"


def _retry_seconds(exc: Exception, default: int) -> int:
    """Lee el retraso que pide el proveedor (p. ej. "retryDelay": "42291s")."""
    import re

    m = re.search(r'retryDelay"?\s*:\s*"?(\d+)', str(exc)) or re.search(r"retry after (\d+)", str(exc), re.IGNORECASE)
    return max(30, min(int(m.group(1)), 86_400)) if m else default


class NoPrivateModel(NoModelAvailable):
    """Hay datos sensibles y ningún modelo 'private' disponible: no se degrada a uno gratuito."""


@dataclass
class LLMResult:
    text: str
    model: str
    cost_eur: float
    tokens_in: int
    tokens_out: int
    latency_ms: int
    truncated: bool = False  # la respuesta se cortó por el límite de tokens


def load_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    return yaml.safe_load(path.read_text())


def _litellm_completion(**kwargs: Any) -> Any:
    import litellm

    # Reintentos con espera ante 429/503 (picos de demanda habituales en niveles gratuitos)
    kwargs.setdefault("timeout", 45)
    return litellm.completion(num_retries=1, **kwargs)


def _litellm_cost(response: Any) -> float:
    try:
        import litellm

        return float(litellm.completion_cost(completion_response=response))
    except Exception:  # noqa: BLE001
        return 0.0


class ModelRouter:
    def __init__(
        self,
        config: dict[str, Any] | None = None,
        completion_fn: Callable[..., Any] | None = None,
        cost_fn: Callable[[Any], float] | None = None,
        monthly_cap_eur: float | None = None,
        env: dict[str, str] | None = None,
        policy_fn: Any = None,
    ) -> None:
        self.config = config or load_config()
        self._completion = completion_fn or _litellm_completion
        self._cost = cost_fn or _litellm_cost
        # None = tope dinámico (base + reinversión de ingresos verificados); un número lo fija.
        self._fixed_cap = monthly_cap_eur
        self.monthly_cap_eur = settings.monthly_cap_eur if monthly_cap_eur is None else monthly_cap_eur
        self.env = dict(os.environ) if env is None else env
        # Modelos que devolvieron 429 (límite de peticiones): se saltan un rato en vez de
        # esperar y reintentar en cada llamada.
        self._cooldown: dict[str, float] = {}
        self.cooldown_seconds = 300
        # None = política guardada en la base de datos; en tests se fija con una función.
        self.policy_fn = policy_fn or paid_policy

    # --- presupuesto -------------------------------------------------------
    def month_spend(self, conn: psycopg.Connection) -> float:
        row = conn.execute(
            "SELECT COALESCE(SUM(cost_eur),0) AS s FROM llm_calls "
            "WHERE ts >= date_trunc('month', now())"
        ).fetchone()
        return float(row["s"])

    def agent_day_cap(self, conn: psycopg.Connection, agent_id: str) -> float | None:
        row = conn.execute(
            "SELECT cap_eur FROM budgets WHERE scope='agent' AND scope_id=%s AND period='day'",
            (agent_id,),
        ).fetchone()
        return float(row["cap_eur"]) if row else None

    def agent_day_spend(self, conn: psycopg.Connection, agent_id: str) -> float:
        row = conn.execute(
            "SELECT COALESCE(SUM(cost_eur),0) AS s FROM llm_calls "
            "WHERE agent_id=%s AND ts >= date_trunc('day', now())",
            (agent_id,),
        ).fetchone()
        return float(row["s"])

    def current_cap(self, conn: psycopg.Connection) -> float:
        """Tope mensual vigente: fijo si se indicó un número; si no, base + reinversión."""
        if self._fixed_cap is not None:
            return self.monthly_cap_eur
        from ..budget import effective_cap

        return float(effective_cap(conn)["cap_eur"])

    def _paid_blocked(self, conn: psycopg.Connection, agent_id: str | None) -> str | None:
        if self.month_spend(conn) >= self.current_cap(conn):
            return "tope mensual global alcanzado"
        if agent_id:
            cap = self.agent_day_cap(conn, agent_id)
            if cap is not None and self.agent_day_spend(conn, agent_id) >= cap:
                return f"tope diario del agente {agent_id} alcanzado"
        return None

    # --- llamada -----------------------------------------------------------
    def candidates(self, tiers: Sequence[str], sensitive: bool = False) -> list[dict[str, Any]]:
        """Modelos disponibles. Con datos sensibles solo los marcados private: true (locales o
        de pago con API sin entrenamiento). Los niveles gratuitos pueden usar el contenido
        para mejorar productos y nunca reciben datos de clientes, credenciales o personales."""
        out: list[dict[str, Any]] = []
        for tier in tiers:
            for m in self.config["tiers"].get(tier, []):
                req = m.get("requires_env")
                if req and not self.env.get(req):
                    continue
                if sensitive and not m.get("private", False):
                    continue
                out.append(m)
        return out

    def complete(
        self,
        conn: psycopg.Connection,
        messages: list[dict[str, str]],
        tiers: Sequence[str],
        *,
        agent_id: str | None = None,
        task_id: str | None = None,
        max_tokens: int = 1024,
        sensitive: bool = False,
        timeout: int = 45,
    ) -> LLMResult:
        candidates = self.candidates(tiers, sensitive)
        if self.policy_fn(conn) == "never":
            candidates = [m for m in candidates if m.get("free", False)]
        if not candidates:
            if sensitive and self.candidates(tiers):
                raise NoPrivateModel(
                    "Tarea con datos sensibles: ningún modelo privado disponible en "
                    f"{list(tiers)}. Añade un nivel 'local', 'cheap' o 'high' con clave.")
            raise NoModelAvailable(f"Sin modelos configurados para los niveles {list(tiers)}")
        blocked: str | None = None
        last_error: Exception | None = None
        cooling = []
        for m in candidates:
            until = self._cooldown.get(m["model"], 0)
            if until > time.monotonic():
                cooling.append(until - time.monotonic())
                continue
            if not m.get("free", False):
                reason = self._paid_blocked(conn, agent_id)
                if reason:
                    blocked = reason
                    continue
            start = time.monotonic()
            try:
                resp = self._completion(
                    model=m["model"], messages=messages, max_tokens=max_tokens, timeout=timeout
                )
            except Exception as exc:  # noqa: BLE001 proveedor caído o límite: probar el siguiente
                last_error = exc
                if "RateLimit" in type(exc).__name__ or "429" in str(exc)[:200]:
                    wait = _retry_seconds(exc, self.cooldown_seconds)
                    self._cooldown[m["model"]] = time.monotonic() + wait
                    cooling.append(wait)
                elif type(exc).__name__ in TRANSIENT:
                    # Saturación o corte del proveedor: esperar un poco, no es un fallo del agente.
                    self._cooldown[m["model"]] = time.monotonic() + 120
                    cooling.append(120)
                emit(conn, "llm.error", agent_id or "system", task_id=task_id,
                     model=m["model"], error=type(exc).__name__)
                continue
            latency = int((time.monotonic() - start) * 1000)
            usage = getattr(resp, "usage", None)
            t_in = int(getattr(usage, "prompt_tokens", 0) or 0)
            t_out = int(getattr(usage, "completion_tokens", 0) or 0)
            cost = 0.0 if m.get("free", False) else self._paid_cost(resp, m, t_in, t_out)
            text = resp.choices[0].message.content or ""
            truncated = getattr(resp.choices[0], "finish_reason", None) == "length" or (
                max_tokens > 0 and t_out >= max_tokens)
            self._record(conn, m["model"], agent_id, task_id, t_in, t_out, cost, latency)
            return LLMResult(text, m["model"], cost, t_in, t_out, latency, truncated)
        if blocked:
            raise BudgetExceeded(blocked)
        if cooling and len(cooling) >= len(candidates):
            raise RateLimited("Modelos en su límite de uso gratuito", int(min(cooling)) + 5)
        raise NoModelAvailable(f"Todos los modelos fallaron: {last_error!r}")

    def _paid_cost(self, resp: Any, m: dict[str, Any], t_in: int, t_out: int) -> float:
        """Coste en EUR. Si LiteLLM no conoce el precio (modelos nuevos) devuelve 0, lo que
        dejaría sin efecto el tope de gasto: en ese caso se estima con precios conservadores."""
        usd = float(self._cost(resp) or 0)
        if usd <= 0 and (t_in or t_out):
            p_in, p_out = m.get("price_usd_per_mtok") or self.config.get(
                "fallback_price_usd_per_mtok", [10.0, 40.0])
            usd = (t_in * p_in + t_out * p_out) / 1_000_000
        return usd * self.config["usd_to_eur"]

    def _record(
        self,
        conn: psycopg.Connection,
        model: str,
        agent_id: str | None,
        task_id: str | None,
        t_in: int,
        t_out: int,
        cost: float,
        latency: int,
    ) -> None:
        provider = model.split("/", 1)[0]
        conn.execute(
            "INSERT INTO llm_calls (task_id, agent_id, provider, model, tokens_in, tokens_out,"
            " cost_eur, latency_ms) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (task_id, agent_id, provider, model, t_in, t_out, cost, latency),
        )
        if cost > 0:
            conn.execute(
                "INSERT INTO ledger_entries (agent_id, kind, amount_eur, source, verified) "
                "VALUES (%s,'cost_llm',%s,%s,true)",
                (agent_id, -cost, f"llm:{model}"),
            )
