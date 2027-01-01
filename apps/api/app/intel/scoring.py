"""Opportunity Scoring Engine: explicable, con pesos configurables y niveles de confianza.

Todas las dimensiones se expresan 0-100 donde 100 = más favorable (p. ej. competencia 90 = poca
competencia, coste de entrada 95 = coste casi nulo).
"""

from dataclasses import dataclass, field

DIMENSIONS = [
    "demand", "demand_trend", "competition", "saturation", "entry_cost", "operating_cost",
    "margin", "time_to_first_sale", "automation", "scalability", "legal_risk",
    "third_party_dependency", "evidence_reliability",
]

DEFAULT_WEIGHTS = {
    "demand": 14, "demand_trend": 8, "competition": 9, "saturation": 6, "entry_cost": 12,
    "operating_cost": 7, "margin": 10, "time_to_first_sale": 6, "automation": 10,
    "scalability": 6, "legal_risk": 5, "third_party_dependency": 4, "evidence_reliability": 3,
}
CONFIDENCE_FACTOR = {"verified": 1.0, "estimate": 0.6, "hypothesis": 0.3}

# Filtros duros: por debajo de este valor la oportunidad se descarta sea cual sea su puntuación.
# El coste de entrada alto NO descarta: baja la puntuación (según las directrices del usuario)
# y obliga a aprobación humana, porque las oportunidades con inversión pueden ser muy rentables.
HARD_MIN = {"legal_risk": 20}


@dataclass
class Dim:
    value: float
    confidence: str  # verified | estimate | hypothesis
    evidence: list[str] = field(default_factory=list)


@dataclass
class ScoreResult:
    score: float  # media ponderada de lo conocido, 0-100
    confidence: float  # 0-1, penaliza lo que falta y lo poco contrastado
    rank_value: float  # score * confidence: para ordenar el pipeline
    rejected: str | None
    breakdown: list[dict]


def score_opportunity(
    dims: dict[str, Dim], weights: dict[str, float] | None = None
) -> ScoreResult:
    w = weights or DEFAULT_WEIGHTS
    unknown = [d for d in dims if d not in w]
    if unknown:
        raise ValueError(f"Dimensiones desconocidas: {unknown}")
    for name, d in dims.items():
        if not 0 <= d.value <= 100:
            raise ValueError(f"{name}: valor fuera de 0-100")
        if d.confidence not in CONFIDENCE_FACTOR:
            raise ValueError(f"{name}: confianza inválida")

    total_w = sum(w.values())
    known_w = sum(w[d] for d in dims)
    if known_w == 0:
        return ScoreResult(0, 0, 0, "sin datos", [])
    score = sum(w[n] * d.value for n, d in dims.items()) / known_w
    confidence = sum(w[n] * CONFIDENCE_FACTOR[d.confidence] for n, d in dims.items()) / total_w
    rejected = next(
        (f"{n} por debajo del mínimo ({d.value:.0f} < {HARD_MIN[n]})"
         for n, d in dims.items() if n in HARD_MIN and d.value < HARD_MIN[n]), None)
    breakdown = [
        {"dimension": n, "value": d.value, "weight": w[n], "confidence": d.confidence,
         "contribution": round(w[n] * d.value / known_w, 2), "evidence": d.evidence}
        for n, d in sorted(dims.items(), key=lambda kv: -w[kv[0]])
    ] + [{"dimension": n, "missing": True, "weight": w[n]} for n in w if n not in dims]
    return ScoreResult(round(score, 2), round(confidence, 3),
                       round(score * confidence, 2), rejected, breakdown)
