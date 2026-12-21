"""Inline citations and their verification.

Answers cite transcript chunks inline as `[[e12:c34]]` (episode 12, chunk 34). A quotation in
double quotes right before a marker is a verbatim claim, and is checked against the cited chunk
and its neighbours (a quote can straddle a chunk boundary). The check is code, not another model
call. `parse_answer` also turns the text into a typed `CitedAnswer` for evals and exports.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Awaitable, Callable

from pydantic import BaseModel

MARKER = re.compile(r"\[\[e(\d+):c(\d+)\]\]")
# A quoted span immediately followed (after optional punctuation/space) by one or more markers.
QUOTED = re.compile(r"[\"“]([^\"“”]{4,600})[\"”][\s,.;:)]*((?:\[\[e\d+:c\d+\]\]\s*)+)")
ELLIPSIS = re.compile(r"\s*(?:\.\.\.|…|\[\.\.\.\])\s*")


class Citation(BaseModel):
    episode_id: int
    chunk_index: int


class Quote(BaseModel):
    text: str
    episode_id: int
    chunk_index: int


class CitedAnswer(BaseModel):
    answer: str
    citations: list[Citation]
    quotes: list[Quote]

    @property
    def episode_ids(self) -> set[int]:
        return {c.episode_id for c in self.citations}


def parse_answer(answer: str) -> CitedAnswer:
    citations: list[Citation] = []
    for match in MARKER.finditer(answer):
        citation = Citation(episode_id=int(match[1]), chunk_index=int(match[2]))
        if citation not in citations:
            citations.append(citation)
    quotes = []
    for match in QUOTED.finditer(answer):
        first = MARKER.search(match[2])
        quotes.append(Quote(text=match[1].strip(), episode_id=int(first[1]), chunk_index=int(first[2])))
    return CitedAnswer(answer=answer, citations=citations, quotes=quotes)


CHUNK_MARKS = re.compile(r"⟦c\d+⟧")


def normalize(text: str) -> str:
    text = CHUNK_MARKS.sub("", text)  # read_transcript's chunk marks are not part of the transcript
    text = unicodedata.normalize("NFKC", text).lower()
    text = text.translate(str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "—": "-", "–": "-"}))
    text = re.sub(r"[^\w'\s-]", " ", text)  # punctuation differs between transcripts and quotes
    return re.sub(r"\s+", " ", text).strip()


def quote_in(quote: str, source: str) -> bool:
    """True if the quote appears in the source, allowing '...' to skip text between pieces."""
    haystack = normalize(source)
    position = 0
    for piece in (normalize(p) for p in ELLIPSIS.split(quote)):
        if not piece:
            continue
        found = haystack.find(piece, position)
        if found < 0:
            return False
        position = found + len(piece)
    return True


# Returns the text of the cited chunk and its neighbours, or None if the chunk doesn't exist.
PassageLookup = Callable[[int, int], Awaitable[str | None]]


class CheckResult(BaseModel):
    missing: list[Citation]  # markers pointing at chunks that don't exist
    misquotes: list[Quote]  # quoted text that isn't in the cited passage

    @property
    def problems(self) -> list[str]:
        return ([f"[[e{c.episode_id}:c{c.chunk_index}]] does not exist" for c in self.missing]
                + [f'"{q.text}" is not in [[e{q.episode_id}:c{q.chunk_index}]]' for q in self.misquotes])


async def check(answer: CitedAnswer, lookup: PassageLookup) -> CheckResult:
    passages: dict[tuple[int, int], str | None] = {}
    missing = []
    for c in answer.citations:
        passages[(c.episode_id, c.chunk_index)] = await lookup(c.episode_id, c.chunk_index)
        if passages[(c.episode_id, c.chunk_index)] is None:
            missing.append(c)
    misquotes = [q for q in answer.quotes
                 if (source := passages.get((q.episode_id, q.chunk_index))) is not None
                 and not quote_in(q.text, source)]
    return CheckResult(missing=missing, misquotes=misquotes)


async def find_problems(answer: CitedAnswer, lookup: PassageLookup) -> list[str]:
    return (await check(answer, lookup)).problems


def repair(text: str, result: CheckResult) -> str:
    """Make text pass the check without a model call: a misquote loses its quotation marks (it
    becomes a paraphrase, still cited), and a marker for a chunk that doesn't exist is removed.
    Used after the last allowed revision, so nothing in quotation marks is ever unverified."""
    bad = {(q.text, q.episode_id, q.chunk_index) for q in result.misquotes}

    def unquote(match: re.Match) -> str:
        first = MARKER.search(match[2])
        if (match[1].strip(), int(first[1]), int(first[2])) not in bad:
            return match[0]
        # match[0] is: open quote, the quoted text (group 1), close quote, then the markers.
        return match[1] + match[0][len(match[1]) + 2:]

    text = QUOTED.sub(unquote, text)
    gone = {(c.episode_id, c.chunk_index) for c in result.missing}
    return MARKER.sub(lambda m: "" if (int(m[1]), int(m[2])) in gone else m[0], text)
