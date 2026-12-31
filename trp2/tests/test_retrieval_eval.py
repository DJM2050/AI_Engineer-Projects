import pytest

from clientops.identity import AuthenticatedPrincipal
from clientops.orchestration import EvidenceItem
from clientops.retrieval_eval import RetrievalCase, evaluate_retrieval


class FixedRetriever:
    def __init__(self, results):
        self.results = results

    def retrieve(self, principal, query):
        return self.results[query]


def principal():
    return AuthenticatedPrincipal(
        "eval-user", "11111111-1111-4111-8111-111111111111",
        frozenset({"cases:read"}),
    )


def evidence(evidence_id):
    return EvidenceItem(evidence_id, principal().tenant_id, evidence_id, 1.0, f"synthetic://{evidence_id}")


def test_precision_recall_and_mrr_are_calculated_per_query():
    retriever = FixedRetriever({
        "q1": [evidence("x"), evidence("a")],
        "q2": [evidence("b"), evidence("z")],
    })
    cases = (
        RetrievalCase("q1", frozenset({"a"})),
        RetrievalCase("q2", frozenset({"b", "c"})),
    )
    result = evaluate_retrieval(retriever, principal(), cases, k=2)
    assert result.query_count == 2
    assert result.precision_at_k == 0.5
    assert result.recall_at_k == 0.75
    assert result.mean_reciprocal_rank == 0.75


def test_no_relevant_result_produces_zero_recall_and_reciprocal_rank():
    retriever = FixedRetriever({"q": [evidence("irrelevant")]})
    result = evaluate_retrieval(
        retriever, principal(),
        (RetrievalCase("q", frozenset({"target"})),), k=3,
    )
    assert result.precision_at_k == 0
    assert result.recall_at_k == 0
    assert result.mean_reciprocal_rank == 0


def test_invalid_evaluation_input_is_rejected():
    retriever = FixedRetriever({})
    with pytest.raises(ValueError, match="evaluation_cases"):
        evaluate_retrieval(retriever, principal(), (), k=3)
    with pytest.raises(ValueError, match="evaluation_cases"):
        evaluate_retrieval(
            retriever, principal(), (RetrievalCase("q", frozenset({"id"})),), k=0,
        )
    with pytest.raises(ValueError, match="each_case"):
        evaluate_retrieval(
            retriever, principal(), (RetrievalCase("", frozenset({"id"})),),
        )
