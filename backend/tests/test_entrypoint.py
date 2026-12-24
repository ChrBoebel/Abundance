"""Check the development server boundary without opening a socket."""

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
