import pytest

from clientops.identity import AuthenticatedPrincipal
from clientops.retrieval import BM25Retriever, KnowledgeDocument


TENANT_A = "11111111-1111-4111-8111-111111111111"
TENANT_B = "22222222-2222-4222-8222-222222222222"


def principal(subject="user-a", tenant=TENANT_A):
    return AuthenticatedPrincipal(subject, tenant, frozenset({"cases:read"}))


def doc(document_id, tenant, content, *, subjects=frozenset(), confidence=0.95, version=1):
    return KnowledgeDocument(
        document_id=document_id,
        tenant_id=tenant,
        version=version,
        content=content,
        source_ref=f"synthetic://{document_id}/v{version}",
        source_confidence=confidence,
        allowed_subjects=subjects,
    )


def test_bm25_returns_ranked_evidence_with_separate_relevance_and_confidence():
    retriever = BM25Retriever((
        doc("onboarding", TENANT_A, "Customer onboarding documents completeness checklist"),
        doc("support", TENANT_A, "Support ticket escalation and priority guide"),
    ))
    results = retriever.retrieve(principal(), "onboarding documents checklist")
    assert results[0].evidence_id == "onboarding:v1"
    assert results[0].confidence == 0.95
    assert results[0].relevance_score > 0
    assert results[0].source_ref == "synthetic://onboarding/v1"


def test_tenant_filter_is_applied_before_retrieval():
    retriever = BM25Retriever((
        doc("tenant-a-doc", TENANT_A, "Enterprise onboarding evidence"),
        doc("tenant-b-doc", TENANT_B, "Enterprise onboarding evidence"),
    ))
    results = retriever.retrieve(principal(), "enterprise onboarding")
    assert [item.evidence_id for item in results] == ["tenant-a-doc:v1"]


def test_subject_acl_is_applied_before_ranking():
    retriever = BM25Retriever((
        doc("private", TENANT_A, "Sensitive renewal forecast", subjects=frozenset({"user-b"})),
        doc("shared", TENANT_A, "Shared renewal preparation guide"),
    ))
    results = retriever.retrieve(principal(), "renewal")
    assert [item.evidence_id for item in results] == ["shared:v1"]


def test_no_lexical_match_returns_no_evidence():
    retriever = BM25Retriever((doc("onboarding", TENANT_A, "Onboarding workflow"),))
    assert retriever.retrieve(principal(), "network outage") == []


def test_unicode_tokenization_supports_non_latin_text():
    retriever = BM25Retriever((
        doc("amharic", TENANT_A, "የደንበኛ መመዝገቢያ ሂደት"),
    ))
    results = retriever.retrieve(principal(), "የደንበኛ መመዝገቢያ")
    assert [item.evidence_id for item in results] == ["amharic:v1"]


def test_duplicate_document_version_is_rejected():
    item = doc("same", TENANT_A, "Same document")
    with pytest.raises(ValueError, match="duplicate_document_version"):
        BM25Retriever((item, item))


def test_invalid_document_confidence_is_rejected():
    with pytest.raises(ValueError, match="invalid_document_version_or_confidence"):
        BM25Retriever((doc("bad", TENANT_A, "Text", confidence=1.2),))
