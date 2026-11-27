"""v2 API: the agent chat.

POST /api/v2/chat streams one chat turn in the Vercel AI SDK UI-message protocol (SDK v7, which
carries tool approval requests; v7 uses the same wire). The server owns conversation history: clients send only the new
message, and history comes from Postgres, never from the client.

Conversations are scoped to the caller (a hash of their IP), so one visitor can't list or read
another's chats. There are no accounts yet.
"""

from __future__ import annotations

import hashlib
import logging
import re
from datetime import datetime
from functools import lru_cache
from types import SimpleNamespace

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from pydantic_ai.ui.vercel_ai import VercelAIAdapter
from sqlalchemy import select

from agents import artifacts
from agents.chat import USAGE_LIMITS, ChatDeps, build_chat_agent, chat_model_name
from api.safeguards import MAX_MESSAGE_CHARS
from db.conversation_store import PostgresConversationStore
from db.models import Episode
from db.session import get_sessionmaker
from tools.library import Library
from tools.models import EpisodeRef
from tools.search_index import PineconeSearchIndex

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v2")

CONVERSATION_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,}$")
MAX_PINNED = 5
SDK_VERSION = 7  # same wire as v6, which added tool approval parts


@lru_cache(maxsize=1)
def services() -> SimpleNamespace:
    sessions = get_sessionmaker()
    library = Library(sessions, PineconeSearchIndex())
    return SimpleNamespace(sessions=sessions, library=library, store=PostgresConversationStore(sessions),
                           agent=build_chat_agent(library))


@lru_cache(maxsize=1)
def email_service():
    """The SMTP service, or None when it isn't configured."""
    from search.email_service import EmailService

    try:
        return EmailService()
    except Exception as exc:
        logger.warning("Email disabled for the chat agent: %s", exc)
        return None


def caller_scope(request: Request) -> str:
    from api.controller import guard

    ip = guard.client_ip(request.headers, request.client.host if request.client else None)
    return "ip:" + hashlib.sha256(ip.encode()).hexdigest()[:24]


def bad_request(message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=400)


def last_user_text(messages: list) -> str:
    for message in reversed(messages or []):
        if isinstance(message, dict) and message.get("role") == "user":
            return " ".join(p.get("text", "") for p in message.get("parts", []) if isinstance(p, dict))
    return ""


def record_cost(model: str):
    """Write the run's usage to llm_usage, which the daily spend cap reads."""
    from search.claude_llm import record_usage

    def on_complete(result) -> None:
        usage = result.usage()
        cache_read, cache_write = usage.cache_read_tokens or 0, usage.cache_write_tokens or 0
        # Pydantic AI counts cached tokens inside input_tokens; the cost table prices them apart.
        record_usage(model.split(":")[-1], "chat_agent", SimpleNamespace(
            input_tokens=max(0, (usage.input_tokens or 0) - cache_read - cache_write),
            output_tokens=usage.output_tokens or 0,
            cache_creation_input_tokens=cache_write,
            cache_read_input_tokens=cache_read,
        ))

    return on_complete


@router.post("/chat")
async def chat(request: Request) -> Response:
    try:
        body = await request.json()  # Starlette caches the body, so the adapter can read it again
    except ValueError:
        return bad_request("Request body must be JSON")
    conversation_id = body.get("id")
    if not isinstance(conversation_id, str) or not CONVERSATION_ID.match(conversation_id):
        return bad_request("id must be 1-64 letters, digits, '-' or '_'")
    if len(last_user_text(body.get("messages"))) > MAX_MESSAGE_CHARS:
        return bad_request(f"Messages are limited to {MAX_MESSAGE_CHARS} characters")
    pinned_ids = [i for i in body.get("pinned_episode_ids") or [] if isinstance(i, int)][:MAX_PINNED]
    email_to = body.get("email_to") or None
    if email_to is not None and (not isinstance(email_to, str) or not EMAIL.match(email_to)):
        return bad_request("email_to is not a valid email address")

    s = services()
    pinned: list[EpisodeRef] = []
    if pinned_ids:
        async with s.sessions() as session:
            rows = await session.execute(
                select(Episode.id, Episode.title, Episode.show, Episode.published_on)
                .where(Episode.id.in_(pinned_ids)))
            pinned = [EpisodeRef(episode_id=r[0], title=r[1], show=r[2], published_on=r[3]) for r in rows]

    from api import controller

    deps = ChatDeps(library=s.library, sessions=s.sessions, conversation_id=conversation_id, pinned=pinned,
                    notion=controller.notion_service, email=email_service(), email_to=email_to)
    model = chat_model_name()
    return await VercelAIAdapter.dispatch_request(
        request,
        agent=s.agent,
        deps=deps,
        sdk_version=SDK_VERSION,
        conversation_store=s.store,
        conversation_scope=caller_scope(request),
        manage_message_history="server",
        conversation_id=conversation_id,
        usage_limits=USAGE_LIMITS,
        on_complete=record_cost(model),
    )


@router.get("/conversations")
async def list_conversations(request: Request) -> dict:
    s = services()
    records = await s.store.read_records(scope=caller_scope(request), limit=50)
    out = []
    for record in records:
        title = record.title
        if title is None:  # name it after its first question, once
            conversation = await s.store.load(record.conversation_id, limit=None, scope=record.scope)
            first = next((p.content for m in (conversation.messages if conversation else [])
                          for p in m.parts if p.part_kind == "user-prompt" and isinstance(p.content, str)), "")
            title = (first[:60] + "…") if len(first) > 60 else (first or "New chat")
            try:
                await s.store.update(record.conversation_id, title=title, scope=record.scope)
            except Exception:  # a concurrent save; the title is set next time
                pass
        out.append({"id": record.conversation_id, "title": title,
                    "updated_at": record.updated_at.isoformat() if isinstance(record.updated_at, datetime)
                    else record.updated_at})
    return {"conversations": out}


@router.get("/conversations/{conversation_id}")
async def get_conversation(conversation_id: str, request: Request) -> Response:
    s = services()
    conversation = await s.store.load(conversation_id, scope=caller_scope(request))
    if conversation is None:
        return JSONResponse({"error": "Conversation not found"}, status_code=404)
    messages = VercelAIAdapter.dump_messages(conversation.messages, sdk_version=SDK_VERSION)
    return JSONResponse({
        "id": conversation_id,
        "messages": [m.model_dump(mode="json", by_alias=True, exclude_none=True) for m in messages],
        "artifacts": await artifacts.list_for_conversation(s.sessions, conversation_id),
    })


@router.delete("/conversations/{conversation_id}")
async def delete_conversation(conversation_id: str, request: Request) -> Response:
    s = services()
    scope = caller_scope(request)
    if await s.store.load(conversation_id, limit=0, scope=scope) is None:
        return JSONResponse({"error": "Conversation not found"}, status_code=404)
    await s.store.delete(conversation_id, scope=scope)
    return Response(status_code=204)


@router.get("/episodes")
async def episodes(q: str | None = None, limit: int = 50) -> dict:
    """The catalog, for the episode picker that pins episodes to a chat."""
    listing = await services().library.list_episodes(title_contains=q or None, limit=min(limit, 200))
    return listing.model_dump(mode="json")


@router.get("/artifacts/{conversation_id}")
async def conversation_artifacts(conversation_id: str, request: Request) -> Response:
    s = services()
    if await s.store.load(conversation_id, limit=0, scope=caller_scope(request)) is None:
        return JSONResponse({"artifacts": []})
    return JSONResponse({"artifacts": await artifacts.list_for_conversation(s.sessions, conversation_id)})



@router.get("/passage")
async def passage(episode_id: int, chunk_index: int) -> Response:
    """The transcript around a citation, for the citation viewer."""
    from tools.library import LibraryError

    library = services().library
    try:
        found = await library.read_passage(episode_id, chunk_index, before=1, after=1)
        info = await library.get_episode_info(episode_id)
    except LibraryError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    return JSONResponse({"episode_id": episode_id, "chunk_index": chunk_index, "title": info.title,
                         "show": info.show, "published_on": info.published_on.isoformat() if info.published_on
                         else None, "source_url": info.source_url, "text": found.text})
