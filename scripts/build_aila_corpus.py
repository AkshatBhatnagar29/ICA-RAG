"""Turn the AILA 2019 dataset into passages and vectors the server can load quickly.

Embedding thousands of passages takes hours on a small host, so it is done once,
here, and the result is committed under corpora/aila-2019.

    python scripts/build_aila_corpus.py <folder with statutes/ and casedocs/>
"""
from __future__ import annotations

import gzip
import json
import re
import sys
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import Settings
from app.services.indexing.compact_embeddings import CompactE5EmbeddingProvider

OUTPUT = ROOT / "corpora/aila-2019"
PASSAGE_CHARS = 1500
_DATE = re.compile(r"^\d{1,2}\s+[A-Z][a-z]+\s+\d{4}$")


def split_passages(text: str, limit: int = PASSAGE_CHARS) -> list[str]:
    """Pack whole lines, then whole sentences, into passages the model reads in full."""
    units: list[str] = []
    for line in (part.strip() for part in text.splitlines()):
        if not line:
            continue
        if len(line) <= limit:
            units.append(line)
            continue
        for sentence in re.split(r"(?<=[.;:])\s+", line):
            while len(sentence) > limit:
                cut = sentence.rfind(" ", 0, limit)
                cut = cut if cut > 0 else limit
                units.append(sentence[:cut])
                sentence = sentence[cut:].strip()
            if sentence:
                units.append(sentence)
    passages: list[str] = []
    current = ""
    for unit in units:
        if current and len(current) + len(unit) + 1 > limit:
            passages.append(current)
            current = unit
        else:
            current = f"{current}\n{unit}" if current else unit
    if current:
        passages.append(current)
    return passages


def statute(row: dict[str, Any]) -> dict[str, Any]:
    title, _, body = str(row["text"]).partition("Desc:")
    return {"id": row["_id"], "type": "STATUTE", "title": title.replace("Title:", "").strip().rstrip("."),
            "citation": None, "publisher": None, "date": None, "passages": split_passages(body)}


def case(row: dict[str, Any]) -> dict[str, Any]:
    lines = [re.sub(r"\s+", " ", line).strip() for line in str(row["text"]).splitlines() if line.strip()]
    date = next((line for line in lines[1:6] if _DATE.match(line)), None)
    return {"id": row["_id"], "type": "CASE_LAW", "title": lines[0][:500],
            "citation": ", ".join(value for value in ("Supreme Court of India", date) if value),
            "publisher": "Supreme Court of India", "date": date, "passages": split_passages(str(row["text"]))}


def main(source: Path) -> None:
    documents = [mapper(json.loads(line)) for folder, mapper in (("statutes", statute), ("casedocs", case))
                 for line in (source / folder / "corpus.jsonl").read_text(encoding="utf-8").splitlines()]
    settings = Settings(embedding_provider="compact", embedding_batch_size=1, embedding_threads=4,
                        embedding_model_file="onnx/model_qint8_avx512_vnni.onnx")
    provider = CompactE5EmbeddingProvider(settings)
    texts = [f"{item['title']}\n{passage}" for item in documents for passage in item["passages"]]
    vocabulary, _ = provider._load()
    longest = max(len(vocabulary.encode(text)) for text in texts)
    print(f"{len(documents)} documents, {len(texts)} passages, longest {longest} tokens", flush=True)
    vectors = np.asarray(provider.embed_documents(texts), dtype=np.float16)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    np.save(OUTPUT / "vectors.npy", vectors, allow_pickle=False)
    with gzip.GzipFile(OUTPUT / "documents.jsonl.gz", "wb", mtime=0) as target:
        for item in documents:
            target.write((json.dumps(item, ensure_ascii=False) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
