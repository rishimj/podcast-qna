"""The v2 chat endpoint end to end: streaming, server-held history, scoping, approvals."""

import json
from types import SimpleNamespace

import httpx
import pytest
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel

import api.controller as controller
import api.v2 as v2
from agents.chat import build_chat_agent
from db.conversation_store import PostgresConversationStore


def user(text, mid="m1"):
    return {"id": mid, "role": "user", "parts": [{"type": "text", "text": text}]}


def streaming(model_fn):
    """A FunctionModel that streams whatever the plain function returns."""

    async def stream(messages, info):
        for i, part in enumerate(model_fn(messages, info).parts):
            if isinstance(part, TextPart):
                yield part.content
            else:
                yield {i: DeltaToolCall(name=part.tool_name, json_args=json.dumps(part.args),
                                        tool_call_id=part.tool_call_id)}

    return FunctionModel(model_fn, stream_function=stream)


def events(response):
    return [json.loads(line[6:]) for line in response.text.splitlines()
            if line.startswith("data: ") and line != "data: [DONE]"]


@pytest.fixture
def make_client(monkeypatch, library, pg_sessions):
    def build(model_fn):
        agent = build_chat_agent(library, streaming(model_fn))
        monkeypatch.setattr(v2, "services", lambda: SimpleNamespace(
            sessions=pg_sessions, library=library, store=PostgresConversationStore(pg_sessions), agent=agent))
        transport = httpx.ASGITransport(app=controller.app, client=("203.0.113.7", 1234))
        return httpx.AsyncClient(transport=transport, base_url="http://testserver")
    return build


async def test_streams_answer_and_keeps_history_server_side(make_client):
    seen_prompts = []

    def model(messages, info: AgentInfo):
        seen_prompts.append([p.content for m in messages for p in m.parts if p.part_kind == "user-prompt"])
        return ModelResponse(parts=[TextPart(f"answer {len(seen_prompts)}")])

    async with make_client(model) as client:
        first = await client.post("/api/v2/chat", json={"id": "conv-a", "messages": [user("first question")], "trigger": "submit-message"})
        assert first.status_code == 200
        assert any(e.get("type") == "text-delta" and "answer 1" in e.get("delta", "") for e in events(first))
        # Only the new message is sent; the earlier turn comes from Postgres.
        await client.post("/api/v2/chat", json={"id": "conv-a", "messages": [user("second", "m2")], "trigger": "submit-message"})
        assert seen_prompts[-1] == ["first question", "second"]

        listed = (await client.get("/api/v2/conversations")).json()["conversations"]
        assert [(c["id"], c["title"]) for c in listed] == [("conv-a", "first question")]
        detail = (await client.get("/api/v2/conversations/conv-a")).json()
        assert [m["role"] for m in detail["messages"]] == ["user", "assistant", "user", "assistant"]


async def test_other_callers_cannot_read_a_conversation(make_client, library, pg_sessions, monkeypatch):
    async with make_client(lambda m, i: ModelResponse(parts=[TextPart("hi")])) as client:
        await client.post("/api/v2/chat", json={"id": "conv-b", "messages": [user("mine")], "trigger": "submit-message"})
    other = httpx.ASGITransport(app=controller.app, client=("198.51.100.9", 1))
    async with httpx.AsyncClient(transport=other, base_url="http://testserver") as stranger:
        assert (await stranger.get("/api/v2/conversations/conv-b")).status_code == 404
        assert (await stranger.get("/api/v2/conversations")).json()["conversations"] == []


async def test_rejects_bad_input_before_any_model_call(make_client):
    calls = []
    async with make_client(lambda m, i: calls.append(1) or ModelResponse(parts=[TextPart("x")])) as client:
        assert (await client.post("/api/v2/chat", json={"id": "bad id!", "messages": [user("q")], "trigger": "submit-message"})).status_code == 400
        too_long = await client.post("/api/v2/chat", json={"id": "c", "messages": [user("x" * 5000)], "trigger": "submit-message"})
        assert too_long.status_code == 400
        bad_email = await client.post("/api/v2/chat", json={"id": "c", "messages": [user("q")], "email_to": "nope"})
        assert bad_email.status_code == 400
    assert calls == []


async def test_approval_round_trip_over_http(make_client):
    saved = []

    class FakeNotion:
        configured = True

        def create_page(self, title, blocks):
            saved.append(title)
            return {"id": "p1", "url": "https://notion.so/p1"}

    def model(messages, info: AgentInfo):
        if not any(isinstance(p, ToolReturnPart) for m in messages for p in m.parts):
            return ModelResponse(parts=[ToolCallPart("save_to_notion", {"title": "T", "markdown": "M"},
                                                     tool_call_id="call-n")])
        return ModelResponse(parts=[TextPart("saved it")])

    controller.notion_service, original = FakeNotion(), controller.notion_service
    try:
        async with make_client(model) as client:
            first = await client.post("/api/v2/chat", json={"id": "conv-c", "messages": [user("save")], "trigger": "submit-message"})
            assert any(e.get("type") == "tool-approval-request" for e in events(first)), events(first)
            assert saved == []
            # The UI resends the assistant message with the approval decision on the tool part.
            detail = (await client.get("/api/v2/conversations/conv-c")).json()
            assistant = detail["messages"][-1]
            for part in assistant["parts"]:
                if part.get("toolCallId") == "call-n":
                    part["state"] = "approval-responded"
                    part["approval"] = {"id": part.get("approval", {}).get("id", "call-n"), "approved": True}
            # Like the web app: only the approval decision goes up; history is on the server.
            assistant["parts"] = [p for p in assistant["parts"] if p.get("state") == "approval-responded"]
            second = await client.post("/api/v2/chat", json={
                "id": "conv-c", "messages": [assistant], "trigger": "submit-message"})
            assert second.status_code == 200, second.text
            assert saved == ["T"]
    finally:
        controller.notion_service = original
