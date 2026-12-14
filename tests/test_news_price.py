"""Testes offline: checagem de preço, classificação de notícias e cenário 'consenso errado'."""
import pytest

from core.metrics import asymmetry, price_jumps
from core.news import classify, name_aliases, parse_items


def test_price_jump_flags_last_move_above_10pct():
    # Fechamentos reais da NVDA: 145,98 → 125,53 (−14,0%)
    check = price_jumps([("2026-11-18", 150.96), ("2026-11-19", 145.98), ("2026-11-20", 125.53)])
    assert check["alerta"]
    assert check["ultima"]["variacao"] == pytest.approx(125.53 / 145.98 - 1)


def test_price_jump_ignores_earlier_jump_and_small_moves():
    check = price_jumps([("d1", 100), ("d2", 120), ("d3", 125)])
    assert not check["alerta"]                       # último movimento: +4,2%
    assert len(check["saltos"]) == 1                 # o +20% anterior fica registrado
    assert price_jumps([("d1", 100)])["ultima"] is None


@pytest.mark.parametrize("text, category", [
    ("Jensen Huang resigns as Nvidia CEO", "Liderança"),
    ("SEC probe examining Nvidia accounting", "Investigação / jurídico"),
    ("Bessent demands answers on export controls", "Regulação"),
    ("CVM abre investigação sobre a empresa", "Investigação / jurídico"),
])
def test_classify_finds_governance_terms(text, category):
    assert category in classify(text)


@pytest.mark.parametrize("text", ["Second-quarter revenue beats", "Bank stocks rally", "Nvidia ships Rubin",
                                  "What SPDR S&P 500 ETF Trust (SPY) Sold"])
def test_classify_avoids_false_positives(text):
    assert classify(text) == {}


def test_parse_items_new_format_and_relevance():
    raw = [
        {"content": {"title": "Nvidia CEO resigns", "pubDate": "2026-11-12T20:00:00Z",
                     "provider": {"displayName": "Reuters"}, "canonicalUrl": {"url": "https://x"},
                     "finance": {"stockTickers": [{"symbol": "NVDA"}]}}},
        {"content": {"title": "Nvidia CEO resigns", "pubDate": "2026-11-12T20:05:00Z"}},  # repetida
        # O Yahoo marca NVDA em manchetes genéricas; o resumo repetido do agregador não torna a manchete relevante.
        {"content": {"title": "McDonald's raises dividend", "pubDate": "2026-11-23T12:00:00Z",
                     "summary": "Today's big story: Reported SEC Probe: Could Nvidia Stock Fall",
                     "finance": {"stockTickers": [{"symbol": "NVDA"}]}}},
        {"content": {"title": "What Sent NVIDIA Stock Lower On Friday?",
                     "summary": "Today's big story: Reported SEC Probe: Could Nvidia Stock Fall"}},
    ]
    items = parse_items(raw, "NVDA", "NVIDIA Corporation")
    by_title = {i["titulo"]: i for i in items}
    assert by_title["Nvidia CEO resigns"]["relevante"]
    assert "Liderança" in by_title["Nvidia CEO resigns"]["governanca"]
    assert not by_title["McDonald's raises dividend"]["relevante"]
    assert by_title["McDonald's raises dividend"]["governanca"] == {}
    assert "Investigação / jurídico" in by_title["What Sent NVIDIA Stock Lower On Friday?"]["governanca"]
    assert len(items) == 3


@pytest.mark.parametrize("name, aliases", [
    ("NVIDIA Corporation", ["nvidia"]),
    ("Broadcom Inc.", ["broadcom"]),
    ("Advanced Micro Devices, Inc.", ["advanced micro devices"]),
    ("Petróleo Brasileiro S.A. - Petrobras", ["petróleo brasileiro", "petrobras"]),
])
def test_name_aliases(name, aliases):
    assert name_aliases(name) == aliases


def test_amd_is_not_matched_by_generic_word():
    items = parse_items([{"content": {"title": "Advanced packaging demand soars"}},
                         {"content": {"title": "Why Did AMD Stock Move?"}}], "AMD", "Advanced Micro Devices, Inc.")
    assert {i["titulo"] for i in items if i["relevante"]} == {"Why Did AMD Stock Move?"}


def test_consensus_wrong_lowers_ceiling_by_20pct():
    base = asymmetry(125.53, 10.72, 0.5, 15, 16.6, 20)
    wrong = asymmetry(125.53, 10.72, 0.5, 15, 16.6 * 0.8, 20)
    assert wrong["teto"] == pytest.approx(base["teto"] * 0.8)
    assert wrong["piso"] == base["piso"]
    assert wrong["razao"] < base["razao"]
