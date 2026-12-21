from datetime import date

import pytest

from tests.tools.conftest import EP1
from tools.library import MAX_TOP_K, LibraryError


async def test_search_library_hydrates_and_drops_unknown_ids(library):
    hits = await library.search_library("agents", top_k=5)
    assert [h.episode_id for h in hits] == [1, 2]  # 999 is in the index but not the db
    assert hits[0].title == "Agents and evals" and hits[0].show == "Show A"
    assert hits[0].match_score == 0.91
    assert hits[0].preview == EP1[:200]


async def test_search_library_clamps_top_k_and_rejects_empty(library):
    await library.search_library("x", top_k=500)
    assert library.fake_index.calls[-1][2] == MAX_TOP_K
    with pytest.raises(LibraryError):
        await library.search_library("   ")


async def test_search_episode_returns_full_chunk_text(library):
    hits = await library.search_episode(1, "evals")
    assert [h.chunk_index for h in hits] == [1, 0]
    assert len(hits[0].text) == 70  # whole chunk, no 400-char style truncation
    with pytest.raises(LibraryError, match="No episode with id 42"):
        await library.search_episode(42, "evals")


async def test_read_passage_removes_chunk_overlap(library):
    passage = await library.read_passage(1, chunk_index=1, before=1, after=1)
    assert (passage.first_chunk, passage.last_chunk) == (0, 2)
    assert passage.text == EP1[:passage_end(EP1, 2)]
    with pytest.raises(LibraryError, match="no chunk 99"):
        await library.read_passage(1, chunk_index=99)


def passage_end(text, last_chunk, size=70, overlap=10):
    return min(len(text), last_chunk * (size - overlap) + size)


async def test_read_transcript_pages_through_whole_episode(library):
    page = await library.read_transcript(1, max_chars=1, mark_chunks=False)  # clamped up to 1,000
    assert page.text == EP1 and page.next_offset is None and page.total_chars == len(EP1)
    with pytest.raises(LibraryError):
        await library.read_transcript(1, offset=10_000)


async def test_grep_literal_is_case_insensitive_and_escapes_regex(library):
    result = await library.grep_transcript("temporal")
    assert {m.episode_id for m in result.matches} == {1}
    assert "Temporal" in result.matches[0].snippet
    assert (await library.grep_transcript("evals.")).matches  # '.' is literal
    assert not (await library.grep_transcript("evals?x")).matches


async def test_grep_regex_scope_limit_and_errors(library):
    result = await library.grep_transcript(r"\[0:0[12]", regex=True, episode_id=1)
    assert result.matches and all(m.episode_id == 1 for m in result.matches)
    capped = await library.grep_transcript("e", max_matches=1)
    assert len(capped.matches) == 1 and capped.truncated
    with pytest.raises(LibraryError, match="grep failed"):
        await library.grep_transcript("(", regex=True)
    with pytest.raises(LibraryError, match="longer than"):
        await library.grep_transcript("a" * 201)


async def test_list_and_info(library):
    listed = await library.list_episodes(published_after=date(2025, 12, 1))
    assert listed.total == 1 and listed.episodes[0].episode_id == 2
    assert (await library.list_episodes(show="show a")).episodes[0].episode_id == 1
    everything = await library.list_episodes()
    assert [e.episode_id for e in everything.episodes] == [2, 1]  # newest first
    info = await library.get_episode_info(1)
    assert info.chunk_count >= 3 and not info.has_summary and info.metadata is None


def test_stopword_only_queries_skip_the_empty_sparse_vector():
    from search.podcast_semantic_search_complete import sparse_arg

    assert sparse_arg({"indices": [], "values": []}) == {}
    assert sparse_arg({"indices": [3], "values": [0.5]}) == {"sparse_vector": {"indices": [3], "values": [0.5]}}


async def test_read_transcript_marks_chunk_starts(library):
    page = await library.read_transcript(1)
    assert page.text.startswith("⟦c0⟧") and "⟦c1⟧" in page.text and "⟦c2⟧" in page.text
    import re

    assert re.sub(r"⟦c\d+⟧", "", page.text) == EP1
    plain = await library.read_transcript(1, mark_chunks=False)
    assert plain.text == EP1
