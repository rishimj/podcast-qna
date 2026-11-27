"""One-off copy of the SQLite databases into Postgres, with verification.

    python backend/db/import_sqlite.py            # import, then verify
    python backend/db/import_sqlite.py --verify   # verify only

Episode ids are kept, because Pinecone stores them as `podcast_id`. The import refuses to
run into a non-empty `episodes` table, so it can't double-load.
"""

from __future__ import annotations

import argparse
import hashlib
import random
import re
import sqlite3
import sys
from datetime import date, datetime
from pathlib import Path

from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from db.models import ApiRequest, Chunk, Episode, LlmUsage, Summary  # noqa: E402
from db.session import sync_database_url  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
INDEX_DB = ROOT / "data" / "databases" / "podcast_index_v2.db"
USAGE_DB = ROOT / "data" / "databases" / "llm_usage.db"

_HEADER = re.compile(r"^# (Show|Episode|YouTube URL|URL|Source): (.+)$", re.MULTILINE)
_DATE_PREFIX = re.compile(r"^(\d{4}-\d{2}-\d{2})_")


_SED_EPISODE = re.compile(r"^\s*EPISODE \d+")


def parse_header(content: str) -> dict[str, str]:
    """Read the '# Key: value' lines that the downloaders write at the top of a transcript.

    Transcripts from the SE Daily site have no header; they start with 'EPISODE <n>'.
    """
    head = content[:1000]
    header = {key: value.strip() for key, value in _HEADER.findall(head)}
    if "Show" not in header and _SED_EPISODE.match(head):
        header["Show"] = "Software Engineering Daily"
    return header


def parse_filename_date(filename: str) -> date | None:
    match = _DATE_PREFIX.match(filename)
    if not match:
        return None
    try:
        return date.fromisoformat(match.group(1))
    except ValueError:
        return None


def parse_local_time(value: str | None) -> datetime | None:
    """SQLite stored naive local times; attach this machine's timezone."""
    if not value:
        return None
    return datetime.fromisoformat(value).astimezone()


def import_all(session: Session) -> None:
    if session.scalar(select(func.count()).select_from(Episode)):
        raise SystemExit("episodes is not empty; refusing to import twice")

    src = sqlite3.connect(f"file:{INDEX_DB}?mode=ro", uri=True)
    for pid, filename, title, content, char_count, indexed_at in src.execute(
        "SELECT id, filename, title, content, char_count, indexed_at FROM podcasts ORDER BY id"
    ):
        header = parse_header(content)
        session.add(Episode(
            id=pid,
            filename=filename,
            title=title,
            show=header.get("Show"),
            published_on=parse_filename_date(filename),
            source_url=header.get("YouTube URL") or header.get("URL") or header.get("Source"),
            content=content,
            char_count=char_count or len(content),
            word_count=len(content.split()),
            indexed_at=parse_local_time(indexed_at),
        ))
    session.flush()

    session.add_all(
        Chunk(episode_id=pid, chunk_index=idx, content=body, char_start=start, char_end=end)
        for pid, idx, body, start, end in src.execute(
            "SELECT podcast_id, chunk_index, content, char_start, char_end FROM chunks"
        )
    )
    session.add_all(
        Summary(episode_id=pid, summary=body, summary_type=kind or "detailed",
                generated_at=parse_local_time(at) or datetime.now().astimezone())
        for pid, body, kind, at in src.execute(
            "SELECT podcast_id, summary, summary_type, generated_at FROM summaries"
        )
    )
    src.close()

    if USAGE_DB.exists():
        usage = sqlite3.connect(f"file:{USAGE_DB}?mode=ro", uri=True)
        session.add_all(
            LlmUsage(created_at=parse_local_time(at), model=model, purpose=purpose,
                     input_tokens=i, output_tokens=o, cache_write_tokens=cw,
                     cache_read_tokens=cr, cost_usd=cost)
            for at, model, purpose, i, o, cw, cr, cost in usage.execute(
                "SELECT created_at, model, purpose, input_tokens, output_tokens, "
                "cache_write_tokens, cache_read_tokens, cost_usd FROM llm_usage"
            )
        )
        session.add_all(
            ApiRequest(created_at=parse_local_time(at), ip=ip, path=path)
            for at, ip, path in usage.execute("SELECT created_at, ip, path FROM api_requests")
        )
        usage.close()

    session.flush()
    # Ids were inserted explicitly, so move the sequence past them.
    session.execute(text(
        "SELECT setval(pg_get_serial_sequence('episodes', 'id'), (SELECT max(id) FROM episodes))"
    ))


def _digest(rows) -> str:
    h = hashlib.sha256()
    for row in rows:
        h.update(repr(tuple(row)).encode())
    return h.hexdigest()


def verify(session: Session) -> bool:
    src = sqlite3.connect(f"file:{INDEX_DB}?mode=ro", uri=True)
    ok = True

    checks = [
        ("podcasts", "episodes", Episode),
        ("chunks", "chunks", Chunk),
        ("summaries", "summaries", Summary),
    ]
    for sqlite_table, pg_table, model in checks:
        expected = src.execute(f"SELECT count(*) FROM {sqlite_table}").fetchone()[0]
        actual = session.scalar(select(func.count()).select_from(model))
        status = "ok" if expected == actual else "MISMATCH"
        ok &= expected == actual
        print(f"{status:8} {pg_table:10} sqlite={expected} postgres={actual}")

    episode_ids = [r[0] for r in src.execute("SELECT id FROM podcasts")]
    sample = random.Random(0).sample(episode_ids, min(10, len(episode_ids)))
    for pid in sample:
        want = _digest(src.execute(
            "SELECT chunk_index, content FROM chunks WHERE podcast_id = ? ORDER BY chunk_index", (pid,)
        ))
        got = _digest(session.execute(
            select(Chunk.chunk_index, Chunk.content)
            .where(Chunk.episode_id == pid).order_by(Chunk.chunk_index)
        ))
        transcript_ok = src.execute("SELECT content FROM podcasts WHERE id = ?", (pid,)).fetchone()[0] \
            == session.scalar(select(Episode.content).where(Episode.id == pid))
        ok &= want == got and transcript_ok
        if want != got or not transcript_ok:
            print(f"MISMATCH episode {pid}: chunk text or transcript differs")
    print(f"{'ok' if ok else 'FAILED':8} content hashes for {len(sample)} sampled episodes")
    src.close()
    return ok


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--verify", action="store_true", help="only verify, don't import")
    args = parser.parse_args()

    engine = create_engine(sync_database_url())
    with Session(engine) as session:
        if not args.verify:
            with session.begin():
                import_all(session)
            print("imported")
        if not verify(session):
            raise SystemExit(1)


if __name__ == "__main__":
    main()
