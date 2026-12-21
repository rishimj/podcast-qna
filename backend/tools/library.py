"""Read access to the podcast library: the logic behind every read tool.

Tools are thin wrappers over `Library`, so the same code serves our agents (in-process MCP)
and outside MCP clients (HTTP). Errors an agent can act on raise `LibraryError` with a
message written for the model.
"""

from __future__ import annotations

import re
from datetime import date

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from db.models import Chunk, Episode, EpisodeMetadata, Summary
from tools.models import (
    ChunkHit,
    EpisodeHit,
    EpisodeInfo,
    EpisodeList,
    EpisodeListing,
    GrepMatch,
    GrepResult,
    Passage,
    TranscriptPage,
)
from tools.search_index import SearchIndex

MAX_TOP_K = 20
MAX_PAGE_CHARS = 80_000
DEFAULT_PAGE_CHARS = 60_000
MAX_PASSAGE_SPAN = 10
MAX_GREP_MATCHES = 50
MAX_PATTERN_CHARS = 200
GREP_TIMEOUT_MS = 2_000
SNIPPET_RADIUS = 150


CHUNK_MARK = "⟦c{}⟧"


def with_chunk_marks(content: str, start: int, end: int, chunk_starts) -> str:
    """content[start:end] with ⟦c<i>⟧ inserted where each chunk begins.

    Chunks overlap; text between two marks belongs to the earlier chunk (and is also in the
    tail of the one before), which is what citation checks look at.
    """
    marks = [(pos, idx) for idx, pos in chunk_starts if pos is not None and start <= pos < end]
    if not marks:
        return content[start:end]
    pieces, cursor = [], start
    for pos, idx in sorted(marks):
        pieces += [content[cursor:pos], CHUNK_MARK.format(idx)]
        cursor = pos
    pieces.append(content[cursor:end])
    return "".join(pieces)


class LibraryError(Exception):
    """A problem the model can fix by calling the tool differently."""


def _clamp(value: int, low: int, high: int) -> int:
    return max(low, min(high, value))


class Library:
    def __init__(self, sessions: async_sessionmaker[AsyncSession], index: SearchIndex) -> None:
        self._sessions = sessions
        self._index = index

    async def _episode(self, session: AsyncSession, episode_id: int) -> Episode:
        episode = await session.get(Episode, episode_id)
        if episode is None:
            raise LibraryError(
                f"No episode with id {episode_id}. Use list_episodes or search_library to find ids."
            )
        return episode

    # --- search ------------------------------------------------------------------------

    async def search_library(self, query: str, top_k: int = 5, mode: str = "fast") -> list[EpisodeHit]:
        if not query.strip():
            raise LibraryError("query is empty")
        scores = await self._index.search_episodes(query, _clamp(top_k, 1, MAX_TOP_K), mode)
        if not scores:
            return []
        async with self._sessions() as session:
            rows = await session.execute(
                select(Episode.id, Episode.title, Episode.show, Episode.published_on,
                       func.left(Episode.content, 200))
                .where(Episode.id.in_([s.episode_id for s in scores]))
            )
            by_id = {row[0]: row for row in rows}
        hits = []
        for s in scores:
            row = by_id.get(s.episode_id)
            if row is None:  # in the vector index but not the database
                continue
            hits.append(EpisodeHit(episode_id=row[0], title=row[1], show=row[2], published_on=row[3],
                                   preview=row[4], match_score=round(s.match_score, 4)))
        return hits

    async def search_episode(self, episode_id: int, query: str, top_k: int = 5) -> list[ChunkHit]:
        if not query.strip():
            raise LibraryError("query is empty")
        async with self._sessions() as session:
            await self._episode(session, episode_id)
            scores = await self._index.search_chunks(query, episode_id, _clamp(top_k, 1, MAX_TOP_K))
            if not scores:
                return []
            rows = await session.execute(
                select(Chunk.chunk_index, Chunk.content, Chunk.char_start)
                .where(Chunk.episode_id == episode_id,
                       Chunk.chunk_index.in_([s.chunk_index for s in scores]))
            )
            by_index = {row[0]: row for row in rows}
        return [
            ChunkHit(chunk_index=s.chunk_index, text=by_index[s.chunk_index][1], score=round(s.score, 4),
                     char_start=by_index[s.chunk_index][2])
            for s in scores if s.chunk_index in by_index
        ]

    # --- reading -----------------------------------------------------------------------

    async def read_passage(self, episode_id: int, chunk_index: int, before: int = 1,
                           after: int = 1) -> Passage:
        before, after = _clamp(before, 0, MAX_PASSAGE_SPAN), _clamp(after, 0, MAX_PASSAGE_SPAN)
        async with self._sessions() as session:
            episode = await self._episode(session, episode_id)
            chunks = (await session.scalars(
                select(Chunk).where(Chunk.episode_id == episode_id,
                                    Chunk.chunk_index.between(chunk_index - before, chunk_index + after))
                .order_by(Chunk.chunk_index)
            )).all()
        if not any(c.chunk_index == chunk_index for c in chunks):
            raise LibraryError(f"Episode {episode_id} has no chunk {chunk_index}.")
        first, last = chunks[0], chunks[-1]
        if first.char_start is not None and last.char_end is not None:
            body = episode.content[first.char_start:last.char_end]  # chunks overlap; slice the source
        else:
            body = "\n".join(c.content for c in chunks)
        return Passage(episode_id=episode_id, first_chunk=first.chunk_index,
                       last_chunk=last.chunk_index, text=body)

    async def read_transcript(self, episode_id: int, offset: int = 0,
                              max_chars: int = DEFAULT_PAGE_CHARS, mark_chunks: bool = True) -> TranscriptPage:
        """A page of the transcript. With `mark_chunks`, each chunk's start is marked inline as
        ⟦c12⟧, so a reader can cite the chunk a quote comes from."""
        max_chars = _clamp(max_chars, 1_000, MAX_PAGE_CHARS)
        async with self._sessions() as session:
            episode = await self._episode(session, episode_id)
            starts = (await session.execute(
                select(Chunk.chunk_index, Chunk.char_start).where(Chunk.episode_id == episode_id)
                .order_by(Chunk.chunk_index)
            )).all() if mark_chunks else []
        total = len(episode.content)
        if offset < 0 or offset > total:
            raise LibraryError(f"offset must be between 0 and {total}")
        end = min(total, offset + max_chars)
        if end < total:  # end the page on a line break when one is close
            cut = episode.content.rfind("\n", offset, end)
            if cut > offset + max_chars // 2:
                end = cut + 1
        return TranscriptPage(episode_id=episode_id, title=episode.title, offset=offset, total_chars=total,
                              text=with_chunk_marks(episode.content, offset, end, starts),
                              next_offset=end if end < total else None)

    async def grep_transcript(self, pattern: str, episode_id: int | None = None, regex: bool = False,
                              max_matches: int = 20) -> GrepResult:
        """Case-insensitive match over chunk text, run inside Postgres with a timeout."""
        if not pattern.strip():
            raise LibraryError("pattern is empty")
        if len(pattern) > MAX_PATTERN_CHARS:
            raise LibraryError(f"pattern is longer than {MAX_PATTERN_CHARS} characters")
        max_matches = _clamp(max_matches, 1, MAX_GREP_MATCHES)
        pg_pattern = pattern if regex else re.escape(pattern)
        query = text(
            """
            SELECT c.episode_id, e.title, c.chunk_index,
                   substring(c.content
                             FROM greatest(1, regexp_instr(c.content, :p, 1, 1, 0, 'i') - :r)
                             FOR 2 * :r + 60) AS snippet
            FROM chunks c JOIN episodes e ON e.id = c.episode_id
            WHERE c.content ~* :p AND (CAST(:eid AS integer) IS NULL OR c.episode_id = :eid)
            ORDER BY c.episode_id, c.chunk_index
            LIMIT :lim
            """
        )
        async with self._sessions() as session:
            if episode_id is not None:
                await self._episode(session, episode_id)
            await session.execute(text(f"SET LOCAL statement_timeout = {GREP_TIMEOUT_MS}"))
            try:
                rows = (await session.execute(
                    query, {"p": pg_pattern, "r": SNIPPET_RADIUS, "eid": episode_id, "lim": max_matches + 1}
                )).all()
            except Exception as exc:  # invalid regex or timeout
                message = str(getattr(exc, "orig", exc)).splitlines()[0]
                raise LibraryError(f"grep failed: {message}") from exc
        matches = [GrepMatch(episode_id=r[0], title=r[1], chunk_index=r[2], snippet=r[3].strip())
                   for r in rows[:max_matches]]
        return GrepResult(pattern=pattern, matches=matches, truncated=len(rows) > max_matches)

    # --- catalog -----------------------------------------------------------------------

    async def get_episode_info(self, episode_id: int) -> EpisodeInfo:
        async with self._sessions() as session:
            episode = await self._episode(session, episode_id)
            chunk_count = await session.scalar(
                select(func.count()).select_from(Chunk).where(Chunk.episode_id == episode_id))
            has_summary = await session.get(Summary, episode_id) is not None
            meta = await session.get(EpisodeMetadata, episode_id)
        return EpisodeInfo(episode_id=episode.id, title=episode.title, show=episode.show,
                           published_on=episode.published_on, source_url=episode.source_url,
                           word_count=episode.word_count, chunk_count=chunk_count or 0,
                           has_summary=has_summary, metadata=meta.data if meta else None)

    async def list_episodes(self, show: str | None = None, title_contains: str | None = None,
                            published_after: date | None = None, published_before: date | None = None,
                            limit: int = 50) -> EpisodeList:
        conditions = []
        if show:
            conditions.append(Episode.show.ilike(f"%{show}%"))
        if title_contains:
            conditions.append(Episode.title.ilike(f"%{title_contains}%"))
        if published_after:
            conditions.append(Episode.published_on >= published_after)
        if published_before:
            conditions.append(Episode.published_on <= published_before)
        async with self._sessions() as session:
            total = await session.scalar(select(func.count()).select_from(Episode).where(*conditions))
            rows = await session.execute(
                select(Episode.id, Episode.title, Episode.show, Episode.published_on, Episode.word_count)
                .where(*conditions)
                .order_by(Episode.published_on.desc().nulls_last(), Episode.id)
                .limit(_clamp(limit, 1, 200))
            )
        return EpisodeList(total=total or 0, episodes=[
            EpisodeListing(episode_id=r[0], title=r[1], show=r[2], published_on=r[3], word_count=r[4])
            for r in rows
        ])
