"""Keep optional query translation offline, bounded and transparent."""

import hashlib
import io
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from abundance_research import scholar
from abundance_research import scholar_multilingual as model
from abundance_research import scholar_translation as translation

SEARCH = "/api/v1/scholar/search"
QUERY = {"q": "Was ist Wetter?", "method": "semantic", "translate": "de-en"}


def test_only_installer_fetches_pinned_artifacts(monkeypatch, tmp_path):
    download = Mock(return_value=io.BytesIO(b"model"))
    monkeypatch.setattr(model, "urlopen", download)
    files = {"onnx/model": hashlib.sha256(b"model").hexdigest()}
    with pytest.raises(ValueError):
        model.verify_artifacts(tmp_path, "https://example.test", files)
    download.assert_not_called()
    model.verify_artifacts(tmp_path, "https://example.test", files, download=True)
    download.assert_called_once_with("https://example.test/onnx/model", timeout=90)
    model.verify_artifacts(tmp_path, "https://example.test", files)
    (tmp_path / "onnx/model").write_bytes(b"edited")
    with pytest.raises(ValueError):
        model.verify_artifacts(tmp_path, "https://example.test", files, download=True)
    assert download.call_count == 1


def fake_translator(predictions):
    tx = translation.Translator.__new__(translation.Translator)
    tx.source = Mock()
    tx.source.encode.return_value = ["Wetter"]
    tx.target = Mock()
    tx.target.decode.side_effect = lambda pieces: " ".join(pieces)
    tx.vocab = {"Wetter": 3}
    tx.tokens = {4: "weather", 5: "patterns"}
    tx.encoder, tx.decoder = Mock(), Mock()
    tx.encoder.run.return_value = [np.zeros((1, 2, 512))]
    keys = [".0.encoder.key", ".0.decoder.key"]
    tx.decoder.get_inputs.return_value = [
        SimpleNamespace(name="past_key_values" + suffix) for suffix in keys
    ]
    tx.decoder.get_outputs.return_value = [
        SimpleNamespace(name="logits"),
        *(SimpleNamespace(name="present" + suffix) for suffix in keys),
    ]
    token_ids = iter(predictions)

    def decode(names, feed):
        choice = next(token_ids)
        logits = np.zeros((1, 1, translation.START + 1), dtype=np.float32)
        logits[0, 0, choice] = 1
        logits[0, 0, translation.START] = 2  # Padding is not eligible.
        return [logits, np.array([choice]), np.array([choice])]

    tx.decoder.run.side_effect = decode
    return tx


def test_decodes_with_request_local_cache_and_preserves_fixed_encoder_state():
    tx = fake_translator([4, 5, 0, 4, 0])
    assert tx.translate("Wetter") == "weather patterns"
    assert tx.translate("Wetter") == "weather"
    first, second, third, again, _ = [c.args[1] for c in tx.decoder.run.call_args_list]
    assert first["input_ids"].item() == again["input_ids"].item() == translation.START
    assert not first["use_cache_branch"].item()
    assert second["use_cache_branch"].item() and second["input_ids"].item() == 4
    assert third["past_key_values.0.encoder.key"].item() == 4
    assert third["past_key_values.0.decoder.key"].item() == 5
    assert again["past_key_values.0.encoder.key"].shape == (1, 8, 0, 64)


def test_refuses_partial_or_overlong_decodes():
    for predictions in ([0], [1], [4] * 14):
        tx = fake_translator(predictions)
        with pytest.raises(ValueError):
            tx.translate("Wetter")
        assert tx.decoder.run.call_count <= 14
    tx = fake_translator([])
    for q in ["", " " * 22, "a" * 257]:
        with pytest.raises(ValueError):
            tx.translate(q)
    tx.source.encode.return_value = ["Wetter"] * 80
    with pytest.raises(ValueError):
        tx.translate("Wetter")
    tx.encoder.run.assert_not_called()


@pytest.fixture
def catalog(monkeypatch, tmp_path):
    instance = SimpleNamespace(
        neural=object(),
        translator=Mock(),
        statistics={"size": 6},
        search=Mock(side_effect=lambda *args: {"items": [], "method": args[7]}),
    )
    instance.translator.translate.return_value = "What is weather?"
    monkeypatch.setattr(scholar, "build", lambda *_: tmp_path)
    monkeypatch.setattr(scholar, "generation", lambda *_: "test")
    monkeypatch.setattr(scholar, "Scholar", lambda *_: instance)
    app = FastAPI()
    app.include_router(scholar.scholar_router(tmp_path))
    return TestClient(app), instance


def test_only_explicit_text_queries_translate_and_disclose_the_actual_search(catalog):
    client, service = catalog
    assert client.get("/api/v1/scholar/stats").json()["translationAvailable"]
    raw = client.get(SEARCH, params={"q": QUERY["q"], "method": "semantic"})
    assert "translatedQuery" not in raw.json()
    assert service.search.call_args.args[0] == QUERY["q"]
    for change in [
        {"q": ""},
        {"q": "W123"},
        {"q": "10.1234/abc"},
        {"q": "„zwei Worte“"},
        {"method": "hybrid"},
        {"translate": "en-de"},
    ]:
        assert client.get(SEARCH, params={**QUERY, **change}).status_code == 422
    service.translator.translate.assert_not_called()
    result = client.get(SEARCH, params=QUERY).json()
    assert (
        result["translatedQuery"]
        == "What is weather?"
        == service.search.call_args.args[0]
    )
    assert result["method"] == "semantic"
    service.translator.translate.assert_called_once_with(QUERY["q"])


def test_failed_translation_releases_slots_and_never_silently_switches_modes(catalog):
    client, service = catalog
    for error, code in [(ValueError, 422), (RuntimeError, 503)] * 4:
        service.translator.translate.side_effect = error("private runtime detail")
        response = client.get(SEARCH, params=QUERY)
        assert response.status_code == code
        assert "private" not in response.text
    service.search.assert_not_called()
    service.translator = None
    assert not client.get("/api/v1/scholar/stats").json()["translationAvailable"]
    assert client.get(SEARCH, params=QUERY).status_code == 503
    assert (
        client.get(SEARCH, params={"q": "rain", "method": "semantic"}).status_code
        == 200
    )
