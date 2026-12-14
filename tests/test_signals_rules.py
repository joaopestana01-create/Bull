"""Testes offline das regras pessoais e do resumo dos sinais."""
import pytest

from analyses.signals import summarize
from core import rules


def _sig(status, title="s"):
    return {"titulo": title, "status": status}


def test_summary_never_says_buy_or_sell():
    for statuses in (["green"] * 5, ["red"] * 5, ["green", "red", "yellow"], ["na"] * 3, []):
        verdict = summarize([_sig(s, f"s{i}") for i, s in enumerate(statuses)])["veredito"]
        assert "compre" not in verdict.lower() and "venda" not in verdict.lower()
        assert "revise sua tese" in verdict


def test_summary_counts_exclude_na():
    s = summarize([_sig("green", "a"), _sig("green", "b"), _sig("red", "c"), _sig("na", "d"), _sig("yellow", "e")])
    assert (len(s["favoraveis"]), s["total"], s["na"], s["neutros"]) == (2, 4, 1, 1)
    assert s["veredito"].startswith("Sinais majoritariamente favoráveis")


def test_summary_mixed_and_unfavorable():
    assert summarize([_sig("green", "a"), _sig("red", "b")])["veredito"].startswith("Sinais mistos")
    assert summarize([_sig("red", "a"), _sig("red", "b"), _sig("yellow", "c")])["veredito"].startswith(
        "Sinais majoritariamente desfavoráveis")


RULES = {"max_posicao_pct": 20.0, "stop_revisao_pct": -25.0, "realizacao_revisao_pct": 50.0}


@pytest.mark.parametrize("price, expected", [(70, "red"), (160, "yellow"), (110, "green")])
def test_review_levels(price, expected):
    alerts = rules.evaluate(RULES, {"preco_medio": 100.0, "pct_carteira": 10.0, "tese": ""}, price)
    level = next(a for a in alerts if a["titulo"].startswith("Níve"))
    assert level["status"] == expected
    if expected == "red":
        assert "Minha tese ainda vale?" in level["mensagem"]


def test_position_size_limit():
    alerts = rules.evaluate(RULES, {"preco_medio": None, "pct_carteira": 35.0, "tese": ""}, 100)
    assert alerts[0]["status"] == "red"
    assert alerts[1]["status"] == "na"  # sem preço médio, sem alerta inventado


def test_rules_file_roundtrip(tmp_path):
    path = tmp_path / "rules.json"
    assert rules.load(path)["max_posicao_pct"] == 20.0  # padrão quando o arquivo não existe
    data = rules.load(path)
    data["posicoes"]["NVDA"] = {"preco_medio": 150.0, "pct_carteira": 12.0, "tese": "IA"}
    rules.save(data, path)
    assert rules.position(rules.load(path), "NVDA")["tese"] == "IA"
    assert rules.position(rules.load(path), "AMD") == rules.EMPTY_POSITION
