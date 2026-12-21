import json

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError
from pydantic_ai import Agent
from pydantic_ai.mcp import MCPToolset
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from mcp_server.server import build_server

EXPECTED_TOOLS = {"search_library", "search_episode", "read_passage", "read_transcript",
                  "grep_transcript", "get_episode_info", "list_episodes"}


async def test_server_exposes_read_only_tools(library):
    async with Client(build_server(library)) as client:
        tools = {t.name: t for t in await client.list_tools()}
    assert set(tools) == EXPECTED_TOOLS
    assert all(t.annotations.read_only_hint for t in tools.values())
    assert "save_to_notion" not in tools and "email_summary" not in tools


async def test_tool_returns_structured_output_and_model_readable_errors(library):
    async with Client(build_server(library)) as client:
        result = await client.call_tool("list_episodes", {"show": "Show B"})
        assert result.structured_content["total"] == 1
        with pytest.raises(ToolError, match="No episode with id 42"):
            await client.call_tool("get_episode_info", {"episode_id": 42})


async def test_pydantic_ai_agent_calls_tools_in_process(library):
    """The integration the agents rely on: MCPToolset over an in-process FastMCP server."""

    def model(messages, info: AgentInfo):
        assert EXPECTED_TOOLS <= {t.name for t in info.function_tools}
        if len(messages) == 1:
            return ModelResponse(parts=[ToolCallPart("grep_transcript", {"pattern": "temporal"})])
        returned = [p for m in messages for p in m.parts if isinstance(p, ToolReturnPart)]
        return ModelResponse(parts=[TextPart(json.dumps(returned[-1].model_response_object()))])

    agent = Agent(FunctionModel(model), toolsets=[MCPToolset(build_server(library), id="library")])
    result = await agent.run("Where is Temporal mentioned?")
    assert '"episode_id": 1' in result.output


async def test_http_app_requires_bearer_token(library):
    import httpx

    from mcp_server.app import http_app

    app = http_app(library, token="s3cret")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        assert (await client.post("/mcp", json={})).status_code == 401
        wrong = await client.post("/mcp", json={}, headers={"Authorization": "Bearer nope"})
        assert wrong.status_code == 401
    with pytest.raises(ValueError):
        http_app(library, token="")
