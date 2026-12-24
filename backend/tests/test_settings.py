import pytest
from pydantic import ValidationError

from abundance_research.adapters.verification import PROMPT_VERSION
from abundance_research.settings import AbundanceSettings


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


def test_every_run_uses_all_tracks_and_the_approved_verification() -> None:
    settings = AbundanceSettings.from_environment({})
    assert settings.retrieval_mode == "hybrid"
    assert settings.claim_verification_mode == "on"
    # The gate released exactly this version. Repeat it before changing either line.
    assert PROMPT_VERSION == "claim-verification-v6"
    # The former mode measured verdicts without trusting them.
    for value, expected in (("shadow", "off"), ("off", "off"), ("on", "on")):
        environment = {"ABUNDANCE_CLAIM_VERIFICATION_MODE": value}
        assert AbundanceSettings.from_environment(environment).claim_verification_mode == expected


def test_settings_bound_reading_and_verification() -> None:
    settings = AbundanceSettings.from_environment(
        {
            "ABUNDANCE_READING_MODEL_MAX_TOKENS": "3500",
            "ABUNDANCE_VERIFICATION_TIMEOUT_SECONDS": "35",
            # Removed limits in an existing file must not stop the server.
            "ABUNDANCE_ASSESSMENT_BATCH_SIZE": "6",
            "ABUNDANCE_EVIDENCE_ASSESSMENT_MODE": "shadow",
            "ABUNDANCE_VERIFICATION_SCHEMA_RETRIES": "2",
        }
    )
    assert settings.reading_model_max_tokens == 3500
    assert settings.verification_timeout_seconds == 35
    with pytest.raises(ValidationError):
        AbundanceSettings(verification_model_alias="unreviewed")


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


@pytest.mark.parametrize(
    ("name", "value", "field"),
    [
        ("INTERNAL_API_TOKEN", "dummy-short", "internal_api_token"),
        ("CORS_ORIGINS", "dummy-origin", "cors_origins"),
        ("SHARE_BASE_URL", "dummy-url", "share_base_url"),
        ("RETRIEVAL_MODE", "dummy-mode", "retrieval_mode"),
        ("DATABASE_POOL_MAX_SIZE", "dummy-size", "database_pool_max_size"),
        # This rule rejects the whole model, so its input contains every setting.
        ("DEPLOYMENT_ENVIRONMENT", "production", "internal_api_token is required"),
    ],
)
def test_errors_name_the_field_but_never_a_value(name, value, field):
    environment = {"ABUNDANCE_DATABASE_URL": "dummy-database", f"ABUNDANCE_{name}": value}
    with pytest.raises(ValidationError) as caught:
        AbundanceSettings.from_environment(environment)
    for text in (str(caught.value), repr(caught.value)):
        assert field in text
        assert "dummy" not in text and "input_value" not in text
