"""Overlong lists from a model are trimmed to the best items, not rejected."""

from agents.research.models import MAX_EPISODES, MAX_FINDINGS, EpisodeFindings, ResearchPlan


def test_long_findings_are_trimmed_not_rejected():
    quotes = [{"text": f"q{i}", "chunk_index": i} for i in range(9)]
    found = EpisodeFindings.model_validate({
        "episode_id": 34, "discussed": True, "summary": "s", "topics": [str(i) for i in range(20)],
        "findings": [{"point": f"p{i}", "quotes": quotes} for i in range(MAX_FINDINGS + 5)]})
    assert [f.point for f in found.findings] == [f"p{i}" for i in range(MAX_FINDINGS)]
    assert len(found.findings[0].quotes) == 4 and len(found.topics) == 8


def test_long_plans_keep_the_most_relevant_episodes():
    plan = ResearchPlan(approach="a", reader_question="q", episode_ids=list(range(50)))
    assert plan.episode_ids == list(range(MAX_EPISODES))
