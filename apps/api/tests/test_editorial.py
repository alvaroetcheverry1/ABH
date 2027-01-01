import json

import pytest

from app import editorial as ed
from app import landing
from app import orchestrator as o
from app import product_files as pf
from app.intel import pipeline as pl
from app.tools.registry import BUILTIN

COMPS = {"count": 12, "examples": [{"name": "Freelancer Cash-Flow Kit", "price": "€25"},
                                   {"name": "Invoice Chaser Templates", "price": "€19"}]}


def chap(i, words=1000):
    return {"title": f"Capítulo {i}", "target_words": words,
            "brief": "El lector aprende a clasificar sus facturas vencidas y sale con un plan de acción.",
            "must_include": ["plantilla de email", "ejemplo resuelto"]}


def spec(**kw):
    return {"kind": "guide", "title": "Cobra tus facturas sin perder clientes", "locale": "es",
            "audience": "Autónomos y microempresas con facturas vencidas de más de 30 días",
            "promise": "Recuperar al menos la mitad de lo pendiente en 30 días con un sistema claro",
            "price_eur": 24, "price_rationale": "Comparables reales entre 19 y 25 €; incluye "
            "plantillas listas, por eso se sitúa en la parte alta del rango.",
            "price_refs": ["Freelancer Cash-Flow Kit", "Invoice Chaser Templates"],
            "deliverables": [{"type": "pdf", "name": "guía", "purpose": "contenido"}],
            "chapters": [chap(i) for i in range(1, 10)], **kw}


def test_valid_spec():
    s = ed.validate_spec(spec(), COMPS)
    assert s["target_words"] == 9000 and len(s["chapters"]) == 9


@pytest.mark.parametrize("bad,match", [
    ({"chapters": [chap(i) for i in range(1, 4)]}, "entre 6 y 15"),
    ({"chapters": [chap(i, 600) for i in range(1, 10)]}, "insuficiente"),
    ({"price_eur": 79}, "no justificado"),
    ({"price_refs": ["Pack Cobro Facturas"]}, "no devolvió"),
    ({"promise": "Recupera el 60 % de tus facturas en 45 días con nuestro método"}, "garantizados"),
    ({"subtitle": "Plantillas con validez legal"}, "validez legal"),
    ({"deliverables": [{"type": "pdf", "name": "g"}, {"type": "xlsx", "name": "x"}]}, "Excel"),
    ({"audience": "todos"}, "audience"),
    ({"chapters": [{**chap(1), "must_include": ["algo"]}] + [chap(i) for i in range(2, 10)]},
     "must_include"),
    ({"deliverables": []}, "PDF"),
])
def test_spec_rules(bad, match):
    with pytest.raises(ed.EditorialError, match=match):
        ed.validate_spec(spec(**bad), COMPS)


def test_without_real_comparables_price_is_capped():
    with pytest.raises(ed.EditorialError, match="no justificado"):
        ed.validate_spec(spec(price_eur=59, price_refs=[]), {"count": 0, "examples": []})
    assert ed.validate_spec(spec(price_eur=29, price_refs=[]), {})


def test_legal_topics_require_disclaimer():
    legal = spec(chapters=[{**chap(i), "title": f"Vía judicial y ley de morosidad {i}"}
                           for i in range(1, 10)])
    with pytest.raises(ed.EditorialError, match="disclaimer"):
        ed.validate_spec(legal, COMPS)
    note = ("Información general y no asesoramiento jurídico. "
            "Para tu caso concreto consulta con un abogado o gestor colegiado.")
    ok = ed.validate_spec({**legal, "disclaimer": note}, COMPS)
    assert ok["disclaimer"]


def test_excel_deliverable_needs_valid_content():
    xs = {"sheets": [{"name": "Registro", "columns": ["Cliente", "Importe"], "rows": [["A", 100]]}]}
    s2 = ed.validate_spec(spec(deliverables=[{"type": "pdf", "name": "g"},
                                             {"type": "xlsx", "name": "x", "xlsx_spec": xs}]), COMPS)
    assert s2["deliverables"][1]["xlsx_spec"] == xs


def test_comparables_come_from_tool_calls_not_from_the_agent(conn):
    conn.execute("INSERT INTO memories (scope, content, provenance, confidence) VALUES "
                 "('agent', 'x', %s, 'verified')",
                 (json.dumps({"source": "gumroad comps", "task_id": "t-zz", "comps": {
                     "count": 3, "examples": [{"name": "Real Kit", "price": "€20"}]}}),))
    c = ed.comps_for_task(conn, "t-zz")
    assert c["count"] == 3 and c["examples"][0]["name"] == "Real Kit"
    assert ed.comps_for_task(conn, "otra") == {"count": 0, "examples": []}


def test_missing_declared_deliverables_block_sales():
    prod = {"spec": {"deliverables": [{"type": "pdf"}, {"type": "xlsx"}]}, "files": ["guia.pdf"]}
    assert ed.missing_deliverables(prod) == ["xlsx"]
    assert ed.missing_deliverables({**prod, "files": ["guia.pdf", "plantillas.xlsx"]}) == []


@pytest.fixture()
def product(conn):
    opp, _ = pl.add_opportunity(conn, "Opp editorial unica")
    g = o.create_goal(conn, "user", "x")
    out = ed.save_spec(conn, spec(), comps=COMPS, goal_id=g, opportunity_id=opp, parent_task_id=None)
    return out["product_id"], g


def test_save_spec_creates_chapter_tasks_and_dependent_review(conn, product):
    pid, g = product
    tasks = conn.execute("SELECT type, status FROM tasks WHERE goal_id=%s", (g,)).fetchall()
    assert sum(t["type"] == "product.chapter" for t in tasks) == 9
    review = [t for t in tasks if t["type"] == "product.review"]
    assert len(review) == 1 and review[0]["status"] == "pending"  # espera a los capítulos
    assert conn.execute("SELECT quality_status FROM products WHERE id=%s", (pid,)).fetchone()[
        "quality_status"] == "pending"


def body(n=900):
    return ("## Diagnóstico\n\n" + "Texto útil con ejemplo concreto. " * (n // 5) +
            "\n\n### Pasos\n\n1. Primer paso\n2. Segundo paso\n")


def test_write_chapter_rules(conn, product):
    pid, _ = product
    cid = str(conn.execute("SELECT id FROM product_chapters WHERE product_id=%s AND idx=1",
                           (pid,)).fetchone()["id"])
    with pytest.raises(ed.EditorialError, match="palabras"):
        ed.write_chapter(conn, cid, body(200))
    with pytest.raises(ed.EditorialError, match="subapartados"):
        ed.write_chapter(conn, cid, "Texto " * 1000 + "\n1. paso")
    with pytest.raises(ed.EditorialError, match="lista"):
        ed.write_chapter(conn, cid, "## a\n\n## b\n\n" + "Texto " * 1000)
    assert ed.write_chapter(conn, cid, body())["words"] >= 800


SCORES = {k: 9 for k in ed.RUBRIC}


def _review(conn, pid, g, **kw):
    r = {"scores": SCORES, "verdict": "approve", "summary": "Producto sólido " * 10, **kw}
    return ed.apply_review(conn, pid, r, goal_id=g, parent_task_id=None)


def test_approval_requires_rubric_threshold(conn, product):
    pid, g = product
    cid = str(conn.execute("SELECT id FROM product_chapters WHERE product_id=%s LIMIT 1", (pid,)
                           ).fetchone()["id"])
    low = {**SCORES, "originality": 6}
    out = _review(conn, pid, g, scores=low, chapter_notes=[{"chapter_id": cid, "notes": "Añade casos"}])
    assert out["verdict"] == "revise" and out["quality_status"] == "in_review"
    st = conn.execute("SELECT status, revision_notes FROM product_chapters WHERE id=%s", (cid,)).fetchone()
    assert st["status"] == "revise" and st["revision_notes"] == "Añade casos"
    n = conn.execute("SELECT count(*) AS n FROM tasks WHERE goal_id=%s AND type='product.review'",
                     (g,)).fetchone()["n"]
    assert n == 2  # nueva revisión tras reescribir


def test_max_rounds_then_reject(conn, product):
    pid, g = product
    cid = str(conn.execute("SELECT id FROM product_chapters WHERE product_id=%s LIMIT 1", (pid,)
                           ).fetchone()["id"])
    note = [{"chapter_id": cid, "notes": "Más profundidad"}]
    for _ in range(ed.MAX_ROUNDS):
        assert _review(conn, pid, g, verdict="revise", chapter_notes=note)["quality_status"] == "in_review"
    assert _review(conn, pid, g, verdict="revise", chapter_notes=note)["quality_status"] == "rejected"


def test_approve_and_recommended_price(conn, product):
    pid, g = product
    out = _review(conn, pid, g, price_eur_recommended=19)
    row = conn.execute("SELECT quality_status, price_eur, quality FROM products WHERE id=%s",
                       (pid,)).fetchone()
    assert out["quality_status"] == "approved" and float(row["price_eur"]) == 19
    assert row["quality"]["average"] == 9


def test_pdf_is_assembled_from_chapters(conn, product, tmp_path, monkeypatch):
    pid, _ = product
    for mod in (landing, pf):
        monkeypatch.setattr(mod, "SITES_DIR", tmp_path)
    with pytest.raises(Exception, match="sin escribir"):
        BUILTIN["product.build_files"].fn(conn, {"product_id": pid, "format": "pdf"}, {})
    for r in conn.execute("SELECT id FROM product_chapters WHERE product_id=%s", (pid,)).fetchall():
        ed.write_chapter(conn, str(r["id"]), body())
    out = BUILTIN["product.build_files"].fn(conn, {"product_id": pid, "format": "pdf"}, {})
    assert out["size_kb"] > 10


def test_forbidden_claims_in_chapters_block_approval(conn, product):
    pid, g = product
    rows = conn.execute("SELECT id FROM product_chapters WHERE product_id=%s", (pid,)).fetchall()
    for r in rows:
        ed.write_chapter(conn, str(r["id"]), body())
    first = str(rows[0]["id"])
    conn.execute("UPDATE product_chapters SET body = body || ' Estas plantillas tienen validez legal.' "
                 "WHERE id=%s", (first,))
    out = _review(conn, pid, g)
    assert out["verdict"] == "revise"
    note = conn.execute("SELECT revision_notes FROM product_chapters WHERE id=%s", (first,)).fetchone()
    assert "validez legal" in note["revision_notes"]


def test_reviewer_price_respects_ceiling(conn, product):
    pid, g = product
    out = _review(conn, pid, g, price_eur_recommended=99)
    assert out["price_eur"] <= 31.25  # máximo comparable (25 €) x 1,25
