"""Regras pessoais (rules.json): limites de posição, níveis de revisão e a tese de cada ativo."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path

from core import fmt
from core.metrics import is_num

RULES_FILE = Path(__file__).resolve().parent.parent / "rules.json"

DEFAULTS = {
    "max_posicao_pct": 20.0,          # máximo da carteira num único ativo
    "stop_revisao_pct": -25.0,        # queda desde o preço médio que pede revisão da tese
    "realizacao_revisao_pct": 50.0,   # alta desde o preço médio que pede revisão (rebalancear?)
    "posicoes": {},                   # {ticker: {"preco_medio", "pct_carteira", "tese", "data_compra"}}
}
EMPTY_POSITION = {"preco_medio": None, "pct_carteira": None, "tese": "", "data_compra": None}  # data: "AAAA-MM-DD"


def load(path: Path | None = None) -> dict:
    path = path or RULES_FILE
    rules = copy.deepcopy(DEFAULTS)
    if path.exists():
        with path.open(encoding="utf-8") as f:
            stored = json.load(f)
        rules.update({k: v for k, v in stored.items() if k in DEFAULTS})
    return rules


def save(rules: dict, path: Path | None = None) -> None:
    path = path or RULES_FILE
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(rules, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def position(rules: dict, ticker: str) -> dict:
    return {**EMPTY_POSITION, **rules.get("posicoes", {}).get(ticker, {})}


def evaluate(rules: dict, pos: dict, price) -> list[dict]:
    """Alertas das regras pessoais: [{status, titulo, mensagem}] (status: red, yellow, green, na)."""
    alerts = []
    share, limit = pos.get("pct_carteira"), rules.get("max_posicao_pct")
    if is_num(share) and is_num(limit):
        if share > limit:
            alerts.append({"status": "red", "titulo": "Tamanho da posição",
                           "mensagem": f"A posição é {fmt.pct_value(share)} da carteira, acima do seu limite de "
                                       f"{fmt.pct_value(limit)}. Considere reduzir para respeitar sua regra."})
        else:
            alerts.append({"status": "green", "titulo": "Tamanho da posição",
                           "mensagem": f"{fmt.pct_value(share)} da carteira, dentro do limite de "
                                       f"{fmt.pct_value(limit)}."})
    else:
        alerts.append({"status": "na", "titulo": "Tamanho da posição",
                       "mensagem": "Informe o % da carteira neste ativo para ativar o alerta."})

    avg = pos.get("preco_medio")
    stop, take = rules.get("stop_revisao_pct"), rules.get("realizacao_revisao_pct")
    if is_num(avg) and avg > 0 and is_num(price):
        change = price / avg - 1
        text = f"Preço atual {fmt.number(price)} vs. preço médio {fmt.number(avg)}: {fmt.signed_pct(change)}."
        if is_num(stop) and change * 100 <= stop:
            alerts.append({"status": "red", "titulo": "Nível de revisão (queda)",
                           "mensagem": f"{text} Atingiu seu nível de revisão de {fmt.pct_value(stop)}. "
                                       "Minha tese ainda vale?"})
        elif is_num(take) and change * 100 >= take:
            alerts.append({"status": "yellow", "titulo": "Nível de revisão (alta)",
                           "mensagem": f"{text} Atingiu seu nível de +{fmt.pct_value(take)}. "
                                       "Considere rebalancear."})
        else:
            alerts.append({"status": "green", "titulo": "Níveis de revisão",
                           "mensagem": f"{text} Entre os seus níveis ({fmt.pct_value(stop)} / "
                                       f"+{fmt.pct_value(take)})."})
    else:
        alerts.append({"status": "na", "titulo": "Níveis de revisão",
                       "mensagem": "Informe o preço médio para ativar os alertas de queda e alta."})
    return alerts
