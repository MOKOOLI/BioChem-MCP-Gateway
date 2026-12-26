"""Offline smoke tests for MCP tool discovery and safety metadata."""
import asyncio

from app.mcp_server.schemas import ALL_TOOLS
from app.mcp_server.server import list_tools


EXPECTED_OPEN_WORLD_TOOLS = {
    "search_rhea_reactions",
    "get_chebi_compound",
    "search_uniprot_by_ec",
    "get_structure",
}


def test_tool_discovery_and_annotations() -> None:
    tools = asyncio.run(list_tools())
    assert len(tools) == len(ALL_TOOLS) == 6

    by_name = {tool.name: tool for tool in tools}
    assert set(by_name) == {tool["name"] for tool in ALL_TOOLS}

    for tool in tools:
        assert tool.annotations is not None
        assert tool.annotations.readOnlyHint is True
        assert tool.annotations.destructiveHint is False
        assert tool.annotations.idempotentHint is True
        assert tool.annotations.openWorldHint is (
            tool.name in EXPECTED_OPEN_WORLD_TOOLS
        )
        assert isinstance(tool.inputSchema, dict)
        assert tool.inputSchema.get("type") == "object"


if __name__ == "__main__":
    test_tool_discovery_and_annotations()
    print("PASS: six MCP tools discovered with explicit safety annotations.")
