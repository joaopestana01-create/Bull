"""Glossário: o texto fica em glossario.json; aqui ficam leitura, busca, exemplos ao vivo e o mapa rótulo → termo.

Para editar ou criar termos, mexa só no glossario.json. Os exemplos ao vivo usam {campos}; os campos
disponíveis estão em KNOWN_KEYS (cada um é calculado em live_values para o ticker atual; "N/D" se faltar).
"""
from __future__ import annotations

import json
import math
import re
import string
import unicodedata
from functools import lru_cache
from pathlib import Path

import pandas as pd

from core import fmt, fundamentals
from core.indicators import drawdown_from_high, rsi, sma
from core.metrics import is_num, num, safe_div

GLOSSARY_FILE = Path(__file__).resolve().parent.parent / "glossario.json"
REQUIRED = ("id", "nome", "curto", "categoria", "apelidos", "definicao", "formula", "interpretar", "pegadinha",
            "relacionados")

KNOWN_KEYS = {
    "ticker", "empresa", "moeda", "preco", "preco_95", "lpa", "pl", "vpa", "pvp", "market_cap", "acoes_total",
    "receita_ttm", "ps", "fcf_ttm", "pfcf", "ev", "ebitda", "margem_ebitda", "ev_ebitda", "peg", "ps_valuation",
    "cresc_receita_pct", "score", "divida_total", "caixa", "divida_liquida", "div_ebitda", "lpa_forward", "analistas",
    "pl_forward", "margem_bruta", "margem_bruta_100", "margem_operacional", "margem_operacional_100",
    "margem_liquida", "margem_liquida_100", "roe", "roic", "roic_ano", "nopat", "capital_investido", "conversao",
    "conversao_ultimo", "acoes_var", "acoes_de", "acoes_ate", "gaap_trimestre", "eps_gaap", "eps_ajustado",
    "dividendo_anual", "dy", "volatilidade", "maxima_52s", "data_maxima", "drawdown", "beta", "beta_queda", "rsi",
    "mm50", "mm200", "bdr_info", "cdi_data", "cdi_dia", "cdi_aa", "selic", "selic_data", "cambio", "cambio_data",
    "dcf_desconto", "dcf_perpetuidade", "dcf_g", "yoy_receita", "cagr_anos", "cagr_receita",
}


# --- leitura e validação -------------------------------------------------------------------------------------
def load(path: Path | None = None) -> dict:
    """{"categorias": [...], "termos": [...], "por_id": {...}}."""
    return _load(str(path or GLOSSARY_FILE), (path or GLOSSARY_FILE).stat().st_mtime)


@lru_cache(maxsize=4)
def _load(path: str, _mtime: float) -> dict:  # o mtime na chave recarrega o arquivo quando ele muda
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    terms = data.get("termos", [])
    return {"categorias": data.get("categorias", []), "termos": terms, "por_id": {t["id"]: t for t in terms}}


def placeholders(text: str | None) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(text or "") if name}


def validate(data: dict) -> list[str]:
    """Problemas encontrados no glossario.json (lista vazia = tudo certo)."""
    problems, ids = [], [t.get("id") for t in data["termos"]]
    if len(ids) != len(set(ids)):
        problems.append("ids repetidos")
    for t in data["termos"]:
        tid = t.get("id", "?")
        problems += [f"{tid}: falta '{k}'" for k in REQUIRED if not t.get(k) and k != "apelidos"]
        if not (t.get("exemplo") or t.get("exemplo_fixo")):
            problems.append(f"{tid}: falta 'exemplo' ou 'exemplo_fixo'")
        if t.get("categoria") not in data["categorias"]:
            problems.append(f"{tid}: categoria desconhecida '{t.get('categoria')}'")
        problems += [f"{tid}: relacionado inexistente '{r}'" for r in t.get("relacionados", []) if r not in ids]
        problems += [f"{tid}: campo desconhecido '{{{k}}}'" for k in placeholders(t.get("exemplo")) - KNOWN_KEYS]
    return problems


# --- busca -----------------------------------------------------------------------------------------------------------
def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", text.lower()).strip()


def search(data: dict, query: str | None) -> list[dict]:
    """Termos que contêm a busca no nome, apelidos ou definição (sem diferenciar acentos e maiúsculas).

    Termos cujo nome ou apelido bate vêm antes dos que só batem na definição.
    """
    q = _plain(query or "")
    if not q:
        return list(data["termos"])
    strong, weak = [], []
    for t in data["termos"]:
        names = " | ".join([t["nome"], t["curto"], *t.get("apelidos", [])])
        if q in _plain(names):
            strong.append(t)
        elif q in _plain(t["definicao"]) or q in _plain(t.get("categoria", "")):
            weak.append(t)
    return strong + weak


# --- exemplos ao vivo ------------------------------------------------------------------------------------------------
class _Values(dict):
    def __missing__(self, key):  # campo sem valor vira N/D (nunca quebra a frase)
        return fmt.ND


def fill(template: str | None, values: dict) -> str:
    return (template or "").format_map(_Values({k: v for k, v in values.items() if v not in (None, "")}))


def _nd(text: str) -> str | None:
    return None if text in (fmt.NA, fmt.ND) else text


def _try(fn):
    try:
        return fn()
    except Exception:  # um campo com problema não derruba o glossário
        return None


def live_values(snap, collected: dict | None = None, rates: dict | None = None) -> dict:
    """Números do ticker atual para os exemplos (texto já formatado; ausente = não incluído → "N/D")."""
    collected, rates = collected or {}, rates or {}
    i = snap.info
    cur = snap.currency or ""
    price = snap.price
    v: dict[str, str | None] = {"ticker": snap.symbol, "empresa": snap.name, "moeda": cur}
    money = lambda x: _nd(fmt.money(x, cur))  # noqa: E731
    v["preco"] = _nd(f"{cur} {fmt.number(price)}") if is_num(price) else None
    v["preco_95"] = _nd(f"{cur} {fmt.number(price * 0.95)}") if is_num(price) else None

    shares, mcap = num(i.get("sharesOutstanding")), num(i.get("marketCap"))
    revenue = snap.to_quote_ccy(num(i.get("totalRevenue")))
    debt, cash = snap.to_quote_ccy(num(i.get("totalDebt"))), snap.to_quote_ccy(num(i.get("totalCash")))
    ebitda = snap.to_quote_ccy(num(i.get("ebitda")))
    ev = mcap + debt - cash if None not in (mcap, debt, cash) else None
    v.update({
        "lpa": _nd(fmt.number(i.get("trailingEps"))), "pl": _nd(fmt.number(i.get("trailingPE"), 1)),
        "vpa": _nd(fmt.number(i.get("bookValue"))), "pvp": _nd(fmt.number(i.get("priceToBook"), 1)),
        "market_cap": money(mcap), "acoes_total": _nd(fmt.money(shares)), "receita_ttm": money(revenue),
        "ps": _nd(fmt.mult(safe_div(mcap, revenue))), "ev": money(ev), "ebitda": money(ebitda),
        "margem_ebitda": _nd(fmt.pct(i.get("ebitdaMargins"))),
        "ev_ebitda": _nd(fmt.mult(safe_div(ev, ebitda))) if is_num(ebitda) and ebitda > 0 else None,
        "peg": _nd(fmt.number(i.get("trailingPegRatio") or i.get("pegRatio"))),
        "divida_total": money(debt), "caixa": money(cash),
        "divida_liquida": money(debt - cash) if None not in (debt, cash) else None,
        "pl_forward": _nd(fmt.number(i.get("forwardPE"), 1)), "beta": _nd(fmt.number(i.get("beta"))),
        "roe": _nd(fmt.pct(i.get("returnOnEquity"))), "yoy_receita": _nd(fmt.signed_pct(i.get("revenueGrowth"))),
    })
    if is_num(debt) and is_num(cash) and is_num(ebitda) and ebitda > 0:
        ratio = (debt - cash) / ebitda
        v["div_ebitda"] = "caixa líquido (negativo)" if ratio < 0 else fmt.mult(ratio)
    if is_num(i.get("beta")):
        v["beta_queda"] = fmt.pct(0.10 * float(i["beta"]))
    for name, key in (("margem_bruta", "grossMargins"), ("margem_operacional", "operatingMargins"),
                      ("margem_liquida", "profitMargins")):
        margin = num(i.get(key))
        if name == "margem_bruta":
            margin = safe_div(num(i.get("grossProfits")), num(i.get("totalRevenue"))) or margin
        v[name] = _nd(fmt.pct(margin))
        v[f"{name}_100"] = _nd(fmt.number(margin * 100, 1)) if is_num(margin) else None
    rate = num(i.get("dividendRate"))
    if is_num(rate) and is_num(price) and price > 0:
        v["dividendo_anual"] = f"{cur} {fmt.number(rate)}"
        v["dy"] = fmt.pct(rate / price, 2)
    elif rate is None and is_num(price):
        v["dy"] = "0% (o Yahoo não registra dividendos para este ativo)"

    est = snap.earnings_estimate
    if est is not None and "+1y" in getattr(est, "index", []):
        v["lpa_forward"] = _nd(fmt.number(num(est.at["+1y", "avg"])))
        if "numberOfAnalysts" in est.columns:
            v["analistas"] = _nd(fmt.number(num(est.at["+1y", "numberOfAnalysts"]), 0))

    _price_stats(snap, v)
    _fundamental_values(snap, v)
    _collected_values(collected, v, cur)
    _bdr(snap, v)
    v.update({k: val for k, val in rates.items() if val})
    return {k: val for k, val in v.items() if val is not None}


def _price_stats(snap, v: dict) -> None:
    close = snap.long_history
    if close is None or len(close) < 30:
        return
    returns = close.pct_change().dropna().iloc[-252:]
    vol = _try(lambda: float(returns.std() * math.sqrt(252)))
    v["volatilidade"] = fmt.pct(vol) if is_num(vol) else None
    dd = _try(lambda: drawdown_from_high(close))
    if dd and dd.get("queda") is not None:
        v["drawdown"] = fmt.signed_pct(dd["queda"])
        v["maxima_52s"] = fmt.number(dd.get("maxima"))
        v["data_maxima"] = fmt.date(dd.get("data_maxima"), with_time=False)
    last_rsi = _try(lambda: rsi(close).dropna().iloc[-1])
    v["rsi"] = fmt.number(last_rsi, 0) if is_num(last_rsi) else None
    for window in (50, 200):
        ma = _try(lambda w=window: sma(close, w).dropna().iloc[-1])
        v[f"mm{window}"] = fmt.number(ma) if is_num(ma) else None


def _fundamental_values(snap, v: dict) -> None:
    f = fundamentals
    roic = _try(lambda: f.roic_history(snap.income_annual, snap.balance_annual)) or []
    last = next((r for r in reversed(roic) if r.get("roic") is not None), None)
    if last:
        v.update({"roic": fmt.pct(last["roic"]), "roic_ano": fmt.date(last["ano_fiscal"], with_time=False),
                  "nopat": fmt.money(last["nopat"], snap.info.get("financialCurrency") or ""),
                  "capital_investido": fmt.money(last["capital_investido"],
                                                 snap.info.get("financialCurrency") or "")})
    conv = _try(lambda: f.fcf_conversion(snap.income_annual, snap.cashflow_annual)) or {}
    v["conversao"] = _nd(fmt.pct(conv.get("media")))
    v["conversao_ultimo"] = _nd(fmt.pct(conv.get("ultimo")))
    sh = _try(lambda: f.share_change(snap.balance_annual, snap.splits)) or {}
    if sh.get("variacao") is not None:
        v.update({"acoes_var": fmt.signed_pct(sh["variacao"]), "acoes_de": fmt.date(sh["de"], with_time=False),
                  "acoes_ate": fmt.date(sh["ate"], with_time=False)})
    growth = _try(lambda: f.growth_history(snap.income_annual, snap.cashflow_annual)) or {}
    rev = growth.get("receita") or {}
    if rev.get("cagr") is not None:
        v["cagr_receita"] = fmt.signed_pct(rev["cagr"])
        v["cagr_anos"] = str(rev.get("anos"))


def _collected_values(collected: dict, v: dict, cur: str) -> None:
    """Números que as outras abas já calcularam (mesmas fórmulas do app)."""
    val = (collected.get("valuation") or {})
    row = (val.get("linhas") or [{}])[0]
    if row:
        v["fcf_ttm"] = _nd(fmt.money(row.get("fcf_ttm"), cur))
        v["pfcf"] = _nd(fmt.mult(row.get("p_fcf")))
        v["ps_valuation"] = _nd(fmt.mult(row.get("ps_ttm")))
        v["cresc_receita_pct"] = _nd(fmt.pct_value(row.get("cresc_receita")))
        v["score"] = _nd(fmt.score(row.get("score")))
    dcf = (val.get("dcf") or {})
    res = dcf.get("resultado") or dcf.get("padrao") or {}
    if res:
        v["dcf_g"] = _nd(fmt.pct(res.get("crescimento")))
        v["dcf_desconto"] = _nd(fmt.pct(res.get("desconto")))
        v["dcf_perpetuidade"] = _nd(fmt.pct(res.get("perpetuidade")))
    flags = (collected.get("red_flags") or {}).get("verificacoes") or []
    gap = next((c for c in flags if c.get("chave") == "gap_gaap"), None)
    rows = sorted((gap or {}).get("detalhes") or [], key=lambda r: str(r.get("trimestre")))
    if rows:
        v["gaap_trimestre"] = fmt.date(rows[-1].get("trimestre"), with_time=False)
        v["eps_gaap"] = _nd(fmt.number(rows[-1].get("eps_gaap")))
        v["eps_ajustado"] = _nd(fmt.number(rows[-1].get("eps_ajustado")))


def _bdr(snap, v: dict) -> None:
    if snap.bdr_quote:
        q = snap.bdr_quote
        v["bdr_info"] = (f"Você está vendo **{snap.input_symbol}**, BDR de {snap.symbol} ({snap.name}), cotado a "
                         f"{q.get('currency') or ''} {fmt.number(q.get('currentPrice') or q.get('regularMarketPrice'))}"
                         " na B3. Os fundamentos do app vêm da empresa americana.")
    else:
        v["bdr_info"] = (f"{snap.symbol} não é um BDR. Exemplo: **NVDC34** é o BDR da NVIDIA na B3; digite-o na busca "
                         "para ver o preço em reais e os fundamentos da NVIDIA.")


def rates_from(cdi_records: list[dict] | None, selic_records: list[dict] | None, usdbrl: pd.Series | None) -> dict:
    """Campos de CDI, Selic e câmbio a partir das respostas do Banco Central e da série USDBRL=X."""
    def number(text) -> float | None:  # o Banco Central manda os números como texto
        try:
            return float(str(text).replace(",", "."))
        except (TypeError, ValueError):
            return None

    out = {}
    if cdi_records:
        last = cdi_records[-1]
        daily = number(last.get("valor"))
        if is_num(daily):
            out.update({"cdi_dia": fmt.number(daily, 6).rstrip("0").rstrip(",") + "%",
                        "cdi_aa": fmt.pct((1 + daily / 100) ** 252 - 1, 2), "cdi_data": last.get("data")})
    if selic_records:
        last = selic_records[-1]
        selic = number(last.get("valor"))
        if is_num(selic):
            out.update({"selic": fmt.pct_value(selic, 2), "selic_data": last.get("data")})
    if usdbrl is not None and len(usdbrl):
        out.update({"cambio": fmt.number(float(usdbrl.iloc[-1]), 4),
                    "cambio_data": fmt.date(usdbrl.index[-1], with_time=False)})
    return out


# --- rótulo da tela → termo ------------------------------------------------------------------------------------------
_W = r"(?<![\w/])"   # início de palavra (P/L não pode casar dentro de "EV/EBITDA" etc.)
_E = r"(?![\w/])"
LABEL_RULES = [  # ordem importa: o mais específico primeiro
    (r"d[ií]vida l[ií]quida\s*[÷/]\s*ebitda", "divida_ebitda"),
    (r"ev\s*/\s*ebitda", "ev_ebitda"), (rf"{_W}p\s*/\s*fcf{_E}", "pfcf"), (rf"{_W}p\s*/\s*vp{_E}", "pvp"),
    (rf"{_W}p\s*/\s*s{_E}", "ps"), (rf"{_W}p\s*/\s*l{_E}", "pl"), (rf"{_W}peg{_E}", "peg"),
    (r"score", "score"), (r"revis[õo]es do (eps|consenso)", "consenso"), (r"consenso", "consenso"),
    (r"margem bruta", "margem_bruta"), (r"margem operacional", "margem_operacional"),
    (r"margem l[ií]quida", "margem_liquida"), (rf"{_W}roic{_E}", "roic"), (rf"{_W}roe{_E}", "roe"),
    (r"convers[ãa]o de caixa|fcf\s*÷\s*lucro", "conversao_caixa"), (r"gaap", "gaap_ajustado"),
    (rf"{_W}fcf{_E}|fluxo de caixa livre", "fcf"), (rf"{_W}ebitda{_E}", "ebitda"),
    (r"d[ií]vida l[ií]quida", "divida_ebitda"),
    (r"n[º°o]\.? de a[çc][õo]es", "diluicao"), (r"valor de mercado|market cap", "market_cap"),
    (r"dividend", "dividend_yield"), (r"volatilidade", "volatilidade"),
    (r"m[áa]x\.? 52|m[áa]xima de 52|dist[âa]ncia da m[áa]xima|drawdown|pior queda", "drawdown"),
    (rf"{_W}beta{_E}", "beta"), (rf"{_W}rsi{_E}", "rsi"), (r"m[ée]dias? (m[óo]ve|de 50|50)", "medias_moveis"),
    (rf"{_W}dcf{_E}|taxa de desconto|perpetuidade", "dcf"), (rf"{_W}cdi{_E}", "cdi"), (r"c[âa]mbio", "cambio"),
    (rf"{_W}cagr{_E}|{_W}yoy{_E}|cresc\.|crescimento da receita", "cagr_yoy"),
    (rf"{_W}ttm{_E}", "ttm"), (rf"{_W}(lpa|eps){_E}", "lpa"),
]
_COMPILED = [(re.compile(p, re.IGNORECASE), tid) for p, tid in LABEL_RULES]


def term_for(label: str | None) -> str | None:
    """Id do termo do glossário que explica um rótulo da tela (ou None)."""
    if not label:
        return None
    for pattern, tid in _COMPILED:
        if pattern.search(label):
            return tid
    return None
