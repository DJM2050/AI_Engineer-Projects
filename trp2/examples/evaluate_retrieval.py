"""Run the synthetic retrieval evaluation smoke test."""
from __future__ import annotations

import json
from pathlib import Path

from clientops.identity import AuthenticatedPrincipal
from clientops.retrieval import BM25Retriever, KnowledgeDocument
from clientops.retrieval_eval import RetrievalCase, evaluate_retrieval


TENANT = "11111111-1111-4111-8111-111111111111"


def main() -> None:
    documents = (
        KnowledgeDocument(
            "onboarding", TENANT, 1,
            "Customer onboarding document completeness checklist and validation.",
            "synthetic://northstar/onboarding", 0.98,
        ),
        KnowledgeDocument(
            "support", TENANT, 1,
            "Support ticket priority escalation guide and service response.",
            "synthetic://northstar/support", 0.98,
        ),
        KnowledgeDocument(
            "renewal", TENANT, 1,
            "Renewal preparation account health risk and customer success plan.",
            "synthetic://northstar/renewal", 0.98,
        ),
    )
    cases_path = Path(__file__).parents[1] / "data/retrieval_eval_cases.json"
    raw_cases = json.loads(cases_path.read_text(encoding="utf-8"))
    cases = tuple(
        RetrievalCase(item["query"], frozenset(item["relevant_evidence_ids"]))
        for item in raw_cases
    )
    actor = AuthenticatedPrincipal(
        "retrieval-eval-user", TENANT, frozenset({"cases:read"}),
    )
    metrics = evaluate_retrieval(BM25Retriever(documents), actor, cases, k=1)
    print(json.dumps({
        "evaluation_type": "synthetic_pipeline_smoke_test",
        "query_count": metrics.query_count,
        "precision_at_k": metrics.precision_at_k,
        "recall_at_k": metrics.recall_at_k,
        "mean_reciprocal_rank": metrics.mean_reciprocal_rank,
        "k": metrics.k,
        "note": "Synthetic smoke-test metrics are not a production benchmark.",
    }, indent=2))


if __name__ == "__main__":
    main()
