"""Busca pública opcional em um servidor compatível com a API JSON do SearXNG."""

import json
import os
import time
from dataclasses import dataclass

import httpx

from . import public_pages

MAX_HITS = 5


@dataclass(frozen=True)
class Hit:
    url: str
    title: str
    snippet: str
    published_at: str


def endpoint() -> httpx.URL | None:
    raw = os.getenv('DOT_WEB_SEARCH_URL', '').strip()
    if not raw:
        return None
    try:
        url = public_pages.url_for_read(raw)
    except public_pages.PageError:
        return None
    return url if url.scheme == 'https' else None


def search(url: httpx.URL, query: str) -> list[Hit]:
    query = ' '.join(query.split())[:500]
    if not query:
        raise public_pages.PageError('Informe o assunto da pesquisa.')
    with httpx.Client(timeout=public_pages.TIMEOUT, trust_env=False) as client:
        _, media, body = public_pages.fetch(
            client, url.copy_merge_params({'q': query, 'format': 'json'}),
            time.monotonic() + public_pages.TIMEOUT,
        )
    if media != 'application/json':
        raise public_pages.PageError('A busca configurada precisa oferecer resultados em JSON.')
    try:
        data = json.loads(body)
    except ValueError:
        raise public_pages.PageError('A busca devolveu dados inválidos.') from None
    results = data.get('results') if isinstance(data, dict) else None
    hits: dict[str, Hit] = {}
    if isinstance(results, list):
        for item in results[:30]:
            if not isinstance(item, dict) or not isinstance(item.get('url'), str):
                continue
            try:
                link = public_pages.url_for_read(item['url'])
            except public_pages.PageError:
                continue
            title = public_pages.shorten(str(item.get('title') or ''), 180)
            snippet = public_pages.shorten(str(item.get('content') or ''), 700)
            published = public_pages.shorten(str(item.get('publishedDate') or ''), 40)
            if (title or snippet) and str(link) not in hits:
                hits[str(link)] = Hit(str(link), title, snippet, published)
            if len(hits) == MAX_HITS:
                break
    if not hits:
        raise public_pages.PageError('A busca configurada não devolveu fontes públicas.')
    return list(hits.values())
