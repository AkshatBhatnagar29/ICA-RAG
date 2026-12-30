from app.services.indexing.passages import PASSAGE_WORDS, passage_texts


def test_long_clause_is_covered_by_overlapping_passages_with_its_heading() -> None:
    words = [f"w{number}" for number in range(400)]
    passages = passage_texts("7. Termination", " ".join(words))
    assert len(passages) > 1
    assert all(passage.startswith("7. Termination. ") for passage in passages)
    covered = {word for passage in passages for word in passage.split()}
    assert set(words) <= covered
    assert all(len(passage.split()) <= PASSAGE_WORDS + 2 for passage in passages)


def test_short_clause_is_one_passage_without_a_repeated_heading() -> None:
    assert passage_texts("7. Termination", "7. Termination\nEither party may leave.") == [
        "7. Termination Either party may leave."]
    assert passage_texts(None, "Either party may leave.") == ["Either party may leave."]
    assert passage_texts("Heading", "   ") == []
