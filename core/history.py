"""Histórico de análises salvo em dados.json (lista de entradas, a mais nova no fim)."""
from __future__ import annotations

import datetime as dt
import json
import math
import numbers
import os
import uuid
from pathlib import Path

DATA_FILE = Path(__file__).resolve().parent.parent / "dados.json"


def _jsonable(value):
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, numbers.Integral):
        return int(value)
    if isinstance(value, numbers.Real):
        return float(value) if math.isfinite(float(value)) else None  # NaN vira null, nunca um número
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    return str(value)


def load(path: Path | None = None) -> list[dict]:
    path = path or DATA_FILE
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as f:
        data = json.load(f)
    return data.get("entradas", []) if isinstance(data, dict) else data


def save_entry(ticker: str, symbol: str, analyses: dict, path: Path | None = None) -> dict:
    """analyses = {chave: {"titulo": ..., "pares": [...], "resultado": {...}}}."""
    path = path or DATA_FILE
    entry = {
        "id": uuid.uuid4().hex[:8],
        "salvo_em": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "origem": "app",
        "ticker": ticker,
        "ativo_fundamentos": symbol,
        "analises": _jsonable(analyses),
    }
    entries = load(path) + [entry]
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump({"versao": 1, "entradas": entries}, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)  # escrita atômica: o arquivo nunca fica pela metade
    return entry
