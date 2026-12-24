import pytest
from pydantic import ValidationError

from abundance_research.settings import AbundanceSettings


def test_verification_budget_reserves_more_output_for_the_same_two_pairs():
    settings = AbundanceSettings.from_environment({})
    assert settings.verification_batch_size == 2
    assert settings.verification_model_max_tokens == 2400


def test_settings_load_only_prefixed_environment_values() -> None:
    settings = AbundanceSettings.from_environment(
        {
            "PROVIDER_MAX_RETRIES": "6",
            "ABUNDANCE_PROVIDER_MAX_RETRIES": "4",
            "ABUNDANCE_CORS_ORIGINS": "https://app.example.org, http://localhost:4290/",
        }
    )

    assert settings.provider_max_retries == 4
    assert settings.cors_origins == ["https://app.example.org", "http://localhost:4290"]


def test_settings_bound_shadow_assessment_cost_and_context() -> None:
    settings = AbundanceSettings.from_environment(
        {
            "ABUNDANCE_EVIDENCE_ASSESSMENT_MODE": "off",
            "ABUNDANCE_ASSESSMENT_BATCH_SIZE": "6",
            "ABUNDANCE_ASSESSMENT_MAX_EVIDENCE": "18",
            "ABUNDANCE_ASSESSMENT_EXCERPT_CHARS": "1800",
        }
    )

    assert settings.evidence_assessment_mode == "off"
    assert settings.assessment_batch_size == 6
    assert settings.assessment_max_evidence == 18
    assert settings.assessment_excerpt_chars == 1800


def test_settings_bound_shadow_claim_verification_cost_and_context() -> None:
    settings = AbundanceSettings.from_environment(
        {
            "ABUNDANCE_CLAIM_VERIFICATION_MODE": "off",
            "ABUNDANCE_VERIFICATION_MODEL_ALIAS": "deepseek-v4-flash",
            "ABUNDANCE_VERIFICATION_MODEL_MAX_TOKENS": "4500",
            "ABUNDANCE_VERIFICATION_BATCH_SIZE": "6",
            "ABUNDANCE_VERIFICATION_MAX_PAIRS": "30",
            "ABUNDANCE_VERIFICATION_EXCERPT_CHARS": "1900",
            "ABUNDANCE_VERIFICATION_TIMEOUT_SECONDS": "35",
            "ABUNDANCE_VERIFICATION_SCHEMA_RETRIES": "2",
        }
    )

    assert settings.claim_verification_mode == "off"
    assert settings.verification_model_alias == "deepseek-v4-flash"
    assert settings.verification_model_max_tokens == 4500
    assert settings.verification_batch_size == 6
    assert settings.verification_max_pairs == 30
    assert settings.verification_excerpt_chars == 1900
    assert settings.verification_timeout_seconds == 35
    assert settings.verification_schema_retries == 2


def test_settings_reject_wildcard_cors_origin() -> None:
    with pytest.raises(ValidationError):
        AbundanceSettings(cors_origins=["*"])


def test_settings_reject_short_internal_api_token() -> None:
    with pytest.raises(ValidationError):
        AbundanceSettings(internal_api_token="too-short")


def test_settings_treat_empty_internal_api_token_as_omitted() -> None:
    settings = AbundanceSettings.from_environment({"ABUNDANCE_INTERNAL_API_TOKEN": "  "})

    assert settings.internal_api_token is None


def test_settings_validate_database_pool_and_share_boundary() -> None:
    settings = AbundanceSettings.from_environment(
        {
            "ABUNDANCE_DATABASE_URL": "postgresql://user:secret@db/abundance",
            "ABUNDANCE_DATABASE_POOL_MIN_SIZE": "2",
            "ABUNDANCE_DATABASE_POOL_MAX_SIZE": "8",
            "ABUNDANCE_SHARE_BASE_URL": "https://app.example.org/shared/",
            "ABUNDANCE_LOG_LEVEL": "warning",
        }
    )

    assert settings.database_url is not None
    assert settings.database_pool_min_size == 2
    assert settings.database_pool_max_size == 8
    assert settings.share_base_url == "https://app.example.org/shared"
    assert settings.log_level == "WARNING"


def test_settings_reject_database_pool_inversion() -> None:
    with pytest.raises(ValidationError):
        AbundanceSettings(database_pool_min_size=5, database_pool_max_size=2)


def test_network_deployment_requires_internal_api_token() -> None:
    with pytest.raises(ValidationError):
        AbundanceSettings(deployment_environment="production")
