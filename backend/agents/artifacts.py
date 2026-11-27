"""Versioned artifacts: summaries, notes and tables shown in the chat's side panel.

v1 artifacts are data only (markdown text or a table); the UI renders them, and no
agent-written HTML or script ever runs in the app's page.
"""

from __future__ import annotations

import uuid
from typing import Any, Literal

from pydantic import BaseModel
from pydantic_ai import ModelRetry
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from db.models import Artifact, ArtifactVersion

ArtifactKind = Literal["markdown", "table"]
MAX_MARKDOWN_CHARS = 60_000
MAX_TABLE_ROWS = 500


class ArtifactRef(BaseModel):
    artifact_id: str
    kind: ArtifactKind
    title: str
    version: int


def content_for(kind: str, markdown: str | None, table: dict[str, Any] | None) -> dict[str, Any]:
    if kind == "markdown":
        if not markdown:
            raise ModelRetry("A markdown artifact needs `markdown`.")
        if len(markdown) > MAX_MARKDOWN_CHARS:
            raise ModelRetry(f"Keep artifacts under {MAX_MARKDOWN_CHARS} characters.")
        return {"markdown": markdown}
    if not table:
        raise ModelRetry("A table artifact needs `table` with columns and rows.")
    if len(table["rows"]) > MAX_TABLE_ROWS:
        raise ModelRetry(f"Tables are limited to {MAX_TABLE_ROWS} rows.")
    if any(len(row) != len(table["columns"]) for row in table["rows"]):
        raise ModelRetry("Every table row needs one value per column.")
    return {"table": table}


async def create(sessions: async_sessionmaker[AsyncSession], conversation_id: str, kind: str, title: str,
                 content: dict[str, Any], run_id: str | None) -> ArtifactRef:
    artifact_id = f"art_{uuid.uuid4().hex[:12]}"
    async with sessions.begin() as session:
        session.add(Artifact(id=artifact_id, conversation_id=conversation_id, kind=kind, title=title,
                             current_version=1))
        await session.flush()
        session.add(ArtifactVersion(artifact_id=artifact_id, version=1, content=content, run_id=run_id))
    return ArtifactRef(artifact_id=artifact_id, kind=kind, title=title, version=1)


async def update(sessions: async_sessionmaker[AsyncSession], conversation_id: str, artifact_id: str,
                 markdown: str | None, table: dict[str, Any] | None, run_id: str | None) -> ArtifactRef:
    async with sessions.begin() as session:
        artifact = await session.scalar(
            select(Artifact).where(Artifact.id == artifact_id, Artifact.conversation_id == conversation_id)
            .with_for_update()
        )
        if artifact is None:
            raise ModelRetry(f"No artifact {artifact_id} in this conversation.")
        content = content_for(artifact.kind, markdown, table)
        artifact.current_version += 1
        session.add(ArtifactVersion(artifact_id=artifact_id, version=artifact.current_version,
                                    content=content, run_id=run_id))
        return ArtifactRef(artifact_id=artifact_id, kind=artifact.kind, title=artifact.title,
                           version=artifact.current_version)


async def list_for_conversation(sessions: async_sessionmaker[AsyncSession], conversation_id: str) -> list[dict]:
    async with sessions() as session:
        rows = await session.execute(
            select(Artifact, ArtifactVersion)
            .join(ArtifactVersion, ArtifactVersion.artifact_id == Artifact.id)
            .where(Artifact.conversation_id == conversation_id)
            .order_by(Artifact.created_at, ArtifactVersion.version)
        )
        out: dict[str, dict] = {}
        for artifact, version in rows:
            entry = out.setdefault(artifact.id, {"artifact_id": artifact.id, "kind": artifact.kind,
                                                 "title": artifact.title, "versions": []})
            entry["versions"].append({"version": version.version, "content": version.content})
    return list(out.values())


async def latest(sessions: async_sessionmaker[AsyncSession], conversation_id: str, artifact_id: str) -> dict | None:
    async with sessions() as session:
        row = (await session.execute(
            select(Artifact, ArtifactVersion)
            .join(ArtifactVersion, (ArtifactVersion.artifact_id == Artifact.id)
                  & (ArtifactVersion.version == Artifact.current_version))
            .where(Artifact.id == artifact_id, Artifact.conversation_id == conversation_id)
        )).first()
    if row is None:
        return None
    artifact, version = row
    return {"artifact_id": artifact.id, "kind": artifact.kind, "title": artifact.title,
            "version": version.version, "content": version.content}
