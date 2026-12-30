"""Turn three Acts from India Code into sections and vectors the server can load quickly.

    python scripts/build_contract_law_corpus.py <folder with the PDFs named below>

The PDFs are the consolidated Acts published by the Government of India. The
result is committed under corpora/contract-law.
"""
from __future__ import annotations

import gzip
import json
import re
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pymupdf

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import Settings
from app.services.indexing.compact_embeddings import CompactE5EmbeddingProvider
from scripts.build_aila_corpus import split_passages

OUTPUT = ROOT / "corpora/contract-law"
ACTS = (
    ("indian_contract_act_1872.pdf", "Indian Contract Act, 1872"),
    ("the_specific_relief_act_1963.pdf", "Specific Relief Act, 1963"),
    ("sale_of_goods_act_1930.pdf", "Sale of Goods Act, 1930"),
)
_NUMBER = re.compile(r"^[\[\s]*(\d{1,3}[A-Z]{0,2})\s*\.\s*(?=\S)")
_FOOTNOTE = re.compile(r"^\s*(1\.(\s|$)|\*)")
_PARAGRAPH = re.compile(r"^[\[\s]*(\(\s*\w{1,4}\s*\)|Explanation|Exception|Illustration|Provided|STATE AMENDMENT)")
_REPEALED = re.compile(r"\bRep\.|\bOmitted\b|^\S+\s*Repealed?\b")
_DIVISION = re.compile(r"^(CHAPTER|PART)\s+[IVXL]+[A-Z]?\b|^(THE\s+)?(FIRST|SECOND|THIRD|FOURTH|FIFTH|SIXTH|SEVENTH|EIGHTH)?\s*SCHEDULE\b")


def page_lines(page: pymupdf.Page) -> list[list[dict[str, Any]]]:
    """Lines from top to bottom, without the watermark, page number, footnotes or footnote marks."""
    rows: list[tuple[float, float, list[dict[str, Any]]]] = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            spans = [span for span in line["spans"] if span["size"] < 25 and not (
                span["size"] < 8.5 and re.fullmatch(r"[\d\s,]*", span["text"]))]
            if spans and "".join(span["text"] for span in spans).strip():
                rows.append((round(line["bbox"][3]), line["bbox"][0], spans))
    rows.sort(key=lambda row: (row[0], row[1]))
    merged: list[tuple[float, list[dict[str, Any]]]] = []
    for bottom, _, spans in rows:
        if merged and abs(merged[-1][0] - bottom) <= 3:
            merged[-1][1].extend(spans)
        else:
            merged.append((bottom, list(spans)))
    if merged and re.fullmatch(r"\s*\d+\s*", text_of(merged[-1][1])):
        merged.pop()
    # Footnotes are the last run of small lines, starting with "1. Subs. by ...".
    start = len(merged)
    while start and max(merged[start - 1][1], key=lambda span: len(span["text"].strip()))["size"] < 10.5:
        start -= 1
    for index in range(start, len(merged)):
        if _FOOTNOTE.match(text_of(merged[index][1])):
            merged = merged[:index]
            break
    return [spans for _, spans in merged]


def text_of(spans: list[dict[str, Any]]) -> str:
    return "".join(span["text"] for span in spans)


def clean(text: str) -> str:
    text = re.sub(r"\*(\s*\*)+\.?|\*", " ", text)     # words left out by an amendment
    text = text.replace("[", "").replace("]", "")     # amendment brackets
    text = re.sub(r"_{3,}", " ", text)
    text = re.sub(r"(?<=[a-z])- (?=[a-z])", "-", text)  # a word divided between two lines
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    text = re.sub(r"\s+([,;.)])", r"\1", text)
    return re.sub(r"\(\s+", "(", text).strip()


def read_act(path: Path) -> list[dict[str, str]]:
    """Each section of an Act, found by its number set in bold at the start of a line."""
    sections: list[dict[str, Any]] = []
    started = False
    paused = False
    for page in pymupdf.open(path):
        for spans in page_lines(page):
            raw = text_of(spans).strip()
            visible = [span for span in spans if span["text"].strip(" [")]
            if not visible:
                continue
            bold = "Bold" in visible[0]["font"]
            number = _NUMBER.match(raw)
            if number and bold:
                if number[1] == "1":
                    sections, started = [], True
                if started:
                    paused = False
                    sections.append({"number": number[1], "lines": []})
            if not started or not sections:
                continue
            if _DIVISION.match(raw.lstrip("[ ")):
                paused = True                        # headings until the next section
            italic = all("Italic" in span["font"] for span in visible)
            if paused or (italic and spans[0]["bbox"][0] > 130 and not raw.startswith("Illustration")):
                continue
            sections[-1]["lines"].append(text_of(spans))
    return [finish(section) for section in sections]


def finish(section: dict[str, Any]) -> dict[str, str]:
    paragraphs: list[str] = []
    for line in section["lines"]:
        text = line.strip()
        if paragraphs and not re.fullmatch(r"Illustrations?\W*", paragraphs[-1]) and not (_PARAGRAPH.match(text) and (text.startswith("STATE") or re.search(r"[.;:,—–-]\W*$|\b(and|or|Illustrations?)$", paragraphs[-1]))):
            paragraphs[-1] += " " + text
        else:
            paragraphs.append(text)
    body = "\n".join(value for value in map(clean, paragraphs) if value)
    title = _NUMBER.sub("", body.split("—", 1)[0]).strip(" .-")
    return {"number": section["number"], "title": title, "text": body}


def documents(source: Path) -> list[dict[str, Any]]:
    found = []
    for filename, act in ACTS:
        for item in read_act(source / filename):
            body = item["text"]
            if _REPEALED.search(body[:300]):
                print(f"left out {act} section {item['number']}: {body[:70]!r}")
                continue
            found.append({"id": f"{act}, section {item['number']}", "type": "STATUTE", "title": item["title"],
                          "citation": f"Section {item['number']}, {act}", "section": item["number"], "publisher": "India Code, Government of India",
                          "date": None, "passages": split_passages(body)})
    return found


def main(source: Path) -> None:
    items = documents(source)
    provider = CompactE5EmbeddingProvider(Settings(embedding_provider="compact", embedding_batch_size=1,
        embedding_threads=4, embedding_model_file="onnx/model_qint8_avx512_vnni.onnx"))
    texts = [f"{item['title']}. {item['citation']}\n{passage}" for item in items for passage in item["passages"]]
    vocabulary, _ = provider._load()
    print(f"{len(items)} sections, {len(texts)} passages, longest {max(len(vocabulary.encode(text)) for text in texts)} tokens")
    vectors = np.asarray(provider.embed_documents(texts), dtype=np.float16)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    np.save(OUTPUT / "vectors.npy", vectors, allow_pickle=False)
    with gzip.GzipFile(OUTPUT / "documents.jsonl.gz", "wb", mtime=0) as target:
        for item in items:
            target.write((json.dumps(item, ensure_ascii=False) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
