"""Shared pytest fixtures and helpers for LexiLight Phase 1 tests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

import pytest
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from app.ai.gateway import AIGateway
from app.ai.providers.base import AIProvider, ProviderRequest, ProviderResponse
from app.core.config import Settings


class ScriptedMockProvider(AIProvider):
    """Deterministic mock provider returning scripted responses in sequence or by handler."""

    provider_name = "mock_sarvam"

    def __init__(
        self,
        responses: list[ProviderResponse | Exception] | None = None,
        handler: Callable[[ProviderRequest, int], ProviderResponse | Exception] | None = None,
    ) -> None:
        self._responses = list(responses or [])
        self._handler = handler
        self.requests: list[ProviderRequest] = []

    def complete(self, request: ProviderRequest) -> ProviderResponse:
        call_idx = len(self.requests)
        self.requests.append(request)

        if self._handler is not None:
            outcome = self._handler(request, call_idx)
        elif call_idx < len(self._responses):
            outcome = self._responses[call_idx]
        else:
            raise AssertionError(
                f"ScriptedMockProvider ran out of scripted responses at call {call_idx}."
            )

        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def make_json_response(
    payload: dict,
    *,
    prompt_tokens: int = 200,
    completion_tokens: int = 150,
    model: str = "sarvam-105b",
) -> ProviderResponse:
    """Create a ProviderResponse wrapping a JSON dict."""
    return ProviderResponse(
        provider_name="mock_sarvam",
        model=model,
        content=json.dumps(payload),
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=prompt_tokens + completion_tokens,
    )


def create_pdf_from_pages(path: Path, page_blocks: list[list[str]], title: str = "Test Self-Help Book") -> Path:
    """Generate a real digital PDF with ReportLab from per-page paragraph/line blocks."""
    c = canvas.Canvas(str(path), pagesize=letter)
    c.setTitle(title)
    c.setAuthor("LexiLight Test Author")

    for lines in page_blocks:
        y = 740
        for line in lines:
            if line == "":
                y -= 18
                continue
            c.drawString(72, y, line)
            y -= 16
        c.showPage()

    c.save()
    return path


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    """Settings isolated to pytest tmp_path with no real API calls."""
    return Settings(
        sarvam_api_key="test_secret_key_12345",
        sarvam_base_url="https://api.sarvam.ai/v1",
        sarvam_model="sarvam-105b",
        ai_timeout_seconds=10.0,
        ai_max_provider_retries=1,
        ai_max_json_retries=1,
        book_spending_limit_usd=2.00,
        user_spending_limit_usd=10.00,
        sarvam_input_cost_per_1m_usd=0.50,
        sarvam_output_cost_per_1m_usd=1.50,
        log_level="INFO",
        output_dir=tmp_path / "outputs",
    )


@pytest.fixture
def sample_book_pdf(tmp_path: Path) -> Path:
    """Create a realistic 6-page sample self-help PDF with TOC, empty page, and 2 chapters."""
    pages = [
        # Page 1: Table of Contents
        [
            "Table of Contents",
            "Chapter 1: Small Habits Compound ...................... 2",
            "Chapter 2: Designing Your Environment ............... 5",
            "Chapter 3: Identity Shifts .......................... 7",
            "Chapter 4: Tracking Progress ........................ 9",
        ],
        # Page 2: Chapter 1 start
        [
            "Chapter 1: Small Habits Compound",
            "",
            "Tiny daily improvements appear invisible on any single Tuesday, yet over a year",
            "they compound into transformative results that reshape your trajectory.",
            "",
            "Focus on the daily system you repeat rather than obsessing over a distant goal.",
        ],
        # Page 3: Empty page
        [],
        # Page 4: Chapter 1 continuation
        [
            "When motivation dips, frictionless routines keep your momentum alive.",
            "",
            "Make the first two minutes of any habit effortless so starting never feels heavy.",
        ],
        # Page 5: Chapter 2 start
        [
            "CHAPTER 2: Designing Your Environment",
            "",
            "Willpower is unreliable when your desk and phone are engineered for distraction.",
            "",
            "Put the cue for good focus directly in your line of sight before work begins.",
        ],
        # Page 6: Chapter 2 end
        [
            "Removing one extra click from a productive tool doubles how often you reach for it.",
        ],
    ]
    return create_pdf_from_pages(tmp_path / "atomic_habits_sample.pdf", pages)


def make_gateway(settings: Settings, provider: AIProvider) -> AIGateway:
    """Construct an AIGateway wired to a mock provider."""
    return AIGateway(settings=settings, provider=provider)
