"""Annotation contracts on real MCP tool definitions, without upstream calls."""

from unittest.mock import patch

from fastmcp import Client, FastMCP
import pytest

from mcp_canada import server

HINTS = ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint")


def production_server(modules: str = "") -> FastMCP:
    """Exercise the CLI registration path without opening a transport."""
    app = FastMCP("annotation-tests")
    with (
        patch.object(server, "mcp", app),
        patch.object(app, "run"),
        patch("sys.argv", ["mcp-canada", "--modules", modules]),
    ):
        server.main()
    return app


@pytest.mark.asyncio
async def test_production_list_tools_has_explicit_boolean_annotations():
    async with Client(production_server()) as client:
        tools = await client.list_tools()
    assert {t.name for t in tools} == {
        "list_modules", "plan_query", "execute_batch", "discover_tools", "call_tool"
    }
    for tool in tools:
        payload = tool.model_dump(exclude_unset=True)
        assert "annotations" in payload and payload["annotations"] is not None, tool.name
        annotations = payload["annotations"]
        assert all(type(annotations.get(key)) is bool for key in HINTS), tool.name


# Independent expectations for every exceptional profile. All other catalog
# entries are external source reads; coverage below rejects stale registry names.
SPECIAL_PROFILES = {
    **{name: (True, False, True, False) for name in (
        "ircc_list_datasets", "wx_get_lightning", "list_modules", "plan_query",
        "discover_tools", "ds_list_tables", "ds_get_schema",
    )},
    "ds_create_table": (False, False, True, False),
    "ds_insert_data": (False, False, False, False),
    "ds_drop_table": (False, True, True, False),
    "ds_query": (False, True, False, False),
    "execute_batch": (False, True, False, True),
    "call_tool": (False, True, False, True),
}


def assert_profile(payload: dict) -> None:
    """Require explicit wire keys, including false values, and semantic values."""
    expected = SPECIAL_PROFILES.get(payload["name"], (True, False, True, True))
    annotations = payload.get("annotations")
    assert isinstance(annotations, dict), payload["name"]
    assert all(type(annotations.get(key)) is bool for key in HINTS), payload["name"]
    assert tuple(annotations[key] for key in HINTS) == expected, payload["name"]


@pytest.mark.asyncio
async def test_complete_authored_catalog_and_registered_policies_match():
    from fastmcp.server.providers import FileSystemProvider
    from mcp_canada.shared.tool_annotations import (
        TOOL_ANNOTATION_POLICIES, ToolAnnotationsTransform,
    )

    app = FastMCP("full-catalog")
    for provider in server._build_providers(""):
        app.add_provider(provider)
    app.add_provider(FileSystemProvider(root=server._META_DIR))
    app.add_transform(ToolAnnotationsTransform())
    async with Client(app) as client:
        tools = await client.list_tools()
    names = {t.name for t in tools}
    assert len(names) == len(tools) == 295
    assert "example_echo" not in names
    assert names | {"discover_tools", "call_tool"} == set(TOOL_ANNOTATION_POLICIES)
    for tool in tools:
        assert_profile(tool.model_dump(exclude_unset=True))


@pytest.mark.asyncio
async def test_every_hidden_tool_is_annotated_in_protocol_discovery_results():
    import json
    from mcp_canada.shared.tool_annotations import TOOL_ANNOTATION_POLICIES

    app = production_server()
    hidden_names = set(TOOL_ANNOTATION_POLICIES) - {
        "list_modules", "plan_query", "execute_batch", "discover_tools", "call_tool"
    }
    assert len(hidden_names) == 292
    seen = set()
    async with Client(app) as client:
        for name in sorted(hidden_names):
            result = await client.call_tool("discover_tools", {"query": name})
            assert result.content[0].type == "text"
            definitions = json.loads(result.content[0].text)
            assert name in {d["name"] for d in definitions}, name
            for definition in definitions:
                assert_profile(definition)
                seen.add(definition["name"])
    assert seen == hidden_names


@pytest.mark.asyncio
async def test_direct_and_synthetic_lookups_match_wire_annotations():
    from mcp_canada.shared.tool_annotations import TOOL_ANNOTATION_POLICIES

    app = production_server()
    for name in TOOL_ANNOTATION_POLICIES:
        tool = await app.get_tool(name)
        assert tool is not None, name
        assert_profile(tool.to_mcp_tool().model_dump(exclude_unset=True))
    assert await app.get_tool("nonexistent_tool") is None


@pytest.mark.asyncio
@pytest.mark.parametrize("modules,query,expected", [
    ("datastore", "ds_drop_table", "ds_drop_table"),
    ("ircc", "ircc_list_datasets", "ircc_list_datasets"),
    ("weather", "wx_get_lightning", "wx_get_lightning"),
    ("bank_of_canada", "boc_get_exchange_rates", "boc_get_exchange_rates"),
])
async def test_selective_production_discovery(modules, query, expected):
    import json

    async with Client(production_server(modules)) as client:
        for tool in await client.list_tools():
            assert_profile(tool.model_dump(exclude_unset=True))
        result = await client.call_tool("discover_tools", {"query": query})
        assert result.content[0].type == "text"
        definitions = json.loads(result.content[0].text)
        assert expected in {d["name"] for d in definitions}
        for definition in definitions:
            assert_profile(definition)


@pytest.mark.asyncio
async def test_local_handler_still_runs_directly_through_proxy_and_batch():
    async with Client(production_server("weather")) as client:
        direct = await client.call_tool("wx_get_lightning", {})
        proxy = await client.call_tool("call_tool", {"name": "wx_get_lightning"})
        batch = await client.call_tool("execute_batch", {
            "calls": [{"tool": "wx_get_lightning", "params": {}}],
        })
    assert direct.data["error"]["code"] == "NOT_FOUND"
    assert proxy.data["error"]["code"] == "NOT_FOUND"
    assert batch.data["data"]["summary"] == {"total": 1, "succeeded": 1, "failed": 0}


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["list", "get", "discover"])
async def test_unreviewed_tool_fails_closed(operation):
    from mcp_canada.shared.tool_annotations import ToolAnnotationsTransform

    app = production_server("datastore") if operation == "discover" else FastMCP("unknown")

    @app.tool
    def future_mutation() -> str:
        return "must receive a reviewed policy first"

    if operation != "discover":
        app.add_transform(ToolAnnotationsTransform())
    with pytest.raises(Exception, match="Tool annotation policy missing for 'future_mutation'"):
        if operation == "list":
            async with Client(app) as client:
                await client.list_tools()
        elif operation == "get":
            await app.get_tool("future_mutation")
        else:
            async with Client(app) as client:
                await client.call_tool("discover_tools", {"query": "future_mutation"})


@pytest.mark.asyncio
async def test_transform_preserves_existing_metadata_and_original_tool():
    from fastmcp.tools.base import Tool
    from mcp.types import ToolAnnotations
    from mcp_canada.shared.tool_annotations import ToolAnnotationsTransform

    def local_handler() -> str:
        return "unchanged"

    original = Tool.from_function(
        local_handler, name="wx_get_lightning",
        annotations=ToolAnnotations(title="Keep this title", readOnlyHint=False),
    )
    transformed, = await ToolAnnotationsTransform().list_tools([original])
    assert transformed is not original
    assert transformed.annotations is not None
    assert original.annotations is not None
    assert transformed.annotations.title == "Keep this title"
    assert original.annotations.readOnlyHint is False
    assert_profile(transformed.to_mcp_tool().model_dump(exclude_unset=True))
    app = FastMCP("preservation")
    app.add_tool(original)
    app.add_transform(ToolAnnotationsTransform())
    async with Client(app) as client:
        result = await client.call_tool("wx_get_lightning", {})
    assert result.data == "unchanged"
