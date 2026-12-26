"""The research workflow: plan, read episodes in parallel, write, check, revise.

    plan ─▶ read (one reader per episode, 6 at a time) ─▶ write ─▶ verify quotes + grade
                                                            ▲            │ fails, ≤ 2 times
                                                            └── revise ◀─┘

Durable: each model request and tool call is a Temporal activity (via `TemporalDurability`), and
so is every database or workspace write below. If the worker dies mid-run, the workflow replays
its history and continues from the last finished step instead of paying for it again.

Findings are saved to the conversation's workspace, so a follow-up research question in the same
conversation reuses episodes already read instead of reading them again.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta

from pydantic_ai import Agent
from pydantic_ai.usage import RunUsage, UsageLimits
from pydantic_ai.durable_exec.temporal import PydanticAIWorkflow
from temporalio import workflow

from agents.research.agents import ResearchDeps, findings_digest
from agents.research.models import (
    MAX_EPISODES,
    ReaderOutcome,
    ResearchReport,
    ResearchRequest,
    ResearchResult,
)
from workflows import activities as acts

TASK_QUEUE = "research"
MAX_REVISIONS = 2
READERS_AT_ONCE = 6
QUICK = {"start_to_close_timeout": timedelta(seconds=30)}
SLOW = {"start_to_close_timeout": timedelta(minutes=5)}

PLANNER_LIMITS = UsageLimits(request_limit=12, tool_calls_limit=16)
# A long episode takes two or three transcript pages plus a few exact-text checks.
READER_LIMITS = UsageLimits(request_limit=14, tool_calls_limit=20)
WRITER_LIMITS = UsageLimits(request_limit=16, tool_calls_limit=10)
GRADER_LIMITS = UsageLimits(request_limit=2)


_AGENTS: dict[str, Agent] = {}


def configure(agents: dict[str, Agent]) -> type:
    """Attach the research agents before building a worker (tests pass agents with function models).

    Temporal needs the workflow class at module level, and Pydantic AI's plugin registers each
    agent's activities from `__pydantic_ai_agents__` when the worker is built.
    """
    _AGENTS.clear()
    _AGENTS.update(agents)
    ResearchWorkflow.__pydantic_ai_agents__ = [agents[k] for k in ("planner", "reader", "writer", "grader")]
    return ResearchWorkflow


@workflow.defn(name="ResearchWorkflow")
class ResearchWorkflow(PydanticAIWorkflow):
    __pydantic_ai_agents__: list[Agent] = []

    def __init__(self) -> None:
        self.usage: dict[str, RunUsage] = {}

    def _count(self, agent: Agent, result) -> None:
        key = f"{agent.name}|{agent.model if isinstance(agent.model, str) else agent.model.model_name}"
        self.usage.setdefault(key, RunUsage())
        self.usage[key] = self.usage[key] + result.usage

    async def _emit(self, run_id: str, key: str, kind: str, payload: dict) -> None:
        await workflow.execute_activity(acts.emit_event, acts.EventIn(
            run_id=run_id, key=f"{run_id}:{key}", kind=kind, payload=payload), **QUICK)

    @workflow.run
    async def run(self, request: ResearchRequest) -> ResearchResult:
        run_id, conversation_id = request.run_id, request.conversation_id
        deps = ResearchDeps(run_id=run_id, conversation_id=conversation_id)
        await self._emit(run_id, "started", "started", {"question": request.question})
        try:
            return await self._research(request, deps)
        except Exception as exc:  # report the failure, then let Temporal record it too
            cost = await self._record_costs()
            message = str(exc)[:500]
            await self._emit(run_id, "failed", "failed", {"error": message})
            await workflow.execute_activity(acts.finish_run, acts.FinishIn(
                run_id=run_id, status="failed", cost_usd=cost, error=message), **QUICK)
            return ResearchResult(run_id=run_id, status="failed", problems=[message], cost_usd=cost)

    async def _research(self, request: ResearchRequest, deps: ResearchDeps) -> ResearchResult:
        run_id, conversation_id = request.run_id, request.conversation_id
        await workflow.execute_activity(acts.export_catalog, **QUICK)
        earlier = await workflow.execute_activity(acts.load_findings, conversation_id, **QUICK)

        # 1. Plan
        pinned = f"\nThe user pinned episodes {request.scope_episode_ids}." if request.scope_episode_ids else ""
        planned = await _AGENTS["planner"].run(f"Question: {request.question}{pinned}", deps=deps,
                                    usage_limits=PLANNER_LIMITS)
        self._count(_AGENTS["planner"], planned)
        plan = planned.output
        episode_ids = list(dict.fromkeys([*request.scope_episode_ids, *plan.episode_ids]))[:MAX_EPISODES]
        titles = await workflow.execute_activity(acts.episode_titles, episode_ids, **QUICK)
        episode_ids = [e for e in episode_ids if e in titles]
        already = {o.episode_id: o for o in earlier if o.status == "read"}
        await self._emit(run_id, "plan", "plan", {
            "approach": plan.approach, "reader_question": plan.reader_question,
            "episodes": [{"episode_id": e, "title": titles[e], "reused": e in already} for e in episode_ids]})

        # 2. Read, in parallel
        gate = asyncio.Semaphore(READERS_AT_ONCE)

        async def read(episode_id: int) -> ReaderOutcome:
            async with gate:
                await self._emit(run_id, f"reader:{episode_id}:start", "reader",
                                 {"episode_id": episode_id, "status": "reading"})
                try:
                    result = await _AGENTS["reader"].run(
                        f"Episode {episode_id}: {titles[episode_id]}\nQuestion: {plan.reader_question}",
                        deps=deps, usage_limits=READER_LIMITS)
                    self._count(_AGENTS["reader"], result)
                    findings = result.output.model_copy(update={"episode_id": episode_id})
                    outcome = ReaderOutcome(episode_id=episode_id, title=titles[episode_id], status="read",
                                            findings=findings)
                except Exception as exc:  # one failed reader doesn't sink the run
                    outcome = ReaderOutcome(episode_id=episode_id, title=titles[episode_id], status="failed",
                                            error=str(exc)[:300])
                    workflow.logger.warning("reader failed for episode %s: %s", episode_id, outcome.error)
                await self._emit(run_id, f"reader:{episode_id}:done", "reader", {
                    "episode_id": episode_id, "status": outcome.status,
                    "discussed": bool(outcome.findings and outcome.findings.discussed),
                    "findings": len(outcome.findings.findings) if outcome.findings else 0,
                    "error": outcome.error})
                return outcome

        fresh = await asyncio.gather(*(read(e) for e in episode_ids if e not in already))
        await workflow.execute_activity(acts.save_findings, acts.SaveFindingsIn(
            conversation_id=conversation_id, outcomes=list(fresh)), **QUICK)
        outcomes = [already[e] for e in episode_ids if e in already] + list(fresh)
        usable = [o for o in outcomes if o.status == "read"]
        if not usable:
            raise RuntimeError("No episode could be read")

        # 3. Write, then check and revise
        await self._emit(run_id, "writing", "writing", {"episodes": len(usable)})
        digest = findings_digest(usable)
        # The writer must know what is missing, or it reads silence as "nobody said this".
        unread = [f"- [e{o.episode_id}] {o.title}" for o in outcomes if o.status == "failed"]
        missing = ("\n\nEpisodes that could NOT be read (list them in the caveats, and never conclude "
                   "anything about what they or their guests say):\n" + "\n".join(unread)) if unread else ""
        written = await _AGENTS["writer"].run(
            f"Question: {request.question}\nApproach: {plan.approach}\n"
            f"Analysis needed: {plan.needs_analysis}\n\nFindings (JSON):\n{digest}{missing}",
            deps=deps, usage_limits=WRITER_LIMITS)
        self._count(_AGENTS["writer"], written)
        report: ResearchReport = written.output

        revisions, problems = 0, []
        while True:
            problems = await workflow.execute_activity(acts.verify_report, report, **SLOW)
            graded = await _AGENTS["grader"].run(
                f"Question: {request.question}\n\nFindings (JSON):\n{digest}{missing}\n\n"
                f"Report:\n{report.summary}\n\n{report.body_markdown}", usage_limits=GRADER_LIMITS)
            self._count(_AGENTS["grader"], graded)
            grade = graded.output
            await self._emit(run_id, f"grade:{revisions}", "grade", {
                "revision": revisions, "coverage": grade.coverage, "faithfulness": grade.faithfulness,
                "disagreements": grade.disagreements, "citation_problems": problems[:10],
                "passed": grade.passed and not problems})
            if (grade.passed and not problems) or revisions >= MAX_REVISIONS:
                break
            revisions += 1
            fixes = "\n".join(f"- {p}" for p in problems) or "- none"
            written = await _AGENTS["writer"].run(
                f"Revise the report.\nCitation problems (quote exactly from the findings or paraphrase "
                f"without quotation marks):\n{fixes}\nGrader feedback: {grade.feedback}\n"
                "Text inside quotation marks must be copied character for character from a finding's quote; "
                "never shorten or reword it. If you change wording, drop the quotation marks.",
                message_history=written.all_messages(), deps=deps, usage_limits=WRITER_LIMITS)
            self._count(_AGENTS["writer"], written)
            report = written.output

        # 4. Repair what revisions didn't fix, in code: unverified quotes become paraphrases.
        repaired: list[str] = []
        if problems:
            fixed = await workflow.execute_activity(acts.repair_report, report, **SLOW)
            report, repaired = fixed.report, fixed.repaired
            problems = await workflow.execute_activity(acts.verify_report, report, **SLOW)
            await self._emit(run_id, "repaired", "repaired", {"unquoted": repaired, "remaining": problems})

        # 5. Save
        artifact_ids = await workflow.execute_activity(acts.save_artifacts, acts.SaveArtifactsIn(
            conversation_id=conversation_id, run_id=run_id, report=report), **QUICK)
        cost = await self._record_costs()
        await self._emit(run_id, "done", "done", {
            "report_artifact_id": artifact_ids[0], "table_artifact_ids": artifact_ids[1:],
            "title": report.title, "revisions": revisions, "unresolved_problems": problems[:10],
            "repaired_quotes": repaired[:10],
            "cost_usd": round(cost, 4)})
        await workflow.execute_activity(acts.finish_run, acts.FinishIn(
            run_id=run_id, status="completed", cost_usd=cost), **QUICK)
        return ResearchResult(run_id=run_id, status="completed", report_artifact_id=artifact_ids[0],
                              table_artifact_ids=artifact_ids[1:], episodes_read=len(usable),
                              revisions=revisions, problems=problems, repaired=repaired, cost_usd=cost)

    async def _record_costs(self) -> float:
        total = 0.0
        for key, usage in self.usage.items():
            agent_name, model = key.split("|", 1)
            total += await workflow.execute_activity(acts.record_usage, acts.UsageIn(
                model=model, purpose=f"research:{agent_name}", input_tokens=usage.input_tokens or 0,
                output_tokens=usage.output_tokens or 0, cache_read_tokens=usage.cache_read_tokens or 0,
                cache_write_tokens=usage.cache_write_tokens or 0), **QUICK)
        self.usage = {}
        return total
