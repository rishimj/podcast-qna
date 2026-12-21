"""Build dataset.json from questions.yaml: reference episodes per question, computed in Postgres.

    .venv/bin/python eval/research/build_dataset.py

References are the episodes with at least MIN_HITS regex matches, most matches first, capped at
MAX_REFERENCES. They approximate "episodes a thorough researcher would read"; recall against
them is a coverage signal, not ground truth.
"""

import asyncio
import json
import sys
from pathlib import Path

import yaml
from sqlalchemy import text

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "backend"))

from db.session import get_engine  # noqa: E402

MIN_HITS = 3
MAX_REFERENCES = 10
COUNT = text("""
    SELECT id, title, (SELECT count(*) FROM regexp_matches(content, :pattern, 'g')) AS hits
    FROM episodes ORDER BY hits DESC, id
""")


async def main() -> None:
    questions = yaml.safe_load((HERE / "questions.yaml").read_text())["questions"]
    cases = []
    async with get_engine().connect() as conn:
        for q in questions:
            rows = (await conn.execute(COUNT, {"pattern": q["pattern"]})).all()
            refs = [{"episode_id": r[0], "title": r[1], "hits": r[2]} for r in rows if r[2] >= MIN_HITS]
            cases.append({**q, "expect": q.get("expect", "covered"), "references": refs[:MAX_REFERENCES],
                          "episodes_mentioning": sum(1 for r in rows if r[2] > 0)})
            print(f"{q['id']:18} refs={len(refs[:MAX_REFERENCES]):2}  mentioning={cases[-1]['episodes_mentioning']}")
    (HERE / "dataset.json").write_text(json.dumps({"min_hits": MIN_HITS, "cases": cases}, indent=1))


if __name__ == "__main__":
    asyncio.run(main())
