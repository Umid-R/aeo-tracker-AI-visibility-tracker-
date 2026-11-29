"""One function per AI provider.

Every function has the same contract:
    input:  model_name (str), question (str)
    output: (answer_text, input_tokens, output_tokens)

run.py only knows this contract, so adding a provider = add one function + one dict entry.
"""
import os

from google import genai

_gemini_client = None


def _gemini():
    global _gemini_client
    if _gemini_client is None:
        _gemini_client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    return _gemini_client


def ask_gemini(model_name: str, question: str):
    resp = _gemini().models.generate_content(model=model_name, contents=question)
    usage = resp.usage_metadata
    return resp.text, usage.prompt_token_count, usage.candidates_token_count


_openai_client = None


def ask_openai(model_name: str, question: str):
    global _openai_client
    if _openai_client is None:
        from openai import OpenAI  # imported here so Gemini-only runs don't need the package
        _openai_client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
    resp = _openai_client.responses.create(model=model_name, input=question)
    return resp.output_text, resp.usage.input_tokens, resp.usage.output_tokens


_claude_client = None


def ask_claude(model_name: str, question: str):
    global _claude_client
    if _claude_client is None:
        import anthropic
        _claude_client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    resp = _claude_client.messages.create(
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

# provider -> env var holding its API key (run.py skips a model whose key is missing)
API_KEY_ENV = {
    "gemini": "GEMINI_API_KEY",
    "openai": "OPENAI_API_KEY",
    "claude": "ANTHROPIC_API_KEY",
}
