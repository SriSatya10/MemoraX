"""Unit tests for the MemoraX trust and correlated-evidence engine."""

from app.models.schemas import EvidenceInput, EvidenceType, SourceConfig
from app.services.trust_engine import (
    ExistingEvidenceView,
    assess_incoming_trust,
    compute_claim_fingerprint,
    compute_item_confidence,
    compute_optional_noisy_or,
    detect_correlated_evidence,
)


def _rfc_source() -> SourceConfig:
    return SourceConfig(
        name="official_rfc",
        source_type="architecture_spec",
        reliability_prior=0.90,
        is_illustrative_prior=True,
    )


def _slack_source() -> SourceConfig:
    return SourceConfig(
        name="chat_slack",
        source_type="informal_chat",
        reliability_prior=0.35,
        is_illustrative_prior=True,
    )


def test_configurable_prior_confidence_calculation() -> None:
    rfc = _rfc_source()
    slack = _slack_source()

    assert compute_item_confidence(rfc, EvidenceType.SIGNED_SPEC) == 0.90
    assert compute_item_confidence(slack, EvidenceType.HEARSAY_RUMOR) == 0.2275


def test_forwarded_copies_flagged_as_correlated_and_not_independent() -> None:
    fp = compute_claim_fingerprint("Auth", "signing_alg", "Opaque", {"env": ["prod"]})

    first = ExistingEvidenceView(
        claim_fingerprint=fp,
        origin_ref="slack-msg-101",
        correlation_group_id="thread-42",
        author_id="dev_alice",
        item_confidence=0.30,
        is_independent=True,
    )
    forwarded = EvidenceInput(
        source_name="chat_slack",
        author_id="dev_bob",
        origin_ref="slack-msg-102",
        correlation_group_id="thread-42",
        evidence_type=EvidenceType.HEARSAY_RUMOR,
        raw_text="Fwd: Alice said Auth uses Opaque tokens.",
    )

    is_corr, reason = detect_correlated_evidence(forwarded, fp, [first])
    assert is_corr is True
    assert "thread-42" in (reason or "")

    # Optional noisy-OR ignores correlated copies (is_independent=False)
    combined = compute_optional_noisy_or(
        [
            first,
            ExistingEvidenceView(
                claim_fingerprint=fp,
                origin_ref="slack-msg-102",
                correlation_group_id="thread-42",
                author_id="dev_bob",
                item_confidence=0.30,
                is_independent=False,
            ),
        ]
    )
    assert combined == 0.30


def test_low_trust_rumor_rejected_against_active_fact() -> None:
    fp = compute_claim_fingerprint("Auth", "signing_alg", "Opaque", {"env": ["prod"]})
    slack = _slack_source()
    rumor = EvidenceInput(
        source_name="chat_slack",
        author_id="dev_alice",
        origin_ref="slack-msg-101",
        evidence_type=EvidenceType.HEARSAY_RUMOR,
        raw_text="Heard prod Auth switched to Opaque tokens.",
    )

    assessment = assess_incoming_trust(
        source=slack,
        evidence=rumor,
        claim_fingerprint=fp,
        conflicting_active_confidence=0.90,
        is_high_impact=False,
    )
    assert assessment.passes_gate is False
    assert assessment.rejection_reason == "INSUFFICIENT_SOURCE_CONFIDENCE"
    assert assessment.is_illustrative_prior is True


def test_high_impact_claim_blocks_unverified_assertion() -> None:
    fp = compute_claim_fingerprint("Auth", "signing_alg", "HS256", {"env": ["prod"]})
    senior_eng = SourceConfig(
        name="senior_engineer",
        source_type="human_expert",
        reliability_prior=0.88,
        is_illustrative_prior=True,
    )
    assertion = EvidenceInput(
        source_name="senior_engineer",
        author_id="eng_1",
        origin_ref="note-77",
        evidence_type=EvidenceType.DIRECT_ASSERTION,
        raw_text="Switch prod Auth to HS256.",
    )

    assessment = assess_incoming_trust(
        source=senior_eng,
        evidence=assertion,
        claim_fingerprint=fp,
        conflicting_active_confidence=0.75,
        is_high_impact=True,
    )
    assert assessment.passes_gate is False
    assert assessment.rejection_reason == "HIGH_IMPACT_REQUIRES_VERIFIED_EVIDENCE"


def test_high_authority_signed_audit_passes_high_impact_gate() -> None:
    fp = compute_claim_fingerprint("Auth", "signing_alg", "Opaque", {"env": ["prod"]})
    audit = SourceConfig(
        name="security_audit",
        source_type="signed_audit",
        reliability_prior=0.94,
        is_illustrative_prior=True,
    )
    signed_doc = EvidenceInput(
        source_name="security_audit",
        author_id="sec_team",
        origin_ref="rfc-119",
        evidence_type=EvidenceType.SIGNED_SPEC,
        raw_text="Confirmed: prod Auth migrated to Opaque tokens.",
    )

    assessment = assess_incoming_trust(
        source=audit,
        evidence=signed_doc,
        claim_fingerprint=fp,
        conflicting_active_confidence=0.90,
        is_high_impact=True,
    )
    assert assessment.passes_gate is True
    assert assessment.rejection_reason is None

