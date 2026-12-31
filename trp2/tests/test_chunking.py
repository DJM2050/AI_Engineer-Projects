import pytest

from clientops.chunking import SourceDocument, chunk_source_document


def source(content):
    return SourceDocument(
        document_id="northstar-onboarding",
        tenant_id="11111111-1111-4111-8111-111111111111",
        version=3,
        content=content,
        source_ref="synthetic://northstar/onboarding.pdf",
        source_confidence=0.97,
        allowed_subjects=frozenset({"cs-lead"}),
    )


def test_chunking_preserves_overlap_version_acl_and_source_offsets():
    content = "one two three four five six seven eight nine ten eleven"
    chunks = chunk_source_document(source(content), max_words=5, overlap_words=2)
    assert len(chunks) == 3
    assert chunks[0].content == "one two three four five"
    assert chunks[1].content == "four five six seven eight"
    assert chunks[2].content == "seven eight nine ten eleven"
    assert chunks[0].document_id == "northstar-onboarding#chunk-0000"
    assert chunks[0].version == 3
    assert chunks[0].allowed_subjects == frozenset({"cs-lead"})
    assert "#chunk=0&start=0&end=" in chunks[0].source_ref


def test_empty_document_returns_no_chunks():
    assert chunk_source_document(source("  \n  "), max_words=10, overlap_words=2) == ()


def test_invalid_overlap_is_rejected():
    with pytest.raises(ValueError, match="invalid_chunk_configuration"):
        chunk_source_document(source("one two"), max_words=5, overlap_words=5)


def test_invalid_source_confidence_is_rejected():
    invalid = SourceDocument(
        document_id="doc", tenant_id="tenant", version=1, content="text",
        source_ref="synthetic://doc", source_confidence=1.5,
    )
    with pytest.raises(ValueError, match="invalid_source_version_or_confidence"):
        chunk_source_document(invalid)
