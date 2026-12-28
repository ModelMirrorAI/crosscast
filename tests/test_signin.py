from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from crosscast import signin
from crosscast.cli import main, signin_providers

OIDC_URL = "https://oidc.example/token?api-version=1"
SECRET = "s3cret-value"
ENV = {
    "ACTIONS_ID_TOKEN_REQUEST_URL": OIDC_URL,
    "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "runner-" + SECRET,
    "ANTHROPIC_FEDERATION_RULE_ID": "rule",
    "ANTHROPIC_ORGANIZATION_ID": "org",
    "OPENAI_WIF_AUDIENCE": "https://api.openai.com/v1",
    "OPENAI_IDENTITY_PROVIDER_ID": "idp",
    "OPENAI_SERVICE_ACCOUNT_ID": "sa",
    "GCP_PROJECT_ID": "project",
    "OPENROUTER_FEDERATION_POLICY_ID": "policy",
    "OPENROUTER_WIF_AUDIENCE": "https://openrouter.ai/api/v1",
    "FUTURESEARCH_API_KEY": "fs-" + SECRET,
}


def client(statuses: dict[str, int] | None = None) -> tuple[httpx.Client, list[httpx.Request]]:
    """An HTTP client answering the OIDC, OpenRouter and FutureSearch endpoints."""
    seen: list[httpx.Request] = []
    overrides = statuses or {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        path = request.url.path
        status = next((code for part, code in overrides.items() if part in path), 200)
        if status != 200:
            return httpx.Response(status, json={"error": "refused " + SECRET})
        if request.url.host == "oidc.example":
            return httpx.Response(200, json={"value": "jwt-" + SECRET})
        if path.endswith("/oauth/token"):
            return httpx.Response(200, json={"access_token": "access-" + SECRET})
        return httpx.Response(200, json={"data": {"limit": 10, "current_balance_dollars": 20}})

    return httpx.Client(transport=httpx.MockTransport(handler)), seen


def test_cli_and_module_name_the_same_providers() -> None:
    assert signin_providers() == sorted(signin.CHECKS)


def test_oidc_token_is_requested_for_the_audience() -> None:
    http, seen = client()
    assert signin.github_oidc_token("https://api.openai.com/v1", ENV, http) == "jwt-" + SECRET
    assert seen[0].url.params["audience"] == "https://api.openai.com/v1"
    assert seen[0].url.params["api-version"] == "1"
    assert seen[0].headers["Authorization"] == "Bearer runner-" + SECRET


def test_openrouter_exchanges_then_reads_the_key() -> None:
    http, seen = client()
    result = signin.run("openrouter", "", ENV, http)
    assert result.ok
    exchange, key = seen[1], seen[2]
    assert exchange.url == "https://openrouter.ai/api/v1/oauth/token"
    assert b"federation_policy_id=policy" in exchange.content
    assert b"subject_token=jwt-" in exchange.content
    assert key.url == "https://openrouter.ai/api/v1/key"
    assert key.headers["Authorization"] == "Bearer access-" + SECRET


def test_futuresearch_reads_billing_with_the_key() -> None:
    http, seen = client()
    assert signin.run("futuresearch", "", ENV, http).ok
    assert seen[0].url == "https://futuresearch.ai/api/v0/billing"
    assert seen[0].headers["Authorization"] == "Bearer fs-" + SECRET


@pytest.mark.parametrize(
    ("provider", "part", "step"),
    [
        ("openrouter", "oauth/token", "OpenRouter token exchange returned HTTP 403"),
        ("openrouter", "/key", "OpenRouter key read returned HTTP 403"),
        ("futuresearch", "billing", "FutureSearch billing read returned HTTP 403"),
        ("openrouter", "/token", "GitHub OIDC token request returned HTTP 403"),
    ],
)
def test_refusal_names_the_step_and_status(provider: str, part: str, step: str) -> None:
    http, _ = client({part: 403})
    result = signin.run(provider, "", ENV, http)
    assert not result.ok
    assert result.detail == step


@pytest.mark.parametrize("provider", sorted(signin.CHECKS))
def test_missing_setting_fails_without_calling_out(provider: str) -> None:
    http, seen = client()
    result = signin.run(provider, "some-model", {}, http)
    assert not result.ok
    assert "is not set" in result.detail
    assert seen == []


@pytest.mark.parametrize("provider", sorted(signin.NEEDS_MODEL))
def test_model_calling_check_needs_a_model(provider: str) -> None:
    http, seen = client()
    assert signin.run(provider, "", ENV, http).detail == "no model named"
    assert seen == []


def test_anthropic_uses_explicit_federation_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    import anthropic

    captured: dict[str, Any] = {}

    class Fake:
        def __init__(self, **kwargs: Any) -> None:
            captured.update(kwargs)
            self.messages = SimpleNamespace(create=self.create)

        def create(self, **kwargs: Any) -> Any:
            captured.update(kwargs)
            return SimpleNamespace(model="m-1")

    monkeypatch.setattr(anthropic, "Anthropic", Fake)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "must-not-be-used")
    http, seen = client()
    env = ENV | {"ANTHROPIC_SERVICE_ACCOUNT_ID": "svac", "ANTHROPIC_WORKSPACE_ID": ""}
    result = signin.run("anthropic", "m", env, http)
    assert result == signin.Result("anthropic", True, "call to m-1 returned")
    assert (captured["model"], captured["max_tokens"]) == ("m", 8)
    assert captured["messages"] == [{"role": "user", "content": signin.PROMPT}]
    credentials = captured["credentials"]
    assert isinstance(credentials, anthropic.lib.credentials.WorkloadIdentityCredentials)
    assert seen == []


def test_anthropic_token_provider_asks_for_anthropics_audience() -> None:
    from anthropic.lib import credentials

    built: dict[str, Any] = {}
    original = credentials.WorkloadIdentityCredentials

    def capture(**kwargs: Any) -> Any:
        built.update(kwargs)
        raise signin.SigninError("stop before any call")

    http, seen = client()
    try:
        credentials.WorkloadIdentityCredentials = capture  # type: ignore[assignment,misc]
        assert not signin.run("anthropic", "m", ENV, http).ok
    finally:
        credentials.WorkloadIdentityCredentials = original  # type: ignore[misc]
    assert (built["federation_rule_id"], built["organization_id"]) == ("rule", "org")
    assert (built["service_account_id"], built["workspace_id"]) == (None, None)
    assert built["identity_token_provider"]() == "jwt-" + SECRET
    assert seen[0].url.params["audience"] == "https://api.anthropic.com"


def test_openai_hands_the_sdk_a_token_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    import openai

    captured: dict[str, Any] = {}

    class Fake:
        def __init__(self, **kwargs: Any) -> None:
            captured.update(kwargs)
            self.responses = SimpleNamespace(create=self.create)

        def create(self, **kwargs: Any) -> Any:
            captured["call"] = kwargs
            return SimpleNamespace(model="g-1")

    monkeypatch.setattr(openai, "OpenAI", Fake)
    http, seen = client()
    assert signin.run("openai", "g", ENV, http).detail == "call to g-1 returned"
    assert captured["call"] == {"model": "g", "input": signin.PROMPT, "max_output_tokens": 16}
    identity = captured["workload_identity"]
    assert (identity["identity_provider_id"], identity["service_account_id"]) == ("idp", "sa")
    assert identity["provider"]["token_type"] == "jwt"
    assert identity["provider"]["get_token"]() == "jwt-" + SECRET
    assert seen[0].url.params["audience"] == "https://api.openai.com/v1"


def test_google_calls_vertex_on_the_global_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    from google import genai

    captured: dict[str, Any] = {}

    class Fake:
        def __init__(self, **kwargs: Any) -> None:
            captured.update(kwargs)
            self.models = SimpleNamespace(generate_content=self.generate)

        def generate(self, **kwargs: Any) -> Any:
            captured["call"] = kwargs
            return SimpleNamespace(model_version=None)

    monkeypatch.setattr(genai, "Client", Fake)
    http, _ = client()
    assert signin.run("google", "gem", ENV, http).detail == "call to gem returned"
    assert captured["call"] == {
        "model": "gem",
        "contents": signin.PROMPT,
        "config": {"max_output_tokens": 16},
    }
    del captured["call"]
    assert captured == {"vertexai": True, "project": "project", "location": "global"}


def test_sdk_error_reports_its_kind_and_status_only(monkeypatch: pytest.MonkeyPatch) -> None:
    import openai

    class Refused(Exception):
        status_code = 401

    def refuse(**_: Any) -> Any:
        raise Refused("bad token " + SECRET)

    monkeypatch.setattr(openai, "OpenAI", refuse)
    http, _ = client()
    result = signin.run("openai", "g", ENV, http)
    assert result == signin.Result("openai", False, "Refused, HTTP 401")


@pytest.mark.parametrize("provider", ["openrouter", "futuresearch"])
@pytest.mark.parametrize("statuses", [None, {"/key": 500, "billing": 500}, {"token": 500}])
def test_no_report_carries_a_credential(provider: str, statuses: dict[str, int] | None) -> None:
    http, _ = client(statuses)
    assert SECRET not in signin.run(provider, "", ENV, http).line()


def test_cli_exit_code_follows_the_result(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in ENV:
        monkeypatch.delenv(name, raising=False)
    assert main(["signin-check", "futuresearch"]) == 1
    assert capsys.readouterr().out == "futuresearch: FAILED (FUTURESEARCH_API_KEY is not set)\n"
