-- MemoraX Migration 002: Configurable Illustrative Source Priors (aligned with default_sources)

INSERT INTO sources (name, source_type, reliability_prior, is_illustrative_prior)
VALUES
    ('official_rfc',    'architecture_spec', 0.92, TRUE),
    ('security_audit',  'signed_audit',      0.95, TRUE),
    ('telemetry_log',   'system_telemetry',  0.90, TRUE),
    ('senior_engineer', 'human_expert',      0.84, TRUE),
    ('oncall_alert',    'monitoring_bot',    0.78, TRUE),
    ('chat_slack',      'informal_chat',     0.35, TRUE)
ON CONFLICT (name) DO NOTHING;
