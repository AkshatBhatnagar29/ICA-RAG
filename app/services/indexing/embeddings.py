from __future__ import annotations

import hashlib
import logging
import math
import threading
from collections.abc import Sequence
from typing import Protocol

from app.core.config import Settings

logger = logging.getLogger(__name__)
DEFAULT_MODEL_FILE = "onnx/model.onnx"


class EmbeddingProvider(Protocol):
    provider: str
    model: str
    dimension: int

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...


def validate_vector(vector: Sequence[float], dimension: int) -> list[float]:
    values = [float(value) for value in vector]
    if len(values) != dimension:
        raise ValueError(f"Embedding dimension mismatch: expected {dimension}, got {len(values)}")
    if not all(math.isfinite(value) for value in values):
        raise ValueError("Embedding vector contains a non-finite value")
    return values


class LocalE5EmbeddingProvider:
    provider = "fastembed"

    def __init__(self, settings: Settings) -> None:
        self.model = settings.embedding_model
        self.dimension = settings.embedding_dimension
        self.batch_size = settings.embedding_batch_size
        self.cache_path = settings.embedding_cache_path
        self.threads = settings.embedding_threads
        self.model_file = settings.embedding_model_file
        self._lock = threading.Lock()
        self._encoder: object | None = None

    def _load(self) -> object:
        with self._lock:
            if self._encoder is None:
                try:
                    from fastembed import TextEmbedding
                    from fastembed.common.model_description import ModelSource, PoolingType

                    supported = {item["model"].lower() for item in TextEmbedding.list_supported_models()}
                    if self.model.lower() not in supported:
                        TextEmbedding.add_custom_model(
                            model=self.model,
                            pooling=PoolingType.MEAN,
                            normalization=True,
                            sources=ModelSource(hf=self.model),
                            dim=self.dimension,
                            model_file=self.model_file,
                            additional_files=[
                                "onnx/config.json",
                                "onnx/sentencepiece.bpe.model",
                                "onnx/special_tokens_map.json",
                                "onnx/tokenizer.json",
                                "onnx/tokenizer_config.json",
                            ],
                        )

                    self._encoder = TextEmbedding(model_name=self.model, cache_dir=self.cache_path,
                                                  threads=self.threads, cuda=False)
                except Exception as exc:
                    raise RuntimeError("The local embedding model could not be loaded") from exc
            return self._encoder

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        encoder = self._load()
        try:
            encoded = encoder.embed(  # type: ignore[attr-defined]
                [f"passage: {text}" for text in texts],
                batch_size=self.batch_size,
            )
            return [validate_vector(vector, self.dimension) for vector in list(encoded)]
        except ValueError:
            raise
        except Exception as exc:
            raise RuntimeError("Document embedding failed") from exc

    def embed_query(self, text: str) -> list[float]:
        encoder = self._load()
        try:
            encoded = encoder.embed([f"query: {text}"], batch_size=1)  # type: ignore[attr-defined]
            return validate_vector(next(iter(encoded)), self.dimension)
        except ValueError:
            raise
        except Exception as exc:
            raise RuntimeError("Query embedding failed") from exc


_shared: dict[tuple[object, ...], EmbeddingProvider] = {}


def shared_embedding_provider(settings: Settings) -> EmbeddingProvider:
    """Return one provider per configuration so the model is loaded only once."""
    key = (settings.embedding_provider, settings.embedding_model, settings.embedding_model_file,
           settings.embedding_dimension, settings.embedding_batch_size, settings.embedding_threads,
           settings.embedding_cache_path)
    if key not in _shared:
        if settings.embedding_provider == "compact":
            from app.services.indexing.compact_embeddings import CompactE5EmbeddingProvider

            _shared[key] = CompactE5EmbeddingProvider(settings)
        else:
            _shared[key] = LocalE5EmbeddingProvider(settings)
    return _shared[key]


def embedding_config_hash(provider: EmbeddingProvider) -> str:
    value = f"{provider.provider}:{provider.model}:{provider.dimension}"
    model_file = getattr(provider, "model_file", DEFAULT_MODEL_FILE)
    if model_file != DEFAULT_MODEL_FILE:
        # Vectors from another ONNX graph are not interchangeable.
        value = f"{value}:{model_file}"
    return hashlib.sha256(value.encode("utf-8")).hexdigest()
