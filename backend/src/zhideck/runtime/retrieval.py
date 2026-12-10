"""Knowledge retrieval for the runtime (T-033): FAQ first, then documents, through the knowledge engine.

The runtime depends only on ``Retriever``. ``EngineRetriever`` searches the datasets of the assistant's mounted
knowledge bases in RAGFlow or Dify; ``StubRetriever`` (tests) contacts nothing and marks every result ``mode="stub"``.
``mode`` says what produced a result: ``none`` (no knowledge base mounted), an engine name, or ``stub``.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Protocol
from uuid import UUID

from zhideck.integrations.knowledge_engine import (
    EngineChunk,
    KnowledgeEngine,
    RetrievalMode,
    open_engine,
)
from zhideck.runtime.dsl import KnowledgeBaseRef


@dataclass(frozen=True)
class RetrievedChunk:
    document_name: str
    chunk_id: str
    text: str
    score: float
    kind: str = "document"  # "faq": a standard answer; "document": a passage
    kb_name: str = ""
    document_id: str = ""  # the engine document it came from (an FAQ is one document)


@dataclass(frozen=True)
class RetrievalResult:
    chunks: list[RetrievedChunk] = field(default_factory=list)
    mode: str = "none"


@dataclass(frozen=True)
class ProbeResult:
    faq: list[RetrievedChunk] = field(default_factory=list)
    documents: list[RetrievedChunk] = field(default_factory=list)


class Retriever(Protocol):
    def retrieve(
        self, *, tenant_id: UUID, query: str, bases: Sequence[KnowledgeBaseRef], top_k: int
    ) -> RetrievalResult: ...


class StubRetriever:
    """Test double: no backend call, no chunks."""

    def retrieve(
        self, *, tenant_id: UUID, query: str, bases: Sequence[KnowledgeBaseRef], top_k: int
    ) -> RetrievalResult:
        return RetrievalResult(chunks=[], mode="stub")


class EngineRetriever:
    """Searches only the datasets of the knowledge bases it is given (which the caller resolved for the tenant)."""

    def __init__(self, open_client: Callable[[str], KnowledgeEngine] = open_engine) -> None:
        self._open = open_client

    def retrieve(
        self, *, tenant_id: UUID, query: str, bases: Sequence[KnowledgeBaseRef], top_k: int
    ) -> RetrievalResult:
        if not bases:
            return RetrievalResult(chunks=[], mode="none")
        engines: list[str] = []
        # FAQ first: a matching FAQ is the standard answer, so the documents are only searched when no FAQ matches (one engine call saved).
        chosen = self._search_all(bases, "faq", query, top_k, engines)
        if not chosen:
            chosen = self._search_all(bases, "document", query, top_k, engines)
        chosen.sort(key=lambda chunk: chunk.score, reverse=True)
        return RetrievalResult(chunks=chosen[:top_k], mode="+".join(dict.fromkeys(engines)))

    def probe(self, *, bases: Sequence[KnowledgeBaseRef], query: str, top_k: int) -> ProbeResult:
        """Every FAQ and document hit with no threshold cut, for the retrieval test; the caller judges each against its threshold."""
        unfiltered = [base.model_copy(update={"threshold": 0.0, "faq_threshold": 0.0}) for base in bases]
        faq = sorted(self._search_all(unfiltered, "faq", query, top_k, []), key=lambda c: c.score, reverse=True)
        documents = sorted(self._search_all(unfiltered, "document", query, top_k, []), key=lambda c: c.score, reverse=True)
        return ProbeResult(faq=faq[:top_k], documents=documents[:top_k])

    def _search_all(self, bases: Sequence[KnowledgeBaseRef], kind: str, query: str, top_k: int, engines: list[str]) -> list[RetrievedChunk]:
        """One pass over the datasets of ``kind`` ("faq" or "document") of every base; only engines that have such a dataset are opened."""
        def dataset_of(base: KnowledgeBaseRef) -> str | None:
            return base.faq_dataset_id if kind == "faq" else base.dataset_id

        found: list[RetrievedChunk] = []
        for engine in dict.fromkeys(base.engine for base in bases if dataset_of(base)):
            engines.append(engine)
            with self._open(engine) as client:
                for base in (b for b in bases if b.engine == engine and dataset_of(b)):
                    found += self._search(client, base, str(dataset_of(base)), query, top_k, kind)
        return found

    @staticmethod
    def _search(
        client: KnowledgeEngine, base: KnowledgeBaseRef, dataset_id: str, query: str, top_k: int, kind: str
    ) -> list[RetrievedChunk]:
        threshold = base.faq_threshold if kind == "faq" and base.faq_threshold is not None else base.threshold
        mode = RetrievalMode(base.retrieval_method, base.hybrid_vector_weight)
        found: list[EngineChunk] = client.search([dataset_id], query, top_k=top_k, threshold=threshold, mode=mode)
        return [
            RetrievedChunk(
                document_name=chunk.document_name, chunk_id=chunk.chunk_id, text=chunk.text,
                score=chunk.score, kind=kind, kb_name=base.name, document_id=chunk.document_id,
            )
            for chunk in found
        ]
