"""Cache das respostas da IA em ai_cache.json: o mesmo pedido no mesmo dia não gera custo de novo.

Chave = tipo (resumo, tese) + ticker + data de hoje + hash do texto do pedido. Entradas com mais de
KEEP_DAYS dias são apagadas a cada gravação.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
from pathlib import Path

CACHE_FILE = Path(__file__).resolve().parent.parent / "ai_cache.json"
KEEP_DAYS = 7


def make_key(kind: str, ticker: str, text: str = "", day: dt.date | None = None) -> str:
    day = day or dt.date.today()
    digest = hashlib.sha256(text.strip().encode("utf-8")).hexdigest()[:12]
    return f"{kind}|{ticker}|{day.isoformat()}|{digest}"


def _load(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        with path.open(encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}  # arquivo corrompido: começa de novo, sem derrubar o app
    return data if isinstance(data, dict) else {}


def get(key: str, path: Path | None = None) -> dict | None:
    return _load(path or CACHE_FILE).get(key)


def find_any_day(kind: str, ticker: str, text: str = "", path: Path | None = None) -> dict | None:
    """Uma entrada do mesmo pedido gravada em qualquer dia (para o que não muda, como traduções)."""
    head, digest = f"{kind}|{ticker}|", make_key(kind, ticker, text).rsplit("|", 1)[1]
    hits = [(k, v) for k, v in _load(path or CACHE_FILE).items() if k.startswith(head) and k.endswith("|" + digest)]
    return max(hits)[1] if hits else None


def put(key: str, entry: dict, path: Path | None = None, today: dt.date | None = None) -> None:
    path = path or CACHE_FILE
    today = today or dt.date.today()
    data = _load(path)
    data[key] = entry
    cutoff = (today - dt.timedelta(days=KEEP_DAYS)).isoformat()
    data = {k: v for k, v in data.items() if len(k.split("|")) >= 3 and k.split("|")[2] >= cutoff}
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
