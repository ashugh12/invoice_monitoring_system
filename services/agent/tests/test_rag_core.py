from invoice_auditor.infrastructure.embeddings import hashed_embedding
from invoice_auditor.mcp_tools.chunk_ranker import rank
from invoice_auditor.mcp_tools.response_synthesizer import extractive_answer
from invoice_auditor.rag_core.chunking import chunk_text
from invoice_auditor.rag_core.scoring import heuristic_triad
from invoice_auditor.rag_core.sql_intents import match_intent


def test_chunking_respects_size_and_overlap():
    text = "\n".join(f"line {i} " + "x" * 80 for i in range(40))
    chunks = chunk_text(text, max_chars=500, overlap=50)
    assert len(chunks) > 5 and all(len(c) <= 500 for c in chunks)


def test_ranker_boosts_reports_for_why_questions():
    chunks = [
        {"chunk_text": "[invoice_text] quantity 650 unit price 4,80", "score": 0.80, "source_type": "invoice_text"},
        {"chunk_text": "[report] recommendation REJECT because quantity exceeds PO", "score": 0.70,
         "source_type": "report"},
    ]
    ranked = rank("Why was the invoice rejected?", chunks, top_n=2)["ranked"]
    assert ranked[0]["source_type"] == "report"


def test_extractive_answer_is_grounded_and_cited():
    chunks = [{"chunk_text": "[report | invoice X]\nRecommendation REJECT: quantity of FRT-2001 is 650 on the "
                             "invoice but 500 on the PO."}]
    answer = extractive_answer("Why was the quantity of FRT-2001 rejected?", chunks)
    assert "[S1]" in answer and "650" in answer
    scores = heuristic_triad("Why was the quantity of FRT-2001 rejected?", answer.replace("[S1]", ""),
                             [chunks[0]["chunk_text"]])
    assert scores["groundedness"] == 1.0


def test_sql_intents():
    assert match_intent("How many invoices were rejected?", []).recommendation == "reject"
    assert match_intent("List invoices from Spedition Müller", []).vendor == "Spedition Müller"
    known = [{"invoice_id": "1", "invoice_number": "FAC-1"}]
    assert match_intent("What is the status of FAC-1?", known).kind == "status"
    assert match_intent("Why was FAC-1 flagged?", known) is None  # open-ended -> RAG


def test_hashed_embedding_is_deterministic_and_normalised():
    a, b = hashed_embedding("road haulage per pallet", 64), hashed_embedding("road haulage per pallet", 64)
    assert a == b and abs(sum(v * v for v in a) - 1.0) < 1e-9
