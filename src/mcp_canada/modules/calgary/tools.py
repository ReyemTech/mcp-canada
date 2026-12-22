"""Calgary module tools — @tool functions for the MCP server.

All tools use standalone @tool from fastmcp.tools (NEVER @mcp.tool).
All tools include lang: Literal["en", "fr"] = "en" parameter.
All tools return make_response() on success; @upstream_guard turns failures
into error envelopes (InvalidInput -> INVALID_INPUT).
All tools use the "calgary_" prefix.

Discovery tools (this module's entire scope):
  calgary_search_datasets, calgary_get_dataset_details, calgary_query_dataset,
  calgary_list_organizations, calgary_list_categories
"""

from __future__ import annotations

from typing import Literal

from fastmcp.tools import tool

from mcp_canada.shared.envelope import make_response, upstream_guard

from . import client as _client
from .constants import BASE_URL, CATALOG_URL

_API_NAME = "calgary-socrata"


@tool
@upstream_guard(_API_NAME)
async def calgary_search_datasets(
    query: str = "",
    limit: int = 10,
    offset: int = 0,
    lang: Literal["en", "fr"] = "en",
) -> dict:
    """Search the City of Calgary open data catalogue on data.calgary.ca (Socrata).

    Use for: searching Calgary's open data portal; discovering datasets by keyword; browsing the Calgary Socrata catalogue; finding municipal government data; paginating through dataset results.
    Keywords: calgary open data catalogue search datasets socrata soda portal browse discover inventory find municipal government data alberta city

    limit must be 1-1000 and offset 0 or more; other values return INVALID_INPUT.
    """
    data, cached = await _client.fetch_search_datasets(query=query, limit=limit, offset=offset)
    return make_response(
        {
            "results": data.get("results", []),
            "total": data.get("total", 0),
            "offset": offset,
            "limit": limit,
        },
        api_name=_API_NAME,
        api_url=CATALOG_URL,
        cached=cached,
        lang=lang,
    )


@tool
@upstream_guard(_API_NAME)
async def calgary_get_dataset_details(
    dataset_id: str,
    lang: Literal["en", "fr"] = "en",
) -> dict:
    """Get schema and metadata for a specific Calgary dataset by its 4x4 dataset ID.

    Use for: inspecting a Calgary dataset schema; finding column names and types; getting attribution, license, and publication date for a specific dataset.
    Keywords: calgary dataset details schema columns metadata views attribution license socrata dataset info fields inspect alberta city
    """
    data, cached = await _client.fetch_dataset_details(dataset_id=dataset_id)
    return make_response(
        data,
        api_name=_API_NAME,
        api_url=f"{BASE_URL}/api/views/{dataset_id}.json",
        cached=cached,
        lang=lang,
    )


@tool
@upstream_guard(_API_NAME)
async def calgary_query_dataset(
    dataset_id: str,
    where: str | None = None,
    select: str | None = None,
    order: str | None = None,
    limit: int = 1000,
    offset: int = 0,
    q: str | None = None,
    group: str | None = None,
    include_geometry: bool = False,
    lang: Literal["en", "fr"] = "en",
) -> dict:
    """Run a SoQL query against any Calgary Socrata dataset via /resource/{id}.json.

    Use for: querying any Calgary dataset with filters; running SoQL against Calgary open data; getting specific rows from a municipal dataset; aggregating Calgary data by field.
    Keywords: calgary query dataset soql where select order limit offset filter socrata resource sql data rows fetch alberta city

    Note: geometry values (the_geom and other GeoJSON columns) are dropped from rows
    unless include_geometry=True, even when select names them. limit must be at
    least 1 and offset 0 or more; other values return INVALID_INPUT.
    Example: dataset_id='35ra-9556', select="incident_description,start_dt,description", limit=100
    """
    data, cached = await _client.fetch_query_dataset(
        dataset_id=dataset_id,
        where=where,
        select=select,
        order=order,
        limit=limit,
        offset=offset,
        q=q,
        group=group,
        include_geometry=include_geometry,
    )
    return make_response(
        data,
        api_name=_API_NAME,
        api_url=f"{BASE_URL}/resource/{dataset_id}.json",
        cached=cached,
        lang=lang,
    )


@tool
@upstream_guard(_API_NAME)
async def calgary_list_organizations(
    lang: Literal["en", "fr"] = "en",
) -> dict:
    """List City of Calgary departments and publishers on data.calgary.ca.

    Use for: discovering which Calgary departments publish open data; finding organization names for Calgary's Socrata portal; browsing data publishers by dataset count.
    Keywords: calgary organizations publishers departments attributions municipal agencies data owners socrata portal list browse alberta city

    Returns two lists over every catalog dataset: departments (Department metadata,
    which not every dataset or portal sets) and publishers (the attribution field).
    datasets_counted vs catalog_total shows coverage.
    """
    data, cached = await _client.fetch_organizations()
    return make_response(
        data,
        api_name=_API_NAME,
        api_url=CATALOG_URL,
        cached=cached,
        lang=lang,
    )


@tool
@upstream_guard(_API_NAME)
async def calgary_list_categories(
    lang: Literal["en", "fr"] = "en",
) -> dict:
    """List Calgary data categories from the data.calgary.ca Socrata catalogue.

    Use for: discovering all topic categories in Calgary's open data portal; finding categories like Transportation/Transit, Environment, Business and Economic Activity; browsing Calgary dataset subjects.
    Keywords: calgary categories topics domains classification transportation environment business government socrata catalogue browse subjects alberta city

    Note: aggregates classification.domain_category client-side across every catalog
    page (datasets_counted vs catalog_total shows coverage) rather than relying on the categories= API parameter, which is unverified
    on this portal and confirmed broken on the sibling Nova Scotia Socrata portal.
    """
    data, cached = await _client.fetch_categories()
    return make_response(
        data,
        api_name=_API_NAME,
        api_url=CATALOG_URL,
        cached=cached,
        lang=lang,
    )
