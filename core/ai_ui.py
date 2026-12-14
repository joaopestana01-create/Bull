"""Componentes visuais da IA: aviso de configuração, linha de tokens/custo e o painel "gerar com IA"."""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterator

import streamlit as st

from core import ai, ai_cache, fmt

_TOTAL_KEY = "ia_total"


def md_safe(text: str) -> str:
    """No Markdown do Streamlit, "$...$" vira fórmula; "US$ 10 e US$ 20" quebraria a formatação."""
    return (text or "").replace("$", "\\$")


def _escaped(chunks: Iterator[str]) -> Iterator[str]:
    for chunk in chunks:
        yield md_safe(chunk)


def setup_box() -> None:
    if ai.on_cloud():
        where = ("2. Em **share.streamlit.io**, abra o menu ⋮ do app → **Settings** → **Secrets** e cole "
                 f"`{ai.KEY_NAME} = \"sua-chave\"`. Clique em **Save** (o app reinicia sozinho).\n")
    else:
        where = f"2. Abra o arquivo `{ai.SECRETS_FILE}` e troque `{ai.PLACEHOLDER}` pela sua chave, entre aspas.\n"
    st.info(
        "**Configure sua chave da API da Anthropic para usar a IA.**\n\n"
        "1. Crie uma chave em **console.anthropic.com** (a cobrança é por uso, separada da assinatura do Claude).\n"
        + where +
        "3. Recarregue esta página.\n\n"
        "Trate a chave como uma senha: não mande para ninguém nem coloque no código.")


def translated(text: str | None, ticker: str) -> tuple[str | None, bool]:
    """Descrição em português quando há chave (traduzida uma vez por ticker e guardada); senão, o original.

    Devolve (texto, traduzido?).
    """
    if not text or not ai.api_key():
        return text, False
    hit = ai_cache.find_any_day("traducao", ticker, text)
    if hit:
        return hit["texto"], True
    with st.spinner("Traduzindo a descrição…"):
        out = ai.translate(text)
    if out.get("erro") or not out.get("texto"):
        return text, False
    entry = {"texto": out["texto"], "uso": out["uso"], "custo_usd": out["custo_usd"], "modelo": ai.MODEL,
             "gerado_em": dt.datetime.now().astimezone().isoformat(timespec="seconds")}
    ai_cache.put(ai_cache.make_key("traducao", ticker, text), entry)
    add_to_total(out)
    return out["texto"], True


def usage_line(entry: dict, from_cache: bool = False) -> str:
    u = entry.get("uso") or {}
    if not u:
        return ""
    total_in = u.get("entrada", 0) + u.get("cache_escrita", 0) + u.get("cache_lido", 0)
    cache = f" ({fmt.number(u.get('cache_lido', 0), 0)} lidos do cache)" if u.get("cache_lido") else ""
    cost = entry.get("custo_usd")
    cost_txt = f"≈ US\\$ {fmt.number(cost, 4)}" if cost is not None else ""
    prefix = "Resposta guardada (sem custo agora) · na geração: " if from_cache else ""
    return (f"{prefix}{fmt.number(total_in, 0)} tokens de entrada{cache} · {fmt.number(u.get('saida', 0), 0)} "
            f"de saída · {cost_txt} · modelo {entry.get('modelo') or ai.MODEL}")


def add_to_total(out: dict) -> None:
    total = st.session_state.setdefault(_TOTAL_KEY, {"chamadas": 0, "tokens": 0, "usd": 0.0})
    u = out.get("uso") or {}
    total["chamadas"] += 1
    total["tokens"] += sum(u.values())
    total["usd"] += out.get("custo_usd") or 0.0


def total_caption() -> None:
    total = st.session_state.get(_TOTAL_KEY)
    if total and total["chamadas"]:
        st.caption(f"Nesta sessão: {total['chamadas']} chamada(s) à IA · {fmt.number(total['tokens'], 0)} tokens · "
                   f"≈ US\\$ {fmt.number(total['usd'], 4)}")


def run_stream(context: str, history: list[dict]) -> dict:
    """Mostra a resposta enquanto é escrita e devolve o resultado (texto, uso, custo, erro)."""
    out: dict = {}
    with st.spinner("A IA está lendo os dados e escrevendo…"):
        st.write_stream(_escaped(ai.stream_reply(context, history, out)))
    if out.get("erro"):
        st.error(out["erro"])
    else:
        out["modelo"] = ai.MODEL
        add_to_total(out)
    return out


def generate_panel(*, kind: str, ticker: str, prompt: str, context_fn: Callable[[], str], key: str,
                   label: str, help_text: str) -> None:
    """Botão que gera um texto com a IA, guardado por ticker e por dia (mesmo pedido = sem custo de novo)."""
    if not ai.api_key():
        setup_box()
        return
    cache_key = ai_cache.make_key(kind, ticker, prompt)
    cached = ai_cache.get(cache_key)
    if cached:
        clicked = st.button("Gerar novamente", key=f"{key}_regen",
                            help="Gera um texto novo (tem custo). O atual foi guardado hoje.")
    else:
        clicked = st.button(label, key=f"{key}_run", type="primary", help=help_text)
    if clicked:
        out = run_stream(context_fn(), [{"role": "user", "content": prompt}])
        if not out.get("erro") and out.get("texto"):
            entry = {"texto": out["texto"], "uso": out["uso"], "custo_usd": out["custo_usd"], "modelo": ai.MODEL,
                     "gerado_em": dt.datetime.now().astimezone().isoformat(timespec="seconds")}
            ai_cache.put(cache_key, entry)
            st.caption(usage_line(entry))
    elif cached:
        st.markdown(md_safe(cached["texto"]))
        st.caption(f"Gerado em {fmt.date(cached.get('gerado_em'))}. " + usage_line(cached, from_cache=True))
    st.caption("Texto gerado por IA a partir dos dados do app. Pode conter erros; confira os números nas abas.")
