"""One function per AI provider.

Every function has the same contract:
    input:  model_name (str), question (str), api_key (str, optional)
    output: (answer_text, input_tokens, output_tokens)

run.py only knows this contract, so adding a provider = add one function + one dict entry.

Several keys per provider: set KEY, KEY_2, KEY_3, ... (e.g. GEMINI_API_KEY, GEMINI_API_KEY_2).
run.py splits the questions between them; see api_keys().
"""
import os

from google import genai
from google.genai import types

# Max seconds to wait for one answer. Without this a stuck connection waits forever
# (happened on 2026-12-03: the run sat 30 min on the first Gemini call).
TIMEOUT_S = 120

# provider -> base env var holding its API key (run.py skips a model with no key)
API_KEY_ENV = {
    "gemini": "GEMINI_API_KEY",
    "openai": "OPENAI_API_KEY",
    "claude": "ANTHROPIC_API_KEY",
}


def api_keys(provider: str) -> list[str]:
    """All keys set for a provider: BASE, BASE_2, BASE_3, ... BASE_9 (empty ones ignored)."""
    base = API_KEY_ENV[provider]
    names = [base] + [f"{base}_{i}" for i in range(2, 10)]
    return [os.environ[n] for n in names if os.environ.get(n)]


_clients = {}  # (provider, api_key) -> client, so each key gets its own client


def _client(provider: str, api_key: str | None, make):
    api_key = api_key or os.environ[API_KEY_ENV[provider]]
    if (provider, api_key) not in _clients:
        _clients[(provider, api_key)] = make(api_key)
    return _clients[(provider, api_key)]


def _gemini(api_key: str | None = None):
    return _client("gemini", api_key, lambda k: genai.Client(
        api_key=k, http_options=types.HttpOptions(timeout=TIMEOUT_S * 1000)))   # milliseconds


def ask_gemini(model_name: str, question: str, api_key: str | None = None):
    resp = _gemini(api_key).models.generate_content(model=model_name, contents=question)
    usage = resp.usage_metadata
    return resp.text, usage.prompt_token_count, usage.candidates_token_count


def ask_openai(model_name: str, question: str, api_key: str | None = None):
    def make(k):
        from openai import OpenAI  # imported here so Gemini-only runs don't need the package
        return OpenAI(api_key=k, timeout=TIMEOUT_S, max_retries=0)   # run.py does the retries
    resp = _client("openai", api_key, make).responses.create(model=model_name, input=question)
    return resp.output_text, resp.usage.input_tokens, resp.usage.output_tokens


def ask_claude(model_name: str, question: str, api_key: str | None = None):
    def make(k):
        import anthropic
        return anthropic.Anthropic(api_key=k, timeout=TIMEOUT_S, max_retries=0)
    resp = _client("claude", api_key, make).messages.create(
        model=model_name,
        max_tokens=2000,
        messages=[{"role": "user", "content": question}],
    )
    text = "".join(b.text for b in resp.content if b.type == "text")
    return text, resp.usage.input_tokens, resp.usage.output_tokens


# provider name in config.yaml -> function
PROVIDERS = {
    "gemini": ask_gemini,
    "openai": ask_openai,
    "claude": ask_claude,
}
