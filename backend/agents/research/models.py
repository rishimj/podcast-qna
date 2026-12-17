"""Typed inputs and outputs of a research run. Everything here crosses Temporal activity
boundaries, so it is all plain Pydantic data."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

MAX_EPISODES = 20


class ResearchRequest(BaseModel):
    run_id: str
    conversation_id: str
    question: str = Field(max_length=2000)
    scope_episode_ids: list[int] = Field(default_factory=list, description="Pinned episodes, if any")


class ResearchPlan(BaseModel):
    approach: str = Field(description="One or two sentences on how the question will be answered")
    episode_ids: list[int] = Field(max_length=MAX_EPISODES, description="Episodes to read, most relevant first")
    reader_question: str = Field(description="What each reader should look for in its episode")
    needs_analysis: bool = Field(
        default=False, description="True if counting, grouping or charting across episodes is needed")


class FindingQuote(BaseModel):
    text: str = Field(description="Exact words from the transcript")
    chunk_index: int = Field(description="The ⟦c..⟧ mark before the quote")


class Finding(BaseModel):
    point: str = Field(description="One claim the episode makes that bears on the question")
    quotes: list[FindingQuote] = Field(default_factory=list, max_length=4)


class EpisodeFindings(BaseModel):
    episode_id: int
    discussed: bool = Field(description="False if the episode does not address the question")
    summary: str = Field(description="Two sentences at most")
    findings: list[Finding] = Field(default_factory=list, max_length=8)
    topics: list[str] = Field(default_factory=list, max_length=8, description="Short topic labels")


class ReaderOutcome(BaseModel):
    episode_id: int
    title: str
    status: Literal["read", "failed"]
    findings: EpisodeFindings | None = None
    error: str | None = None


class ReportTable(BaseModel):
    title: str
    columns: list[str]
    rows: list[list[str | int | float | None]]


class ResearchReport(BaseModel):
    title: str
    summary: str = Field(description="Three to five sentences answering the question, with citations")
    body_markdown: str = Field(
        description="The full report in markdown. Cite every claim as [[e<episode_id>:c<chunk_index>]] and "
                    "put exact words in double quotes before the citation.")
    tables: list[ReportTable] = Field(default_factory=list, max_length=3)
    episodes_without_coverage: list[int] = Field(
        default_factory=list, description="Episodes read that did not discuss the question")


class Grade(BaseModel):
    coverage: int = Field(ge=1, le=5, description="Uses the findings from every relevant episode")
    faithfulness: int = Field(ge=1, le=5, description="Claims match the findings; nothing invented")
    disagreements: int = Field(ge=1, le=5, description="States where guests disagree, if they do")
    feedback: str = Field(description="Concrete fixes, or 'none'")

    @property
    def passed(self) -> bool:
        return min(self.coverage, self.faithfulness, self.disagreements) >= 4


class ResearchResult(BaseModel):
    run_id: str
    status: Literal["completed", "failed"]
    report_artifact_id: str | None = None
    table_artifact_ids: list[str] = Field(default_factory=list)
    episodes_read: int = 0
    revisions: int = 0
    problems: list[str] = Field(default_factory=list)
    repaired: list[str] = Field(default_factory=list, description="Misquotes unquoted in code after revisions")
    cost_usd: float = 0.0
