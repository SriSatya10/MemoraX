"""Live Gemini API integration test (executed ONLY when GEMINI_API_KEY is explicitly set)."""

import os

import pytest

from app.models.schemas import ClaimExtractionRequest
from app.services.extractor import GeminiClaimExtractor


GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")

pytestmark = [
    pytest.mark.gemini,
    pytest.mark.skipif(
        not GEMINI_API_KEY,
        reason="GEMINI_API_KEY not set; live Gemini integration test skipped.",
    ),
]


def test_live_gemini_claim_extraction() -> None:
    extractor = GeminiClaimExtractor(api_key=GEMINI_API_KEY)
    res = extractor.extract(
        ClaimExtractionRequest(
            raw_text="According to RFC-104, production AuthService uses RS256 effective 2026-11-15.",
            source_hint="official_rfc",
        )
    )
    assert res.committed is False
    assert len(res.candidates) >= 1
    assert res.candidates[0].claim.subject

