from datetime import date

import pytest

from tests.pg import pg_sessions  # noqa: F401
from tools.library import Library
from tools.search_index import ChunkScore, EpisodeScore

# Two short "transcripts". Chunks overlap by 10 characters, like the real chunker.
EP1 = ("[0:00:01] HOST: Welcome back. Today we talk about agents and evals.\n"
       "[0:01:10] GUEST: Evals are the unit tests of LLM apps. Temporal keeps runs durable.\n"
       "[0:02:30] HOST: What about pricing? GUEST: Usage-based pricing won.\n")
EP2 = "Second show. Nobody mentions the keyword here except Kubernetes once.\n"


def chunked(text: str, size: int = 70, overlap: int = 10):
    out, start, i = [], 0, 0
    while start < len(text):
        end = min(len(text), start + size)
        out.append((i, text[start:end], start, end))
        if end == len(text):
            break
        start, i = end - overlap, i + 1
    return out


class FakeIndex:
    def __init__(self):
        self.calls = []

    async def search_episodes(self, query, top_k, mode):
        self.calls.append(("episodes", query, top_k, mode))
        return [EpisodeScore(1, 0.91), EpisodeScore(999, 0.5), EpisodeScore(2, 0.3)][:top_k]

    async def search_chunks(self, query, episode_id, top_k):
        self.calls.append(("chunks", query, episode_id, top_k))
        return [ChunkScore(1, 0.8), ChunkScore(0, 0.4)][:top_k]


@pytest.fixture
async def library(pg_sessions):
    from db.models import Chunk, Episode

    async with pg_sessions() as s:
        s.add_all([
            Episode(id=1, filename="2025-06-01_Show A_Agents.txt", title="Agents and evals", show="Show A",
                    published_on=date(2025, 6, 1), content=EP1, char_count=len(EP1),
                    word_count=len(EP1.split())),
            Episode(id=2, filename="2026-01-15_Show B_Other.txt", title="Other topic", show="Show B",
                    published_on=date(2026, 1, 15), content=EP2, char_count=len(EP2),
                    word_count=len(EP2.split())),
        ])
        await s.flush()
        for eid, body in ((1, EP1), (2, EP2)):
            s.add_all(Chunk(episode_id=eid, chunk_index=i, content=c, char_start=a, char_end=b)
                      for i, c, a, b in chunked(body))
        await s.commit()
    index = FakeIndex()
    lib = Library(pg_sessions, index)
    lib.fake_index = index
    return lib
