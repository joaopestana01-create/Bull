"""Teste ponta a ponta das funções de IA na interface, com dados reais do Yahoo e um cliente de API falso.

Não chama a API da Anthropic nem gasta créditos. Rode com: pytest -m network tests/test_ai_app.py
"""
from pathlib import Path

import pytest

from core import ai, ai_cache
from tests.test_ai import FAKE_KEY, FakeClient, FakeStream

pytestmark = pytest.mark.network
ROOT = Path(__file__).resolve().parent.parent


def _button(at, label):
    return next(b for b in at.button if b.label == label)


def _no_errors(at):
    assert not at.exception, at.exception
    errors = [e.value for e in at.error if "Verifique este preço" not in e.value]
    assert not errors, errors


def test_ai_features_with_fake_client(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest

    clients: list[FakeClient] = []

    def make_client():
        clients.append(FakeClient(FakeStream(["**Pontos fortes**: margem ", "alta (US$ 10)."])))
        return clients[-1]

    monkeypatch.setattr(ai, "api_key", lambda: FAKE_KEY)
    monkeypatch.setattr(ai, "make_client", make_client)
    monkeypatch.setattr(ai_cache, "CACHE_FILE", tmp_path / "ai_cache.json")
    monkeypatch.setattr(ai, "translate", lambda text, client=None: {
        "texto": "Descrição traduzida.", "uso": {"entrada": 10, "saida": 5}, "custo_usd": 0.0, "erro": None})

    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=300).run()
    _no_errors(at)

    # 1. Chat: a pergunta vai com os dados do app, e a resposta + linha de tokens aparecem
    at.chat_input[0].set_value("Quais os maiores riscos?").run()
    _no_errors(at)
    assert len(clients) == 1
    params = clients[0].calls[0]
    context = params["messages"][0]["content"][0]["text"]
    assert "Ativo analisado: NVDA" in context and "Valuation relativo" in context and "Red flags" in context
    assert params["messages"][0]["content"][1]["text"] == "Quais os maiores riscos?"
    assert len(at.chat_message) == 2
    assert any("tokens de entrada" in c.value for c in at.caption)

    # Segunda pergunta leva o histórico (usuário, IA, usuário)
    at.chat_input[0].set_value("E a margem?").run()
    roles = [m["role"] for m in clients[-1].calls[0]["messages"]]
    assert roles == ["user", "assistant", "user"]

    # 2. Resumo IA: gera uma vez, guarda no cache e não chama a API de novo
    calls_before = len(clients)
    _button(at, "Resumo IA").click().run()
    _no_errors(at)
    assert len(clients) == calls_before + 1
    assert ai_cache.CACHE_FILE.exists()
    at.run()
    assert len(clients) == calls_before + 1  # recarregar mostra o texto guardado, sem custo
    assert any("Resposta guardada" in c.value for c in at.caption)
    assert _button(at, "Gerar novamente")

    # 3. Desafie minha tese
    at.text_area(key="sinais_tese_txt").set_value("A demanda por IA vai continuar forte.").run()
    _button(at, "Desafie minha tese").click().run()
    _no_errors(at)
    prompt = clients[-1].calls[0]["messages"][0]["content"][1]["text"]
    assert "A demanda por IA vai continuar forte." in prompt and "contra-argumentos" in prompt

    # A chave nunca aparece na tela
    assert FAKE_KEY not in str([e.value for e in at.markdown] + [c.value for c in at.caption])


def test_without_key_shows_setup_instructions(monkeypatch):
    from streamlit.testing.v1 import AppTest

    monkeypatch.setattr(ai, "api_key", lambda: None)
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=300).run()
    _no_errors(at)
    assert any("Configure sua chave" in i.value for i in at.info)
    assert not at.chat_input
