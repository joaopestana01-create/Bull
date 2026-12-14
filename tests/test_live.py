"""Testes com dados reais do Yahoo (NVDA, AMD, AVGO). Rode com: pytest -m network"""
import json
from pathlib import Path

import pytest

from analyses import load_all
from core.data import get_snapshot

pytestmark = pytest.mark.network

TICKERS = ["NVDA", "AMD", "AVGO"]


@pytest.fixture(scope="module")
def snaps():
    return {t: get_snapshot(t) for t in TICKERS}


@pytest.mark.parametrize("analysis", load_all(), ids=lambda a: a.key)
@pytest.mark.parametrize("ticker", TICKERS)
def test_every_analysis_runs_and_is_serializable(analysis, ticker, snaps):
    main = snaps[ticker]
    peers = [snaps[t] for t in TICKERS if t != ticker][: analysis.peer_count]
    result = analysis.run(main, peers)
    assert result["as_of"]["coletado_em"]
    json.dumps(result)  # precisa caber no dados.json


def test_valuation_picks_lowest_score(snaps):
    valuation = next(a for a in load_all() if a.key == "valuation")
    result = valuation.run(snaps["NVDA"], [snaps["AMD"], snaps["AVGO"]])
    scored = [r for r in result["linhas"] if r["score"] is not None]
    assert result["melhor"] == min(scored, key=lambda r: r["score"])["ticker"]


def test_app_end_to_end(tmp_path, monkeypatch):
    """Abre o app, troca o ticker, salva no histórico e reexibe o histórico, sem exceções."""
    import shutil

    from streamlit.testing.v1 import AppTest

    from core import history

    root = Path(__file__).resolve().parent.parent
    fake = tmp_path / "dados.json"
    if (root / "dados.json").exists():  # o dados.json é pessoal e não vai para o GitHub: o teste roda sem ele
        shutil.copy(root / "dados.json", fake)
    monkeypatch.setattr(history, "DATA_FILE", fake)
    before = len(history.load())

    at = AppTest.from_file(str(root / "app.py"), default_timeout=300).run()
    assert not at.exception, at.exception
    assert len(at.tabs) == len(load_all()) + 2  # + Histórico e Glossário
    assert at.tabs[-1].label == "Glossário"
    search = at.text_input(key="gl_busca")
    search.set_value("roic").run()
    assert not at.exception, at.exception
    assert any("ROIC" in e.label for e in at.tabs[-1].expander)
    search.set_value("").run()

    for ticker in ["AMD", "AVGO", "NVDA"]:
        at.text_input[0].set_value(ticker).run()
        assert not at.exception, (ticker, at.exception)
        # O alerta vermelho de preço é esperado; qualquer outro erro não.
        errors = [e.value for e in at.error if "Verifique este preço" not in e.value]
        assert not errors, (ticker, errors)

    at.button[0].click().run()
    assert not at.exception, at.exception
    entries = history.load()
    assert len(entries) == before + 1 and entries[-1]["ticker"] == "NVDA"
    assert set(entries[-1]["analises"]) == {a.key for a in load_all()}


def test_bdr_uses_underlying_fundamentals():
    snap = get_snapshot("NVDC34.SA")
    assert snap.symbol == "NVDA"
    assert snap.bdr_quote["currency"] == "BRL"
