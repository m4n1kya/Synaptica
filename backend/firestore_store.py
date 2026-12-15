import firebase_admin
from firebase_admin import credentials, firestore
from typing import List, Optional, Dict, Any
from models import Fact, Relationship, Document, CaseStudy
import os
import json

# Initialize Firebase Admin once
if not firebase_admin._apps:
    cred_path = os.path.join(os.path.dirname(__file__), 'firebase-adminsdk.json')
    if os.path.exists(cred_path):
        # Local development: use service account JSON file
        cred = credentials.Certificate(cred_path)
        firebase_admin.initialize_app(cred)
    elif os.environ.get("FIREBASE_SERVICE_ACCOUNT"):
        # Production (Render): use environment variable
        cert_dict = json.loads(os.environ.get("FIREBASE_SERVICE_ACCOUNT"))
        cred = credentials.Certificate(cert_dict)
        firebase_admin.initialize_app(cred)
    else:
        try:
            firebase_admin.initialize_app()
        except Exception:
            pass

def get_db():
    return firestore.client()

class FirestoreStore:
    def __init__(self, user_id: str):
        self.user_id = user_id
        db = get_db()
        self.user_ref = db.collection('users').document(user_id)

    def add_document(self, doc: Document) -> Document:
        doc_dict = doc.model_dump()
        self.user_ref.collection('documents').document(doc.id).set(doc_dict)
        return doc

    def add_fact(self, fact: Fact) -> Fact:
        fact_dict = fact.model_dump()
        self.user_ref.collection('facts').document(fact.id).set(fact_dict)
        # Update doc fact count
        doc_ref = self.user_ref.collection('documents').document(fact.source_doc_id)
        doc_snap = doc_ref.get()
        if doc_snap.exists:
            count = doc_snap.to_dict().get('fact_count', 0)
            doc_ref.update({'fact_count': count + 1})
        return fact

    def add_relationship(self, rel: Relationship) -> Relationship:
        rel_dict = rel.model_dump()
        self.user_ref.collection('relationships').document(rel.id).set(rel_dict)
        return rel

    def delete_document(self, doc_id: str) -> bool:
        doc_ref = self.user_ref.collection('documents').document(doc_id)
        if not doc_ref.get().exists:
            return False
            
        doc_ref.delete()
        
        # Delete facts
        facts_query = self.user_ref.collection('facts').where('source_doc_id', '==', doc_id).stream()
        fact_ids = set()
        for f in facts_query:
            fact_ids.add(f.id)
            f.reference.delete()
            
        # Delete relationships referencing those facts
        if fact_ids:
            rels = self.user_ref.collection('relationships').stream()
            for r in rels:
                r_data = r.to_dict()
                if r_data.get('fact_a_id') in fact_ids or r_data.get('fact_b_id') in fact_ids:
                    r.reference.delete()
                    
        return True

    def get_all_documents(self, dataset: Optional[str] = None) -> List[Document]:
        query = self.user_ref.collection('documents')
        if dataset:
            query = query.where('dataset', '==', dataset)
        docs = []
        for doc in query.stream():
            docs.append(Document(**doc.to_dict()))
        return docs

    def get_all_facts(self, category: Optional[str] = None, 
                      doc_id: Optional[str] = None,
                      min_confidence: float = 0.0) -> List[Fact]:
        query = self.user_ref.collection('facts')
        if category:
            query = query.where('category', '==', category)
        if doc_id:
            query = query.where('source_doc_id', '==', doc_id)
        if min_confidence > 0:
            query = query.where('confidence', '>=', min_confidence)
            
        facts = []
        for f in query.stream():
            facts.append(Fact(**f.to_dict()))
        return facts

    def search_facts(self, query_text: str) -> List[Fact]:
        """Case-insensitive search across user fact statements, evidence text, and categories."""
        if not query_text or not query_text.strip():
            return []
        q_lower = query_text.strip().lower()
        return [
            f for f in self.get_all_facts()
            if q_lower in f.statement.lower()
            or q_lower in f.evidence_text.lower()
            or q_lower in f.category.lower()
        ]

    def get_top_facts(self, limit: int = 10) -> List[Fact]:
        """Return highest-confidence facts for the authenticated user ordered descending."""
        if limit <= 0:
            return []
        return sorted(self.get_all_facts(), key=lambda f: f.confidence, reverse=True)[:limit]

    def get_relationships(self, min_confidence: float = 0.0) -> List[Relationship]:
        query = self.user_ref.collection('relationships')
        if min_confidence > 0:
            query = query.where('confidence', '>=', min_confidence)
            
        rels = []
        for r in query.stream():
            rels.append(Relationship(**r.to_dict()))
        return rels

    def get_relationships_for_document(self, doc_id: str) -> List[Relationship]:
        """Return all relationships referencing facts extracted from doc_id."""
        doc_fact_ids = {f.id for f in self.get_all_facts(doc_id=doc_id)}
        if not doc_fact_ids:
            return []
        return [
            r for r in self.get_relationships()
            if r.fact_a_id in doc_fact_ids or r.fact_b_id in doc_fact_ids
        ]
        
    def get_cases(self) -> List[CaseStudy]:
        # Return empty list as cases are not currently generated per user
        return []

    def get_category_distribution(self) -> Dict[str, int]:
        """Return fact counts grouped by category for the authenticated user."""
        counts: Dict[str, int] = {}
        for f in self.get_all_facts():
            counts[f.category] = counts.get(f.category, 0) + 1
        return dict(sorted(counts.items(), key=lambda x: -x[1]))

    def get_relationship_type_counts(self) -> Dict[str, int]:
        """Return relationship counts grouped by relationship type for the authenticated user."""
        counts = {
            "corroborates": 0,
            "contradicts": 0,
            "contextual_difference": 0,
            "extraction_failure": 0,
        }
        for r in self.get_relationships():
            counts[r.relationship_type] = counts.get(r.relationship_type, 0) + 1
        return counts

    def get_document_pair_relationship_counts(self) -> Dict[str, Dict[str, int]]:
        """Return relationship breakdown counts grouped by canonical document pairs for the authenticated user."""
        matrix: Dict[str, Dict[str, int]] = {}
        facts_by_id = {f.id: f for f in self.get_all_facts()}
        for r in self.get_relationships():
            fact_a = facts_by_id.get(r.fact_a_id)
            fact_b = facts_by_id.get(r.fact_b_id)
            if not fact_a or not fact_b:
                continue
            doc_a_id = fact_a.source_doc_id
            doc_b_id = fact_b.source_doc_id
            if not doc_a_id or not doc_b_id or doc_a_id == doc_b_id:
                continue
            pair_key = f"{doc_a_id}__{doc_b_id}" if doc_a_id <= doc_b_id else f"{doc_b_id}__{doc_a_id}"
            if pair_key not in matrix:
                matrix[pair_key] = {
                    "corroborates": 0,
                    "contradicts": 0,
                    "contextual_difference": 0,
                    "extraction_failure": 0,
                    "total": 0,
                }
            matrix[pair_key][r.relationship_type] = matrix[pair_key].get(r.relationship_type, 0) + 1
            matrix[pair_key]["total"] += 1
        return matrix

    def get_document_summary(self, doc_id: str) -> Optional[Dict[str, Any]]:
        """Return detailed analytics summary for a user's document, or None if not found."""
        doc_ref = self.user_ref.collection('documents').document(doc_id).get()
        if not doc_ref.exists:
            return None
        doc = Document(**doc_ref.to_dict())
        facts = self.get_all_facts(doc_id=doc_id)
        fact_ids = {f.id for f in facts}
        rels = [
            r for r in self.get_relationships()
            if r.fact_a_id in fact_ids or r.fact_b_id in fact_ids
        ] if fact_ids else []
        categories: Dict[str, int] = {}
        for f in facts:
            categories[f.category] = categories.get(f.category, 0) + 1
        rel_breakdown = {
            "corroborates": 0,
            "contradicts": 0,
            "contextual_difference": 0,
            "extraction_failure": 0,
        }
        for r in rels:
            rel_breakdown[r.relationship_type] = rel_breakdown.get(r.relationship_type, 0) + 1
        avg_conf = round(sum(f.confidence for f in facts) / len(facts), 3) if facts else 0.0
        return {
            "document": doc.to_export_dict(),
            "fact_count": len(facts),
            "relationship_count": len(rels),
            "avg_confidence": avg_conf,
            "categories": dict(sorted(categories.items(), key=lambda x: -x[1])),
            "relationship_breakdown": rel_breakdown,
        }
