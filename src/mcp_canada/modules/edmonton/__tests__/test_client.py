"""Unit tests for Edmonton module client.py.

TDD: written against the discovery-only client (search, details, query,
organizations, categories) mirroring nova_scotia's Plan 02 test shape.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import httpx
import pytest

from mcp_canada.shared.errors import InvalidInput, NotFound, UpstreamData

from .conftest import SAMPLE_CATALOG_RESPONSE

# The two fixture datasets as a complete, one-page catalog.
ONE_PAGE_CATALOG = {**SAMPLE_CATALOG_RESPONSE, "resultSetSize": 2}


class TestFetchSearchDatasets:
    """fetch_search_datasets returns shaped results with count."""

    @pytest.mark.asyncio
    async def test_returns_shaped_results_and_total(self) -> None:
        with patch("mcp_canada.modules.edmonton.client.socrata") as mock_socrata:
            mock_socrata.search_catalog = AsyncMock(return_value=SAMPLE_CATALOG_RESPONSE)
            mock_socrata.shape_catalog_result = lambda r: {
                "id": r["resource"]["id"],
                "name": r["resource"]["name"],
                "category": r["classification"]["domain_category"],
            }

            from mcp_canada.modules.edmonton.client import fetch_search_datasets

            data, was_cached = await fetch_search_datasets(query="permits", limit=10, offset=0)

            assert "results" in data
            assert "total" in data
            assert data["total"] == 1421
            assert len(data["results"]) == 2
            assert was_cached is False

    @pytest.mark.asyncio
    async def test_passes_app_token(self) -> None:
        with patch("mcp_canada.modules.edmonton.client.socrata") as mock_socrata:
            mock_socrata.search_catalog = AsyncMock(return_value=SAMPLE_CATALOG_RESPONSE)

            from mcp_canada.modules.edmonton.client import fetch_search_datasets

            await fetch_search_datasets()

            call_kwargs = mock_socrata.search_catalog.call_args[1]
            assert "app_token" in call_kwargs

    @pytest.mark.asyncio
    @pytest.mark.parametrize(("limit", "offset"), [(0, 0), (1001, 0), (10, -1)])
    async def test_rejects_out_of_range_paging(self, limit: int, offset: int) -> None:
        with patch("mcp_canada.modules.edmonton.client.socrata") as mock_socrata:
            mock_socrata.search_catalog = AsyncMock(return_value=SAMPLE_CATALOG_RESPONSE)

            from mcp_canada.modules.edmonton.client import fetch_search_datasets

            with pytest.raises(InvalidInput):
                await fetch_search_datasets(limit=limit, offset=offset)

            mock_socrata.search_catalog.assert_not_called()


class TestFetchDatasetDetails:
    """fetch_dataset_details returns metadata dict."""

    @pytest.mark.asyncio
    async def test_returns_details_with_columns(self) -> None:
        with patch("mcp_canada.modules.edmonton.client.socrata") as mock_socrata:
            mock_socrata.get_dataset_metadata = AsyncMock(
                return_value={
                    "id": "24uj-dj8v",
                    "name": "General Building Permits",
                    "category": "Urban Planning & Economy",
                    "description": "List of issued building permits.",
                    "columns": [
                        {"name": "Permit Date", "field_name": "permit_date", "data_type": "calendar_date", "description": ""},
                    ],
                    "attribution": "City of Edmonton",
                    "license_name": "Open Government Licence – Edmonton",
                    "publication_date": "2024-01-01T00:00:00.000Z",
                    "tags": ["permits", "building"],
                }
            )

            from mcp_canada.modules.edmonton.client import fetch_dataset_details

            data, was_cached = await fetch_dataset_details("24uj-dj8v")

            assert "details" in data
            details = data["details"]
            assert details["id"] == "24uj-dj8v"
            assert "columns" in details
            assert "attribution" in details
            assert "license_name" in details
            assert was_cached is False

    @pytest.mark.asyncio
    async def test_passes_dataset_id_and_app_token(self) -> None:
        flat_meta = {
            "id": "msh8-if28",
            "name": "Property Assessment Data",
            "columns": [],
            "attribution": "Assessment and Taxation",
            "license_name": "Open Government",
            "publication_date": None,
            "tags": [],
        }
        with patch("mcp_canada.modules.edmonton.client.socrata") as mock_socrata:
            mock_socrata.get_dataset_metadata = AsyncMock(return_value=flat_meta)

            from mcp_canada.modules.edmonton.client import fetch_dataset_details

            await fetch_dataset_details("msh8-if28")

            call_args = mock_socrata.get_dataset_metadata.call_args
            assert "msh8-if28" in call_args[0]
            assert "app_token" in call_args[1]


class TestFetchQueryDataset:
    """fetch_query_dataset passes SoQL params through to socrata.query_dataset."""

    @pytest.mark.asyncio
    async def test_returns_rows_count_and_truncated(self) -> None:
        with patch("mcp_canada.modules.edmonton.client.socrata") as mock_socrata:
            mock_socrata.query_dataset = AsyncMock(
                return_value=[{"status": "Issued", "job_description": "New single family dwelling"}]
            )

            from mcp_canada.modules.edmonton.client import fetch_query_dataset

            data, was_cached = await fetch_query_dataset(
                "24uj-dj8v", where="status='Issued'", limit=100
            )

            assert data["rows"] == [{"status": "Issued", "job_description": "New single family dwelling"}]
            assert data["count"] == 1
            assert data["truncated"] is False
            assert was_cached is False

    @pytest.mark.asyncio
    async def test_truncated_true_when_rows_hit_limit(self) -> None:
        with patch("mcp_canada.modules.edmonton.client.socrata") as mock_socrata:
            mock_socrata.query_dataset = AsyncMock(return_value=[{"a": 1}, {"a": 2}])

            from mcp_canada.modules.edmonton.client import fetch_query_dataset

            data, _ = await fetch_query_dataset("24uj-dj8v", limit=2)

            assert data["truncated"] is True

    @pytest.mark.asyncio
    async def test_passes_soql_params(self) -> None:
        with patch("mcp_canada.modules.edmonton.client.socrata") as mock_socrata:
            mock_socrata.query_dataset = AsyncMock(return_value=[])

            from mcp_canada.modules.edmonton.client import fetch_query_dataset

            await fetch_query_dataset(
                "24uj-dj8v",
                where="status='Issued'",
                select="status,job_description",
                order="permit_date DESC",
                q="dwelling",
                group=None,
            )

            call_kwargs = mock_socrata.query_dataset.call_args[1]
            assert call_kwargs["where"] == "status='Issued'"
            assert call_kwargs["select"] == "status,job_description"
            assert call_kwargs["order"] == "permit_date DESC"
            assert call_kwargs["q"] == "dwelling"


    @pytest.mark.asyncio
    async def test_drops_geometry_by_default(self) -> None:
        row = {"status": "Issued", "the_geom": {"type": "Point", "coordinates": [-113.5, 53.5]}}
        with patch("mcp_canada.modules.edmonton.client.socrata") as mock_socrata:
            mock_socrata.query_dataset = AsyncMock(return_value=[row])

            from mcp_canada.modules.edmonton.client import fetch_query_dataset

            data, _ = await fetch_query_dataset("abcd-1234", select="status,the_geom")

            assert data["rows"] == [{"status": "Issued"}]

    @pytest.mark.asyncio
    async def test_keeps_geometry_when_requested(self) -> None:
        row = {"status": "Issued", "the_geom": {"type": "Point", "coordinates": [-113.5, 53.5]}}
        with patch("mcp_canada.modules.edmonton.client.socrata") as mock_socrata:
            mock_socrata.query_dataset = AsyncMock(return_value=[row])

            from mcp_canada.modules.edmonton.client import fetch_query_dataset

            data, _ = await fetch_query_dataset("abcd-1234", include_geometry=True)

            assert data["rows"] == [row]

    @pytest.mark.asyncio
    @pytest.mark.parametrize(("limit", "offset"), [(0, 0), (10, -1)])
    async def test_rejects_out_of_range_paging(self, limit: int, offset: int) -> None:
        with patch("mcp_canada.modules.edmonton.client.socrata") as mock_socrata:
            mock_socrata.query_dataset = AsyncMock(return_value=[])

            from mcp_canada.modules.edmonton.client import fetch_query_dataset

            with pytest.raises(InvalidInput):
                await fetch_query_dataset("abcd-1234", limit=limit, offset=offset)

            mock_socrata.query_dataset.assert_not_called()


class TestFetchFullCatalog:
    """Organizations and categories count every page of the catalog."""

    @pytest.mark.asyncio
    async def test_pages_through_whole_catalog(self, monkeypatch: pytest.MonkeyPatch) -> None:
        first, second = SAMPLE_CATALOG_RESPONSE["results"]
        pages = [
            {"results": [first, second], "resultSetSize": 3},
            {"results": [first], "resultSetSize": 3},
        ]
        monkeypatch.setattr("mcp_canada.modules.edmonton.client.CATALOG_PAGE_SIZE", 2)
        with patch("mcp_canada.modules.edmonton.client.socrata") as mock_socrata:
            mock_socrata.search_catalog = AsyncMock(side_effect=pages)

            from mcp_canada.modules.edmonton.client import fetch_categories

            data, _ = await fetch_categories()

            offsets = [c.kwargs["offset"] for c in mock_socrata.search_catalog.call_args_list]
            assert offsets == [0, 2]
            assert data["datasets_counted"] == 3
            assert data["catalog_total"] == 3
            assert sum(c["count"] for c in data["categories"]) == 3

    @pytest.mark.asyncio
    async def test_stops_on_empty_page(self, monkeypatch: pytest.MonkeyPatch) -> None:
        pages = [
            {"results": SAMPLE_CATALOG_RESPONSE["results"], "resultSetSize": 5},
            {"results": [], "resultSetSize": 5},
        ]
        monkeypatch.setattr("mcp_canada.modules.edmonton.client.CATALOG_PAGE_SIZE", 2)
        with patch("mcp_canada.modules.edmonton.client.socrata") as mock_socrata:
            mock_socrata.search_catalog = AsyncMock(side_effect=pages)

            from mcp_canada.modules.edmonton.client import fetch_organizations

            data, _ = await fetch_organizations()

            assert mock_socrata.search_catalog.call_count == 2
            assert data["datasets_counted"] == 2
            assert data["catalog_total"] == 5


class TestFetchOrganizations:
    """fetch_organizations lists departments and publishers separately."""

    @pytest.mark.asyncio
    async def test_counts_departments_not_owner(self) -> None:
        with patch("mcp_canada.modules.edmonton.client.socrata") as mock_socrata:
            mock_socrata.search_catalog = AsyncMock(return_value=ONE_PAGE_CATALOG)

            from mcp_canada.modules.edmonton.client import fetch_organizations

            data, was_cached = await fetch_organizations()

            names = {d["name"] for d in data["departments"]}
            assert names == {"Urban Planning & Economy", "Assessment and Taxation"}
            assert was_cached is False

    @pytest.mark.asyncio
    async def test_parses_json_array_departments(self) -> None:
        result = dict(SAMPLE_CATALOG_RESPONSE["results"][0])
        result["classification"] = {
            **result["classification"],
            "domain_metadata": [
                {"key": "Data-Supplier_Department", "value": '[ "Operational Services", "Roads" ]'},
            ],
        }
        with patch("mcp_canada.modules.edmonton.client.socrata") as mock_socrata:
            mock_socrata.search_catalog = AsyncMock(
                return_value={"results": [result], "resultSetSize": 1}
            )

            from mcp_canada.modules.edmonton.client import fetch_organizations

            data, _ = await fetch_organizations()

            assert data["departments"] == [
                {"name": "Operational Services", "dataset_count": 1},
                {"name": "Roads", "dataset_count": 1},
            ]

    @pytest.mark.asyncio
    async def test_counts_publishers_from_attribution(self) -> None:
        first, second = SAMPLE_CATALOG_RESPONSE["results"]
        first = {**first, "resource": {**first["resource"], "attribution": "Statistics Canada"}}
        with patch("mcp_canada.modules.edmonton.client.socrata") as mock_socrata:
            mock_socrata.search_catalog = AsyncMock(
                return_value={"results": [first, second], "resultSetSize": 2}
            )

            from mcp_canada.modules.edmonton.client import fetch_organizations

            data, _ = await fetch_organizations()

            assert data["publishers"] == [{"name": "Statistics Canada", "dataset_count": 1}]


class TestFetchCategories:
    """fetch_categories aggregates domain_category client-side (never sends categories=)."""

    @pytest.mark.asyncio
    async def test_aggregates_categories_with_counts(self) -> None:
        with patch("mcp_canada.modules.edmonton.client.socrata") as mock_socrata:
            mock_socrata.search_catalog = AsyncMock(return_value=ONE_PAGE_CATALOG)

            from mcp_canada.modules.edmonton.client import fetch_categories

            data, was_cached = await fetch_categories()

            assert "categories" in data
            names = {c["name"] for c in data["categories"]}
            assert "Urban Planning & Economy" in names
            assert "City Administration" in names
            assert was_cached is False

    @pytest.mark.asyncio
    async def test_never_sends_categories_param(self) -> None:
        with patch("mcp_canada.modules.edmonton.client.socrata") as mock_socrata:
            mock_socrata.search_catalog = AsyncMock(return_value=ONE_PAGE_CATALOG)

            from mcp_canada.modules.edmonton.client import fetch_categories

            await fetch_categories()

            call_kwargs = mock_socrata.search_catalog.call_args[1]
            assert "categories" not in call_kwargs


class TestClassifiedErrors:
    """Reject malformed upstream payloads and distinguish missing records."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "raw",
        [
            {},
            {"results": []},
            {"resultSetSize": 0},
            {"results": {}, "resultSetSize": 0},
            {"results": [None], "resultSetSize": 1},
            {"results": [], "resultSetSize": "0"},
            {"results": [], "resultSetSize": True},
            {"results": [], "resultSetSize": -1},
            [],
        ],
    )
    async def test_malformed_search_payload(self, raw: object) -> None:
        from mcp_canada.modules.edmonton import client

        with patch.object(client.socrata, "search_catalog", AsyncMock(return_value=raw)):
            with pytest.raises(UpstreamData):
                await client.fetch_search_datasets()

    @pytest.mark.asyncio
    async def test_valid_empty_search(self) -> None:
        from mcp_canada.modules.edmonton import client

        raw = {"results": [], "resultSetSize": 0}
        with patch.object(client.socrata, "search_catalog", AsyncMock(return_value=raw)):
            data, _ = await client.fetch_search_datasets()
        assert data == {"results": [], "total": 0}

    @pytest.mark.asyncio
    @pytest.mark.parametrize("operation", ["fetch_categories", "fetch_organizations"])
    async def test_malformed_second_page(self, operation: str) -> None:
        from mcp_canada.modules.edmonton import client

        pages = [SAMPLE_CATALOG_RESPONSE, {"resultSetSize": 5000}]
        with patch.object(client.socrata, "search_catalog", AsyncMock(side_effect=pages)):
            with pytest.raises(UpstreamData):
                await getattr(client, operation)()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("operation", ["fetch_dataset_details", "fetch_query_dataset"])
    async def test_invalid_id_before_request(self, operation: str) -> None:
        from mcp_canada.modules.edmonton import client

        with patch.object(client, "socrata") as mock_socrata:
            with pytest.raises(InvalidInput):
                await getattr(client, operation)("../invalid")
            mock_socrata.get_dataset_metadata.assert_not_called()
            mock_socrata.query_dataset.assert_not_called()

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("operation", "upstream"),
        [
            ("fetch_dataset_details", "get_dataset_metadata"),
            ("fetch_query_dataset", "query_dataset"),
        ],
    )
    @pytest.mark.parametrize(("status", "error"), [(404, NotFound), (500, httpx.HTTPStatusError)])
    async def test_record_http_status(
        self, operation: str, upstream: str, status: int, error: type[Exception]
    ) -> None:
        from mcp_canada.modules.edmonton import client

        request = httpx.Request("GET", "https://example.com")
        response = httpx.Response(status, request=request)
        failure = httpx.HTTPStatusError("failed", request=request, response=response)
        with patch.object(client.socrata, upstream, AsyncMock(side_effect=failure)):
            with pytest.raises(error):
                await getattr(client, operation)("abcd-1234")
