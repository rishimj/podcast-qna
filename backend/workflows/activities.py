"""Temporal activities for research runs: everything that touches the database, the workspace
or the cost log. Agent model calls and tool calls are separate activities that
`TemporalDurability` creates."""

from __future__ import annotations

import csv
from datetime import datetime, timezone
from types import SimpleNamespace

from pydantic import BaseModel
from sqlalchemy import select, text, update
from sqlalchemy.dialects.postgresql import insert
from temporalio import activity

from agents.research.models import ReaderOutcome, ResearchReport
from db.models import Episode, ResearchRun, RunEvent
from db.session import get_sessionmaker
from sandbox.runner import CATALOG, workspace_dir


class EventIn(BaseModel):
    run_id: str
    key: str
    kind: str
    payload: dict


@activity.defn
async def emit_event(event: EventIn) -> None:
    """Idempotent: a retried activity re-sends the same key, which is ignored."""
    async with get_sessionmaker().begin() as session:
        await session.execute(
            insert(RunEvent).values(run_id=event.run_id, event_key=event.key, kind=event.kind,
                                    payload=event.payload).on_conflict_do_nothing(index_elements=["event_key"]))
        await session.execute(text("SELECT pg_notify('run_events', :run_id)"), {"run_id": event.run_id})


@activity.defn
async def export_catalog() -> int:
    """Write /data/episodes.csv for the sandbox."""
    async with get_sessionmaker()() as session:
        rows = (await session.execute(
            select(Episode.id, Episode.title, Episode.show, Episode.published_on, Episode.word_count)
            .order_by(Episode.id))).all()
    CATALOG.mkdir(parents=True, exist_ok=True)
    with open(CATALOG / "episodes.csv", "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["episode_id", "title", "show", "published_on", "word_count"])
        writer.writerows(rows)
    return len(rows)


@activity.defn
async def episode_titles(episode_ids: list[int]) -> dict[int, str]:
    async with get_sessionmaker()() as session:
        rows = (await session.execute(select(Episode.id, Episode.title).where(Episode.id.in_(episode_ids)))).all()
    return {r[0]: r[1] for r in rows}


@activity.defn
async def load_findings(conversation_id: str) -> list[ReaderOutcome]:
    """Findings already in this conversation's workspace, from earlier research runs."""
    folder = workspace_dir(conversation_id) / "findings"
    out = []
    for path in sorted(folder.glob("*.json")):
        try:
            out.append(ReaderOutcome.model_validate_json(path.read_text()))
        except ValueError:
            continue
    return out


class SaveFindingsIn(BaseModel):
    conversation_id: str
    outcomes: list[ReaderOutcome]


@activity.defn
async def save_findings(request: SaveFindingsIn) -> int:
    folder = workspace_dir(request.conversation_id) / "findings"
    saved = 0
    for outcome in request.outcomes:
        if outcome.status == "read" and outcome.findings is not None:
            (folder / f"{outcome.episode_id}.json").write_text(outcome.model_dump_json(indent=1))
            saved += 1
    return saved


@activity.defn
async def verify_report(report: ResearchReport) -> list[str]:
    """The same verbatim citation check the chat agent's answers go through."""
    from agents.chat import passage
    from agents.citations import find_problems, parse_answer
    from agents.research.agents import runtime

    library = runtime()
    text_to_check = "\n\n".join([report.summary, report.body_markdown])
    return await find_problems(parse_answer(text_to_check), lambda e, c: passage(library, e, c))


class Repaired(BaseModel):
    report: ResearchReport
    repaired: list[str]


@activity.defn
async def repair_report(report: ResearchReport) -> Repaired:
    """After the last revision: unquote any misquote and drop markers to missing chunks, in code,
    so the saved report never has unverified text in quotation marks."""
    from agents.chat import passage
    from agents.citations import check, parse_answer, repair
    from agents.research.agents import runtime

    library = runtime()
    result = await check(parse_answer("\n\n".join([report.summary, report.body_markdown])),
                         lambda e, c: passage(library, e, c))
    fixed = report.model_copy(update={"summary": repair(report.summary, result),
                                      "body_markdown": repair(report.body_markdown, result)})
    return Repaired(report=fixed, repaired=result.problems)


class SaveArtifactsIn(BaseModel):
    conversation_id: str
    run_id: str
    report: ResearchReport


@activity.defn
async def save_artifacts(request: SaveArtifactsIn) -> list[str]:
    from agents import artifacts

    sessions = get_sessionmaker()
    report = request.report
    markdown = f"# {report.title}\n\n{report.summary}\n\n{report.body_markdown}"
    ids = [(await artifacts.create(sessions, request.conversation_id, "markdown", report.title,
                                   {"markdown": markdown}, request.run_id)).artifact_id]
    for table in report.tables:
        content = artifacts.content_for("table", None, {"columns": table.columns, "rows": table.rows})
        ids.append((await artifacts.create(sessions, request.conversation_id, "table", table.title, content,
                                           request.run_id)).artifact_id)
    return ids


class UsageIn(BaseModel):
    model: str
    purpose: str
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int


@activity.defn
async def record_usage(usage: UsageIn) -> float:
    """Log to llm_usage, which the site's daily spend cap reads. Returns the estimated cost."""
    from search.claude_llm import PRICING, estimate_cost, record_usage as log

    model = usage.model.split(":")[-1]
    if model not in PRICING:  # test and scripted models cost nothing; keep them out of the spend log
        return 0.0
    as_anthropic = SimpleNamespace(
        input_tokens=max(0, usage.input_tokens - usage.cache_read_tokens - usage.cache_write_tokens),
        output_tokens=usage.output_tokens, cache_creation_input_tokens=usage.cache_write_tokens,
        cache_read_input_tokens=usage.cache_read_tokens)
    log(model, usage.purpose, as_anthropic)
    return estimate_cost(model, as_anthropic)


class FinishIn(BaseModel):
    run_id: str
    status: str
    cost_usd: float
    error: str | None = None


@activity.defn
async def finish_run(request: FinishIn) -> None:
    async with get_sessionmaker().begin() as session:
        await session.execute(update(ResearchRun).where(ResearchRun.id == request.run_id).values(
            status=request.status, cost_usd=request.cost_usd, error=request.error,
            finished_at=datetime.now(timezone.utc)))


ALL = [emit_event, export_catalog, episode_titles, load_findings, save_findings, verify_report,
       repair_report, save_artifacts, record_usage, finish_run]
