import asyncio
import sys
from pathlib import Path
from typing import Any

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client


BACKEND_DIRECTORY = Path(__file__).resolve().parents[2]
MCP_SERVER_PATH = (
    BACKEND_DIRECTORY
    / "app"
    / "mcp_servers"
    / "clinic_integrations"
    / "server.py"
)


async def _call_tool(tool_name: str, arguments: dict[str, Any]) -> Any:
    if not MCP_SERVER_PATH.is_file():
        raise RuntimeError(f"MCP server script is missing: {MCP_SERVER_PATH}")
    parameters = StdioServerParameters(
        command=sys.executable,
        args=[str(MCP_SERVER_PATH)],
        cwd=str(BACKEND_DIRECTORY),
    )
    async with stdio_client(parameters) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            result = await session.call_tool(tool_name, arguments)
            if result.isError:
                details = "\n".join(
                    item.text for item in result.content if hasattr(item, "text")
                )
                raise RuntimeError(details or f"MCP tool failed: {tool_name}")
            if result.structuredContent is not None:
                return result.structuredContent
            return [
                item.text if hasattr(item, "text") else item.model_dump()
                for item in result.content
            ]


def call_mcp_tool(tool_name: str, arguments: dict[str, Any]) -> Any:
    try:
        return asyncio.run(_call_tool(tool_name, arguments))
    except ExceptionGroup as group:
        pending = list(group.exceptions)
        while pending:
            error = pending.pop(0)
            if isinstance(error, ExceptionGroup):
                pending[0:0] = error.exceptions
            elif isinstance(error, RuntimeError):
                raise error
        raise RuntimeError(f"MCP tool call failed: {tool_name}") from group
