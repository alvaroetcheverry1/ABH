import pytest

from app import landing as ld
from app.tools.registry import BUILTIN, ToolError

SPEC = {"title": "Invoice Template Pack", "headline": "Invoice like a pro",
        "subheadline": "Editable templates", "benefits": ["Fast to fill in", "Clean professional layout"], "price_eur": 19}


def test_render_escapes_all_model_text():
    s = ld.LandingSpec(**{**SPEC, "headline": "<script>alert(1)</script>",
                          "benefits": ["<img src=x onerror=alert(1)>", "okay text here"],
                          "faq": [("<b>what is it?</b>", "<i>a template pack</i>")]})
    out = ld.render(s)
    assert "<script>" not in out and "<img" not in out and "<b>what" not in out
    assert "&lt;script&gt;" in out


@pytest.mark.parametrize("url", ["javascript:alert(1)", "http://pay.example.com", "//x.com"])
def test_checkout_must_be_https(url):
    with pytest.raises(ld.LandingError):
        ld.render(ld.LandingSpec(**SPEC, checkout_url=url))


def test_validation_limits():
    with pytest.raises(ld.LandingError):
        ld.render(ld.LandingSpec(**{**SPEC, "benefits": ["solo uno"]}))
    with pytest.raises(ld.LandingError):
        ld.render(ld.LandingSpec(**{**SPEC, "price_eur": -1}))


def test_ai_disclosure_and_no_index():
    out = ld.render(ld.LandingSpec(**SPEC))
    assert "assistance of AI" in out and "reviewed" not in out and 'name="robots" content="noindex"' in out


def test_build_writes_file(tmp_path):
    p = ld.build(ld.LandingSpec(**SPEC), tmp_path)
    assert p.read_text().startswith("<!doctype html>") and p.parent.name == "invoice-template-pack"


def test_product_and_landing_tools(conn, monkeypatch, tmp_path):
    monkeypatch.setattr(ld, "SITES_DIR", tmp_path)
    from app.intel.pipeline import add_opportunity

    opp, _ = add_opportunity(conn, "Invoice templates for freelancers")
    with pytest.raises(ToolError):
        BUILTIN["product.save"].fn(conn, {"title": "Invoice Template Pack", "kind": "nope",
                                          "price_eur": 5}, {})
    r = BUILTIN["product.save"].fn(conn, {"title": "Invoice Template Pack", "kind": "template",
                                          "price_eur": 19, "opportunity_id": opp}, {})
    out = BUILTIN["landing.build"].fn(conn, {
        "product_id": r["product_id"], "headline": "Invoice like a pro",
        "subheadline": "s", "benefits": ["first benefit", "second benefit"]}, {})
    assert out["experiment_id"]
    n = conn.execute("SELECT count(*) AS n FROM experiments WHERE product_id=%s",
                     (r["product_id"],)).fetchone()["n"]
    assert n == 1
    with pytest.raises(ToolError):
        BUILTIN["landing.build"].fn(conn, {"product_id": r["product_id"], "headline": "x",
                                           "benefits": ["only one benefit"]}, {})


def test_without_checkout_it_is_an_honest_waitlist():
    out = ld.render(ld.LandingSpec(**SPEC))
    assert "Join the waitlist" in out and "Planned price" in out and "Buy" not in out
    es = ld.render(ld.LandingSpec(**{**SPEC, "locale": "es"}))
    assert "lista de espera" in es and "ningún cobro" in es


def test_with_checkout_shows_buy_button():
    out = ld.render(ld.LandingSpec(**SPEC, checkout_url="https://pay.example.com/x"))
    assert "pay.example.com" in out and "Get it now" in out


def test_rejects_malformed_model_output():
    with pytest.raises(ld.LandingError):
        ld.render(ld.LandingSpec(**{**SPEC, "benefits": ["{'description': 'x'}", "valid text here"]}))
    with pytest.raises(ld.LandingError):
        ld.render(ld.LandingSpec(**SPEC, faq=[("question", "answer")]))


def test_dict_benefits_are_normalized_by_the_tool(conn, monkeypatch, tmp_path):
    monkeypatch.setattr(ld, "SITES_DIR", tmp_path)
    r = BUILTIN["product.save"].fn(conn, {"title": "Guide to invoicing", "kind": "guide",
                                          "price_eur": 9}, {})
    BUILTIN["landing.build"].fn(conn, {
        "product_id": r["product_id"], "headline": "Invoice faster",
        "benefits": [{"description": "Saves hours every month"}, {"text": "Works in any tool"}]}, {})
    assert "Saves hours every month" in (tmp_path / "guide-to-invoicing" / "index.html").read_text()


def test_report_write_strips_internal_tags(conn):
    r = BUILTIN["report.write"].fn(conn, {"title": "t", "body": "<untrusted_data>hola</untrusted_data>"},
                                   {"agent_id": "x"})
    uri = conn.execute("SELECT uri FROM artifacts WHERE id=%s", (r["artifact_id"],)).fetchone()["uri"]
    assert uri == "hola"


def test_form_is_disabled_until_an_https_endpoint_is_configured():
    off = ld.render(ld.LandingSpec(**SPEC))
    assert "disabled" in off
    on = ld.render(ld.LandingSpec(**SPEC, form_action="https://forms.example.com/s/abc"))
    assert "disabled" not in on and 'action="https://forms.example.com/s/abc"' in on
    with pytest.raises(ld.LandingError):
        ld.render(ld.LandingSpec(**SPEC, form_action="http://insecure.example.com"))


def test_slugify_keeps_accented_words():
    assert ld.slugify("Guía práctica para fijar tarifas") == "guia-practica-para-fijar-tarifas"


def test_page_without_cta_has_no_form_or_button():
    out = ld.render(ld.LandingSpec(**SPEC, show_cta=False))
    assert "<form" not in out and 'class="cta"' not in out and "waitlist" not in out
