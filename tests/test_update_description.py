"""Tests for the repository description update."""
import importlib.util
import json
from pathlib import Path
from unittest.mock import patch

import pytest

spec = importlib.util.spec_from_file_location("update_description", Path(__file__).resolve().parents[1] / ".github/scripts/update-description.py")
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


@pytest.mark.parametrize("count", [1, 387])
def test_description_uses_live_count(count):
    class Response:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def read(self):
            return json.dumps({"description": f"Canadian government data MCP server with {count} tools for federal, provincial, and municipal APIs."}).encode()

    async def catalog():
        return count

    with patch.dict("os.environ", {"GITHUB_REPOSITORY": "owner/repo", "REPOSITORY_ADMIN_TOKEN": "token"}), patch.object(module, "tool_count", catalog), patch.object(module, "urlopen", return_value=Response()) as request:
        module.main()
        assert json.loads(request.call_args.args[0].data)["description"].startswith(f"Canadian government data MCP server with {count} tools")


def test_invalid_repository_rejected():
    with patch.dict("os.environ", {"GITHUB_REPOSITORY": "owner/repo?bad"}), pytest.raises(ValueError, match="Invalid repository"):
        module.main()


def test_missing_token_rejected():
    with patch.dict("os.environ", {"GITHUB_REPOSITORY": "owner/repo"}, clear=True), pytest.raises(ValueError, match="REPOSITORY_ADMIN_TOKEN"):
        module.main()
