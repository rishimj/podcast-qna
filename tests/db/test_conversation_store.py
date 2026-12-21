import pytest
from pydantic_ai import Agent
from pydantic_ai.conversation_store import ConversationConflict
from pydantic_ai.models.test import TestModel
from sqlalchemy import func, select

from db.conversation_store import PostgresConversationStore
from db.models import ConversationEntry
from tests.pg import pg_sessions  # noqa: F401


@pytest.fixture
def store(pg_sessions):
    return PostgresConversationStore(pg_sessions)


async def two_turns(store, cid="c1", scope="ip:1"):
    agent = Agent(TestModel(custom_output_text="ok"))
    first = await agent.run("hello", conversation_id=cid)
    await store.save(first, scope=scope)
    loaded = await store.load(cid, scope=scope)
    second = await agent.run("again", conversation=loaded)
    await store.save(second, scope=scope)
    return await store.load(cid, scope=scope)


async def test_history_round_trips_across_turns(store):
    conversation = await two_turns(store)
    prompts = [p.content for m in conversation.messages for p in m.parts if p.part_kind == "user-prompt"]
    assert prompts == ["hello", "again"]
    assert conversation.usage.requests == 2
    assert len(await store.read_history((await store.read_record("c1")).head_id, limit=2)) == 2


async def test_scope_isolates_conversations(store):
    await two_turns(store, "c1", scope="ip:1")
    await two_turns(store, "c2", scope="ip:2")
    assert [r.conversation_id for r in await store.read_records(scope="ip:2")] == ["c2"]
    assert await store.load("c1", scope="ip:2") is None


async def test_stale_revision_is_rejected(store):
    await two_turns(store)
    record = await store.read_record("c1")
    await store.update("c1", title="first title")
    with pytest.raises(ConversationConflict):
        await store.write_record(record, expected_revision="not-the-revision")
    assert (await store.read_record("c1")).title == "first title"


async def test_save_keeps_title_and_delete_collects_entries(store, pg_sessions):
    await two_turns(store, "c1")
    await store.update("c1", title="kept", metadata={"pinned": [3]})
    loaded = await store.load("c1")
    third = await Agent(TestModel(custom_output_text="x")).run("third", conversation=loaded)
    await store.save(third)
    record = await store.read_record("c1")
    assert record.title == "kept" and record.metadata == {"pinned": [3]}

    await two_turns(store, "c2")
    await store.delete("c1")
    assert await store.read_record("c1") is None
    async with pg_sessions() as s:
        remaining = await s.scalar(select(func.count()).select_from(ConversationEntry))
    assert remaining == len((await store.load("c2")).messages)
