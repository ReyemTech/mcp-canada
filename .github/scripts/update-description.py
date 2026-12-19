"""Update the repository description from the production tool catalog."""

import asyncio
import json
import os
import re
from urllib.request import Request, urlopen

from fastmcp import Client, FastMCP
from fastmcp.server.providers import FileSystemProvider

from mcp_canada import server


async def tool_count():
    app = FastMCP("description-catalog")
    for provider in server._build_providers(""):
        app.add_provider(provider)
    app.add_provider(FileSystemProvider(root=server._META_DIR))
    async with Client(app) as client:
        tools = await client.list_tools()
    names = {tool.name for tool in tools}
    if not names or len(names) != len(tools):
        raise ValueError("Tool catalog is empty or contains duplicate names")
    return len(names)


def main():
    repository = os.environ["GITHUB_REPOSITORY"]
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        raise ValueError("Invalid repository name")
    token = os.environ.get("REPOSITORY_ADMIN_TOKEN")
    if not token:
        raise ValueError("Set REPOSITORY_ADMIN_TOKEN to a fine-grained token with repository administration write access")
    count = asyncio.run(tool_count())
    description = f"Canadian government data MCP server with {count} tools for federal, provincial, and municipal APIs."
    request = Request(
        f"https://api.github.com/repos/{repository}",
        data=json.dumps({"description": description}).encode(),
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "Content-Type": "application/json", "X-GitHub-Api-Version": "2022-11-28"},
        method="PATCH",
    )
    with urlopen(request) as response:
        if json.load(response).get("description") != description:
            raise ValueError("GitHub did not return the updated description")
    print(f"Updated repository description with {count} tools")


if __name__ == "__main__":
    main()
