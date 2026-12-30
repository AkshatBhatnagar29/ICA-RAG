from types import SimpleNamespace

from app.services.contracts.extraction import _matches


def test_titled_clause_wins_over_a_passing_mention():
    texts = ["6. Limitation of Liability. The cap does not apply to breach of confidentiality.",
             "7. Confidentiality. Information must be protected for 7 years."]
    items = [SimpleNamespace(text=text, clause_title=None) for text in texts]
    assert _matches(items, "confidential") == [items[1], items[0]]
