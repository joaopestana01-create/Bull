"""Coleta de dados via yfinance (sem scraping), com cache em memória.

Cada endpoint do Yahoo é buscado sob demanda e protegido: se falhar, o valor vira
None (exibido como "N/A") e o erro fica registrado em `Snapshot.errors`.
"""
from __future__ import annotations

import time
from datetime import datetime
from functools import cached_property

import pandas as pd
import yfinance as yf

from core import bdr, fmt
from core.metrics import is_num, price_jumps

CACHE_TTL_SECONDS = 5 * 60
PRICE_JUMP_LIMIT = 0.10  # variação entre os dois últimos pontos de preço que dispara o alerta vermelho
_cache: dict[tuple[str, str | None], tuple[float, "Snapshot"]] = {}


class TickerNotFound(Exception):
    pass


class Snapshot:
    """Todos os dados de um ativo, coletados num mesmo momento (`fetched_at`)."""

    def __init__(self, input_symbol: str, underlying: str | None = None):
        self.input_symbol = input_symbol.strip().upper()
        self.fetched_at = datetime.now().astimezone()
        self.errors: list[str] = []
        self.bdr_quote: dict | None = None

        symbol = self.input_symbol
        if bdr.is_bdr(symbol):
            quote = self._safe("cotação do BDR", lambda: yf.Ticker(symbol).info) or {}
            self.bdr_quote = {k: quote.get(k) for k in
                              ("currentPrice", "regularMarketPrice", "currency", "longName", "regularMarketTime")}
            symbol = underlying or bdr.resolve(symbol, quote)
            if not symbol:
                raise TickerNotFound(
                    f"Não foi possível identificar o ativo-objeto do BDR {self.input_symbol}. "
                    "Informe-o no campo 'Ativo-objeto do BDR'.")
        self.symbol = symbol.strip().upper()
        self._ticker = yf.Ticker(self.symbol)
        if self.price is None:
            raise TickerNotFound(f"Ticker '{self.symbol}' não encontrado no Yahoo Finance (ou sem cotação).")

    def _safe(self, name: str, fn):
        try:
            value = fn()
        except Exception as e:  # o Yahoo falha de muitas formas; nenhuma deve derrubar o app
            self.errors.append(f"{name}: {type(e).__name__}: {e}")
            return None
        if isinstance(value, (pd.DataFrame, pd.Series)) and value.empty:
            return None
        if isinstance(value, dict) and not value:
            return None
        return value

    # --- endpoints do yfinance -------------------------------------------------
    @cached_property
    def info(self) -> dict:
        return self._safe("info", lambda: self._ticker.info) or {}

    @cached_property
    def q_income(self) -> pd.DataFrame | None:
        return self._safe("DRE trimestral", lambda: self._ticker.quarterly_income_stmt)

    @cached_property
    def q_cashflow(self) -> pd.DataFrame | None:
        return self._safe("fluxo de caixa trimestral", lambda: self._ticker.quarterly_cashflow)

    @cached_property
    def revenue_estimate(self) -> pd.DataFrame | None:
        return self._safe("estimativas de receita", lambda: self._ticker.revenue_estimate)

    @cached_property
    def earnings_estimate(self) -> pd.DataFrame | None:
        return self._safe("estimativas de EPS", lambda: self._ticker.earnings_estimate)

    @cached_property
    def eps_trend(self) -> pd.DataFrame | None:
        return self._safe("tendência do EPS", lambda: self._ticker.eps_trend)

    @cached_property
    def eps_revisions(self) -> pd.DataFrame | None:
        return self._safe("revisões do EPS", lambda: self._ticker.eps_revisions)

    @cached_property
    def earnings_history(self) -> pd.DataFrame | None:
        return self._safe("histórico de resultados", lambda: self._ticker.earnings_history)

    @cached_property
    def insider_transactions(self) -> pd.DataFrame | None:
        return self._safe("transações de insiders", lambda: self._ticker.insider_transactions)

    @cached_property
    def calendar(self) -> dict | None:
        return self._safe("calendário", lambda: self._ticker.calendar)

    @cached_property
    def price_targets(self) -> dict | None:
        return self._safe("preços-alvo", lambda: self._ticker.analyst_price_targets)

    @cached_property
    def income_annual(self) -> pd.DataFrame | None:
        return self._safe("DRE anual", lambda: self._ticker.income_stmt)

    @cached_property
    def balance_annual(self) -> pd.DataFrame | None:
        return self._safe("balanço anual", lambda: self._ticker.balance_sheet)

    @cached_property
    def cashflow_annual(self) -> pd.DataFrame | None:
        return self._safe("fluxo de caixa anual", lambda: self._ticker.cashflow)

    @cached_property
    def splits(self) -> pd.Series | None:
        return self._safe("desdobramentos", lambda: self._ticker.splits)

    @cached_property
    def long_history(self) -> pd.Series | None:
        """Fechamentos diários de ~7 anos, ajustados por desdobramentos e dividendos (5 anos de backtest + MM200)."""
        h = self._safe("histórico longo de preços", lambda: self._ticker.history(period="7y", auto_adjust=True))
        return h["Close"].dropna() if h is not None and "Close" in h.columns else None

    @cached_property
    def recent_closes(self) -> pd.Series | None:
        h = self._safe("histórico de preços", lambda: self._ticker.history(period="1mo", auto_adjust=False))
        return h["Close"].dropna() if h is not None and "Close" in h.columns else None

    @cached_property
    def news(self) -> list | None:
        def fetch():
            try:
                return self._ticker.get_news(count=30, tab="news")
            except TypeError:  # versões antigas do yfinance não aceitam count/tab
                return self._ticker.news
        return self._safe("notícias", fetch)

    @cached_property
    def price_check(self) -> dict:
        """Compara a cotação atual com os fechamentos anteriores (alerta > PRICE_JUMP_LIMIT)."""
        closes = self.recent_closes
        points = [(pd.Timestamp(ts).date().isoformat(), float(v)) for ts, v in closes.items()] if closes is not None else []
        if self.price is not None and self.price_time is not None:
            today = self.price_time.date().isoformat()
            if points and points[-1][0] == today:
                points[-1] = (today, self.price)  # pregão em andamento: usa a cotação mais recente
            elif not points or today > points[-1][0]:
                points.append((today, self.price))
        check = price_jumps(points[-8:], PRICE_JUMP_LIMIT)
        check["pontos"] = points[-8:]
        check["mensagem"] = None
        if check["alerta"]:
            last = check["ultima"]
            check["mensagem"] = (
                f"{self.symbol}: variação de {fmt.signed_pct(last['variacao'])} entre {fmt.date(last['de'])} "
                f"({fmt.number(last['preco_de'])}) e {fmt.date(last['para'])} ({fmt.number(last['preco_para'])}), "
                f"acima de {fmt.pct(PRICE_JUMP_LIMIT, 0)}. Verifique este preço em outra fonte.")
        return check

    # --- atalhos ---------------------------------------------------------------
    @property
    def name(self) -> str:
        return self.info.get("longName") or self.info.get("shortName") or self.symbol

    @property
    def price(self) -> float | None:
        v = self.info.get("currentPrice") or self.info.get("regularMarketPrice")
        return float(v) if is_num(v) else None

    @property
    def currency(self) -> str:
        return self.info.get("currency") or ""

    @property
    def price_time(self) -> datetime | None:
        ts = self.info.get("regularMarketTime")
        return datetime.fromtimestamp(ts).astimezone() if is_num(ts) else None

    @cached_property
    def fx_rate(self) -> float | None:
        """Multiplicador: moeda dos demonstrativos → moeda da cotação (1,0 quando são iguais)."""
        fin, cur = self.info.get("financialCurrency"), self.currency
        if not fin or not cur or fin == cur:
            return 1.0
        scale = 1.0
        if cur == "GBp":  # Londres cota em pence
            cur, scale = "GBP", 100.0
        if fin == cur:
            return scale
        rate = self._safe("câmbio", lambda: yf.Ticker(f"{fin}{cur}=X").fast_info.last_price)
        return rate * scale if is_num(rate) else None

    def to_quote_ccy(self, value) -> float | None:
        fx = self.fx_rate
        return float(value) * fx if is_num(value) and is_num(fx) else None

    def as_of(self) -> dict:
        """Data/hora dos dados, gravada em cada resultado de análise."""
        return {
            "coletado_em": self.fetched_at.isoformat(timespec="seconds"),
            "preco_em": self.price_time.isoformat(timespec="seconds") if self.price_time else None,
            "alerta_preco": self.price_check["mensagem"],
        }


def get_snapshot(symbol: str, underlying: str | None = None) -> Snapshot:
    key = (symbol.strip().upper(), (underlying or "").strip().upper() or None)
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_TTL_SECONDS:
        return hit[1]
    snap = Snapshot(*key)
    _cache[key] = (time.time(), snap)
    return snap


def clear_cache() -> None:
    _cache.clear()
    _strip_cache.clear()


def invalidate(symbols: list[str]) -> None:
    """Força nova coleta destes tickers na próxima consulta (botão Atualizar)."""
    wanted = {s.strip().upper() for s in symbols}
    for key in [k for k in _cache if k[0] in wanted]:
        _cache.pop(key, None)
    _strip_cache.clear()


# --- faixa de índices do topo (apenas exibição) ---------------------------------
MARKET_STRIP = [("^NDX", "Nasdaq 100"), ("^IXIC", "Nasdaq Composite"), ("^SOX", "Semicondutores (SOX)"),
                ("^GSPC", "S&P 500"), ("USDBRL=X", "Dólar em reais")]
STRIP_TTL_SECONDS = 5 * 60
_strip_cache: dict[str, tuple[float, list[dict], str]] = {}


def get_market_strip() -> tuple[list[dict], str]:
    """[{simbolo, nome, valor, variacao, serie, anterior}] + data/hora da coleta. Falhas viram None (N/A).

    `serie` = preços intradiários do último pregão (5 min) e `anterior` = fechamento anterior; servem só ao
    minigráfico da lista.
    """
    hit = _strip_cache.get("strip")
    if hit and time.time() - hit[0] < STRIP_TTL_SECONDS:
        return hit[1], hit[2]
    quotes = []
    for symbol, name in MARKET_STRIP:
        value = change = prev = series = None
        try:
            ticker = yf.Ticker(symbol)
            fi = ticker.fast_info
            last, prev = fi.last_price, fi.previous_close
            value = float(last) if is_num(last) else None
            prev = float(prev) if is_num(prev) and prev else None
            if value is not None and prev:
                change = value / prev - 1
            intraday = ticker.history(period="1d", interval="5m")
            if intraday is not None and "Close" in intraday.columns:
                series = [float(v) for v in intraday["Close"].dropna()] or None
        except Exception:
            pass
        quotes.append({"simbolo": symbol.replace("=X", ""), "nome": name, "valor": value, "variacao": change,
                       "serie": series, "anterior": prev})
    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    _strip_cache["strip"] = (time.time(), quotes, stamp)
    return quotes, stamp
