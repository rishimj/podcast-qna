"""The vector search backend behind `search_library` and `search_episode`.

`PineconeSearchIndex` wraps the existing, benchmarked hybrid search (nomic embeddings via
Ollama, BM25, Pinecone, pinecone-rerank-v0). It is synchronous and network-bound, so calls
run in a worker thread. Tests use a fake that satisfies the same protocol.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import anyio


@dataclass(frozen=True)
class EpisodeScore:
    episode_id: int
    match_score: float


@dataclass(frozen=True)
class ChunkScore:
    chunk_index: int
    score: float


class SearchIndex(Protocol):
    async def search_episodes(self, query: str, top_k: int, mode: str) -> list[EpisodeScore]: ...

    async def search_chunks(self, query: str, episode_id: int, top_k: int) -> list[ChunkScore]: ...


class PineconeSearchIndex:
    """Adapter over `search.podcast_semantic_search_complete.PodcastTwoTierSearch`."""

    def __init__(self) -> None:
        self._search = None

    def _engine(self):
        if self._search is None:
            from search.podcast_semantic_search_complete import PodcastTwoTierSearch

            self._search = PodcastTwoTierSearch()
        return self._search

    async def search_episodes(self, query: str, top_k: int, mode: str) -> list[EpisodeScore]:
        results = await anyio.to_thread.run_sync(
            lambda: self._engine().search_two_tier(query, top_k=top_k, mode=mode)
        )
        return [EpisodeScore(int(r["podcast_id"]), float(r["match_score"])) for r in results]

    async def search_chunks(self, query: str, episode_id: int, top_k: int) -> list[ChunkScore]:
        results = await anyio.to_thread.run_sync(
            lambda: self._engine().search_chunks_for_podcast(query, episode_id, top_k=top_k)
        )
        return [ChunkScore(int(r["chunk_index"]), float(r["score"])) for r in results]
