import uuid
from types import SimpleNamespace

from app.api.v1.endpoints.ui import _ASKS_ABOUT_LAW, templates
from app.services.agents.models import AgentResponse, AgentStatus, AgentTask


def test_answer_page_separates_legal_evidence_and_states_its_limits():
    corpus = SimpleNamespace(id=uuid.uuid4(), corpus_name="AILA", release_identifier="2019",
                             legal_metadata={"note": "A 2019 dataset."})
    evidence = [{"domain": "contract", "evidence_id": "E1", "text": "Either party may\nterminate.", "page_start": 2},
                {"domain": "legal", "evidence_id": "L1", "text": "The rule is void.", "title": "A v B",
                 "source_citation": "Supreme Court of India, 6 April 1986"}]
    result = AgentResponse(request_id=uuid.uuid4(), status=AgentStatus.COMPLETED,
        task_type=AgentTask.COMBINED_CONTRACT_LEGAL_ANALYSIS, answer="The contract allows it.",
        citations=["E1", "L1"], execution_summary={"evidence": evidence, "steps": []})
    page = templates.get_template("partials/ask.html").render(
        agent_result=result, query="q", corpora=[corpus], corpus_id=corpus.id, documents=[], selected_version=None)
    assert page.index("The contract allows it.") < page.index("Contract evidence") < page.index("Legal evidence")
    assert "A v B" in page and "A 2019 dataset." in page and "Either party may terminate." in page


def test_legal_questions_are_recognised():
    assert _ASKS_ABOUT_LAW.search("what does the law say about penalties?")
    assert not _ASKS_ABOUT_LAW.search("how much notice is required?")
