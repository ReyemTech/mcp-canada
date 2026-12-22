"""Edmonton module client — async functions returning (data, was_cached) tuples.

Discovery-only slice, mirroring data.novascotia.ca's Plan 02 client functions.
shared/socrata.py provides search_catalog, get_dataset_metadata, query_dataset.
cached_fetch + get_limiter live here (NOT inside shared/socrata.py).
"""

from __future__ import annotations

import json
import os
import re
from collections import Counter
from typing import Any

import httpx

from mcp_canada.shared import socrata
from mcp_canada.shared.cache import cached_fetch
from mcp_canada.shared.errors import InvalidInput, NotFound, UpstreamData
from mcp_canada.shared.rate_limiter import get_limiter

from .constants import (
    BASE_DOMAIN,
    CACHE_KEY_PREFIX,
    CACHE_TTL_META,
    CACHE_TTL_SEARCH,
    CATALOG_PAGE_SIZE,
    DEFAULT_PAGE_SIZE,
    EDMONTON_APP_TOKEN_ENV,
    RATE_GROUP,
    RATE_LIMIT,
)

# ---------------------------------------------------------------------------
# Module-level setup
# ---------------------------------------------------------------------------

# App token: read from environment at module import; passed to all socrata.* calls.
# Default is None (keyless). Set EDMONTON_APP_TOKEN env var for higher throttle limits.
APP_TOKEN: str | None = os.environ.get(EDMONTON_APP_TOKEN_ENV)

# Single shared rate limiter for all Edmonton SODA calls.
_limiter = get_limiter(RATE_GROUP, RATE_LIMIT)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _check_paging(limit: int, offset: int, max_limit: int | None = None) -> None:
    """Reject paging values the SODA helpers would silently change or drop."""
    if limit < 1 or (max_limit is not None and limit > max_limit):
        upper = f" and at most {max_limit}" if max_limit is not None else ""
        raise InvalidInput(f"limit must be at least 1{upper}; got {limit}.")
    if offset < 0:
        raise InvalidInput(f"offset must be 0 or more; got {offset}.")


def _catalog_page(raw: dict[str, Any]) -> tuple[list[dict[str, Any]], int]:
    """Validate the catalog response before using its results and total."""
    if not isinstance(raw, dict):
        raise UpstreamData("Socrata catalog response must be an object.")
    page = raw.get("results")
    total = raw.get("resultSetSize")
    if not isinstance(page, list) or not all(isinstance(row, dict) for row in page):
        raise UpstreamData("Socrata catalog response has invalid or missing results.")
    if not isinstance(total, int) or isinstance(total, bool) or total < 0:
        raise UpstreamData("Socrata catalog response has invalid or missing resultSetSize.")
    return page, total


def _check_dataset_id(dataset_id: str) -> None:
    """Validate the identifier before building a resource URL."""
    if not re.fullmatch(r"[a-zA-Z0-9]{4}-[a-zA-Z0-9]{4}", dataset_id):
        raise InvalidInput(f"Expected a 4x4 Socrata dataset ID; got {dataset_id!r}.")


def _is_geometry(value: Any) -> bool:
    """True for a GeoJSON geometry value, the shape SODA returns for the_geom."""
    return isinstance(value, dict) and "type" in value and "coordinates" in value


def _departments(result: dict[str, Any]) -> list[str]:
    """Return the dataset's departments from its Department metadata.

    Calgary stores the value as JSON array text ('[ "Operational Services" ]');
    a plain string is taken as one department.
    """
    for meta in (result.get("classification") or {}).get("domain_metadata") or []:
        if isinstance(meta, dict) and str(meta.get("key", "")).endswith("Department"):
            value = meta.get("value") or ""
            try:
                parsed = json.loads(value)
            except (json.JSONDecodeError, TypeError):
                parsed = value
            names = parsed if isinstance(parsed, list) else [parsed]
            return [str(n).strip() for n in names if str(n).strip()]
    return []


def _ranked(counts: Counter[str]) -> list[dict[str, Any]]:
    """Sort name counts by dataset count, then name."""
    return [
        {"name": name, "dataset_count": count}
        for name, count in sorted(counts.items(), key=lambda x: (-x[1], x[0]))
    ]


async def _fetch_full_catalog() -> tuple[list[dict[str, Any]], int]:
    """Page through every dataset in the catalog.

    Returns (results, catalog_total). Stops when the pages cover resultSetSize
    or a page comes back empty, so a shrinking catalog cannot loop forever.
    """
    results: list[dict[str, Any]] = []
    catalog_total = 0
    while True:
        await _limiter.acquire()
        raw = await socrata.search_catalog(
            BASE_DOMAIN,
            q="",
            limit=CATALOG_PAGE_SIZE,
            offset=len(results),
            only="datasets",
            app_token=APP_TOKEN,
        )
        page, catalog_total = _catalog_page(raw)
        results.extend(page)
        if not page or len(results) >= catalog_total:
            return results, catalog_total


# ---------------------------------------------------------------------------
# Discovery client functions
# ---------------------------------------------------------------------------


async def fetch_search_datasets(
    query: str = "",
    limit: int = 10,
    offset: int = 0,
) -> tuple[dict[str, Any], bool]:
    """Search the Edmonton Socrata catalog by keyword with pagination.

    Returns shaped results: {"results": [...], "total": int}.
    Raises InvalidInput unless 1 <= limit <= 1000 and offset >= 0.
    """
    _check_paging(limit, offset, max_limit=CATALOG_PAGE_SIZE)
    cache_key = f"{CACHE_KEY_PREFIX}catalog:search:{query}:{limit}:{offset}"

    async def fetcher() -> dict[str, Any]:
        await _limiter.acquire()
        raw = await socrata.search_catalog(
            BASE_DOMAIN,
            q=query,
            limit=limit,
            offset=offset,
            only="datasets",
            app_token=APP_TOKEN,
        )
        page, total = _catalog_page(raw)
        results = [socrata.shape_catalog_result(r) for r in page]
        return {"results": results, "total": total}

    return await cached_fetch(cache_key, CACHE_TTL_SEARCH, fetcher)


async def fetch_dataset_details(
    dataset_id: str,
) -> tuple[dict[str, Any], bool]:
    """Fetch /api/views/{id}.json metadata for a dataset.

    Returns {"details": flat_metadata_dict}.
    """
    _check_dataset_id(dataset_id)
    cache_key = f"{CACHE_KEY_PREFIX}metadata:{dataset_id}"

    async def fetcher() -> dict[str, Any]:
        await _limiter.acquire()
        try:
            flat = await socrata.get_dataset_metadata(
                BASE_DOMAIN,
                dataset_id,
                app_token=APP_TOKEN,
            )
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                raise NotFound(f"Dataset not found: {dataset_id}") from exc
            raise
        return {"details": flat}

    return await cached_fetch(cache_key, CACHE_TTL_META, fetcher)


async def fetch_query_dataset(
    dataset_id: str,
    where: str | None = None,
    select: str | None = None,
    order: str | None = None,
    limit: int = DEFAULT_PAGE_SIZE,
    offset: int = 0,
    q: str | None = None,
    group: str | None = None,
    include_geometry: bool = False,
) -> tuple[dict[str, Any], bool]:
    """Pass-through SoQL query for any Edmonton dataset.

    With include_geometry=False (default), GeoJSON geometry values such as
    the_geom are dropped from every row, whether or not select names them.
    With include_geometry=True, rows come back as Socrata returns them.
    Raises InvalidInput unless limit >= 1 and offset >= 0.
    """
    _check_dataset_id(dataset_id)
    _check_paging(limit, offset)
    cache_key = (
        f"{CACHE_KEY_PREFIX}query:{dataset_id}:{where}:{select}:"
        f"{order}:{limit}:{offset}:{q}:{group}:{include_geometry}"
    )

    async def fetcher() -> dict[str, Any]:
        await _limiter.acquire()
        try:
            rows = await socrata.query_dataset(
                BASE_DOMAIN,
                dataset_id,
                where=where,
                select=select,
                order=order,
                limit=limit,
                offset=offset,
                q=q,
                group=group,
                app_token=APP_TOKEN,
            )
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                raise NotFound(f"Dataset not found: {dataset_id}") from exc
            raise
        if not include_geometry:
            rows = [{k: v for k, v in row.items() if not _is_geometry(v)} for row in rows]
        return {"rows": rows, "count": len(rows), "truncated": len(rows) >= limit}

    return await cached_fetch(cache_key, CACHE_TTL_SEARCH, fetcher)


async def fetch_organizations() -> tuple[dict[str, Any], bool]:
    """List the departments and publishers on the Edmonton Socrata catalog.

    Counts every dataset in two labelled lists: departments from the Department
    metadata (when the portal sets it) and publishers from resource.attribution.
    owner.display_name is not used: it names the uploading account, not a
    department. Never uses a dedicated organizations endpoint — derives from
    catalog results (same approach as Nova Scotia).
    """
    cache_key = f"{CACHE_KEY_PREFIX}organizations"

    async def fetcher() -> dict[str, Any]:
        results, catalog_total = await _fetch_full_catalog()
        department_counts: Counter[str] = Counter()
        publisher_counts: Counter[str] = Counter()
        for result in results:
            department_counts.update(_departments(result))
            publisher = (result.get("resource") or {}).get("attribution")
            if publisher:
                publisher_counts[str(publisher)] += 1

        return {
            "departments": _ranked(department_counts),
            "publishers": _ranked(publisher_counts),
            "datasets_counted": len(results),
            "catalog_total": catalog_total,
        }

    return await cached_fetch(cache_key, CACHE_TTL_META, fetcher)


async def fetch_categories() -> tuple[dict[str, Any], bool]:
    """List domain categories from the Edmonton Socrata catalog.

    Pages through the whole catalog and aggregates classification.domain_category
    client-side, the same defensive approach Nova Scotia uses — the categories=
    catalog param is unreliable across Socrata portals (confirmed broken on
    data.novascotia.ca) and was never live-verified as working on Edmonton
    either, so it is never sent here.
    """
    cache_key = f"{CACHE_KEY_PREFIX}categories"

    async def fetcher() -> dict[str, Any]:
        results, catalog_total = await _fetch_full_catalog()
        category_counts: Counter[str] = Counter()
        for result in results:
            category = (result.get("classification") or {}).get("domain_category")
            if category:
                category_counts[str(category)] += 1

        return {
            "categories": [
                {"name": name, "count": count}
                for name, count in sorted(category_counts.items(), key=lambda x: (-x[1], x[0]))
            ],
            "datasets_counted": len(results),
            "catalog_total": catalog_total,
        }

    return await cached_fetch(cache_key, CACHE_TTL_META, fetcher)
