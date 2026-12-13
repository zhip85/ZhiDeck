import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from zhideck import intent_service
from zhideck.capability_registry import Recalled
from zhideck.models import Base, Organization, Tenant
from zhideck.models.capability_registry import CapabilityEntry
from zhideck.models.faq import Faq
from zhideck.models.knowledge import KnowledgeBase
from zhideck.runtime.intent import Candidate
from zhideck.runtime.retrieval import RetrievalResult, RetrievedChunk


class IntentCandidateTests(unittest.TestCase):
    def test_large_scope_caps_recall_and_excludes_entries_outside_scope(self) -> None:
        entries = [CapabilityEntry(id=uuid4(), source_id=uuid4(), kind="skill", name=f"Skill {i}") for i in range(5)]
        outside = CapabilityEntry(id=uuid4(), source_id=uuid4(), kind="skill", name="Unattached skill")
        scope = intent_service.Scope({str(entry.id): entry for entry in entries})
        db, tenant_id = Mock(spec=Session), uuid4()
        ranked = [Recalled(outside, 1.0), Recalled(entries[3], 0.9), Recalled(entries[1], 0.7), Recalled(entries[0], 0.6)]
        with patch.object(intent_service.registry, "recall", return_value=ranked) as recall:
            candidates = intent_service.build_candidates(db, tenant_id, {}, scope, "renewal", k=2)

        self.assertEqual([(candidate.id, candidate.recall_score) for candidate in candidates], [
            (str(entries[3].id), 0.9), (str(entries[1].id), 0.7),
        ])
        recall.assert_called_once_with(db, tenant_id, {}, "renewal", k=50)


class IntentFaqTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite://")
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        self.tenant_id, self.organization_id, self.kb_id = uuid4(), uuid4(), uuid4()
        self.query = "How do I renew?"
        self.target = Candidate(id=str(uuid4()), source_id=str(self.kb_id), kind="kb", name="Renewal FAQ")
        self.retriever = Mock(spec=["retrieve"])
        with Session(self.engine) as db:
            db.add_all([
                Tenant(id=self.tenant_id, name="Tenant", slug="faq-tenant"),
                Organization(id=self.organization_id, tenant_id=self.tenant_id, name="Support"),
                KnowledgeBase(
                    id=self.kb_id, tenant_id=self.tenant_id, organization_id=self.organization_id,
                    name="Renewal FAQ", engine_dataset_id="documents", engine_faq_dataset_id="faqs",
                ),
                Faq(
                    tenant_id=self.tenant_id, kb_id=self.kb_id, question=self.query, answer="Use the renewal form.",
                    status="published", sync_status="synced", engine_document_id="published-faq",
                ),
                Faq(
                    tenant_id=self.tenant_id, kb_id=self.kb_id, question="Old procedure", answer="Old answer",
                    status="expired", sync_status="synced", engine_document_id="expired-faq",
                ),
            ])
            db.commit()

    def test_returns_current_published_answer_and_citation_from_faq_hits_only(self) -> None:
        self.retriever.retrieve.return_value = RetrievalResult(chunks=[
            RetrievedChunk("manual.pdf", "chunk-1", "Document passage", 0.99, document_id="manual"),
            RetrievedChunk("Renewal FAQ", "chunk-2", "Indexed answer", 0.95, kind="faq", document_id="published-faq"),
        ])

        answer = intent_service.faq_answer(self.engine, self.tenant_id, self.target, self.query, self.retriever)

        self.assertIsNotNone(answer)
        self.assertEqual(answer.text, "Use the renewal form.")
        self.assertEqual(answer.chunk["chunk_id"], "chunk-2")
        self.assertEqual(answer.chunk["document_id"], "published-faq")
        self.assertEqual(answer.chunk["kind"], "faq")
        self.retriever.retrieve.assert_called_once()
        request = self.retriever.retrieve.call_args.kwargs
        self.assertEqual((request["tenant_id"], request["query"], request["top_k"]), (self.tenant_id, self.query, 3))
        ref, = request["bases"]
        self.assertEqual((ref.kb_id, ref.dataset_id, ref.faq_dataset_id), (self.kb_id, None, "faqs"))

    def test_retrieved_expired_faq_does_not_answer(self) -> None:
        self.retriever.retrieve.return_value = RetrievalResult(chunks=[
            RetrievedChunk("Renewal FAQ", "chunk-1", "Stale answer", 0.98, kind="faq", document_id="expired-faq"),
        ])

        self.assertIsNone(intent_service.faq_answer(self.engine, self.tenant_id, self.target, self.query, self.retriever))

    def test_foreign_tenant_mount_never_reaches_retriever(self) -> None:
        self.assertIsNone(intent_service.faq_answer(self.engine, uuid4(), self.target, self.query, self.retriever))
        self.retriever.retrieve.assert_not_called()

    def test_low_confidence_faq_is_not_used_for_direct_answer(self) -> None:
        self.retriever.retrieve.return_value = RetrievalResult(chunks=[
            RetrievedChunk("Renewal FAQ", "chunk-1", "Low confidence", 0.2, kind="faq", document_id="published-faq"),
        ])

        self.assertIsNone(intent_service.faq_answer(self.engine, self.tenant_id, self.target, self.query, self.retriever))
