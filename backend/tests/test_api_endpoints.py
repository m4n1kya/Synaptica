"""
Integration contract tests for Synaptica REST API endpoints.
"""
from unittest.mock import MagicMock, AsyncMock, patch
import pytest
from fastapi.testclient import TestClient
from main import app

client = TestClient(app)


def test_health_check_endpoint():
    """Verify that /api/health responds with 200 OK and valid status payload."""
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data.get("status") == "ok"
    assert data.get("service") == "synaptica"
    assert "version" in data


def test_readiness_endpoint():
    """Verify /api/ready reports ready status and loaded entity counts."""
    response = client.get("/api/ready")
    assert response.status_code == 200
    data = response.json()
    assert data.get("status") == "ready"
    assert data.get("service") == "synaptica"
    assert data.get("documents_loaded") > 0
    assert data.get("facts_loaded") > 0
    assert data.get("relationships_loaded") > 0
    assert data.get("cases_loaded") > 0


def test_stats_endpoint():
    """Verify /api/stats returns aggregated metrics across the knowledge layer."""
    response = client.get("/api/stats")
    assert response.status_code == 200
    data = response.json()
    assert "total_documents" in data
    assert "total_facts" in data
    assert "total_relationships" in data
    assert "avg_confidence" in data
    assert data["total_documents"] >= 0


def test_stats_summary_endpoint():
    """Verify /api/stats/summary returns detailed breakdown of relationships and categories."""
    response = client.get("/api/stats/summary")
    assert response.status_code == 200
    data = response.json()
    assert data.get("status") == "ok"
    assert "total_documents" in data
    assert "total_facts" in data
    assert "total_relationships" in data
    assert "relationship_breakdown" in data
    assert "category_distribution" in data
    assert "corroborations" in data["relationship_breakdown"]
    assert "contradictions" in data["relationship_breakdown"]


def test_export_endpoint_demo():
    """Verify /api/export returns complete knowledge graph in guest demo mode."""
    response = client.get("/api/export")
    assert response.status_code == 200
    data = response.json()
    assert "documents" in data
    assert "facts" in data
    assert "relationships" in data
    assert "cases" in data
    assert "categories" in data
    assert "stats" in data
    assert len(data["documents"]) > 0
    assert len(data["facts"]) > 0
    assert len(data["relationships"]) > 0
    assert len(data["cases"]) == 4

    # Check export fields on entities
    first_doc = data["documents"][0]
    assert "display_name" in first_doc
    assert "is_ready" in first_doc

    first_fact = data["facts"][0]
    assert "citation" in first_fact
    assert "confidence_percentage" in first_fact

    first_rel = data["relationships"][0]
    assert "summary_label" in first_rel
    assert "is_epistemic_conflict" in first_rel


def test_export_endpoint_authenticated():
    """Verify /api/export returns authenticated user's knowledge graph."""
    mock_doc = MagicMock()
    mock_doc.to_export_dict.return_value = {"id": "d1", "display_name": "User Doc", "is_ready": True}

    mock_fact = MagicMock()
    mock_fact.confidence = 0.95
    mock_fact.to_export_dict.return_value = {"id": "f1", "statement": "User Fact", "citation": "p. 1"}

    mock_rel = MagicMock()
    mock_rel.to_export_dict.return_value = {"id": "r1", "summary_label": "[CORROBORATES] (95.0%)"}

    with patch("firebase_admin.auth.verify_id_token", return_value={"uid": "user_auth_export"}), \
         patch("main.FirestoreStore") as MockStore:
        mock_instance = MockStore.return_value
        mock_instance.get_all_documents.return_value = [mock_doc]
        mock_instance.get_all_facts.return_value = [mock_fact]
        mock_instance.get_relationships.return_value = [mock_rel]
        mock_instance.get_category_distribution.return_value = {"General": 1}
        mock_instance.get_relationship_type_counts.return_value = {"corroborates": 1}

        response = client.get("/api/export", headers={"Authorization": "Bearer export_token"})
        assert response.status_code == 200
        data = response.json()
        assert len(data["documents"]) == 1
        assert len(data["facts"]) == 1
        assert len(data["relationships"]) == 1
        assert data["stats"]["total_documents"] == 1
        assert data["stats"]["total_facts"] == 1


def test_document_pairs_matrix_endpoint_demo():
    """Verify /api/matrix/document-pairs returns pairwise relationship aggregations in demo mode."""
    response = client.get("/api/matrix/document-pairs")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert "total_pairs" in data
    assert "pairs" in data
    assert isinstance(data["pairs"], dict)
    if data["total_pairs"] > 0:
        first_pair = next(iter(data["pairs"].values()))
        assert "total" in first_pair
        assert "corroborates" in first_pair
        assert "contradicts" in first_pair


def test_document_pairs_matrix_endpoint_authenticated():
    """Verify /api/matrix/document-pairs operates on authenticated user workspace."""
    with patch("firebase_admin.auth.verify_id_token", return_value={"uid": "user_auth_matrix"}), \
         patch("main.FirestoreStore") as MockStore:
        mock_instance = MockStore.return_value
        mock_instance.get_document_pair_relationship_counts.return_value = {
            "d1__d2": {"corroborates": 2, "contradicts": 0, "total": 2}
        }

        response = client.get("/api/matrix/document-pairs", headers={"Authorization": "Bearer matrix_token"})
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert data["total_pairs"] == 1
        assert "d1__d2" in data["pairs"]
        assert data["pairs"]["d1__d2"]["total"] == 2





def test_documents_endpoint():
    """Verify /api/documents returns an array of ingested document summaries."""
    response = client.get("/api/documents")
    assert response.status_code == 200
    docs = response.json()
    assert isinstance(docs, list)
    if docs:
        first = docs[0]
        assert "id" in first
        assert "filename" in first
        assert "page_count" in first


def test_documents_endpoint_dataset_filtering():
    """Verify /api/documents supports filtering by dataset query parameter."""
    res_macro = client.get("/api/documents?dataset=india-macroeconomy")
    assert res_macro.status_code == 200
    macro_docs = res_macro.json()
    assert len(macro_docs) > 0
    for doc in macro_docs:
        assert doc["dataset"] == "india-macroeconomy"

    res_nonexistent = client.get("/api/documents?dataset=non_existent_dataset_abc")
    assert res_nonexistent.status_code == 200
    assert res_nonexistent.json() == []


def test_documents_endpoint_search_and_status():
    """Verify /api/documents filters by search query and processing status."""
    res_search = client.get("/api/documents?search=delhivery")
    assert res_search.status_code == 200
    docs_search = res_search.json()
    assert len(docs_search) > 0
    for doc in docs_search:
        combined = f"{doc['filename']} {doc.get('original_filename', '')} {doc.get('description', '')}".lower()
        assert "delhivery" in combined

    res_status = client.get("/api/documents?status=processed")
    assert res_status.status_code == 200
    assert len(res_status.json()) > 0

    res_error = client.get("/api/documents?status=error")
    assert res_error.status_code == 200
    assert res_error.json() == []


def test_facts_dataset_filtering():
    """Verify /api/facts filters extracted facts by dataset identifier."""
    res_delhivery_docs = client.get("/api/documents?dataset=delhivery")
    assert res_delhivery_docs.status_code == 200
    delhivery_doc_ids = {d["id"] for d in res_delhivery_docs.json()}

    res_facts = client.get("/api/facts?dataset=delhivery")
    assert res_facts.status_code == 200
    facts = res_facts.json()
    assert len(facts) > 0
    for f in facts:
        assert f["source_doc_id"] in delhivery_doc_ids



def test_cases_endpoint():
    """Verify /api/cases serves the analytical case studies."""
    response = client.get("/api/cases")
    assert response.status_code == 200
    cases = response.json()
    assert isinstance(cases, list)
    assert len(cases) == 4
    case_types = [c.get("case_type") for c in cases]
    assert "corroboration" in case_types
    assert "contradiction" in case_types


def test_get_case_detail_success_and_not_found():
    """Verify /api/cases/{case_id} retrieves a specific case study or returns 404."""
    res_list = client.get("/api/cases")
    assert res_list.status_code == 200
    first_case = res_list.json()[0]
    case_id = first_case["id"]

    response = client.get(f"/api/cases/{case_id}")
    assert response.status_code == 200
    data = response.json()
    assert data["id"] == case_id
    assert "title" in data
    assert "case_type" in data
    assert isinstance(data.get("facts"), list)

    res_404 = client.get("/api/cases/non_existent_case_999")
    assert res_404.status_code == 404
    assert res_404.json().get("detail") == "Case study not found"



def test_facts_filtering_endpoint():
    """Verify /api/facts query endpoint responds with fact list."""
    response = client.get("/api/facts")
    assert response.status_code == 200
    facts = response.json()
    assert isinstance(facts, list)


def test_relationships_endpoint():
    """Verify /api/relationships responds with graph edges."""
    response = client.get("/api/relationships")
    assert response.status_code == 200
    rels = response.json()
    assert isinstance(rels, list)


def test_categories_endpoint():
    """Verify /api/categories returns category names and fact distribution counts."""
    response = client.get("/api/categories")
    assert response.status_code == 200
    categories = response.json()
    assert isinstance(categories, list)
    assert len(categories) > 0
    first = categories[0]
    assert "name" in first
    assert "count" in first
    assert first["count"] >= 1


def test_get_document_detail_success():
    """Verify /api/documents/{doc_id} retrieves document metadata and extracted facts."""
    response = client.get("/api/documents/doc-eco-survey")
    assert response.status_code == 200
    data = response.json()
    assert "document" in data
    assert "facts" in data
    assert data["document"]["id"] == "doc-eco-survey"
    assert isinstance(data["facts"], list)
    assert len(data["facts"]) > 0


def test_get_document_detail_not_found():
    """Verify /api/documents/{doc_id} returns 404 for an invalid doc_id."""
    response = client.get("/api/documents/non_existent_doc_12345")
    assert response.status_code == 404
    data = response.json()
    assert data.get("detail") == "Document not found"


def test_get_document_relationships_success_and_not_found():
    """Verify /api/documents/{doc_id}/relationships returns cross-document relationships or 404."""
    response = client.get("/api/documents/doc-eco-survey/relationships")
    assert response.status_code == 200
    data = response.json()
    assert data["doc_id"] == "doc-eco-survey"
    assert data["total_relationships"] > 0
    assert isinstance(data["relationships"], list)
    first_rel = data["relationships"][0]
    assert "relationship" in first_rel
    assert "fact_a" in first_rel
    assert "fact_b" in first_rel

    resp_404 = client.get("/api/documents/non_existent_doc_404/relationships")
    assert resp_404.status_code == 404
    assert resp_404.json().get("detail") == "Document not found"


def test_get_document_summary_demo_and_not_found():
    """Verify /api/documents/{doc_id}/summary computes metrics or returns 404."""
    response = client.get("/api/documents/doc-eco-survey/summary")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["document"]["id"] == "doc-eco-survey"
    assert data["fact_count"] > 0
    assert data["relationship_count"] > 0
    assert "categories" in data
    assert "relationship_breakdown" in data

    resp_404 = client.get("/api/documents/missing_doc_999/summary")
    assert resp_404.status_code == 404
    assert resp_404.json().get("detail") == "Document not found"


def test_get_document_summary_authenticated():
    """Verify /api/documents/{doc_id}/summary delegates to FirestoreStore."""
    with patch("firebase_admin.auth.verify_id_token", return_value={"uid": "user_doc_sum"}), \
         patch("main.FirestoreStore") as MockStore:
        mock_store = MockStore.return_value
        mock_store.get_document_summary.return_value = {
            "document": {"id": "d_auth", "filename": "auth.pdf"},
            "fact_count": 3,
            "relationship_count": 1,
            "avg_confidence": 0.9,
            "categories": {"Revenue": 3},
            "relationship_breakdown": {"corroborates": 1},
        }
        res = client.get("/api/documents/d_auth/summary", headers={"Authorization": "Bearer sum_tok"})
        assert res.status_code == 200
        assert res.json()["fact_count"] == 3

        mock_store.get_document_summary.return_value = None
        res_404 = client.get("/api/documents/d_missing/summary", headers={"Authorization": "Bearer sum_tok"})
        assert res_404.status_code == 404




def test_delete_document_unauthorized():
    """Verify /api/documents/{doc_id} rejects deletion when unauthenticated."""
    response = client.delete("/api/documents/doc-eco-survey")
    assert response.status_code == 401
    assert "Authentication required" in response.json().get("detail", "")


def test_upload_invalid_file_extension():
    """Verify /api/upload rejects non-PDF file uploads with 400 Bad Request."""
    files = {"file": ("notes.txt", b"plain text content", "text/plain")}
    response = client.post("/api/upload", files=files)
    assert response.status_code == 400
    assert "Only PDF files are accepted" in response.json().get("detail", "")


def test_facts_pagination_limit_and_offset():
    """Verify /api/facts respects limit and offset query parameters."""
    res_all = client.get("/api/facts")
    assert res_all.status_code == 200
    all_facts = res_all.json()
    assert len(all_facts) >= 5

    res_limited = client.get("/api/facts?limit=3")
    assert res_limited.status_code == 200
    limited_facts = res_limited.json()
    assert len(limited_facts) == 3
    assert limited_facts == all_facts[:3]

    res_offset = client.get("/api/facts?limit=2&offset=2")
    assert res_offset.status_code == 200
    offset_facts = res_offset.json()
    assert len(offset_facts) == 2
    assert offset_facts == all_facts[2:4]


def test_facts_text_search():
    """Verify /api/facts performs case-insensitive text search across statements."""
    response = client.get("/api/facts?search=gdp")
    assert response.status_code == 200
    matching_facts = response.json()
    assert len(matching_facts) > 0
    for fact in matching_facts:
        searchable = f"{fact['statement']} {fact['evidence_text']}".lower()
        assert "gdp" in searchable


def test_facts_sorting_confidence():
    """Verify /api/facts sorts facts by confidence in ascending and descending order."""
    res_desc = client.get("/api/facts?sort_by=confidence&order=desc&limit=10")
    assert res_desc.status_code == 200
    facts_desc = res_desc.json()
    assert len(facts_desc) >= 2
    for i in range(len(facts_desc) - 1):
        assert facts_desc[i]["confidence"] >= facts_desc[i + 1]["confidence"]

    res_asc = client.get("/api/facts?sort_by=confidence&order=asc&limit=10")
    assert res_asc.status_code == 200
    facts_asc = res_asc.json()
    assert len(facts_asc) >= 2
    for i in range(len(facts_asc) - 1):
        assert facts_asc[i]["confidence"] <= facts_asc[i + 1]["confidence"]


def test_facts_sorting_category():
    """Verify /api/facts sorts facts by category alphabetically."""
    res_cat = client.get("/api/facts?sort_by=category&order=asc&limit=15")
    assert res_cat.status_code == 200
    facts_cat = res_cat.json()
    assert len(facts_cat) >= 2
    for i in range(len(facts_cat) - 1):
        assert facts_cat[i]["category"].lower() <= facts_cat[i + 1]["category"].lower()


def test_facts_conflicts_endpoint_demo_and_filtered():
    """Verify /api/facts/conflicts returns contradictions and contextual differences with filtering."""
    res_all = client.get("/api/facts/conflicts")
    assert res_all.status_code == 200
    data = res_all.json()
    assert data["status"] == "ok"
    assert data["total_conflicts"] == len(data["conflicts"])
    assert data["total_conflicts"] > 0
    for item in data["conflicts"]:
        assert item["relationship"]["relationship_type"] in ("contradicts", "contextual_difference")
        assert "fact_a" in item
        assert "fact_b" in item

    res_contra = client.get("/api/facts/conflicts?conflict_type=contradicts")
    assert res_contra.status_code == 200
    contra_data = res_contra.json()
    assert contra_data["total_conflicts"] >= 1
    for item in contra_data["conflicts"]:
        assert item["relationship"]["relationship_type"] == "contradicts"


def test_facts_conflicts_endpoint_authenticated():
    """Verify /api/facts/conflicts filters user workspace conflicts properly."""
    from models import Fact, Relationship
    f1 = Fact(id="fa", statement="A", source_doc_id="d1")
    f2 = Fact(id="fb", statement="B", source_doc_id="d2")
    r1 = Relationship(id="r1", fact_a_id="fa", fact_b_id="fb", relationship_type="contradicts", confidence=0.9)
    r2 = Relationship(id="r2", fact_a_id="fa", fact_b_id="fb", relationship_type="corroborates", confidence=0.95)

    with patch("firebase_admin.auth.verify_id_token", return_value={"uid": "user_conflicts"}), \
         patch("main.FirestoreStore") as MockStore:
        mock_store = MockStore.return_value
        mock_store.get_relationships.return_value = [r1, r2]
        mock_store.get_all_facts.return_value = [f1, f2]

        res = client.get("/api/facts/conflicts", headers={"Authorization": "Bearer conflict_tok"})
        assert res.status_code == 200
        payload = res.json()
        assert payload["total_conflicts"] == 1
        assert payload["conflicts"][0]["relationship"]["id"] == "r1"
        assert payload["conflicts"][0]["fact_a"]["id"] == "fa"


def test_facts_summary_endpoint_demo():
    """Verify /api/facts/summary computes numeric, range, confidence, and word telemetry."""
    res = client.get("/api/facts/summary")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "ok"
    assert data["total_facts"] > 0
    assert data["numeric_facts"] + data["qualitative_facts"] == data["total_facts"]
    assert 0.0 <= data["avg_confidence"] <= 1.0
    assert data["avg_word_count"] > 0
    assert isinstance(data["categories"], dict)


def test_facts_summary_endpoint_authenticated():
    """Verify /api/facts/summary handles empty and populated authenticated workspaces."""
    from models import Fact
    f1 = Fact(id="f1", statement="Real GDP rose 8.2%", value="8.2", confidence=0.9, category="GDP Growth")
    f2 = Fact(id="f2", statement="Policy range 6.0 to 6.5%", value="6.0 - 6.5", confidence=0.8, category="Monetary Policy")

    with patch("firebase_admin.auth.verify_id_token", return_value={"uid": "user_fact_summary"}), \
         patch("main.FirestoreStore") as MockStore:
        mock_store = MockStore.return_value
        mock_store.get_all_facts.return_value = [f1, f2]
        mock_store.get_category_distribution.return_value = {"GDP Growth": 1, "Monetary Policy": 1}

        res = client.get("/api/facts/summary", headers={"Authorization": "Bearer summary_tok"})
        assert res.status_code == 200
        data = res.json()
        assert data["total_facts"] == 2
        assert data["numeric_facts"] == 1
        assert data["qualitative_facts"] == 1
        assert data["range_facts"] == 1
        assert data["avg_confidence"] == 0.85

        # Empty workspace edge case
        mock_store.get_all_facts.return_value = []
        mock_store.get_category_distribution.return_value = {}
        res_empty = client.get("/api/facts/summary", headers={"Authorization": "Bearer summary_tok"})
        assert res_empty.status_code == 200
        empty_data = res_empty.json()
        assert empty_data["total_facts"] == 0
        assert empty_data["avg_confidence"] == 0.0
        assert empty_data["avg_word_count"] == 0.0





def test_relationships_filtered_by_type():
    """Verify /api/relationships filters by relationship_type."""
    res_corroborates = client.get("/api/relationships?relationship_type=corroborates")
    assert res_corroborates.status_code == 200
    corroborates = res_corroborates.json()
    assert len(corroborates) > 0
    for item in corroborates:
        assert item["relationship"]["relationship_type"] == "corroborates"


def test_relationships_stats_endpoint_demo():
    """Verify /api/relationships/stats returns breakdown and ratios in demo mode."""
    res = client.get("/api/relationships/stats")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "ok"
    assert data["total_relationships"] > 0
    assert 0.0 <= data["avg_confidence"] <= 1.0
    assert 0.0 <= data["conflict_ratio"] <= 1.0
    assert "corroborates" in data["breakdown"]
    assert "contradicts" in data["breakdown"]


def test_relationships_stats_endpoint_authenticated():
    """Verify /api/relationships/stats handles empty and populated authenticated stores."""
    from models import Relationship
    r1 = Relationship(id="r1", fact_a_id="a", fact_b_id="b", relationship_type="corroborates", confidence=0.9)
    r2 = Relationship(id="r2", fact_a_id="a", fact_b_id="c", relationship_type="contradicts", confidence=0.7)

    with patch("firebase_admin.auth.verify_id_token", return_value={"uid": "user_rel_stats"}), \
         patch("main.FirestoreStore") as MockStore:
        mock_store = MockStore.return_value
        mock_store.get_relationships.return_value = [r1, r2]
        mock_store.get_relationship_type_counts.return_value = {
            "corroborates": 1,
            "contradicts": 1,
            "contextual_difference": 0,
            "extraction_failure": 0,
        }

        res = client.get("/api/relationships/stats", headers={"Authorization": "Bearer rel_tok"})
        assert res.status_code == 200
        data = res.json()
        assert data["total_relationships"] == 2
        assert data["avg_confidence"] == 0.8
        assert data["conflict_ratio"] == 0.5

        mock_store.get_relationships.return_value = []
        mock_store.get_relationship_type_counts.return_value = {
            "corroborates": 0,
            "contradicts": 0,
            "contextual_difference": 0,
            "extraction_failure": 0,
        }
        res_empty = client.get("/api/relationships/stats", headers={"Authorization": "Bearer rel_tok"})
        assert res_empty.status_code == 200
        assert res_empty.json()["total_relationships"] == 0
        assert res_empty.json()["conflict_ratio"] == 0.0


def test_relationships_search_and_ordering():
    """Verify /api/relationships search query and sorting by confidence."""
    res_desc = client.get("/api/relationships?sort_by=confidence&order=desc")
    assert res_desc.status_code == 200
    items_desc = res_desc.json()
    assert len(items_desc) > 1
    for i in range(len(items_desc) - 1):
        assert items_desc[i]["relationship"]["confidence"] >= items_desc[i + 1]["relationship"]["confidence"]

    res_asc = client.get("/api/relationships?sort_by=confidence&order=asc")
    assert res_asc.status_code == 200
    items_asc = res_asc.json()
    assert len(items_asc) > 1
    for i in range(len(items_asc) - 1):
        assert items_asc[i]["relationship"]["confidence"] <= items_asc[i + 1]["relationship"]["confidence"]

    res_search = client.get("/api/relationships?search=growth")
    assert res_search.status_code == 200
    search_items = res_search.json()
    for item in search_items:
        rel = item["relationship"]
        text = f"{rel.get('explanation', '')} {rel.get('reconciliation', '')}".lower()
        assert "growth" in text



def test_get_fact_detail_success():
    """Verify /api/facts/{fact_id} retrieves a specific fact with its linked relationships."""
    res_facts = client.get("/api/facts?limit=1")
    assert res_facts.status_code == 200
    first_fact = res_facts.json()[0]
    fact_id = first_fact["id"]

    response = client.get(f"/api/facts/{fact_id}")
    assert response.status_code == 200
    data = response.json()
    assert "fact" in data
    assert data["fact"]["id"] == fact_id
    assert "related" in data
    assert isinstance(data["related"], list)


def test_get_fact_detail_not_found():
    """Verify /api/facts/{fact_id} returns 404 for non-existent fact ID."""
    response = client.get("/api/facts/fact-nonexistent-999")
    assert response.status_code == 404
    assert response.json().get("detail") == "Fact not found"


def test_debug_env_endpoint():
    """Verify /api/debug/env reports masked presence of core environment variables."""
    with patch.dict("os.environ", {"GEMINI_API_KEY": "AIzaSySecret", "FIREBASE_SERVICE_ACCOUNT": "{}"}):
        response = client.get("/api/debug/env")
        assert response.status_code == 200
        data = response.json()
        assert data["GEMINI_API_KEY"] == "SET"
        assert data["FIREBASE_SERVICE_ACCOUNT"] == "SET"


def test_debug_gemini_missing_key():
    """Verify /api/debug/gemini returns error when GEMINI_API_KEY is unset."""
    with patch.dict("os.environ", {}, clear=True):
        response = client.get("/api/debug/gemini")
        assert response.status_code == 200
        assert response.json().get("error") == "GEMINI_API_KEY not set"


def test_debug_gemini_success_mock():
    """Verify /api/debug/gemini generates response payload successfully."""
    mock_resp = MagicMock()
    mock_resp.text = '[{"statement": "Test fact works", "category": "General", "confidence": 0.9}]'

    mock_client = MagicMock()
    mock_client.aio.models.generate_content = AsyncMock(return_value=mock_resp)

    with patch.dict("os.environ", {"GEMINI_API_KEY": "dummy_key"}), patch("google.genai.Client", return_value=mock_client):
        response = client.get("/api/debug/gemini")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert "Test fact works" in data["raw_text"]


def test_debug_gemini_exception_handled():
    """Verify /api/debug/gemini gracefully handles exceptions raised by genai client."""
    with patch.dict("os.environ", {"GEMINI_API_KEY": "dummy_key"}), \
         patch("google.genai.Client", side_effect=RuntimeError("Connection refused by Gemini API")):
        response = client.get("/api/debug/gemini")
        assert response.status_code == 200
        data = response.json()
        assert data.get("error") == "RuntimeError"
        assert "Connection refused by Gemini API" in data.get("detail", "")



def test_invalid_bearer_token_fallback():
    """Verify invalid Authorization header logs warning and falls back to demo mode without 500 error."""
    with patch("firebase_admin.auth.verify_id_token", side_effect=Exception("Invalid token")):
        response = client.get("/api/stats", headers={"Authorization": "Bearer fake_token_xyz"})
        assert response.status_code == 200
        data = response.json()
        assert "total_documents" in data
        assert "total_facts" in data


def test_serve_root_endpoint():
    """Verify GET / returns index.html shell or fallback message."""
    response = client.get("/")
    assert response.status_code == 200


def test_upload_pdf_extraction_failure():
    """Verify /api/upload returns 500 when PDF text extraction returns None."""
    with patch("main.extract_pdf_text", return_value=None):
        files = {"file": ("corrupted.pdf", b"%PDF-1.4 mock content", "application/pdf")}
        response = client.post("/api/upload", files=files)
        assert response.status_code == 500
        assert response.json().get("error") == "Failed to extract text"


def test_upload_pdf_success_mock():
    """Verify /api/upload extracts facts and returns processed document payload."""
    from pdf_processor import DocumentContent, PageContent
    from models import Fact

    mock_content = DocumentContent(
        filename="test_upload.pdf",
        total_pages=1,
        pages=[PageContent(page_number=1, text="Headline GDP grew 8.2% in FY24.")]
    )
    mock_fact = Fact(
        id="f-upload-1",
        statement="GDP grew 8.2% in FY24",
        category="Macroeconomics",
        confidence=0.95,
        source_doc_name="test_upload.pdf",
    )

    with patch("main.extract_pdf_text", return_value=mock_content), \
         patch("main.extract_all_facts", new_callable=AsyncMock, return_value=[mock_fact]), \
         patch.dict("os.environ", {"GEMINI_API_KEY": "valid_test_key"}):

        files = {"file": ("test_upload.pdf", b"%PDF-1.4 mock content", "application/pdf")}
        response = client.post("/api/upload", files=files)
        assert response.status_code == 200
        data = response.json()
        assert data.get("status") == "processed"
        assert data.get("fact_count") == 1
        assert len(data.get("facts", [])) == 1
        assert data["facts"][0]["statement"] == "GDP grew 8.2% in FY24"


def test_delete_document_authenticated_success_and_not_found():
    """Verify authenticated users can delete documents or receive 404 when not found."""
    with patch("firebase_admin.auth.verify_id_token", return_value={"uid": "user_auth_1"}), \
         patch("main.FirestoreStore") as MockStore:

        mock_instance = MockStore.return_value

        # Case 1: Document deleted successfully
        mock_instance.delete_document.return_value = True
        res_ok = client.delete("/api/documents/doc-valid-1", headers={"Authorization": "Bearer token1"})
        assert res_ok.status_code == 200
        assert res_ok.json().get("status") == "success"

        # Case 2: Document does not exist
        mock_instance.delete_document.return_value = False
        res_404 = client.delete("/api/documents/doc-missing-1", headers={"Authorization": "Bearer token1"})
        assert res_404.status_code == 404
        assert res_404.json().get("detail") == "Document not found"


def test_get_document_authenticated():
    """Verify retrieving document detail for authenticated user with FirestoreStore."""
    with patch("firebase_admin.auth.verify_id_token", return_value={"uid": "user_auth_2"}), \
         patch("main.FirestoreStore") as MockStore:

        mock_instance = MockStore.return_value
        doc_mock = MagicMock()
        doc_mock.exists = True
        doc_mock.to_dict.return_value = {"id": "doc-u1", "filename": "user_doc.pdf", "page_count": 5}

        mock_instance.user_ref.collection.return_value.document.return_value.get.return_value = doc_mock
        mock_instance.get_all_facts.return_value = []

        res = client.get("/api/documents/doc-u1", headers={"Authorization": "Bearer token2"})
        assert res.status_code == 200
        data = res.json()
        assert data["document"]["id"] == "doc-u1"

        # Test document not found
        doc_mock.exists = False
        res_404 = client.get("/api/documents/doc-u1", headers={"Authorization": "Bearer token2"})
        assert res_404.status_code == 404


def test_stats_and_cases_authenticated():
    """Verify /api/stats and /api/cases return expected data when user is authenticated."""
    with patch("firebase_admin.auth.verify_id_token", return_value={"uid": "user_auth_3"}), \
         patch("main.FirestoreStore") as MockStore:

        mock_instance = MockStore.return_value
        mock_instance.get_all_documents.return_value = [MagicMock()]
        mock_instance.get_all_facts.return_value = [MagicMock(), MagicMock()]
        mock_instance.get_relationships.return_value = []
        mock_instance.get_category_distribution.return_value = {"Economy": 2}

        res_stats = client.get("/api/stats", headers={"Authorization": "Bearer token3"})
        assert res_stats.status_code == 200
        stats = res_stats.json()
        assert stats["documents"] == 1
        assert stats["facts"] == 2

        res_summary = client.get("/api/stats/summary", headers={"Authorization": "Bearer token3"})
        assert res_summary.status_code == 200
        summary = res_summary.json()
        assert summary["status"] == "ok"
        assert summary["total_documents"] == 1
        assert summary["total_facts"] == 2
        assert "category_distribution" in summary

        res_cases = client.get("/api/cases", headers={"Authorization": "Bearer token3"})
        assert res_cases.status_code == 200
        assert res_cases.json() == []


def test_facts_query_validation_bounds():
    """Verify /api/facts validates query parameter bounds (422) and sorts by extracted_at."""
    assert client.get("/api/facts?min_confidence=1.5").status_code == 422
    assert client.get("/api/facts?min_confidence=-0.1").status_code == 422
    assert client.get("/api/facts?limit=0").status_code == 422
    assert client.get("/api/facts?offset=-1").status_code == 422

    res_ext = client.get("/api/facts?sort_by=extracted_at&order=asc&limit=5")
    assert res_ext.status_code == 200
    items = res_ext.json()
    assert len(items) == 5
    for i in range(len(items) - 1):
        assert items[i]["extracted_at"] <= items[i + 1]["extracted_at"]


def test_relationships_type_sorting_and_pagination():
    """Verify /api/relationships sorts alphabetically by type and supports limit/offset pagination."""
    assert client.get("/api/relationships?min_confidence=2.0").status_code == 422
    assert client.get("/api/relationships?limit=0").status_code == 422

    res_all = client.get("/api/relationships?sort_by=type&order=asc")
    assert res_all.status_code == 200
    all_items = res_all.json()
    assert len(all_items) >= 3
    for i in range(len(all_items) - 1):
        assert all_items[i]["relationship"]["relationship_type"].lower() <= all_items[i + 1]["relationship"]["relationship_type"].lower()

    res_page = client.get("/api/relationships?sort_by=type&order=asc&offset=1&limit=2")
    assert res_page.status_code == 200
    assert res_page.json() == all_items[1:3]


def test_get_document_relationships_authenticated():
    """Verify /api/documents/{doc_id}/relationships retrieves user edges or 404."""
    from models import Fact, Relationship
    f1 = Fact(id="f1", statement="Claim A", source_doc_id="doc_u")
    f2 = Fact(id="f2", statement="Claim B", source_doc_id="doc_v")
    r1 = Relationship(id="r1", fact_a_id="f1", fact_b_id="f2", relationship_type="corroborates")

    with patch("firebase_admin.auth.verify_id_token", return_value={"uid": "user_doc_rel"}), \
         patch("main.FirestoreStore") as MockStore:
        mock_store = MockStore.return_value
        doc_ref = MagicMock()
        doc_ref.exists = True
        mock_store.user_ref.collection.return_value.document.return_value.get.return_value = doc_ref
        mock_store.get_relationships_for_document.return_value = [r1]
        mock_store.get_all_facts.return_value = [f1, f2]

        res = client.get("/api/documents/doc_u/relationships", headers={"Authorization": "Bearer doc_rel_tok"})
        assert res.status_code == 200
        data = res.json()
        assert data["doc_id"] == "doc_u"
        assert data["total_relationships"] == 1
        assert data["relationships"][0]["relationship"]["id"] == "r1"

        doc_ref.exists = False
        res_404 = client.get("/api/documents/doc_missing/relationships", headers={"Authorization": "Bearer doc_rel_tok"})
        assert res_404.status_code == 404






