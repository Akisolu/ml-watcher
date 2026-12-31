from __future__ import annotations

import json
import logging
from typing import Any
import urllib.parse
import urllib.request

from .config import WatchConfig

LOG = logging.getLogger("ml_watcher.fetcher")


def fetch_mercadolibre_api(site_id: str, query: str, limit: int) -> list[dict[str, Any]]:
    params = urllib.parse.urlencode({"q": query, "limit": limit})
    url = f"https://api.mercadolibre.com/sites/{site_id}/search?{params}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "ml-watcher/1.0 (+https://github.com/tu-usuario/ml-watcher)",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    results = data.get("results", [])
    return results if isinstance(results, list) else []


def matches_filters(item: dict[str, Any], cfg: WatchConfig) -> bool:
    title = str(item.get("title", "")).lower()
    if cfg.required_keywords:
        if not any(kw.lower() in title for kw in cfg.required_keywords):
            return False
    if cfg.max_price is not None:
        price = item.get("price")
        if isinstance(price, (int, float)) and price > cfg.max_price:
            return False
    return True


def collect_candidates(cfg: WatchConfig) -> list[dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    errors: list[str] = []

    for query in cfg.queries:
        try:
            raw_items = fetch_mercadolibre_api(cfg.site_id, query, cfg.limit_per_query)
        except Exception as exc:
            msg = f"Consulta '{query}' falló: {exc}"
            LOG.warning(msg)
            errors.append(msg)
            continue

        for item in raw_items:
            item_id = item.get("id")
            if not item_id or not matches_filters(item, cfg):
                continue
            found[str(item_id)] = {
                "id": str(item_id),
                "title": item.get("title", ""),
                "price": item.get("price"),
                "currency": item.get("currency_id"),
                "condition": item.get("condition"),
                "permalink": item.get("permalink"),
                "query": query,
            }

    if errors and not found:
        raise RuntimeError("Todas las consultas fallaron: " + " | ".join(errors))
    return list(found.values())