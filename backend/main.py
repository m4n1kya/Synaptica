"""
Synaptica - Main API Server
FastAPI application serving the knowledge layer API and frontend static files.
"""
import os
import sys
import uuid
import shutil
import logging
from typing import Optional, List, Dict, Any
from fastapi import FastAPI, UploadFile, File, Query, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse, FileResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
import firebase_admin
from firebase_admin import auth
import uvicorn

# Add backend dir to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pdf_processor import extract_pdf_text, chunk_pages
from fact_extractor import extract_all_facts
from fact_linker import link_all_facts
from firestore_store import FirestoreStore
from knowledge_store import KnowledgeStore

# -- App Setup --------------------------------------------------------------

app = FastAPI(
    title="Synaptica API",
    description="AI-Powered Fact Knowledge Layer - Extract, Link, and Reconcile facts across documents",
    version="1.0.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

UPLOAD_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

# Initialize global demo store for unauthenticated users
demo_store = KnowledgeStore(load_demo=True)
logger = logging.getLogger("synaptica.api")

# -- Authentication ---------------------------------------------------------

security = HTTPBearer(auto_error=False)

def get_current_user(credentials: Optional[HTTPAuthorizationCredentials] = Depends(security)):
    if not credentials:
        return None
    token = credentials.credentials
    try:
        decoded_token = auth.verify_id_token(token)
        return decoded_token['uid']
    except Exception as e:
        logger.warning("Token verification failed: %s", e)
        return None

def get_optional_user(user_id: Optional[str] = Depends(get_current_user)):
    return user_id

# -- Health & Stats ---------------------------------------------------------

@app.get("/api/health")
async def health_check() -> Dict[str, str]:
    """Service health check returning service status and version."""
    return {"status": "ok", "service": "synaptica", "version": "1.0.0"}

@app.get("/api/ready")
async def readiness_check() -> Dict[str, Any]:
    """Service readiness check verifying in-memory demo data and runtime status."""
    return {
        "status": "ready",
        "service": "synaptica",
        "documents_loaded": len(demo_store.documents),
        "facts_loaded": len(demo_store.facts),
        "relationships_loaded": len(demo_store.relationships),
        "cases_loaded": len(demo_store.cases),
    }

@app.get("/api/debug/env")
async def debug_env():
    """Check critical environment variables (values masked)."""
    return {
        "GEMINI_API_KEY": "SET" if os.environ.get("GEMINI_API_KEY") else "MISSING",
        "FIREBASE_SERVICE_ACCOUNT": "SET" if os.environ.get("FIREBASE_SERVICE_ACCOUNT") else "NOT_SET",
    }

@app.get("/api/debug/gemini")
async def debug_gemini():
    """Test Gemini API directly and return raw response."""
    api_key = os.environ.get("GEMINI_API_KEY", "")
    if not api_key:
        return {"error": "GEMINI_API_KEY not set"}
    try:
        from google import genai
        client = genai.Client(api_key=api_key)
        response = await client.aio.models.generate_content(
            model="gemini-3.6-flash",
            contents='Return this JSON array: [{"statement": "Test fact works", "category": "General", "confidence": 0.9}]',
        )
        return {
            "status": "ok",
            "raw_text": response.text,
            "text_length": len(response.text),
        }
    except Exception as e:
        return {"error": type(e).__name__, "detail": str(e)}

@app.get("/api/stats")
async def get_stats(user_id: Optional[str] = Depends(get_optional_user)) -> Dict[str, Any]:
    """Retrieve aggregate knowledge layer metrics across documents, facts, and relationships."""
    if not user_id:
        return demo_store.get_stats().model_dump()
    store = FirestoreStore(user_id)
    return {
        "documents": len(store.get_all_documents()),
        "facts": len(store.get_all_facts()),
        "relationships": len(store.get_relationships()),
        "cases": 0
    }

@app.get("/api/stats/summary")
async def get_stats_summary(user_id: Optional[str] = Depends(get_optional_user)) -> Dict[str, Any]:
    """Retrieve detailed telemetry summary including category distribution and relationship type breakdown."""
    if not user_id:
        stats = demo_store.get_stats()
        return {
            "status": "ok",
            "total_documents": stats.total_documents,
            "total_facts": stats.total_facts,
            "total_relationships": stats.total_relationships,
            "avg_confidence": stats.avg_confidence,
            "relationship_breakdown": {
                "corroborations": stats.corroborations,
                "contradictions": stats.contradictions,
                "contextual_differences": stats.contextual_differences,
                "extraction_failures": stats.extraction_failures,
            },
            "category_distribution": stats.categories,
        }
    store = FirestoreStore(user_id)
    rels = store.get_relationships()
    facts = store.get_all_facts()
    docs = store.get_all_documents()
    categories = store.get_category_distribution()
    avg_conf = round(sum(f.confidence for f in facts) / len(facts), 3) if facts else 0.0

    return {
        "status": "ok",
        "total_documents": len(docs),
        "total_facts": len(facts),
        "total_relationships": len(rels),
        "avg_confidence": avg_conf,
        "relationship_breakdown": store.get_relationship_type_counts(),
        "category_distribution": categories,
    }

@app.get("/api/export")
async def export_knowledge_graph(user_id: Optional[str] = Depends(get_optional_user)) -> Dict[str, Any]:
    """Export the complete knowledge graph including documents, facts, relationships, categories, and telemetry."""
    if not user_id:
        stats = demo_store.get_stats()
        return {
            "documents": [d.to_export_dict() for d in demo_store.get_all_documents()],
            "facts": [f.to_export_dict() for f in demo_store.get_all_facts()],
            "relationships": [r.to_export_dict() for r in demo_store.get_relationships()],
            "cases": [c.model_dump() for c in demo_store.cases],
            "categories": [{"name": k, "count": v} for k, v in stats.categories.items()],
            "stats": stats.model_dump(),
        }
    store = FirestoreStore(user_id)
    docs = store.get_all_documents()
    facts = store.get_all_facts()
    rels = store.get_relationships()
    cats = store.get_category_distribution()
    stats_dict = {
        "total_documents": len(docs),
        "total_facts": len(facts),
        "total_relationships": len(rels),
        "categories": cats,
        "avg_confidence": round(sum(f.confidence for f in facts) / len(facts), 3) if facts else 0.0,
        "relationship_breakdown": store.get_relationship_type_counts(),
    }
    return {
        "documents": [d.to_export_dict() for d in docs],
        "facts": [f.to_export_dict() for f in facts],
        "relationships": [r.to_export_dict() for r in rels],
        "cases": [],
        "categories": [{"name": k, "count": v} for k, v in cats.items()],
        "stats": stats_dict,
    }


@app.get("/api/matrix/document-pairs")
async def get_document_pairs_matrix(user_id: Optional[str] = Depends(get_optional_user)) -> Dict[str, Any]:
    """Retrieve relationship distribution counts grouped by canonical document pairs."""
    store = FirestoreStore(user_id) if user_id else demo_store
    matrix = store.get_document_pair_relationship_counts()
    return {
        "status": "ok",
        "total_pairs": len(matrix),
        "pairs": matrix,
    }

# -- Documents --------------------------------------------------------------

@app.get("/api/documents")
async def list_documents(
    dataset: Optional[str] = Query(None, description="Filter documents by dataset identifier"),
    search: Optional[str] = Query(None, description="Case-insensitive text search across filename and description"),
    status: Optional[str] = Query(None, description="Filter documents by processing status"),
    user_id: Optional[str] = Depends(get_optional_user)
) -> List[Dict[str, Any]]:
    """List all ingested documents in the active workspace with optional dataset, search, and status filtering."""
    store = FirestoreStore(user_id) if user_id else demo_store
    docs = store.get_all_documents(dataset=dataset)
    if status:
        docs = [d for d in docs if d.status.lower() == status.lower()]
    if search:
        s_lower = search.lower()
        docs = [
            d for d in docs
            if s_lower in d.filename.lower()
            or s_lower in (d.original_filename or "").lower()
            or s_lower in (d.description or "").lower()
        ]
    return [d.model_dump() for d in docs]


@app.get("/api/documents/{doc_id}")
async def get_document(doc_id: str, user_id: Optional[str] = Depends(get_optional_user)) -> Dict[str, Any]:
    """Retrieve detailed document metadata and its associated extracted facts."""
    if user_id:
        store = FirestoreStore(user_id)
        doc_ref = store.user_ref.collection('documents').document(doc_id).get()
        if not doc_ref.exists:
            raise HTTPException(status_code=404, detail="Document not found")
        doc_dict = doc_ref.to_dict()
        facts = store.get_all_facts(doc_id=doc_id)
    else:
        doc = demo_store.documents.get(doc_id)
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found")
        doc_dict = doc.model_dump()
        facts = demo_store.get_all_facts(doc_id=doc_id)
        
    return {
        "document": doc_dict,
        "facts": [f.model_dump() for f in facts]
    }


@app.get("/api/documents/{doc_id}/relationships")
async def get_document_relationships(doc_id: str, user_id: Optional[str] = Depends(get_optional_user)) -> Dict[str, Any]:
    """Retrieve all cross-document relationships involving facts extracted from a specific document."""
    if user_id:
        store = FirestoreStore(user_id)
        doc_ref = store.user_ref.collection('documents').document(doc_id).get()
        if not doc_ref.exists:
            raise HTTPException(status_code=404, detail="Document not found")
        matching_rels = store.get_relationships_for_document(doc_id)
        all_facts = {f.id: f for f in store.get_all_facts()}
    else:
        doc = demo_store.documents.get(doc_id)
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found")
        matching_rels = demo_store.get_relationships_for_document(doc_id)
        all_facts = demo_store.facts

    enriched = _enrich_relationships(matching_rels, all_facts)

    return {
        "doc_id": doc_id,
        "total_relationships": len(enriched),
        "relationships": enriched,
    }


@app.get("/api/documents/{doc_id}/summary")
async def get_document_summary(doc_id: str, user_id: Optional[str] = Depends(get_optional_user)) -> Dict[str, Any]:
    """Retrieve aggregate analytical telemetry and relationship breakdown for a specific document."""
    store = FirestoreStore(user_id) if user_id else demo_store
    summary = store.get_document_summary(doc_id)
    if not summary:
        raise HTTPException(status_code=404, detail="Document not found")
    return {"status": "ok", **summary}


def _enrich_relationships(rels: List[Any], facts_by_id: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Attach source and target Fact payloads to each Relationship object."""
    enriched = []
    for rel in rels:
        fact_a = facts_by_id.get(rel.fact_a_id)
        fact_b = facts_by_id.get(rel.fact_b_id)
        enriched.append({
            "relationship": rel.model_dump(),
            "fact_a": fact_a.model_dump() if fact_a else None,
            "fact_b": fact_b.model_dump() if fact_b else None,
        })
    return enriched


@app.delete("/api/documents/{doc_id}")
async def delete_document(doc_id: str, user_id: Optional[str] = Depends(get_current_user)) -> Dict[str, str]:
    """Delete a document and cascade remove all its linked facts and relationships."""
    if not user_id:
        raise HTTPException(status_code=401, detail="Authentication required to delete")
    store = FirestoreStore(user_id)
    success = store.delete_document(doc_id)
    if not success:
        raise HTTPException(status_code=404, detail="Document not found")
    return {"status": "success", "message": "Document deleted"}


@app.post("/api/upload")
async def upload_pdf(file: UploadFile = File(...), user_id: Optional[str] = Depends(get_current_user)):
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are accepted")

    doc_id = f"doc-{uuid.uuid4().hex[:8]}"
    filepath = os.path.join(UPLOAD_DIR, f"{doc_id}_{file.filename}")
    
    with open(filepath, "wb") as f:
        content = await file.read()
        f.write(content)

    from models import Document
    doc = Document(
        id=doc_id,
        filename=file.filename,
        original_filename=file.filename,
        status="parsing",
        dataset="uploaded"
    )

    doc_content = extract_pdf_text(filepath)
    if not doc_content:
        doc.status = "error"
        return JSONResponse(status_code=500, content={"error": "Failed to extract text", "doc_id": doc_id})

    doc.page_count = doc_content.total_pages
    doc.status = "extracting"

    api_key = os.environ.get("GEMINI_API_KEY", "")
    facts = []
    new_rels = []
    
    if api_key:
        chunks = chunk_pages(doc_content)
        
        # Render has a strict 100-second request timeout.
        # Sequential processing of 50 chunks takes ~250s and causes 502 Bad Gateway.
        # We limit to the first 3 chunks (~8 pages) to ensure it completes within 20s.
        if len(chunks) > 3:
            print(f"Limiting {len(chunks)} chunks to 3 to avoid Render timeout.")
            chunks = chunks[:3]
            
        facts = await extract_all_facts(chunks, doc_id, file.filename, api_key)
        
        if user_id:
            store = FirestoreStore(user_id)
            existing_facts = [f for f in store.get_all_facts() if f.source_doc_id != doc_id]
            if existing_facts and facts:
                from fact_linker import link_incremental
                new_rels = await link_incremental(facts, existing_facts, api_key)
                
    doc.fact_count = len(facts)
    doc.status = "processed"

    if user_id:
        store = FirestoreStore(user_id)
        store.add_document(doc)
        for fact in facts:
            store.add_fact(fact)
        for rel in new_rels:
            store.add_relationship(rel)

    return {
        "doc_id": doc_id,
        "filename": file.filename,
        "document": doc.model_dump(),
        "facts": [f.model_dump() for f in facts],
        "relationships": [r.model_dump() for r in new_rels],
        "fact_count": len(facts),
        "status": doc.status,
        "message": "Processed successfully",
        "debug": {
            "gemini_key_present": bool(api_key),
            "chunks_processed": len(chunk_pages(doc_content)) if api_key else 0,
        }
    }

# -- Facts ------------------------------------------------------------------

@app.get("/api/facts")
async def list_facts(
    category: Optional[str] = Query(None, description="Filter by category"),
    doc_id: Optional[str] = Query(None, description="Filter by source document ID"),
    dataset: Optional[str] = Query(None, description="Filter facts by source document dataset identifier"),
    min_confidence: float = Query(0.0, ge=0.0, le=1.0, description="Minimum confidence score"),
    search: Optional[str] = Query(None, description="Case-insensitive text search"),
    sort_by: Optional[str] = Query(None, description="Field to sort facts by (confidence, category, extracted_at)"),
    order: str = Query("desc", description="Sort order: 'asc' or 'desc'"),
    limit: Optional[int] = Query(None, ge=1, le=500, description="Max results limit"),
    offset: int = Query(0, ge=0, description="Number of items to skip"),
    user_id: Optional[str] = Depends(get_optional_user)
) -> List[Dict[str, Any]]:
    """Query extracted facts with optional filters for category, document, dataset, search text, sorting, and pagination."""
    store = FirestoreStore(user_id) if user_id else demo_store
    facts = store.get_all_facts(category=category, doc_id=doc_id, min_confidence=min_confidence)
    if dataset:
        dataset_doc_ids = {d.id for d in store.get_all_documents(dataset=dataset)}
        facts = [f for f in facts if f.source_doc_id in dataset_doc_ids]
    if search:
        s_lower = search.lower()
        facts = [f for f in facts if s_lower in f.statement.lower() or s_lower in f.evidence_text.lower()]
    if sort_by:
        reverse = (order.lower() != "asc")
        if sort_by == "confidence":
            facts = sorted(facts, key=lambda f: f.confidence, reverse=reverse)
        elif sort_by == "category":
            facts = sorted(facts, key=lambda f: f.category.lower(), reverse=reverse)
        elif sort_by == "extracted_at":
            facts = sorted(facts, key=lambda f: f.extracted_at, reverse=reverse)
    if offset > 0:
        facts = facts[offset:]
    if limit is not None:
        facts = facts[:limit]
    return [f.model_dump() for f in facts]


@app.get("/api/facts/conflicts")
async def list_fact_conflicts(
    conflict_type: Optional[str] = Query(None, description="Filter conflict type ('contradicts' or 'contextual_difference')"),
    min_confidence: float = Query(0.0, ge=0.0, le=1.0, description="Minimum confidence score"),
    user_id: Optional[str] = Depends(get_optional_user)
) -> Dict[str, Any]:
    """Retrieve all conflicting fact pairs (contradictions and contextual differences) with full context."""
    from fact_linker import get_conflicting_relationships

    store = FirestoreStore(user_id) if user_id else demo_store
    rels = get_conflicting_relationships(store.get_relationships(min_confidence=min_confidence))
    if conflict_type:
        rels = [r for r in rels if r.relationship_type.lower() == conflict_type.lower()]

    facts_by_id = demo_store.facts if not user_id else {f.id: f for f in store.get_all_facts()}
    enriched = _enrich_relationships(rels, facts_by_id)
    return {
        "status": "ok",
        "total_conflicts": len(enriched),
        "conflicts": enriched,
    }


@app.get("/api/facts/summary")
async def get_facts_summary(user_id: Optional[str] = Depends(get_optional_user)) -> Dict[str, Any]:
    """Retrieve aggregate analytical telemetry for extracted facts."""
    store = FirestoreStore(user_id) if user_id else demo_store
    facts = store.get_all_facts()
    total = len(facts)
    numeric_count = sum(1 for f in facts if f.is_numeric())
    range_count = sum(1 for f in facts if f.has_numeric_range())
    avg_conf = round(sum(f.confidence for f in facts) / total, 3) if total > 0 else 0.0
    avg_words = round(sum(f.word_count for f in facts) / total, 1) if total > 0 else 0.0

    return {
        "status": "ok",
        "total_facts": total,
        "numeric_facts": numeric_count,
        "qualitative_facts": total - numeric_count,
        "range_facts": range_count,
        "avg_confidence": avg_conf,
        "avg_word_count": avg_words,
        "categories": store.get_category_distribution(),
    }


@app.get("/api/facts/{fact_id}")
async def get_fact_detail(fact_id: str, user_id: Optional[str] = Depends(get_optional_user)) -> Dict[str, Any]:
    """Retrieve details for a specific fact including its cross-document relationships."""
    if user_id:
        store = FirestoreStore(user_id)
        fact_ref = store.user_ref.collection('facts').document(fact_id).get()
        if not fact_ref.exists:
            raise HTTPException(status_code=404, detail="Fact not found")
        fact_data = fact_ref.to_dict()
        all_rels = store.get_relationships()
        related = [r for r in all_rels if r.fact_a_id == fact_id or r.fact_b_id == fact_id]
        all_facts = {f.id: f for f in store.get_all_facts()}
        related_facts = []
        for r in related:
            other_id = r.fact_b_id if r.fact_a_id == fact_id else r.fact_a_id
            other_fact = all_facts.get(other_id)
            if other_fact:
                related_facts.append({"fact": other_fact.model_dump(), "relationship": r.model_dump()})
        return {
            "fact": fact_data,
            "related": related_facts
        }
    else:
        result = demo_store.get_fact_with_relationships(fact_id)
        if not result:
            raise HTTPException(status_code=404, detail="Fact not found")
        return {
            "fact": result["fact"].model_dump(),
            "related": [
                {
                    "fact": item["fact"].model_dump(),
                    "relationship": item["relationship"].model_dump()
                }
                for item in result["related"]
            ]
        }


@app.get("/api/categories")
async def list_categories(user_id: Optional[str] = Depends(get_optional_user)) -> List[Dict[str, Any]]:
    """Retrieve fact distribution count grouped by category."""
    store = FirestoreStore(user_id) if user_id else demo_store
    counts = store.get_category_distribution()
    return [{"name": k, "count": v} for k, v in counts.items()]

# -- Relationships ----------------------------------------------------------

@app.get("/api/relationships/stats")
async def get_relationships_stats(user_id: Optional[str] = Depends(get_optional_user)) -> Dict[str, Any]:
    """Retrieve aggregate statistics and type breakdown across cross-document relationships."""
    store = FirestoreStore(user_id) if user_id else demo_store
    rels = store.get_relationships()
    counts = store.get_relationship_type_counts()
    total = len(rels)
    avg_conf = round(sum(r.confidence for r in rels) / total, 3) if total > 0 else 0.0
    conflict_count = counts.get("contradicts", 0) + counts.get("contextual_difference", 0)
    conflict_ratio = round(conflict_count / total, 3) if total > 0 else 0.0

    return {
        "status": "ok",
        "total_relationships": total,
        "avg_confidence": avg_conf,
        "conflict_ratio": conflict_ratio,
        "breakdown": counts,
    }


@app.get("/api/relationships")
async def list_relationships(
    relationship_type: Optional[str] = Query(None, description="Filter by relationship type (corroborates, contradicts, contextual_difference)"),
    min_confidence: float = Query(0.0, ge=0.0, le=1.0, description="Minimum confidence score"),
    search: Optional[str] = Query(None, description="Case-insensitive text search on explanation or reconciliation"),
    sort_by: Optional[str] = Query(None, description="Sort field ('confidence', 'type')"),
    order: str = Query("desc", description="Sort order: 'asc' or 'desc'"),
    limit: Optional[int] = Query(None, ge=1, le=500, description="Max results limit"),
    offset: int = Query(0, ge=0, description="Number of items to skip"),
    user_id: Optional[str] = Depends(get_optional_user)
) -> List[Dict[str, Any]]:
    """Retrieve cross-document relationships enriched with source and target facts, with optional filtering, search, sorting, and pagination."""
    store = FirestoreStore(user_id) if user_id else demo_store
    rels = store.get_relationships(min_confidence=min_confidence)
    if relationship_type:
        rels = [r for r in rels if r.relationship_type.lower() == relationship_type.lower()]
    if search:
        s_lower = search.lower()
        rels = [
            r for r in rels
            if s_lower in (r.explanation or "").lower() or s_lower in (r.reconciliation or "").lower()
        ]
    if sort_by:
        reverse = (order.lower() != "asc")
        if sort_by == "confidence":
            rels = sorted(rels, key=lambda r: r.confidence, reverse=reverse)
        elif sort_by in ("type", "relationship_type"):
            rels = sorted(rels, key=lambda r: r.relationship_type.lower(), reverse=reverse)
    
    # Store API signature is different for demo_store vs FirestoreStore
    if not user_id:
        # demo_store has self.facts dictionary
        facts = demo_store.facts
    else:
        facts = {f.id: f for f in store.get_all_facts()}
    
    if offset > 0:
        rels = rels[offset:]
    if limit is not None:
        rels = rels[:limit]

    return _enrich_relationships(rels, facts)

@app.get("/api/cases")
async def get_cases(user_id: Optional[str] = Depends(get_optional_user)) -> List[Dict[str, Any]]:
    """Retrieve pre-verified benchmark case studies demonstrating cross-document reconciliation."""
    if not user_id:
        # demo_store returns a list of CaseStudy objects
        return [c.model_dump() for c in demo_store.cases]
    return []


@app.get("/api/cases/{case_id}")
async def get_case_detail(case_id: str, user_id: Optional[str] = Depends(get_optional_user)) -> Dict[str, Any]:
    """Retrieve details for a specific benchmark case study by its identifier."""
    if not user_id:
        for c in demo_store.cases:
            if c.id == case_id:
                return c.model_dump()
        raise HTTPException(status_code=404, detail="Case study not found")
    raise HTTPException(status_code=404, detail="Case study not found")


# -- Static Frontend -------------------------------------------------------

FRONTEND_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")

@app.get("/")
async def serve_root():
    """Serve the single-page application shell."""
    index_path = os.path.join(FRONTEND_DIR, "index.html")
    if os.path.exists(index_path):
        return FileResponse(index_path)
    return {"message": "Synaptica API is running."}

if os.path.exists(FRONTEND_DIR):
    app.mount("/css", StaticFiles(directory=os.path.join(FRONTEND_DIR, "css")), name="css")
    app.mount("/js", StaticFiles(directory=os.path.join(FRONTEND_DIR, "js")), name="js")
    img_dir = os.path.join(FRONTEND_DIR, "img")
    if os.path.exists(img_dir):
        app.mount("/img", StaticFiles(directory=img_dir), name="img")
    assets_dir = os.path.join(FRONTEND_DIR, "assets")
    if os.path.exists(assets_dir):
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
