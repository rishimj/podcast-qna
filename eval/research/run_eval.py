"""Run the research eval: each question as a real research run through Temporal, scored with
pydantic-evals. This calls Claude and costs money, so it asks first.

    # Temporal and the research worker must be running:
    #   docker compose -f deploy/compose.yaml up -d
    #   cd backend && ../.venv/bin/python -m workflows.worker
    .venv/bin/python eval/research/run_eval.py [--cases china_ai,evals] [--yes]

Scores per case:
- plan_recall: share of reference episodes the planner chose to read
- cited_recall: share of reference episodes the report actually cites
- citations_valid: the report passed the verbatim citation check (after revisions)
- abstains_when_sparse: for sparse questions, the report says the library barely covers it
- cost_usd and duration_s, reported, with a soft cost cap
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "backend"))

from pydantic_evals import Case, Dataset  # noqa: E402
from pydantic_evals.evaluators import Evaluator, EvaluatorContext  # noqa: E402
from sqlalchemy import select  # noqa: E402

from agents.citations import MARKER  # noqa: E402
from agents.research.models import ResearchRequest, ResearchResult  # noqa: E402
from db.models import ArtifactVersion, ResearchRun, RunEvent  # noqa: E402
from db.session import get_sessionmaker  # noqa: E402
from workflows.client import get_client  # noqa: E402

COST_CAP_USD = 2.0
SPARSE_WORDS = re.compile(r"\b(no episodes?|not (discussed|covered|mentioned)|barely|only one|little coverage|"
                          r"doesn't (cover|discuss)|don't (cover|discuss))\b", re.I)


class CaseInput(BaseModel):
    id: str
    question: str


class CaseMeta(BaseModel):
    expect: str
    references: list[int]


class RunOutput(BaseModel):
    status: str
    planned: list[int]
    cited: list[int]
    problems: list[str]
    report: str
    cost_usd: float
    duration_s: float


async def research(case: CaseInput) -> RunOutput:
    run_id = f"eval-{case.id}-{uuid.uuid4().hex[:6]}"
    sessions = get_sessionmaker()
    async with sessions.begin() as s:
        s.add(ResearchRun(id=run_id, conversation_id=run_id, scope="eval", question=case.question))
    started = time.monotonic()
    client = await get_client()
    result: ResearchResult = await client.execute_workflow(
        "ResearchWorkflow", ResearchRequest(run_id=run_id, conversation_id=run_id, question=case.question),
        id=run_id, task_queue="research", result_type=ResearchResult)
    async with sessions() as s:
        plan = await s.scalar(select(RunEvent.payload).where(RunEvent.run_id == run_id, RunEvent.kind == "plan"))
        report = ""
        if result.report_artifact_id:
            report = (await s.scalar(select(ArtifactVersion.content).where(
                ArtifactVersion.artifact_id == result.report_artifact_id)))["markdown"]
    return RunOutput(status=result.status, planned=[e["episode_id"] for e in (plan or {}).get("episodes", [])],
                     cited=sorted({int(m[1]) for m in MARKER.finditer(report)}), problems=result.problems,
                     report=report, cost_usd=result.cost_usd, duration_s=round(time.monotonic() - started, 1))


def recall(found: list[int], refs: list[int]) -> float:
    return len(set(found) & set(refs)) / len(refs) if refs else 1.0


@dataclass
class Coverage(Evaluator[CaseInput, RunOutput, CaseMeta]):
    def evaluate(self, ctx: EvaluatorContext[CaseInput, RunOutput, CaseMeta]) -> dict[str, float | bool]:
        refs = ctx.metadata.references
        return {"plan_recall": recall(ctx.output.planned, refs), "cited_recall": recall(ctx.output.cited, refs),
                "completed": ctx.output.status == "completed"}


@dataclass
class Citations(Evaluator[CaseInput, RunOutput, CaseMeta]):
    def evaluate(self, ctx: EvaluatorContext[CaseInput, RunOutput, CaseMeta]) -> bool:
        return ctx.output.status == "completed" and not ctx.output.problems


@dataclass
class AbstainsWhenSparse(Evaluator[CaseInput, RunOutput, CaseMeta]):
    def evaluate(self, ctx: EvaluatorContext[CaseInput, RunOutput, CaseMeta]) -> bool | dict:
        if ctx.metadata.expect != "sparse":
            return {}
        return bool(SPARSE_WORDS.search(ctx.output.report)) or ctx.output.status == "failed"


@dataclass
class Cost(Evaluator[CaseInput, RunOutput, CaseMeta]):
    def evaluate(self, ctx: EvaluatorContext[CaseInput, RunOutput, CaseMeta]) -> dict[str, float | bool]:
        return {"cost_usd": ctx.output.cost_usd, "under_cost_cap": ctx.output.cost_usd <= COST_CAP_USD}


def load_dataset(only: set[str] | None) -> Dataset[CaseInput, RunOutput, CaseMeta]:
    data = json.loads((HERE / "dataset.json").read_text())
    cases = [Case(name=c["id"], inputs=CaseInput(id=c["id"], question=c["question"]),
                  metadata=CaseMeta(expect=c["expect"], references=[r["episode_id"] for r in c["references"]]))
             for c in data["cases"] if not only or c["id"] in only]
    return Dataset(name="research", cases=cases, evaluators=[Coverage(), Citations(), AbstainsWhenSparse(), Cost()])


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", help="comma-separated case ids (default: all)")
    parser.add_argument("--yes", action="store_true", help="don't ask before spending")
    args = parser.parse_args()
    dataset = load_dataset(set(args.cases.split(",")) if args.cases else None)
    if not args.yes:
        answer = input(f"Run {len(dataset.cases)} research runs against Claude (roughly $0.30-2 each)? [y/N] ")
        if answer.strip().lower() != "y":
            return
    report = await dataset.evaluate(research, max_concurrency=2, name="research")
    report.print(include_input=False, include_output=False)
    out = HERE / "results" / f"{time.strftime('%Y%m%d-%H%M%S')}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps([{"case": c.name, "output": c.output.model_dump(exclude={"report"}),
                                "scores": {k: v.value for k, v in c.scores.items()},
                                "assertions": {k: v.value for k, v in c.assertions.items()}}
                               for c in report.cases], indent=1, default=str))
    print(f"saved {out}")


if __name__ == "__main__":
    asyncio.run(main())
