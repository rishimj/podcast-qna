from types import SimpleNamespace

import httpx
import pytest
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import FunctionModel
from sqlalchemy import select

import api.controller as controller
import api.v2 as v2
import workflows.client as wf_client
from agents import artifacts
from agents.chat import ChatDeps, build_chat_agent
from db.conversation_store import PostgresConversationStore
from db.models import ResearchRun, RunEvent


def calls_then_says(tool, args, final="ok"):
    def model(messages, info):
        if not any(isinstance(p, ToolReturnPart) for m in messages for p in m.parts):
            return ModelResponse(parts=[ToolCallPart(tool, args)])
        returned = [p for m in messages for p in m.parts if isinstance(p, ToolReturnPart)][-1]
        return ModelResponse(parts=[TextPart(f"{final}: {returned.content}")])
    return model


@pytest.fixture
def deps(library, pg_sessions):
    return ChatDeps(library=library, sessions=pg_sessions, conversation_id="conv-r", scope="ip:a")


async def test_start_research_records_run_and_starts_workflow(library, deps, pg_sessions, monkeypatch):
    started = []

    async def fake_start(request):
        started.append(request)
        return request.run_id

    monkeypatch.setattr(wf_client, "start_research", fake_start)
    agent = build_chat_agent(library, FunctionModel(calls_then_says("start_research", {"question": "Compare guests"})))
    result = await agent.run("compare", deps=deps)
    assert "started" in result.output and started[0].question == "Compare guests"
    async with pg_sessions() as s:
        run = (await s.scalars(select(ResearchRun))).one()
    assert run.scope == "ip:a" and run.status == "running" and run.id == started[0].run_id


async def test_start_research_enforces_daily_and_concurrency_limits(library, deps, pg_sessions, monkeypatch):
    async def fake_start(request):
        return request.run_id

    monkeypatch.setattr(wf_client, "start_research", fake_start)
    async with pg_sessions.begin() as s:
        for i in range(3):
            s.add(ResearchRun(id=f"r{i}", conversation_id="c", scope="ip:a", question="q", status="completed"))
    agent = build_chat_agent(library, FunctionModel(calls_then_says("start_research", {"question": "q"})))
    assert "limited to 3 runs a day" in (await agent.run("go", deps=deps)).output

    deps.scope = "ip:b"
    async with pg_sessions.begin() as s:
        for i in range(2):
            s.add(ResearchRun(id=f"busy{i}", conversation_id="c", scope="ip:z", question="q", status="running"))
    assert "in progress" in (await agent.run("go", deps=deps)).output


async def test_start_research_reports_unavailable_temporal(library, deps, pg_sessions, monkeypatch):
    async def broken(request):
        raise RuntimeError("connection refused")

    monkeypatch.setattr(wf_client, "start_research", broken)
    agent = build_chat_agent(library, FunctionModel(calls_then_says("start_research", {"question": "q"})))
    assert "unavailable" in (await agent.run("go", deps=deps)).output
    async with pg_sessions() as s:
        assert (await s.scalars(select(ResearchRun))).one().status == "failed"


async def test_read_artifact_and_artifact_list_in_instructions(library, deps, pg_sessions):
    ref = await artifacts.create(pg_sessions, "conv-r", "markdown", "Report", {"markdown": "# R"}, None)
    seen = {}

    def model(messages, info):
        seen.setdefault("instructions", messages[0].instructions)
        return calls_then_says("read_artifact", {"artifact_id": ref.artifact_id})(messages, info)

    result = await build_chat_agent(library, FunctionModel(model)).run("what did it say", deps=deps)
    assert ref.artifact_id in seen["instructions"] and "# R" in result.output


async def test_research_event_stream_replays_and_ends(monkeypatch, library, pg_sessions):
    monkeypatch.setattr(v2, "services", lambda: SimpleNamespace(
        sessions=pg_sessions, library=library, store=PostgresConversationStore(pg_sessions), agent=None))
    transport = httpx.ASGITransport(app=controller.app, client=("203.0.113.7", 1))
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
        scope = v2.caller_scope(SimpleNamespace(headers={}, client=SimpleNamespace(host="203.0.113.7")))
        async with pg_sessions.begin() as s:
            s.add(ResearchRun(id="run-1", conversation_id="c", scope=scope, question="q", status="completed"))
            await s.flush()
            s.add_all([RunEvent(run_id="run-1", event_key=f"k{i}", kind=k, payload={"i": i})
                       for i, k in enumerate(["started", "plan", "done"])])
        response = await client.get("/api/v2/research/run-1/events")
        assert response.headers["content-type"].startswith("text/event-stream")
        assert [line[7:] for line in response.text.splitlines() if line.startswith("event: ")] == \
            ["started", "plan", "done"]
        plan_id = [line[4:] for line in response.text.splitlines() if line.startswith("id: ")][1]
        resumed = await client.get("/api/v2/research/run-1/events", headers={"Last-Event-ID": plan_id})
        assert [line[7:] for line in resumed.text.splitlines() if line.startswith("event: ")] == ["done"]
        # Reconnecting after the end of a finished run returns at once instead of waiting.
        caught_up = await client.get("/api/v2/research/run-1/events", headers={"Last-Event-ID": "999999"})
        assert "event:" not in caught_up.text
    other = httpx.ASGITransport(app=controller.app, client=("198.51.100.1", 1))
    async with httpx.AsyncClient(transport=other, base_url="http://t") as stranger:
        assert (await stranger.get("/api/v2/research/run-1/events")).status_code == 404
