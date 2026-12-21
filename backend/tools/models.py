"""Typed inputs and outputs for the library tools. These are what agents see."""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field

SearchMode = Literal["fast", "deep"]


class EpisodeRef(BaseModel):
    episode_id: int
    title: str
    show: str | None = None
    published_on: date | None = None


class EpisodeListing(EpisodeRef):
    word_count: int


class EpisodeList(BaseModel):
    total: int = Field(description="Episodes matching the filter, before the limit")
    episodes: list[EpisodeListing]


class EpisodeHit(EpisodeRef):
    match_score: float = Field(description="0 to 1, higher is a better match")
    preview: str = Field(description="Opening of the transcript, for a quick look")


class ChunkHit(BaseModel):
    chunk_index: int
    text: str = Field(description="Full chunk text, not truncated")
    score: float
    char_start: int | None = None


class Passage(BaseModel):
    episode_id: int
    first_chunk: int
    last_chunk: int
    text: str = Field(description="Contiguous transcript text covering the chunks, overlap removed")


class TranscriptPage(BaseModel):
    episode_id: int
    title: str
    offset: int
    total_chars: int
    text: str
    next_offset: int | None = Field(description="Pass as offset to keep reading; null at the end")


class GrepMatch(BaseModel):
    episode_id: int
    title: str
    chunk_index: int
    snippet: str = Field(description="About 300 characters around the first match in the chunk")


class GrepResult(BaseModel):
    pattern: str
    matches: list[GrepMatch]
    truncated: bool = Field(description="True when more chunks matched than were returned")


class EpisodeInfo(EpisodeRef):
    source_url: str | None = None
    word_count: int
    chunk_count: int
    has_summary: bool
    metadata: dict[str, Any] | None = Field(
        default=None, description="Guests, chapters and topics, when extracted"
    )
