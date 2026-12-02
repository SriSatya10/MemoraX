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


def test_exact_origin_ref_and_same_author_duplicate_detection() -> None:
    fp = compute_claim_fingerprint("Auth", "token_ttl", "15m", {"env": ["prod"]})
    existing = ExistingEvidenceView(
        claim_fingerprint=fp,
        origin_ref="msg-500",
        correlation_group_id="grp-a",
        author_id="eng_charlie",
        item_confidence=0.68,
        is_independent=True,
    )

    same_origin = EvidenceInput(
        source_name="senior_engineer",
        author_id="eng_dana",
        origin_ref="msg-500",
        correlation_group_id="grp-b",
        evidence_type=EvidenceType.DIRECT_ASSERTION,
        raw_text="TTL is 15m",
    )
    is_corr_origin, _ = detect_correlated_evidence(same_origin, fp, [existing])
    assert is_corr_origin is True

    same_author = EvidenceInput(
        source_name="senior_engineer",
        author_id="eng_charlie",
        origin_ref="msg-501",
        correlation_group_id="grp-c",
        evidence_type=EvidenceType.DIRECT_ASSERTION,
        raw_text="Repeating TTL is 15m",
    )
    is_corr_author, _ = detect_correlated_evidence(same_author, fp, [existing])
    assert is_corr_author is True


def test_distinct_claims_from_same_document_are_not_false_duplicates() -> None:
    fp1 = compute_claim_fingerprint("Auth", "signing_alg", "RS256", {"env": ["prod"]})
    fp2 = compute_claim_fingerprint("Auth", "token_ttl", "15m", {"env": ["prod"]})

    rec1 = ExistingEvidenceView(
        claim_fingerprint=fp1,
        origin_ref="rfc-104",
        correlation_group_id="rfc-104",
        author_id="arch_lead",
        item_confidence=0.90,
        is_independent=True,
    )
    claim2_ev = EvidenceInput(
        source_name="official_rfc",
        author_id="arch_lead",
        origin_ref="rfc-104",
        correlation_group_id="rfc-104",
        evidence_type=EvidenceType.SIGNED_SPEC,
        raw_text="TTL is 15m",
    )

    is_corr, _ = detect_correlated_evidence(claim2_ev, fp2, [rec1])
    assert is_corr is False


def test_optional_noisy_or_combines_genuinely_independent_groups() -> None:
    fp = compute_claim_fingerprint("RateLimit", "rpm", "500", {"env": ["prod"]})
    r1 = ExistingEvidenceView(fp, "obs-1", "src-1", "a1", 0.60, is_independent=True)
    r2 = ExistingEvidenceView(fp, "obs-2", "src-2", "a2", 0.70, is_independent=True)

    # 1 - (1 - 0.60) * (1 - 0.70) = 1 - 0.12 = 0.88
    assert compute_optional_noisy_or([r1, r2]) == 0.88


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


def test_high_impact_claim_blocks_unverified_and_insufficient_evidence() -> None:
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

    unverified = assess_incoming_trust(
        source=senior_eng,
        evidence=assertion,
        claim_fingerprint=fp,
        conflicting_active_confidence=0.75,
        is_high_impact=True,
    )
    assert unverified.passes_gate is False
    assert unverified.rejection_reason == "HIGH_IMPACT_REQUIRES_VERIFIED_EVIDENCE"

    weak_log_source = SourceConfig(
        name="staging_log",
        source_type="system_telemetry",
        reliability_prior=0.65,
        is_illustrative_prior=True,
    )
    weak_log = EvidenceInput(
        source_name="staging_log",
        origin_ref="log-12",
        evidence_type=EvidenceType.DIRECT_LOG,
        raw_text="Auth changed to HS256",
    )
    insufficient = assess_incoming_trust(
        source=weak_log_source,
        evidence=weak_log,
        claim_fingerprint=fp,
        conflicting_active_confidence=0.90,
        is_high_impact=True,
    )
    assert insufficient.passes_gate is False
    assert insufficient.rejection_reason == "HIGH_IMPACT_INSUFFICIENT_VERIFICATION"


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
