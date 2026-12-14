"""Manchetes do yfinance (.news) e classificação de governança por palavras-chave.

A classificação é um PROXY: indica manchetes que *mencionam* liderança, investigações ou regulação.
Sempre leia a notícia antes de concluir algo.
"""
from __future__ import annotations

import html
import re
from datetime import datetime

CATEGORIES: dict[str, list[str]] = {
    "Liderança": [
        r"ceo", r"cfo", r"chief executive", r"resign\w*", r"steps? down", r"stepping down", r"oust\w*",
        r"succession", r"successor", r"interim", r"chairman", r"fired",
        r"renúncia", r"renunci\w*", r"sucess\w*", r"presidente[- ]executivo",
    ],
    "Investigação / jurídico": [
        r"investigat\w*", r"probes?", r"probing", r"sec", r"doj", r"justice department", r"subpoena\w*",
        r"lawsuits?", r"sue[sd]?", r"class action", r"fraud\w*", r"accounting", r"restat\w*",
        r"whistleblower\w*", r"scandal\w*", r"testif\w*", r"hearings?", r"congress\w*", r"senat\w*",
        r"espionage", r"short[- ]sellers?", r"indict\w*",
        r"investiga\w*", r"cvm", r"fraude\w*", r"denúncia\w*", r"processos?", r"escândalo\w*",
    ],
    "Regulação": [
        r"export\w*", r"sanction\w*", r"bans?", r"banned", r"antitrust", r"regulat\w*", r"tariffs?",
        r"fined", r"fines", r"penalt\w*", r"licen[cs]\w*", r"ftc", r"shell compan\w*",
        r"regula\w*", r"multa\w*", r"cade", r"aneel", r"anatel", r"exporta\w*",
    ],
}
_PATTERNS = {cat: re.compile(r"\b(" + "|".join(words) + r")\b", re.IGNORECASE) for cat, words in CATEGORIES.items()}
_TAG_RE = re.compile(r"<[^>]+>")


def classify(text: str) -> dict[str, list[str]]:
    """{categoria: termos encontrados}; só as categorias com alguma ocorrência."""
    found = {}
    for cat, pattern in _PATTERNS.items():
        terms = sorted({m.group(0).lower() for m in pattern.finditer(text or "")})
        if terms:
            found[cat] = terms
    return found


def _clean(text: str) -> str:
    return " ".join(html.unescape(_TAG_RE.sub(" ", text or "")).split())


def _date(content: dict) -> str | None:
    raw = content.get("pubDate") or content.get("displayTime")
    if isinstance(raw, str):
        try:
            return datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone().isoformat(timespec="minutes")
        except ValueError:
            return None
    ts = content.get("providerPublishTime")
    if isinstance(ts, (int, float)):
        return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="minutes")
    return None


_LEGAL_SUFFIX = re.compile(
    r"[,.]?\s+(inc|incorporated|corp|corporation|co|company|ltd|limited|plc|holdings?|group|s\.?a|n\.?v|ag|se)\.?$",
    re.IGNORECASE)


def name_aliases(name: str) -> list[str]:
    """Formas do nome da empresa procuradas no título.

    'NVIDIA Corporation' → ['nvidia']; 'Advanced Micro Devices, Inc.' → ['advanced micro devices'];
    'Petróleo Brasileiro S.A. - Petrobras' → ['petróleo brasileiro', 'petrobras'].
    """
    aliases = []
    for part in (name or "").split(" - "):
        part = part.strip()
        while True:
            cleaned = _LEGAL_SUFFIX.sub("", part).strip()
            if cleaned == part:
                break
            part = cleaned
        if len(part) >= 3:
            aliases.append(part.lower())
    return aliases


def parse_items(raw: list | None, symbol: str, name: str) -> list[dict]:
    """Normaliza o formato do yfinance (antigo e novo), remove repetidas e marca relevância e governança.

    Relevante = o TÍTULO cita o ticker ou o nome da empresa. As tags de ticker do Yahoo não bastam:
    o feed marca o ativo em manchetes genéricas de mercado.
    """
    aliases = name_aliases(name)
    items, seen = [], set()
    for n in raw or []:
        if not isinstance(n, dict):
            continue
        c = n["content"] if isinstance(n.get("content"), dict) else n
        title = _clean(c.get("title") or "")
        if not title or title.lower() in seen:
            continue
        seen.add(title.lower())
        summary = _clean(c.get("summary") or c.get("description") or "")
        provider = c.get("provider")
        url = ((c.get("canonicalUrl") or {}).get("url") or (c.get("clickThroughUrl") or {}).get("url")
               or c.get("link"))
        title_l = title.lower()
        relevant = any(re.search(rf"\b{re.escape(term)}\b", title_l)
                       for term in [symbol.lower().split(".")[0], *aliases])
        items.append({
            "titulo": title,
            "resumo": summary[:400],
            "data": _date(c),
            "fonte": provider.get("displayName") if isinstance(provider, dict) else c.get("publisher"),
            "url": url,
            "relevante": relevant,
            "governanca": classify(f"{title} {summary}") if relevant else {},
        })
    return sorted(items, key=lambda i: i["data"] or "", reverse=True)
