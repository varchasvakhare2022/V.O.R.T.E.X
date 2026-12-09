from __future__ import annotations

from dataclasses import dataclass
import threading
from typing import Iterable

import numpy as np
import requests
from django.conf import settings

from .models import Message


@dataclass
class RetrievedMemory:
    message_id: int
    conversation_id: int
    role: str
    content: str
    score: float
    created_at: str


class EmbeddingService:
    def __init__(self) -> None:
        self.provider = settings.VORTEX_EMBEDDING_PROVIDER
        self.model_name = settings.VORTEX_EMBEDDING_MODEL
        self._model = None
        self._model_lock = threading.Lock()

    def is_ready(self) -> bool:
        if self.provider == "ollama":
            return True
        return self._model is not None

    def _get_sentence_transformer(self):
        if self._model is not None:
            return self._model
        with self._model_lock:
            if self._model is None:
                from sentence_transformers import SentenceTransformer

                try:
                    self._model = SentenceTransformer(self.model_name, local_files_only=True)
                except Exception:
                    self._model = SentenceTransformer(self.model_name)
        return self._model

    def embed_text(self, text: str) -> list[float]:
        normalized = (text or "").strip()
        if not normalized:
            return []

        if self.provider == "ollama":
            response = requests.post(
                f"{settings.VORTEX_OLLAMA_BASE_URL.rstrip('/')}/api/embeddings",
                json={"model": self.model_name, "prompt": normalized},
                timeout=30,
            )
            response.raise_for_status()
            return list((response.json().get("embedding") or []))

        vector = self._get_sentence_transformer().encode(normalized, normalize_embeddings=True)
        return vector.tolist()


class RetrievalService:
    def __init__(self, embedding_service: EmbeddingService | None = None) -> None:
        self.embedding_service = embedding_service or EmbeddingService()

    def find_relevant_memories(
        self,
        *,
        query: str,
        user_id: str,
        conversation_id: int | None,
        memory_scope: str = "session",
        limit: int | None = None,
        exclude_message_ids: Iterable[int] | None = None,
    ) -> list[RetrievedMemory]:
        queryset = Message.objects.exclude(embedding__isnull=True).filter(user_id=user_id)
        if memory_scope == "session" and conversation_id is not None:
            queryset = queryset.filter(conversation_id=conversation_id)

        excluded_ids = [item for item in (exclude_message_ids or []) if item]
        if excluded_ids:
            queryset = queryset.exclude(pk__in=excluded_ids)

        messages = list(
            queryset.select_related("conversation")
            .order_by("-created_at", "-id")[:200]
        )
        if not messages:
            return []

        query_embedding = self.embedding_service.embed_text(query)
        if not query_embedding:
            return []

        query_vector = np.array(query_embedding, dtype=np.float32)
        query_norm = float(np.linalg.norm(query_vector))
        if query_norm == 0:
            return []

        scored: list[RetrievedMemory] = []
        for message in messages:
            if not message.embedding:
                continue

            message_vector = np.array(message.embedding, dtype=np.float32)
            if message_vector.size != query_vector.size:
                continue

            denominator = float(np.linalg.norm(message_vector) * query_norm)
            if denominator == 0:
                continue

            score = float(np.dot(query_vector, message_vector) / denominator)
            if score <= 0.15:
                continue

            scored.append(
                RetrievedMemory(
                    message_id=message.id,
                    conversation_id=message.conversation_id,
                    role=message.role,
                    content=message.content,
                    score=score,
                    created_at=message.created_at.isoformat(),
                )
            )

        top_k = limit or settings.VORTEX_MEMORY_TOP_K
        scored.sort(key=lambda item: item.score, reverse=True)
        return scored[:top_k]

    def build_context_block(self, memories: list[RetrievedMemory]) -> str:
        if not memories:
            return "No relevant memory retrieved."

        lines: list[str] = []
        total_chars = 0
        max_chars = settings.VORTEX_MEMORY_MAX_CHARS
        for index, memory in enumerate(memories, start=1):
            chunk = (
                f"[Memory {index} | score={memory.score:.2f} | role={memory.role} | "
                f"conversation={memory.conversation_id}]\n{memory.content.strip()}\n"
            )
            if total_chars + len(chunk) > max_chars:
                break
            lines.append(chunk)
            total_chars += len(chunk)

        return "\n".join(lines) if lines else "No relevant memory retrieved."
