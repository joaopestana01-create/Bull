"""Glossário: o glossario.json está completo e coerente; busca, exemplos e mapa rótulo → termo funcionam."""
import pytest

from core import fmt, glossary as g

DATA = g.load()


def test_json_is_valid_and_complete():
    assert g.validate(DATA) == []


def test_requested_terms_and_categories_exist():
    ids = set(DATA["por_id"])
    requested = {"pl", "pvp", "ps", "pfcf", "ev_ebitda", "peg", "score", "margem_bruta", "margem_operacional",
                 "margem_liquida", "roe", "roic", "divida_ebitda", "fcf", "conversao_caixa", "diluicao", "market_cap",
                 "dividend_yield", "volatilidade", "drawdown", "beta", "rsi", "medias_moveis", "acao", "bdr", "adr",
                 "ipo", "ordens", "cdi", "selic", "cambio", "dcf"}
    extras = {"lpa", "ebitda", "ev", "ttm", "cagr_yoy", "consenso", "gaap_ajustado", "recompra"}
    assert requested | extras == ids
    assert DATA["categorias"] == ["Valuation", "Rentabilidade", "Saúde financeira", "Mercado", "Conceitos"]


def test_definitions_are_one_plain_line():
    for t in DATA["termos"]:
        assert "\n" not in t["definicao"] and "**" not in t["definicao"], t["id"]
        assert len(t["definicao"]) <= 200, t["id"]


def test_validate_catches_problems():
    bad = {"categorias": ["A"], "termos": [
        {"id": "x", "nome": "X", "curto": "X", "categoria": "B", "definicao": "d", "formula": "f", "interpretar": "i",
         "pegadinha": "p", "relacionados": ["nao_existe"], "exemplo": "{campo_inventado}"}]}
    bad["por_id"] = {"x": bad["termos"][0]}
    problems = " | ".join(g.validate(bad))
    assert "categoria desconhecida" in problems and "nao_existe" in problems and "campo_inventado" in problems


@pytest.mark.parametrize("query, expected_first", [
    ("roic", "roic"), ("ROIC", "roic"), ("preco/lucro", "pl"), ("P/E", "pl"), ("divida", "divida_ebitda"),
    ("cambio", "cambio"), ("câmbio", "cambio"), ("dólar", "cambio"), ("buyback", "recompra"), ("EPS", "lpa"),
])
def test_search_ignores_accents_and_case(query, expected_first):
    results = g.search(DATA, query)
    assert results and results[0]["id"] == expected_first


def test_search_empty_returns_all_and_unknown_returns_none():
    assert len(g.search(DATA, "")) == len(DATA["termos"])
    assert g.search(DATA, "xyzxyz") == []


def test_fill_uses_nd_for_missing_values():
    assert g.fill("P/L {pl} e LPA {lpa}", {"pl": "13,3", "lpa": None}) == f"P/L 13,3 e LPA {fmt.ND}"


@pytest.mark.parametrize("label, term", [
    ("P/L", "pl"), ("P/S TTM", "ps"), ("P/S forward", "ps"), ("EV/EBITDA", "ev_ebitda"), ("P/FCF", "pfcf"),
    ("Dívida líquida ÷ EBITDA", "divida_ebitda"), ("Dívida líquida", "divida_ebitda"), ("EBITDA", "ebitda"),
    ("Margem bruta", "margem_bruta"), ("ROE", "roe"), ("ROIC (retorno sobre o capital investido)", "roic"),
    ("Score Valor/Crescimento", "score"), ("Revisões do EPS pelos analistas (90 dias)", "consenso"),
    ("Valor de mercado", "market_cap"), ("Máx. 52 sem.", "drawdown"), ("Beta", "beta"),
    ("Preço e médias móveis", "medias_moveis"), ("Cresc. receita YoY", "cagr_yoy"), ("DCF reverso", "dcf"),
    ("Conversão de caixa (FCF ÷ lucro líquido)", "conversao_caixa"), ("Nº de ações em 3 anos", "diluicao"),
    ("FCF TTM", "fcf"), ("CDI", "cdi"), ("Câmbio", "cambio"),
])
def test_label_to_term(label, term):
    assert g.term_for(label) == term


@pytest.mark.parametrize("label", ["Abertura", "Volume", "Ticker", "Empresa", "Preço", "Ações sugeridas", "Mín. 52 sem.",
                                   None])
def test_labels_without_term(label):
    assert g.term_for(label) is None


def test_rates_from_bcb_records():
    out = g.rates_from([{"data": "11/12/2026", "valor": "0.050788"}], [{"data": "11/12/2026", "valor": "13.75"}], None)
    assert out["cdi_dia"] == "0,050788%" and out["cdi_aa"].startswith("13,")
    assert out["selic"] == "13,75%" and out["selic_data"] == "11/12/2026"
