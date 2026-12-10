from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

KbType = Literal["standard", "faq"]
Language = Literal["multilingual", "zh-CN", "en"]
EmbeddingModel = Literal["bge-m3", "text-embedding-3-large", "cohere-embed-v3"]
Chunking = Literal["semantic", "fixed_512", "by_heading"]
KbStatus = Literal["draft", "processing", "indexed"]
Engine = Literal["ragflow", "dify"]
SyncStatus = Literal["pending", "synced", "failed", "not_configured"]
RetrievalMethod = Literal["semantic", "hybrid", "keyword"]


class KnowledgeBaseCreate(BaseModel):
    kb_type: KbType = "standard"
    name: str = Field(min_length=1, max_length=50)
    description: str = Field(default="", max_length=500)
    language: Language = "multilingual"
    organization_id: UUID | None = None


class KnowledgeBaseUpdate(BaseModel):
    """Settings save (KNW-032); every field is sent, ``row_version`` guards against concurrent edits."""

    name: str = Field(min_length=1, max_length=50)
    description: str = Field(default="", max_length=500)
    language: Language
    kb_type: KbType
    embedding_model: EmbeddingModel
    chunking: Chunking
    retrieval_threshold: Decimal = Field(ge=0, le=1, decimal_places=2)
    # Optional so clients that predate the retrieval settings keep theirs: a field is applied only when the request sends it.
    retrieval_method: RetrievalMethod = "semantic"
    hybrid_vector_weight: Decimal = Field(default=Decimal("0.70"), ge=0, le=1, decimal_places=2)
    faq_threshold: Decimal | None = Field(default=None, ge=0, le=1, decimal_places=2)
    faq_margin: Decimal = Field(default=Decimal("0.05"), ge=0, le=1, decimal_places=2)
    row_version: int
    # The client confirmed that changing the model / chunking re-indexes every document.
    confirm_reindex: bool = False


class KnowledgeBaseResponse(BaseModel):
    id: UUID
    name: str
    description: str
    kb_type: KbType
    language: Language
    embedding_model: EmbeddingModel
    chunking: Chunking
    retrieval_threshold: Decimal
    organization_id: UUID
    retrieval_method: RetrievalMethod
    hybrid_vector_weight: Decimal
    faq_threshold: Decimal | None
    faq_margin: Decimal
    organization_name: str
    owner_id: UUID | None
    created_by: str | None
    updated_by: str | None
    status: KbStatus
    docs_count: int
    faq_count: int
    engine: Engine
    sync_status: SyncStatus
    sync_error: str | None
    reindexing: bool
    row_version: int
    created_at: datetime
    updated_at: datetime
    can_edit: bool


class KnowledgeReferencesResponse(BaseModel):
    count: int


class RetrievalTestRequest(BaseModel):
    """Retrieval test (T-180 section 2). Overrides apply to this request only and are never saved."""

    query: str = Field(min_length=1, max_length=500)
    top_k: int = Field(default=5, ge=1, le=20)
    retrieval_method: RetrievalMethod | None = None
    hybrid_vector_weight: Decimal | None = Field(default=None, ge=0, le=1, decimal_places=2)
    threshold: Decimal | None = Field(default=None, ge=0, le=1, decimal_places=2)
    faq_threshold: Decimal | None = Field(default=None, ge=0, le=1, decimal_places=2)
    faq_margin: Decimal | None = Field(default=None, ge=0, le=1, decimal_places=2)


class RetrievalTestHit(BaseModel):
    kind: Literal["faq", "document"]
    kb_name: str
    document_name: str
    document_id: str
    chunk_id: str
    text: str
    score: float
    threshold: float
    above_threshold: bool


class FaqDirectAnswer(BaseModel):
    would_answer: bool
    reason: Literal["no_faq_hits", "below_threshold", "margin_too_small", "direct_answer"]
    threshold: float
    margin: float


class RetrievalTestResponse(BaseModel):
    retrieval_method: RetrievalMethod
    elapsed_ms: int
    faq_direct: FaqDirectAnswer
    faq_hits: list[RetrievalTestHit]
    document_hits: list[RetrievalTestHit]


DocumentFormat = Literal["pdf", "docx", "html", "markdown", "txt", "url"]
DocumentStatus = Literal["processing", "indexed", "failed"]


class DocumentResponse(BaseModel):
    id: UUID
    kb_id: UUID
    name: str
    format: DocumentFormat
    source_url: str | None
    size_bytes: int
    chunks: int
    owner_name: str | None
    status: DocumentStatus
    error_message: str | None
    indexed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    can_download: bool
    scan_status: str = "clean"  # scanning | clean | infected | skipped (T-121)


class DocumentPage(BaseModel):
    items: list[DocumentResponse]
    total: int
    limit: int
    offset: int
    counts: dict[str, int]  # status -> number of documents, plus "all"; for the status bar (KNW-030)


class UrlDocumentsRequest(BaseModel):
    urls: list[str] = Field(min_length=1, max_length=20)


class ChunkPreviewResponse(BaseModel):
    items: list[str]
    total: int
    page: int
