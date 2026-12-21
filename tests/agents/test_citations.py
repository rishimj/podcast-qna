import pytest

from agents.citations import find_problems, normalize, parse_answer, quote_in

SOURCE = "GUEST: Evals are the unit tests of LLM apps. Temporal keeps runs durable, honestly."


def test_parse_answer_extracts_markers_and_quotes():
    answer = parse_answer('She said “evals are the unit tests” [[e1:c2]] and more [[e1:c3]][[e2:c0]].')
    assert [(c.episode_id, c.chunk_index) for c in answer.citations] == [(1, 2), (1, 3), (2, 0)]
    assert [(q.text, q.episode_id, q.chunk_index) for q in answer.quotes] == [("evals are the unit tests", 1, 2)]
    assert answer.episode_ids == {1, 2}


def test_unquoted_marker_is_a_citation_not_a_quote():
    answer = parse_answer("Evals matter a lot [[e1:c2]].")
    assert answer.quotes == [] and len(answer.citations) == 1


@pytest.mark.parametrize("quote", [
    "Evals are the unit tests of LLM apps",
    "evals are the unit tests of llm apps.",          # case and trailing punctuation
    "Temporal keeps runs durable... honestly",          # ellipsis skips text
    "Evals are the unit tests … durable",
])
def test_quote_in_accepts_faithful_quotes(quote):
    assert quote_in(quote, SOURCE)


@pytest.mark.parametrize("quote", [
    "Evals are the integration tests of LLM apps",      # changed word
    "durable ... Evals are",                            # pieces out of order
])
def test_quote_in_rejects_altered_quotes(quote):
    assert not quote_in(quote, SOURCE)


def test_normalize_curly_quotes_and_dashes():
    assert normalize("It’s — fine") == normalize("it's - fine")


async def test_find_problems_reports_missing_chunks_and_bad_quotes():
    async def lookup(episode_id, chunk_index):
        return SOURCE if (episode_id, chunk_index) == (1, 2) else None

    answer = parse_answer('"Evals are the unit tests" [[e1:c2]] "made up words" [[e1:c2]] see [[e9:c9]]')
    problems = await find_problems(answer, lookup)
    assert problems == ["[[e9:c9]] does not exist", '"made up words" is not in [[e1:c2]]']


async def test_repair_unquotes_misquotes_and_drops_missing_markers():
    from agents.citations import check, repair

    async def lookup(episode_id, chunk_index):
        return SOURCE if (episode_id, chunk_index) == (1, 2) else None

    text = ('Good: "Evals are the unit tests" [[e1:c2]]. Bad: “the evals look great” [[e1:c2]]. '
            'Gone [[e9:c9]].')
    result = await check(parse_answer(text), lookup)
    fixed = repair(text, result)
    assert fixed == 'Good: "Evals are the unit tests" [[e1:c2]]. Bad: the evals look great [[e1:c2]]. Gone .'
    assert (await check(parse_answer(fixed), lookup)).problems == []
