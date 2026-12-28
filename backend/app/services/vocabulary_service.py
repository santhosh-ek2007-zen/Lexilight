"""Contextual vocabulary lookup with Redis caching."""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from typing import Any, Protocol

import redis
from sqlalchemy.orm import Session, sessionmaker

from app.ai.gateway import AIGateway
from app.ai.prompts.templates import (
    CONTEXTUAL_VOCAB_PROMPT_VERSION,
    build_contextual_vocabulary_prompt,
)
from app.ai.providers.base import AIProvider
from app.ai.schemas.learning import ContextualVocabularyMeaning
from app.core.config import Settings
from app.core.logging import get_logger
from app.schemas.learning import VocabularyLookupResponse
from app.services.chapter_service import get_owned_chapter
from app.services.pipeline_service import PersistentAIGateway

_LOGGER = get_logger("services.vocabulary")
_EDGE_PUNCT_RE = re.compile(r"^[^\w]+|[^\w]+$", re.UNICODE)
DEFAULT_VOCAB_CACHE_TTL_SECONDS = 7 * 24 * 60 * 60


class RedisLike(Protocol):
    """Minimal Redis interface needed for contextual vocabulary caching."""

    def get(self, name: str) -> str | None: ...
    def setex(self, name: str, time: int, value: str) -> Any: ...


def normalize_word(word: str) -> str:
    """Normalize a selected word for deterministic cache keying."""
    cleaned = _EDGE_PUNCT_RE.sub("", word.strip()).lower()
    return cleaned or word.strip().lower()


def build_vocab_cache_key(
    *,
    word: str,
    paragraph: str,
    word_position: int,
    model_version: str,
    prompt_version: str = CONTEXTUAL_VOCAB_PROMPT_VERSION,
) -> str:
    """Build a deterministic Redis cache key from all 5 required identity components."""
    normalized = normalize_word(word)
    identity_payload = json.dumps(
        {
            "normalized_word": normalized,
            "paragraph": paragraph,
            "word_position": word_position,
            "model_version": model_version,
            "prompt_version": prompt_version,
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    digest = hashlib.sha256(identity_payload.encode("utf-8")).hexdigest()
    return f"lexilight:vocab:{digest}"


def get_redis_client(settings: Settings) -> redis.Redis:
    """Create a Redis client configured from settings."""
    return redis.Redis.from_url(settings.redis_url, decode_responses=True)


def lookup_contextual_vocabulary(
    db: Session,
    *,
    book_id: uuid.UUID,
    chapter_id: uuid.UUID,
    user_id: uuid.UUID,
    word: str,
    paragraph: str,
    word_position: int,
    settings: Settings,
    session_factory: sessionmaker[Session],
    redis_client: RedisLike | None = None,
    provider: AIProvider | None = None,
    ttl_seconds: int = DEFAULT_VOCAB_CACHE_TTL_SECONDS,
) -> VocabularyLookupResponse:
    """Return contextual definition & explanation for a selected word, cached in Redis."""
    book, chapter = get_owned_chapter(
        db, book_id=book_id, chapter_id=chapter_id, user_id=user_id
    )

    normalized = normalize_word(word)
    prompt = build_contextual_vocabulary_prompt(
        word=word.strip(),
        paragraph=paragraph,
        word_position=word_position,
    )
    model_version = settings.sarvam_model
    cache_key = build_vocab_cache_key(
        word=word,
        paragraph=paragraph,
        word_position=word_position,
        model_version=model_version,
        prompt_version=prompt.prompt_version,
    )

    client: RedisLike = redis_client if redis_client is not None else get_redis_client(settings)

    cached_raw: str | None = None
    try:
        cached_raw = client.get(cache_key)
    except Exception as exc:
        _LOGGER.warning("Redis GET failed for vocab cache (%s): %s", cache_key, exc)

    if cached_raw:
        cached_data = json.loads(cached_raw)
        return VocabularyLookupResponse(
            word=word.strip(),
            normalized_word=normalized,
            word_position=word_position,
            part_of_speech=cached_data.get("part_of_speech", "term"),
            concise_definition=cached_data["concise_definition"],
            contextual_explanation=cached_data["contextual_explanation"],
            model_version=model_version,
            prompt_version=prompt.prompt_version,
            cache_hit=True,
            cache_key=cache_key,
        )

    gateway: AIGateway = PersistentAIGateway(
        settings=settings,
        session_factory=session_factory,
        chapter_id=chapter.id,
        provider=provider,
    )
    result = gateway.generate_structured(
        prompt,
        ContextualVocabularyMeaning,
        book_id=str(book.id),
        user_id=str(user_id),
        temperature=0.2,
        max_tokens=512,
    )
    meaning = result.data

    payload_to_cache = {
        "word": word.strip(),
        "normalized_word": normalized,
        "part_of_speech": meaning.part_of_speech,
        "concise_definition": meaning.concise_definition,
        "contextual_explanation": meaning.contextual_explanation,
    }
    try:
        client.setex(cache_key, ttl_seconds, json.dumps(payload_to_cache, ensure_ascii=False))
    except Exception as exc:
        _LOGGER.warning("Redis SETEX failed for vocab cache (%s): %s", cache_key, exc)

    return VocabularyLookupResponse(
        word=word.strip(),
        normalized_word=normalized,
        word_position=word_position,
        part_of_speech=meaning.part_of_speech,
        concise_definition=meaning.concise_definition,
        contextual_explanation=meaning.contextual_explanation,
        model_version=model_version,
        prompt_version=prompt.prompt_version,
        cache_hit=False,
        cache_key=cache_key,
    )
