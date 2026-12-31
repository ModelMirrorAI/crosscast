"""Check that a workflow job can sign in to one provider and make its cheapest call.

Each check proves one credential path end to end and reports a single line.
A report never carries a token, a key or a balance: workflow logs in a public
repository are public. On failure it names the step or the kind of error, and
the HTTP status where there is one, which is enough to tell a refused sign-in
from a refused call. The federation ids a job is given as environment
variables are not credentials, and GitHub prints them in the job's log; the
storage check, which lives in the workflow, takes its settings as secrets.

The clients built here are the ones every provider call in the package uses,
so the sign-in a check proves is the sign-in a forecast makes.

Keyless providers exchange the job's GitHub OIDC token. Anthropic and OpenAI
do the exchange inside their SDKs; OpenRouter's is a plain OAuth token
exchange; Google's is done by the workflow's auth step, which leaves
application default credentials for the SDK to find.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import quote

import httpx

if TYPE_CHECKING:
    import anthropic
    import openai
    from google import genai

PROMPT = "Reply with the single word OK."
ANTHROPIC_AUDIENCE = "https://api.anthropic.com"
OPENROUTER_API = "https://openrouter.ai/api/v1"
FUTURESEARCH_API = "https://futuresearch.ai/api/v0"
TIMEOUT = httpx.Timeout(60.0)

Env = Mapping[str, str]


class SigninError(Exception):
    """A check could not run or was refused; the message is safe to print."""


@dataclass(frozen=True)
class Result:
    provider: str
    ok: bool
    detail: str

    def line(self) -> str:
        return f"{self.provider}: {'ok' if self.ok else 'FAILED'} ({self.detail})"


def _need(env: Env, name: str) -> str:
    value = env.get(name, "")
    if not value:
        raise SigninError(f"{name} is not set")
    return value


def _checked(response: httpx.Response, step: str) -> httpx.Response:
    if response.status_code != httpx.codes.OK:
        raise SigninError(f"{step} returned HTTP {response.status_code}")
    return response


def github_oidc_token(audience: str, env: Env, http: httpx.Client) -> str:
    """The job's GitHub OIDC token for ``audience``; needs ``id-token: write``."""
    url = _need(env, "ACTIONS_ID_TOKEN_REQUEST_URL")
    bearer = _need(env, "ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    response = http.get(
        f"{url}&audience={quote(audience, safe='')}",
        headers={"Authorization": f"Bearer {bearer}"},
    )
    token = _checked(response, "GitHub OIDC token request").json().get("value")
    if not isinstance(token, str) or not token:
        raise SigninError("GitHub OIDC token request returned no token")
    return token


def anthropic_client(env: Env, http: httpx.Client) -> anthropic.Anthropic:
    """A client that signs in by federation and by nothing else."""
    import anthropic
    from anthropic.lib.credentials import WorkloadIdentityCredentials

    # Explicit credentials, so that an API key or profile in the environment
    # can never stand in for the federation.
    credentials = WorkloadIdentityCredentials(
        identity_token_provider=lambda: github_oidc_token(ANTHROPIC_AUDIENCE, env, http),
        federation_rule_id=_need(env, "ANTHROPIC_FEDERATION_RULE_ID"),
        organization_id=_need(env, "ANTHROPIC_ORGANIZATION_ID"),
        service_account_id=env.get("ANTHROPIC_SERVICE_ACCOUNT_ID") or None,
        workspace_id=env.get("ANTHROPIC_WORKSPACE_ID") or None,
    )
    return anthropic.Anthropic(credentials=credentials)


def openai_client(env: Env, http: httpx.Client) -> openai.OpenAI:
    import openai

    audience = _need(env, "OPENAI_WIF_AUDIENCE")
    return openai.OpenAI(
        workload_identity={
            "identity_provider_id": _need(env, "OPENAI_IDENTITY_PROVIDER_ID"),
            "service_account_id": _need(env, "OPENAI_SERVICE_ACCOUNT_ID"),
            "provider": {
                "token_type": "jwt",
                "get_token": lambda: github_oidc_token(audience, env, http),
            },
        }
    )


def google_client(env: Env) -> genai.Client:
    """A Vertex AI client on the global endpoint, the one route every Gemini call takes.

    It signs in with the application default credentials the workflow's auth
    step leaves behind.
    """
    from google import genai

    return genai.Client(vertexai=True, project=_need(env, "GCP_PROJECT_ID"), location="global")


def openrouter_token(env: Env, http: httpx.Client) -> str:
    """Exchange the job's OIDC token for an OpenRouter token, good for 15 minutes."""
    exchange = http.post(
        f"{OPENROUTER_API}/oauth/token",
        data={
            "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
            "subject_token_type": "urn:ietf:params:oauth:token-type:jwt",
            "federation_policy_id": _need(env, "OPENROUTER_FEDERATION_POLICY_ID"),
            "subject_token": github_oidc_token(_need(env, "OPENROUTER_WIF_AUDIENCE"), env, http),
        },
    )
    token = _checked(exchange, "OpenRouter token exchange").json().get("access_token")
    if not isinstance(token, str) or not token:
        raise SigninError("OpenRouter token exchange returned no access token")
    return token


def check_anthropic(model: str, env: Env, http: httpx.Client) -> str:
    message = anthropic_client(env, http).messages.create(
        model=model, max_tokens=8, messages=[{"role": "user", "content": PROMPT}]
    )
    return f"call to {message.model} returned"


def check_openai(model: str, env: Env, http: httpx.Client) -> str:
    response = openai_client(env, http).responses.create(
        model=model, input=PROMPT, max_output_tokens=16
    )
    return f"call to {response.model} returned"


def check_google(model: str, env: Env, http: httpx.Client) -> str:
    response = google_client(env).models.generate_content(
        model=model, contents=PROMPT, config={"max_output_tokens": 16}
    )
    return f"call to {response.model_version or model} returned"


def check_openrouter(model: str, env: Env, http: httpx.Client) -> str:
    """Exchange the OIDC token, then read the key the short-lived token acts as.

    Reading the key is free, so the sign-in is proven without credit on the
    account. No model is called.
    """
    token = openrouter_token(env, http)
    _checked(
        http.get(f"{OPENROUTER_API}/key", headers={"Authorization": f"Bearer {token}"}),
        "OpenRouter key read",
    )
    return "token exchanged and key read; no model called"


def check_futuresearch(model: str, env: Env, http: httpx.Client) -> str:
    """Read the account's billing record, the one call that costs nothing."""
    key = _need(env, "FUTURESEARCH_API_KEY")
    _checked(
        http.get(f"{FUTURESEARCH_API}/billing", headers={"Authorization": f"Bearer {key}"}),
        "FutureSearch billing read",
    )
    return "key accepted; no forecast requested"


Check = Callable[[str, Env, httpx.Client], str]

CHECKS: dict[str, Check] = {
    "anthropic": check_anthropic,
    "openai": check_openai,
    "google": check_google,
    "openrouter": check_openrouter,
    "futuresearch": check_futuresearch,
}
NEEDS_MODEL = frozenset({"anthropic", "openai", "google"})


def run(provider: str, model: str, env: Env, http: httpx.Client | None = None) -> Result:
    """Run one provider's check; a failure is a result, never an exception."""
    if provider in NEEDS_MODEL and not model:
        return Result(provider, False, "no model named")
    client = http or httpx.Client(timeout=TIMEOUT)
    try:
        return Result(provider, True, CHECKS[provider](model, env, client))
    except SigninError as error:
        return Result(provider, False, str(error))
    except Exception as error:
        # A provider SDK's own message can quote the request, so only the kind
        # of error and its status leave this function.
        status = getattr(error, "status_code", None)
        suffix = f", HTTP {status}" if isinstance(status, int) else ""
        return Result(provider, False, f"{type(error).__name__}{suffix}")
    finally:
        if http is None:
            client.close()
