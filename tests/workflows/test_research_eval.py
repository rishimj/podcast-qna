"""The research eval's scoring, on hand-made outputs (no model calls)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "eval" / "research"))

import run_eval  # noqa: E402


def test_dataset_loads_and_every_case_has_references_or_is_sparse():
    dataset = run_eval.load_dataset(None)
    assert len(dataset.cases) >= 20
    for case in dataset.cases:
        assert case.metadata.references or case.metadata.expect == "sparse", case.name


def test_recall_and_sparse_detection():
    assert run_eval.recall([1, 2, 9], [1, 2, 3, 4]) == 0.5
    assert run_eval.recall([], []) == 1.0
    assert run_eval.SPARSE_WORDS.search("Only one episode touches on this.")
    assert not run_eval.SPARSE_WORDS.search("Five guests agree that pricing matters.")
