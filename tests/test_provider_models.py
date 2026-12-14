"""The provider's own model list, behind the Add Model form's "Load models"."""
import json
from unittest.mock import AsyncMock

import pytest

from opalabot.ide_server import AsyncHTTPServer
from opalabot.provider_models import ProviderModelsError, list_provider_models


def scripted_http(answers):
    """An HTTP stub answering each URL prefix with (status, payload); records requests."""
    requests = []

    def http(url, headers):
        requests.append((url, dict(headers)))
        for prefix, (status, payload) in answers.items():
            if url.startswith(prefix):
                return status, payload if isinstance(payload, str) else json.dumps(payload)
        raise AssertionError(f"unexpected request: {url}")

    http.requests = requests
    return http


def test_openai_compatible_listing_uses_the_connection_address_and_key():
    http = scripted_http({
        "https://opencode.ai/zen/go/v1/models": (200, {"data": [{"id": "glm-5"}, {"id": "claude-haiku"}, {"id": "glm-5"}]}),
    })
    models = list_provider_models(
        {"provider": "openai", "api_base": "https://opencode.ai/zen/go/v1/", "api_key": "k"}, http=http
    )
    assert models == ["claude-haiku", "glm-5"]
    assert http.requests[0][1]["Authorization"] == "Bearer k"


def test_known_providers_without_an_address_use_their_public_one():
    http = scripted_http({"https://api.deepseek.com/models": (200, {"data": [{"id": "deepseek-chat"}]})})
    assert list_provider_models({"provider": "deepseek", "api_key": "k"}, http=http) == ["deepseek-chat"]


def test_an_unknown_provider_without_an_address_is_refused_with_the_remedy():
    with pytest.raises(ProviderModelsError, match="Set the connection's API base URL"):
        list_provider_models({"provider": "somecloud", "api_key": "k"}, http=scripted_http({}))


def test_a_key_left_to_the_environment_is_used(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "from-env")
    http = scripted_http({"https://openrouter.ai/api/v1/models": (200, {"data": [{"id": "openrouter/free"}]})})
    list_provider_models({"provider": "openrouter", "api_key": ""}, http=http)
    assert http.requests[0][1]["Authorization"] == "Bearer from-env"


def test_anthropic_is_read_page_by_page():
    pages = iter([
        (200, {"data": [{"id": "claude-b"}], "has_more": True, "last_id": "claude-b"}),
        (200, {"data": [{"id": "claude-a"}], "has_more": False, "last_id": "claude-a"}),
    ])
    requests = []

    def http(url, headers):
        requests.append((url, headers))
        status, payload = next(pages)
        return status, json.dumps(payload)

    assert list_provider_models({"provider": "anthropic", "api_key": "k"}, http=http) == ["claude-a", "claude-b"]
    assert requests[0][0].startswith("https://api.anthropic.com/v1/models?")
    assert "after_id=claude-b" in requests[1][0]
    assert requests[0][1]["x-api-key"] == "k"
    assert requests[0][1]["anthropic-version"] == "2023-06-01"


def test_gemini_names_lose_their_models_prefix():
    http = scripted_http({
        "https://generativelanguage.googleapis.com/v1beta/models": (
            200, {"models": [{"name": "models/gemini-2.5-flash"}, {"name": "models/gemini-2.5-pro"}]},
        ),
    })
    models = list_provider_models({"provider": "gemini", "api_key": "g"}, http=http)
    assert models == ["gemini-2.5-flash", "gemini-2.5-pro"]
    assert http.requests[0][1]["x-goog-api-key"] == "g"


@pytest.mark.parametrize("api_base, expected", [
    ("http://localhost:11434/v1", "http://localhost:11434/api/tags"),
    ("", "http://localhost:11434/api/tags"),
    ("https://ollama.com", "https://ollama.com/api/tags"),
])
def test_ollama_is_listed_from_its_tags(api_base, expected):
    http = scripted_http({expected: (200, {"models": [{"name": "qwen3:8b"}, {"name": "gemma4:latest"}]})})
    models = list_provider_models({"provider": "ollama", "api_base": api_base}, http=http)
    assert models == ["gemma4:latest", "qwen3:8b"]


def test_a_refusal_is_reported_with_the_status_and_the_providers_words():
    http = scripted_http({"https://api.openai.com/v1/models": (401, {"error": {"message": "Incorrect API key"}})})
    with pytest.raises(ProviderModelsError, match=r"HTTP 401 .*Incorrect API key"):
        list_provider_models({"provider": "openai", "api_key": "bad"}, http=http)


def test_an_answer_that_is_not_a_model_list_is_reported():
    http = scripted_http({"https://x/v1/models": (200, "<html>login</html>")})
    with pytest.raises(ProviderModelsError, match="not JSON"):
        list_provider_models({"provider": "custom", "api_base": "https://x/v1"}, http=http)


async def _get(server, query):
    responses = []

    def mock_send_response(_writer, status_code, body, content_type="text/plain"):
        responses.append((status_code, json.loads(body.decode("utf-8"))))

    server.send_response = mock_send_response
    await server.route_api("GET", "/api/settings/providers/models", query, {}, b"", AsyncMock())
    return responses


@pytest.mark.asyncio
async def test_endpoint_lists_the_models_of_a_saved_connection(monkeypatch):
    connection = {"id": "ds", "provider": "deepseek", "api_key": "k", "api_base": ""}
    monkeypatch.setattr("opalabot.models_store.get_connection", lambda cid: connection if cid == "ds" else None)
    seen = []
    monkeypatch.setattr(
        "opalabot.provider_models.list_provider_models",
        lambda conn: seen.append(conn) or ["deepseek-chat", "deepseek-reasoner"],
    )
    responses = await _get(AsyncHTTPServer(), {"connection_id": ["ds"]})
    assert responses == [(200, {"models": ["deepseek-chat", "deepseek-reasoner"]})]
    assert seen == [connection]


@pytest.mark.asyncio
async def test_endpoint_reports_a_missing_connection_and_a_provider_failure(monkeypatch):
    monkeypatch.setattr("opalabot.models_store.get_connection", lambda cid: {"id": cid, "provider": "x"} if cid == "x" else None)

    def fail(_conn):
        raise ProviderModelsError("The provider answered HTTP 401.")

    monkeypatch.setattr("opalabot.provider_models.list_provider_models", fail)
    server = AsyncHTTPServer()
    assert (await _get(server, {}))[0][0] == 400
    assert (await _get(server, {"connection_id": ["nope"]}))[0][0] == 404
    assert await _get(server, {"connection_id": ["x"]}) == [(502, {"error": "The provider answered HTTP 401."})]
