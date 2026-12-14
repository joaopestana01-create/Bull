"""Formatação em pt-BR. Qualquer valor ausente vira "N/A"."""
from __future__ import annotations

import datetime as dt

import pandas as pd

from core.metrics import is_num

NA = "N/A"
ND = "N/D"  # usado nas seções de fundamentos de longo prazo e da carteira


def nd(text: str) -> str:
    """Troca o "N/A" de um valor formatado por "N/D"."""
    return ND if text == NA else text


def _br(x: float, dec: int) -> str:
    return f"{x:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def number(x, dec: int = 2) -> str:
    return _br(float(x), dec) if is_num(x) else NA


def mult(x, dec: int = 1) -> str:
    return f"{_br(float(x), dec)}x" if is_num(x) else NA


def pct(ratio, dec: int = 1) -> str:
    """Formata uma razão (0,749) como porcentagem (74,9%)."""
    return f"{_br(float(ratio) * 100, dec)}%" if is_num(ratio) else NA


def pct_value(x, dec: int = 1) -> str:
    """Formata um número que já está em % (103,2)."""
    return f"{_br(float(x), dec)}%" if is_num(x) else NA


def signed_pct(ratio, dec: int = 1) -> str:
    if not is_num(ratio):
        return NA
    return ("+" if ratio > 0 else "") + pct(ratio, dec)


def score(x) -> str:
    return number(x, 3)


def money(x, currency: str = "", dec: int = 2) -> str:
    if not is_num(x):
        return NA
    x = float(x)
    sign, a = ("-" if x < 0 else ""), abs(x)
    for limit, suffix in ((1e12, " tri"), (1e9, " bi"), (1e6, " mi")):
        if a >= limit:
            return f"{sign}{currency} {_br(a / limit, dec)}{suffix}".strip()
    return f"{sign}{currency} {_br(a, dec)}".strip()


def ago(value, now: dt.datetime | None = None) -> str:
    """Tempo relativo em português: "há 5 min", "há 3 h", "há 1 dia". Acima de 30 dias, a data."""
    if value is None or value == "":
        return NA
    if isinstance(value, str):
        try:
            value = dt.datetime.fromisoformat(value)
        except ValueError:
            return value
    if isinstance(value, pd.Timestamp):
        value = value.to_pydatetime()
    if not isinstance(value, dt.datetime):
        return date(value)
    now = now or (dt.datetime.now(value.tzinfo) if value.tzinfo else dt.datetime.now())
    seconds = (now - value).total_seconds()
    if seconds < 60:
        return "agora"
    if seconds < 3600:
        return f"há {int(seconds // 60)} min"
    if seconds < 86400:
        return f"há {int(seconds // 3600)} h"
    days = int(seconds // 86400)
    if days <= 30:
        return f"há {days} dia" + ("s" if days > 1 else "")
    return date(value, with_time=False)


def date(value, with_time: bool = True) -> str:
    if value is None or value == "":
        return NA
    if isinstance(value, str):
        try:
            value = dt.datetime.fromisoformat(value)
        except ValueError:
            return value
    if isinstance(value, pd.Timestamp):
        value = value.to_pydatetime()
    if isinstance(value, dt.datetime):
        if with_time and (value.hour or value.minute):
            return value.strftime("%d/%m/%Y %H:%M")
        return value.strftime("%d/%m/%Y")
    if isinstance(value, dt.date):
        return value.strftime("%d/%m/%Y")
    return str(value)
