"""Pydantic AI `ConversationStore` on Postgres.

The chat endpoint hands this to the UI adapter with `manage_message_history='server'`, so the
server owns history: clients send only the new message, and history is never trusted from them.

Records carry a `revision`; every write checks it under `SELECT ... FOR UPDATE`, so two
concurrent saves of one conversation can't silently overwrite each other.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Sequence
from typing import Any

from pydantic import TypeAdapter
from pydantic_ai.conversation_store import (
    ConversationConflict,
    ConversationDetails,
    ConversationEntry,
    ConversationRecord,
    ConversationStore,
)
from sqlalchemy import delete, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from db.models import Conversation
from db.models import ConversationEntry as EntryRow

_records = TypeAdapter(ConversationRecord)
_entries = TypeAdapter(ConversationEntry)

_HISTORY = text(
    """
    WITH RECURSIVE walk(id, parent_id, entry, depth) AS (
        SELECT id, parent_id, entry, 0 FROM conversation_entries WHERE id = :head
        UNION ALL
        SELECT e.id, e.parent_id, e.entry, w.depth + 1
        FROM conversation_entries e JOIN walk w ON e.id = w.parent_id
        WHERE CAST(:lim AS integer) IS NULL OR w.depth + 1 < :lim
    )
    SELECT entry FROM walk ORDER BY depth DESC
    """
)

# Entries no record can reach any more, after a delete. Forks share entries, so this walks
# from every remaining head and branch tip rather than deleting by conversation.
_GARBAGE = text(
    """
    WITH RECURSIVE tips(id) AS (
        SELECT head_id FROM conversations WHERE head_id IS NOT NULL
        UNION SELECT jsonb_array_elements_text(record->'branches') FROM conversations
    ), reachable(id, parent_id) AS (
        SELECT e.id, e.parent_id FROM conversation_entries e JOIN tips t ON e.id = t.id
        UNION SELECT e.id, e.parent_id FROM conversation_entries e JOIN reachable r ON e.id = r.parent_id
    )
    DELETE FROM conversation_entries WHERE id NOT IN (SELECT id FROM reachable)
    """
)


def _dump_record(record: ConversationRecord) -> dict[str, Any]:
    return _records.dump_python(record, mode="json")


def _row_values(record: ConversationRecord) -> dict[str, Any]:
    return {"scope": record.scope, "title": record.title, "head_id": record.head_id,
            "revision": record.revision, "record": _dump_record(record), "updated_at": record.updated_at}


class PostgresConversationStore(ConversationStore):
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def read_record(self, conversation_id: str) -> ConversationRecord | None:
        async with self._sessions() as session:
            data = await session.scalar(select(Conversation.record).where(Conversation.id == conversation_id))
        return _records.validate_python(data) if data is not None else None

    async def read_records(self, *, scope: str | None = None, limit: int | None = None) -> Sequence[ConversationRecord]:
        query = select(Conversation.record).order_by(Conversation.updated_at.desc()).limit(limit)
        if scope is not None:
            query = query.where(Conversation.scope == scope)
        async with self._sessions() as session:
            rows = (await session.scalars(query)).all()
        return [_records.validate_python(r) for r in rows]

    async def read_entry(self, entry_id: str) -> ConversationEntry:
        async with self._sessions() as session:
            data = await session.scalar(select(EntryRow.entry).where(EntryRow.id == entry_id))
        if data is None:
            raise KeyError(entry_id)
        return _entries.validate_python(data)

    async def read_history(self, head_id: str | None, *, limit: int | None = None) -> list[ConversationEntry]:
        """One recursive query instead of the base class's one round trip per message."""
        if head_id is None or limit == 0:
            return []
        async with self._sessions() as session:
            rows = (await session.execute(_HISTORY, {"head": head_id, "lim": limit})).scalars().all()
        return [_entries.validate_python(r) for r in rows]

    async def write_record(self, record: ConversationRecord, *, new_entries: Sequence[ConversationEntry] = (),
                           expected_revision: str | None) -> None:
        try:
            async with self._sessions.begin() as session:
                stored = await session.scalar(
                    select(Conversation).where(Conversation.id == record.conversation_id).with_for_update()
                )
                if (stored.revision if stored else None) != expected_revision:
                    raise ConversationConflict(record.conversation_id)
                new_ids = {e.id for e in new_entries}
                if record.head_id is not None and record.head_id not in new_ids:
                    exists = await session.scalar(select(EntryRow.id).where(EntryRow.id == record.head_id))
                    if exists is None:
                        raise ConversationConflict(record.conversation_id)
                if new_entries:
                    await session.execute(
                        insert(EntryRow).on_conflict_do_nothing(index_elements=["id"]),
                        [{"id": e.id, "parent_id": e.parent_id, "entry": _entries.dump_python(e, mode="json")}
                         for e in new_entries],
                    )
                if stored is None:
                    session.add(Conversation(id=record.conversation_id, **_row_values(record)))
                else:
                    # A save keeps title and metadata, which only write_details changes.
                    kept = _records.validate_python(stored.record)
                    record = dataclasses.replace(record, title=kept.title, metadata=kept.metadata)
                    for key, value in _row_values(record).items():
                        setattr(stored, key, value)
        except IntegrityError as exc:  # two first saves of the same new conversation raced
            raise ConversationConflict(record.conversation_id) from exc

    async def write_details(self, conversation_id: str, details: ConversationDetails, *,
                            expected_revision: str,
                            expected: ConversationDetails | None = None) -> ConversationRecord:
        async with self._sessions.begin() as session:
            stored = await session.scalar(
                select(Conversation).where(Conversation.id == conversation_id).with_for_update()
            )
            if stored is None or stored.revision != expected_revision:
                raise ConversationConflict(conversation_id)
            record = _records.validate_python(stored.record)
            if expected and any(getattr(record, k) != v for k, v in expected.items()):
                raise ConversationConflict(conversation_id)
            changes = {k: details[k] for k in ("title", "metadata") if k in details}
            record = dataclasses.replace(record, **changes)
            stored.title, stored.record = record.title, _dump_record(record)
        return record

    async def delete_record(self, conversation_id: str, *, expected_revision: str) -> None:
        async with self._sessions.begin() as session:
            result = await session.execute(
                delete(Conversation).where(Conversation.id == conversation_id,
                                           Conversation.revision == expected_revision)
            )
            if result.rowcount == 0:
                raise ConversationConflict(conversation_id)
            await session.execute(_GARBAGE)
