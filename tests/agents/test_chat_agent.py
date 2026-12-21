import json

import pytest
from pydantic_ai import DeferredToolRequests, DeferredToolResults
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agents.artifacts import list_for_conversation
from agents.chat import ChatDeps, build_chat_agent


def tool_returns(messages):
    return [p for m in messages for p in m.parts if isinstance(p, ToolReturnPart)]


def chunk_with(messages, needle):
    for part in tool_returns(messages):
        content = part.content if isinstance(part.content, list) else []
        for hit in content:
            if needle in hit.get("text", ""):
                return hit["chunk_index"]
    raise AssertionError(f"no chunk containing {needle!r}")


@pytest.fixture
def deps(library, pg_sessions):
    return ChatDeps(library=library, sessions=pg_sessions, conversation_id="conv-1")


async def test_answers_with_verified_quote(library, deps):
    def model(messages, info: AgentInfo):
        if len(messages) == 1:
            return ModelResponse(parts=[ToolCallPart("search_episode", {"episode_id": 1, "query": "durable"})])
        c = chunk_with(messages, "unit tests")
        return ModelResponse(parts=[TextPart(f'The guest says "Evals are the unit tests" of LLM apps [[e1:c{c}]].')])

    result = await build_chat_agent(library, FunctionModel(model)).run("What keeps runs durable?", deps=deps)
    assert "[[e1:c" in result.output


async def test_misquote_is_sent_back_and_corrected(library, deps):
    seen_retry = []

    def model(messages, info: AgentInfo):
        # Output-validator retries on text output come back as a user-prompt part.
        retries = [p for m in messages for p in m.parts
                   if isinstance(getattr(p, 'content', None), str) and 'verbatim check' in p.content]
        if len(messages) == 1:
            return ModelResponse(parts=[ToolCallPart("search_episode", {"episode_id": 1, "query": "durable"})])
        c = chunk_with(messages, "unit tests")
        if not retries:
            return ModelResponse(parts=[TextPart(f'He said "Evals are the integration tests" [[e1:c{c}]].')])
        seen_retry.append(retries[-1].content)
        return ModelResponse(parts=[TextPart(f"He compares evals to unit tests [[e1:c{c}]].")])

    result = await build_chat_agent(library, FunctionModel(model)).run("What keeps runs durable?", deps=deps)
    assert "integration" not in result.output
    assert "failed the verbatim check" in seen_retry[0] and "integration tests" in seen_retry[0]


async def test_notion_save_waits_for_approval(library, deps):
    saved = []

    class FakeNotion:
        configured = True

        def create_page(self, title, blocks):
            saved.append((title, blocks))
            return {"id": "page-1", "url": "https://notion.so/page-1"}

    deps.notion = FakeNotion()

    def model(messages, info: AgentInfo):
        if not tool_returns(messages):
            return ModelResponse(parts=[ToolCallPart("save_to_notion", {"title": "Notes", "markdown": "# Hi"},
                                                     tool_call_id="call-1")])
        return ModelResponse(parts=[TextPart("Saved.")])

    agent = build_chat_agent(library, FunctionModel(model))
    first = await agent.run("Save that to Notion", deps=deps)
    assert isinstance(first.output, DeferredToolRequests)
    assert [c.tool_name for c in first.output.approvals] == ["save_to_notion"] and saved == []

    second = await agent.run(message_history=first.all_messages(), deps=deps,
                             deferred_tool_results=DeferredToolResults(approvals={"call-1": True}))
    assert second.output == "Saved." and saved[0][0] == "Notes"


async def test_denied_email_never_sends(library, deps):
    sent = []

    class FakeEmail:
        def send_summary_email(self, *args):
            sent.append(args)
            return {"success": True}

    deps.email, deps.email_to = FakeEmail(), "user@example.com"

    def model(messages, info: AgentInfo):
        if len(messages) == 1:
            return ModelResponse(parts=[ToolCallPart("email_summary", {"subject": "S", "markdown": "body"},
                                                     tool_call_id="call-2")])
        return ModelResponse(parts=[TextPart("Okay, not sent.")])

    agent = build_chat_agent(library, FunctionModel(model))
    first = await agent.run("Email it", deps=deps)
    second = await agent.run(message_history=first.all_messages(), deps=deps,
                             deferred_tool_results=DeferredToolResults(approvals={"call-2": False}))
    assert second.output == "Okay, not sent." and sent == []


async def test_artifacts_are_versioned(library, deps, pg_sessions):
    def model(messages, info: AgentInfo):
        returns = tool_returns(messages)
        if not returns:
            return ModelResponse(parts=[ToolCallPart("create_artifact", {
                "kind": "table", "title": "Episodes", "table": {"columns": ["id", "title"], "rows": [[1, "A"]]}})])
        if len(returns) == 1:
            ref = returns[0].model_response_object()
            return ModelResponse(parts=[ToolCallPart("update_artifact", {
                "artifact_id": ref["artifact_id"],
                "table": {"columns": ["id", "title"], "rows": [[1, "A"], [2, "B"]]}})])
        return ModelResponse(parts=[TextPart("Done.")])

    await build_chat_agent(library, FunctionModel(model)).run("Make a table", deps=deps)
    [artifact] = await list_for_conversation(pg_sessions, "conv-1")
    assert artifact["kind"] == "table" and [v["version"] for v in artifact["versions"]] == [1, 2]
    assert len(artifact["versions"][1]["content"]["table"]["rows"]) == 2
