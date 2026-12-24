"""Check the development server boundary without opening a socket."""

import os
import traceback
from unittest.mock import Mock

import pytest

import backend_server


@pytest.mark.parametrize(
    ("configured", "expected"),
    [(None, "127.0.0.1"), ("", "127.0.0.1"), ("0.0.0.0", "0.0.0.0"), ("::1", "::1")],
)
def test_development_host_is_local_by_default(monkeypatch, configured, expected):
    run = Mock()
    monkeypatch.setattr("uvicorn.run", run)
    monkeypatch.setenv("PORT", "8888")
    if configured is None:
        monkeypatch.delenv("ABUNDANCE_BIND_HOST", raising=False)
    else:
        monkeypatch.setenv("ABUNDANCE_BIND_HOST", configured)
    backend_server.serve()
    run.assert_called_once_with(
        backend_server.app, host=expected, port=8888, access_log=False
    )


def test_a_prepared_application_is_served_in_place_of_the_default(monkeypatch):
    run = Mock()
    monkeypatch.setattr("uvicorn.run", run)
    application = backend_server.create_app()
    backend_server.serve(application)
    assert run.call_args.args == (application,)


@pytest.mark.parametrize(
    ("name", "value", "field"),
    [
        ("INTERNAL_API_TOKEN", "never-print-this", "internal_api_token"),
        ("CORS_ORIGINS", "never-print-this", "cors_origins"),
        ("RETRIEVAL_MODE", "never-print-this", "retrieval_mode"),
        ("DATABASE_POOL_MAX_SIZE", "never-print-this", "database_pool_max_size"),
        ("DEPLOYMENT_ENVIRONMENT", "production", "settings"),
    ],
)
def test_a_configuration_error_names_the_field_and_no_value(monkeypatch, name, value, field):
    for key in [key for key in os.environ if key.startswith("ABUNDANCE_")]:
        monkeypatch.delenv(key)
    monkeypatch.setenv("ABUNDANCE_DATABASE_URL", "postgresql://user:never-print-this@db/x")
    monkeypatch.setenv(f"ABUNDANCE_{name}", value)
    with pytest.raises(ValueError) as caught:
        backend_server.create_app()
    text = "".join(traceback.format_exception(caught.value))
    assert f" {field}: " in str(caught.value)
    assert "never-print" not in text and "postgres" not in text
    assert caught.value.__context__ is None
