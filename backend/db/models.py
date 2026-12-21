"""Postgres schema for the app.

Episode ids are carried over unchanged from the SQLite `podcasts` table, because the
Pinecone vectors store them as `podcast_id` metadata.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSONB, list[Any]: JSONB}


def _created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


# --- Library -------------------------------------------------------------------------------


class Episode(Base):
    __tablename__ = "episodes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    filename: Mapped[str] = mapped_column(Text, unique=True)
    title: Mapped[str] = mapped_column(Text)
    show: Mapped[str | None] = mapped_column(Text)
    published_on: Mapped[date | None] = mapped_column(Date, index=True)
    source_url: Mapped[str | None] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)
    char_count: Mapped[int] = mapped_column(Integer)
    word_count: Mapped[int] = mapped_column(Integer)
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created()

    chunks: Mapped[list[Chunk]] = relationship(back_populates="episode", order_by="Chunk.chunk_index")

    __table_args__ = (Index("ix_episodes_show", "show"),)


class Chunk(Base):
    __tablename__ = "chunks"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    episode_id: Mapped[int] = mapped_column(ForeignKey("episodes.id", ondelete="CASCADE"))
    chunk_index: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    char_start: Mapped[int | None] = mapped_column(Integer)
    char_end: Mapped[int | None] = mapped_column(Integer)

    episode: Mapped[Episode] = relationship(back_populates="chunks")

    __table_args__ = (UniqueConstraint("episode_id", "chunk_index"),)


class Summary(Base):
    __tablename__ = "summaries"

    episode_id: Mapped[int] = mapped_column(
        ForeignKey("episodes.id", ondelete="CASCADE"), primary_key=True
    )
    summary: Mapped[str] = mapped_column(Text)
    summary_type: Mapped[str] = mapped_column(String(32), default="detailed")
    generated_at: Mapped[datetime] = _created()


class EpisodeMetadata(Base):
    """Structured metadata from the maintenance agent (guests, chapters, topics)."""

    __tablename__ = "episode_metadata"

    episode_id: Mapped[int] = mapped_column(
        ForeignKey("episodes.id", ondelete="CASCADE"), primary_key=True
    )
    data: Mapped[dict[str, Any]]
    model: Mapped[str] = mapped_column(Text)
    extracted_at: Mapped[datetime] = _created()


# --- Chat ----------------------------------------------------------------------------------


class Conversation(Base):
    """A Pydantic AI `ConversationRecord`, stored whole in `record` with its lookup fields beside it.

    Written only through `db.conversation_store.PostgresConversationStore`.
    """

    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    scope: Mapped[str | None] = mapped_column(String(128), index=True)
    title: Mapped[str | None] = mapped_column(Text)
    head_id: Mapped[str | None] = mapped_column(String(64))
    revision: Mapped[str] = mapped_column(String(64))
    record: Mapped[dict[str, Any]]
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class ConversationEntry(Base):
    """One message in a conversation log. Entries can be shared between a conversation and its forks."""

    __tablename__ = "conversation_entries"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    parent_id: Mapped[str | None] = mapped_column(String(64), index=True)
    entry: Mapped[dict[str, Any]]
    created_at: Mapped[datetime] = _created()


# --- Artifacts -----------------------------------------------------------------------------


class Artifact(Base):
    __tablename__ = "artifacts"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    # No foreign key: artifacts are written during a run, before the conversation store saves
    # the conversation's first turn.
    conversation_id: Mapped[str] = mapped_column(String(64), index=True)
    kind: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(Text)
    current_version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ArtifactVersion(Base):
    """Small artifacts keep their content inline; large ones point into the workspace."""

    __tablename__ = "artifact_versions"

    artifact_id: Mapped[str] = mapped_column(
        ForeignKey("artifacts.id", ondelete="CASCADE"), primary_key=True
    )
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    content: Mapped[dict[str, Any] | None]
    workspace_path: Mapped[str | None] = mapped_column(Text)
    run_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = _created()


# --- Research runs -------------------------------------------------------------------------


class ResearchRun(Base):
    __tablename__ = "research_runs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # Temporal workflow id
    conversation_id: Mapped[str] = mapped_column(String(64), index=True)  # no FK, as for artifacts
    scope: Mapped[str | None] = mapped_column(String(128), index=True)  # who started it, for limits
    question: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="running")
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = _created()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RunEvent(Base):
    """Progress events for SSE. `event_key` makes writes idempotent across activity retries."""

    __tablename__ = "run_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("research_runs.id", ondelete="CASCADE"))
    event_key: Mapped[str] = mapped_column(String(200), unique=True)
    kind: Mapped[str] = mapped_column(String(32))
    payload: Mapped[dict[str, Any]]
    created_at: Mapped[datetime] = _created()

    __table_args__ = (Index("ix_run_events_run_id_id", "run_id", "id"),)


# --- Cost and abuse ------------------------------------------------------------------------


class LlmUsage(Base):
    __tablename__ = "llm_usage"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = _created()
    model: Mapped[str] = mapped_column(Text)
    purpose: Mapped[str] = mapped_column(Text)
    agent: Mapped[str | None] = mapped_column(Text)
    run_id: Mapped[str | None] = mapped_column(String(64), index=True)
    input_tokens: Mapped[int] = mapped_column(Integer)
    output_tokens: Mapped[int] = mapped_column(Integer)
    cache_write_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cache_read_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float)

    __table_args__ = (Index("ix_llm_usage_created_at", "created_at"),)


class ApiRequest(Base):
    __tablename__ = "api_requests"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = _created()
    ip: Mapped[str] = mapped_column(String(64))
    path: Mapped[str] = mapped_column(Text)

    __table_args__ = (Index("ix_api_requests_created_at_ip", "created_at", "ip"),)


# --- Evals ---------------------------------------------------------------------------------


class EvalRun(Base):
    __tablename__ = "eval_runs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    dataset: Mapped[str] = mapped_column(Text)
    system: Mapped[str] = mapped_column(Text)  # e.g. "corrective_rag", "episode_agent"
    git_sha: Mapped[str | None] = mapped_column(String(40))
    summary: Mapped[dict[str, Any]]
    created_at: Mapped[datetime] = _created()


class EvalResult(Base):
    __tablename__ = "eval_results"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    eval_run_id: Mapped[str] = mapped_column(ForeignKey("eval_runs.id", ondelete="CASCADE"))
    case_id: Mapped[str] = mapped_column(Text)
    scores: Mapped[dict[str, Any]]
    output: Mapped[dict[str, Any] | None]
    cost_usd: Mapped[float | None] = mapped_column(Float)
    duration_s: Mapped[float | None] = mapped_column(Float)

    __table_args__ = (UniqueConstraint("eval_run_id", "case_id"),)
