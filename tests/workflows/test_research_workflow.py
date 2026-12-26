"""The research workflow end to end on a real Temporal server, with function models standing in
for Claude. Skipped when Temporal isn't reachable (docker compose -f deploy/compose.yaml up -d)."""

import os
import uuid

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from sqlalchemy import select

import agents.research.agents as research_agents
import workflows.activities as acts
from agents.research.models import ResearchRequest
from db.models import ArtifactVersion, ResearchRun, RunEvent

TEMPORAL = os.getenv("TEMPORAL_ADDRESS", "127.0.0.1:7233")


def output(info: AgentInfo, **args) -> ModelResponse:
    return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, args)])


def returns(messages):
    return [p for m in messages for p in m.parts if isinstance(p, ToolReturnPart)]


def planner_model(messages, info):
    return output(info, approach="Read both episodes.", episode_ids=[1, 2], reader_question="What about evals?")


def reader_model(messages, info):
    if not returns(messages):
        prompt = messages[0].parts[-1].content
        episode = int(prompt.split()[1].rstrip(":"))
        return ModelResponse(parts=[ToolCallPart("read_transcript", {"episode_id": episode})])
    page = returns(messages)[-1].content
    if "unit tests" in page["text"]:
        return output(info, episode_id=0, discussed=True, summary="Evals as unit tests.", topics=["evals"],
                      findings=[{"point": "Evals are like unit tests",
                                 "quotes": [{"text": "Evals are the unit tests of LLM apps", "chunk_index": 1}]}])
    return output(info, episode_id=0, discussed=False, summary="Not discussed.")


class Writer:
    def __init__(self):
        self.calls = 0

    def __call__(self, messages, info):
        self.calls += 1
        quote = "Evals are the integration tests" if self.calls == 1 else "Evals are the unit tests"
        return output(info, title="Evals", summary=f'One guest says "{quote}" [[e1:c1]].',
                      body_markdown="Only episode 1 discusses evals [[e1:c1]].",
                      tables=[{"title": "Coverage", "columns": ["episode", "discussed"], "rows": [[1, "yes"], [2, "no"]]}],
                      episodes_without_coverage=[2])


def grader_model(messages, info):
    return output(info, coverage=5, faithfulness=5, disagreements=5, feedback="none")


@pytest.fixture
async def temporal_client():
    from pydantic_ai.durable_exec.temporal import PydanticAIPlugin
    from temporalio.client import Client

    try:
        return await Client.connect(TEMPORAL, plugins=[PydanticAIPlugin()])
    except Exception as exc:
        pytest.skip(f"Temporal not reachable at {TEMPORAL} ({exc})")


async def test_research_run_plans_reads_revises_and_saves(temporal_client, library, pg_sessions, monkeypatch, tmp_path):
    from temporalio.worker import UnsandboxedWorkflowRunner, Worker

    from sandbox import runner
    from workflows import research

    monkeypatch.setattr(research_agents, "runtime", lambda: library)
    monkeypatch.setattr(acts, "get_sessionmaker", lambda: pg_sessions)
    monkeypatch.setattr(runner, "WORKSPACES", tmp_path)
    monkeypatch.setattr(acts, "CATALOG", tmp_path / "_catalog")

    writer = Writer()
    workflow_class = research.configure(research_agents.build_agents(
        FunctionModel(planner_model), FunctionModel(reader_model), FunctionModel(grader_model),
        writer_model=FunctionModel(writer)))

    run_id, queue = f"test-{uuid.uuid4().hex[:8]}", f"research-test-{uuid.uuid4().hex[:6]}"
    async with pg_sessions.begin() as s:
        s.add(ResearchRun(id=run_id, conversation_id="conv-r", question="What about evals?"))

    async with Worker(temporal_client, task_queue=queue, workflows=[workflow_class], activities=acts.ALL,
                      workflow_runner=UnsandboxedWorkflowRunner()):
        result = await temporal_client.execute_workflow(
            "ResearchWorkflow", ResearchRequest(run_id=run_id, conversation_id="conv-r", question="What about evals?"),
            id=run_id, task_queue=queue, result_type=research.ResearchResult)

    assert result.status == "completed", result.problems
    assert result.episodes_read == 2 and result.revisions == 1 and result.problems == []
    assert writer.calls == 2  # the misquote was caught and revised
    async with pg_sessions() as s:
        kinds = [k for (k,) in (await s.execute(select(RunEvent.kind).where(RunEvent.run_id == run_id)
                                                .order_by(RunEvent.id))).all()]
        run = await s.get(ResearchRun, run_id)
        versions = (await s.scalars(select(ArtifactVersion))).all()
    assert kinds[0] == "started" and kinds[1] == "plan" and kinds.count("reader") == 4 and kinds[-1] == "done"
    assert kinds.count("grade") == 2
    assert run.status == "completed"
    assert len(versions) == 2  # report + coverage table
    assert (tmp_path / "conv-r" / "findings" / "1.json").exists()


async def test_worker_restart_resumes_without_repeating_model_calls(temporal_client, library, pg_sessions,
                                                                  monkeypatch, tmp_path):
    """Stop the worker while readers are mid-call, start a new one: the plan isn't redone."""
    import asyncio

    from temporalio.worker import UnsandboxedWorkflowRunner, Worker

    from sandbox import runner
    from workflows import research

    monkeypatch.setattr(research_agents, "runtime", lambda: library)
    monkeypatch.setattr(acts, "get_sessionmaker", lambda: pg_sessions)
    monkeypatch.setattr(runner, "WORKSPACES", tmp_path)
    monkeypatch.setattr(acts, "CATALOG", tmp_path / "_catalog")

    planner_calls, reader_started, crashed = [], asyncio.Event(), {"on": True}

    def counting_planner(messages, info):
        planner_calls.append(1)
        return planner_model(messages, info)

    async def flaky_reader(messages, info):
        if crashed["on"]:
            reader_started.set()
            await asyncio.sleep(3600)  # stuck until the worker goes away
        return reader_model(messages, info)

    agents = research_agents.build_agents(FunctionModel(counting_planner), FunctionModel(flaky_reader),
                                          FunctionModel(grader_model), writer_model=FunctionModel(Writer()))
    workflow_class = research.configure(agents)
    run_id, queue = f"test-{uuid.uuid4().hex[:8]}", f"research-test-{uuid.uuid4().hex[:6]}"
    async with pg_sessions.begin() as s:
        s.add(ResearchRun(id=run_id, conversation_id="conv-d", question="q"))

    def worker():
        return Worker(temporal_client, task_queue=queue, workflows=[workflow_class], activities=acts.ALL,
                      workflow_runner=UnsandboxedWorkflowRunner())

    handle = None
    async with worker():
        handle = await temporal_client.start_workflow(
            "ResearchWorkflow", ResearchRequest(run_id=run_id, conversation_id="conv-d", question="q"),
            id=run_id, task_queue=queue, result_type=research.ResearchResult)
        await asyncio.wait_for(reader_started.wait(), 30)
    # The first worker is gone with readers mid-call. A fresh worker picks the run up.
    crashed["on"] = False
    async with worker():
        result = await asyncio.wait_for(handle.result(), 120)

    assert result.status == "completed"
    assert planner_calls == [1]  # planned once, before the crash; replay reused it


async def test_misquotes_left_after_last_revision_are_unquoted(temporal_client, library, pg_sessions,
                                                                monkeypatch, tmp_path):
    from temporalio.worker import UnsandboxedWorkflowRunner, Worker

    from sandbox import runner
    from workflows import research

    monkeypatch.setattr(research_agents, "runtime", lambda: library)
    monkeypatch.setattr(acts, "get_sessionmaker", lambda: pg_sessions)
    monkeypatch.setattr(runner, "WORKSPACES", tmp_path)
    monkeypatch.setattr(acts, "CATALOG", tmp_path / "_catalog")

    def stubborn_writer(messages, info):  # misquotes on every draft
        return output(info, title="Evals", summary='One guest says "Evals are the integration tests" [[e1:c1]].',
                      body_markdown="Only episode 1 discusses evals [[e1:c1]].")

    workflow_class = research.configure(research_agents.build_agents(
        FunctionModel(planner_model), FunctionModel(reader_model), FunctionModel(grader_model),
        writer_model=FunctionModel(stubborn_writer)))
    run_id, queue = f"test-{uuid.uuid4().hex[:8]}", f"research-test-{uuid.uuid4().hex[:6]}"
    async with pg_sessions.begin() as s:
        s.add(ResearchRun(id=run_id, conversation_id="conv-s", question="q"))
    async with Worker(temporal_client, task_queue=queue, workflows=[workflow_class], activities=acts.ALL,
                      workflow_runner=UnsandboxedWorkflowRunner()):
        result = await temporal_client.execute_workflow(
            "ResearchWorkflow", ResearchRequest(run_id=run_id, conversation_id="conv-s", question="q"),
            id=run_id, task_queue=queue, result_type=research.ResearchResult)

    assert result.status == "completed" and result.revisions == 2
    assert result.problems == [] and result.repaired == ['"Evals are the integration tests" is not in [[e1:c1]]']
    async with pg_sessions() as s:
        saved = await s.scalar(select(ArtifactVersion.content).where(
            ArtifactVersion.artifact_id == result.report_artifact_id))
    assert "One guest says Evals are the integration tests [[e1:c1]]" in saved["markdown"]
    assert '"Evals are the integration tests"' not in saved["markdown"]


async def test_writer_is_told_which_episodes_could_not_be_read(temporal_client, library, pg_sessions,
                                                               monkeypatch, tmp_path):
    from temporalio.worker import UnsandboxedWorkflowRunner, Worker

    from sandbox import runner
    from workflows import research

    monkeypatch.setattr(research_agents, "runtime", lambda: library)
    monkeypatch.setattr(acts, "get_sessionmaker", lambda: pg_sessions)
    monkeypatch.setattr(runner, "WORKSPACES", tmp_path)
    monkeypatch.setattr(acts, "CATALOG", tmp_path / "_catalog")
    prompts = []

    def reader(messages, info):
        if "Episode 2:" in messages[0].parts[-1].content:  # never satisfies the schema
            return output(info, episode_id=2, summary="no 'discussed' field")
        return reader_model(messages, info)

    def writer(messages, info):
        prompts.append(messages[0].parts[-1].content)
        return output(info, title="Evals", summary="Episode 1 covers evals [[e1:c1]].", body_markdown="See above.")

    workflow_class = research.configure(research_agents.build_agents(
        FunctionModel(planner_model), FunctionModel(reader), FunctionModel(grader_model),
        writer_model=FunctionModel(writer)))
    run_id, queue = f"test-{uuid.uuid4().hex[:8]}", f"research-test-{uuid.uuid4().hex[:6]}"
    async with pg_sessions.begin() as s:
        s.add(ResearchRun(id=run_id, conversation_id="conv-m", question="q"))
    async with Worker(temporal_client, task_queue=queue, workflows=[workflow_class], activities=acts.ALL,
                      workflow_runner=UnsandboxedWorkflowRunner()):
        result = await temporal_client.execute_workflow(
            "ResearchWorkflow", ResearchRequest(run_id=run_id, conversation_id="conv-m", question="q"),
            id=run_id, task_queue=queue, result_type=research.ResearchResult)

    assert result.status == "completed" and result.episodes_read == 1
    assert "could NOT be read" in prompts[0] and "[e2] Other topic" in prompts[0]
    async with pg_sessions() as s:
        events = (await s.scalars(select(RunEvent.payload).where(
            RunEvent.run_id == run_id, RunEvent.kind == "reader"))).all()
    failed = [e for e in events if e["status"] == "failed"]
    assert [e["episode_id"] for e in failed] == [2] and failed[0]["error"]
