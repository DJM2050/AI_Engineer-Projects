# Tenant-scoped retrieval baseline

## Implementation

`src/clientops/retrieval.py` implements a deterministic BM25 lexical retriever over versioned
knowledge documents. It filters documents by verified tenant and optional subject ACL **before**
ranking. Each returned evidence item includes:

- stable document/version evidence ID;
- tenant ID;
- source content and source reference;
- source-confidence metadata;
- separate BM25 relevance score.

Relevance score is not represented as confidence. The orchestration layer uses source-confidence
metadata for its confidence gate and evidence IDs for citation grounding.

## Scope and limitations

This is a small lexical baseline for synthetic demos and unit tests. It is not a vector database,
semantic embedding model, hybrid retriever or production RAG stack. It does not perform OCR,
document ingestion, chunking, document-level authorization synchronization, freshness invalidation
or semantic reranking.

The next retrieval increments should add versioned chunk storage, tenant-aware document ACL
synchronization, an embedding adapter, hybrid lexical/vector ranking, reranking and citation
evaluation. Select the vector store only after data residency, scale, operational ownership and
client environment are known.

## Security invariants

- Tenant and subject filters run before scoring.
- The retriever returns no documents from another tenant.
- A document with a non-empty subject allowlist is visible only to listed subjects.
- Evidence source references are preserved for downstream citation display.
- No model or user prompt can expand the tenant or ACL filter.

## Evaluation

Tests cover BM25 ranking, tenant isolation, subject ACL filtering, no-match behavior, duplicate
version rejection, confidence metadata validation and Unicode tokenization. The synthetic demo
uses the BM25 adapter; no external model or vector service is required.
