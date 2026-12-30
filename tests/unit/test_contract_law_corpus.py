from __future__ import annotations

import json

import numpy as np

from app.services.legal.bundled import AILA, BUNDLED, CONTRACT_LAW, read_documents
from app.services.legal.retrieval import _SECTION, expand_terms


def test_every_section_has_text_and_a_vector() -> None:
    items = list(read_documents(CONTRACT_LAW.folder))
    vectors = np.load(CONTRACT_LAW.folder / "vectors.npy", allow_pickle=False)
    assert len(items) == len({item["id"] for item in items}) == 304
    assert sum(len(item["passages"]) for item in items) == len(vectors)
    assert all(item["title"] and item["citation"] and all(item["passages"]) for item in items)


def test_sections_are_whole_and_free_of_footnotes() -> None:
    text = {item["citation"]: "\n".join(item["passages"]) for item in read_documents(CONTRACT_LAW.folder)}
    assert "restrained from exercising a lawful profession" in text["Section 27, Indian Contract Act, 1872"]
    assert text["Section 238, Indian Contract Act, 1872"].startswith("238. Effect, on agreement")
    assert "substituted performance" in text["Section 20, Specific Relief Act, 1963"]
    assert "Section 76, Indian Contract Act, 1872" not in text      # repealed in 1930
    assert not any(mark in body for body in text.values() for mark in ("Subs. by", "Ins. by", "ibid", "IndiaCode"))


def test_questions_point_at_sections_that_exist() -> None:
    names = {"ICA": "Indian Contract Act, 1872", "SRA": "Specific Relief Act, 1963", "SGA": "Sale of Goods Act, 1930"}
    citations = {item["citation"] for item in read_documents(CONTRACT_LAW.folder)}
    groups = json.loads((CONTRACT_LAW.folder / "questions.json").read_text(encoding="utf-8"))
    for _, sections in groups["tuning"] + groups["check"]:
        for section in sections:
            act, number = section.split()
            assert f"Section {number}, {names[act]}" in citations


def test_everyday_words_gain_the_words_of_the_act() -> None:
    glossary = CONTRACT_LAW.search["glossary"]
    assert "restraint of trade" in expand_terms("Is a non-compete clause valid?", glossary)
    assert expand_terms("What is bailment?", glossary) == "What is bailment?"
    assert expand_terms("Any offer?", None) == "Any offer?"


def test_section_numbers_are_read_from_a_question() -> None:
    assert _SECTION.findall("Explain section 19A and Sec. 27") == ["19A", "27"]
    assert _SECTION.findall("a contract of 27 pages") == []


def test_contract_law_is_loaded_last_so_it_is_offered_first() -> None:
    assert BUNDLED == (AILA, CONTRACT_LAW)
    assert AILA.prefix == ""      # live databases already hold AILA under these ids
