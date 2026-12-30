"""E5 embeddings for hosts with about 512 MB of memory.

FastEmbed loads the model's 250,000-entry `tokenizer.json`, which alone takes
about 280 MB. This provider reads the same vocabulary through SentencePiece and
runs the quantized ONNX graph directly, one small batch at a time.
"""
from __future__ import annotations

import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.services.indexing.embeddings import validate_vector

MAX_TOKENS = 512
# XLM-RoBERTa reserves the first ids and shifts SentencePiece ids by one.
BOS_ID, PAD_ID, EOS_ID, UNK_ID = 0, 1, 2, 3
SENTENCEPIECE_FILE = "onnx/sentencepiece.bpe.model"


class CompactE5EmbeddingProvider:
    provider = "onnx-compact"

    def __init__(self, settings: Settings) -> None:
        self.model = settings.embedding_model
        self.model_file = settings.embedding_model_file
        self.dimension = settings.embedding_dimension
        self.batch_size = settings.embedding_batch_size
        self.threads = settings.embedding_threads
        self.cache_path = settings.embedding_cache_path
        self._lock = threading.Lock()
        self._loaded: tuple[Any, Any] | None = None

    def _file(self, name: str) -> str:
        from huggingface_hub import hf_hub_download

        try:
            return hf_hub_download(self.model, name, cache_dir=self.cache_path, local_files_only=True)
        except FileNotFoundError:
            return hf_hub_download(self.model, name, cache_dir=self.cache_path)

    def _load(self) -> tuple[Any, Any]:
        with self._lock:
            if self._loaded is None:
                try:
                    import onnxruntime as ort
                    import sentencepiece as spm

                    options = ort.SessionOptions()
                    options.intra_op_num_threads = self.threads
                    options.inter_op_num_threads = 1
                    # Return memory after each run instead of keeping the peak.
                    options.enable_cpu_mem_arena = False
                    options.enable_mem_pattern = False
                    vocabulary = spm.SentencePieceProcessor(model_file=self._file(SENTENCEPIECE_FILE))
                    session = ort.InferenceSession(str(Path(self._file(self.model_file))), options,
                                                   providers=["CPUExecutionProvider"])
                except Exception as exc:
                    raise RuntimeError("The local embedding model could not be loaded") from exc
                self._loaded = (vocabulary, session)
            return self._loaded

    @staticmethod
    def token_ids(vocabulary: Any, text: str) -> list[int]:
        pieces = [piece + 1 if piece else UNK_ID for piece in vocabulary.encode(text)]
        return [BOS_ID, *pieces[:MAX_TOKENS - 2], EOS_ID]

    def _embed(self, texts: Sequence[str]) -> list[list[float]]:
        import numpy as np

        vocabulary, session = self._load()
        names = {item.name for item in session.get_inputs()}
        output: list[list[float]] = []
        for start in range(0, len(texts), self.batch_size):
            batch = [self.token_ids(vocabulary, text) for text in texts[start:start + self.batch_size]]
            width = max(len(ids) for ids in batch)
            ids = np.full((len(batch), width), PAD_ID, dtype=np.int64)
            mask = np.zeros_like(ids)
            for row, values in enumerate(batch):
                ids[row, :len(values)] = values
                mask[row, :len(values)] = 1
            feeds = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in names:
                feeds["token_type_ids"] = np.zeros_like(ids)
            hidden = session.run(None, feeds)[0]
            weights = mask[..., None].astype(hidden.dtype)
            pooled = (hidden * weights).sum(axis=1) / weights.sum(axis=1)
            pooled /= np.linalg.norm(pooled, axis=1, keepdims=True)
            output.extend(validate_vector(vector, self.dimension) for vector in pooled)
        return output

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return self._run([f"passage: {text}" for text in texts], "Document embedding failed")

    def embed_query(self, text: str) -> list[float]:
        return self._run([f"query: {text}"], "Query embedding failed")[0]

    def _run(self, texts: Sequence[str], message: str) -> list[list[float]]:
        try:
            return self._embed(texts) if texts else []
        except (ValueError, RuntimeError):
            raise
        except Exception as exc:
            raise RuntimeError(message) from exc
