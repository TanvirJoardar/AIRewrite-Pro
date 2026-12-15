import json
import httpx
import pytest
from airewrite.providers import AIClient, AIError, PROVIDER_BY_ID, suggest_fast_model

def client(handler):
    return AIClient(transport=httpx.MockTransport(handler))

GEM, OAI, ANT = PROVIDER_BY_ID["gemini"], PROVIDER_BY_ID["groq"], PROVIDER_BY_ID["anthropic"]

def gem_ok(text="Hello."):
    return {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}]}

def test_gemini_request_shape_and_parse():
    seen = {}
    def h(req):
        seen["url"], seen["key"], seen["body"] = str(req.url), req.headers["x-goog-api-key"], json.loads(req.content)
        return httpx.Response(200, json=gem_ok("Fixed."))
    out = client(h).complete(GEM, GEM.base_url, "K", "gemini-flash-lite-latest", "sys", "txt")
    assert out == "Fixed."
    assert seen["url"].endswith("/v1beta/models/gemini-flash-lite-latest:generateContent")
    assert seen["key"] == "K"
    assert seen["body"]["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 0}
    assert seen["body"]["contents"][0]["parts"][0]["text"] == "txt"        # user text is NOT in the system prompt
    assert seen["body"]["systemInstruction"]["parts"][0]["text"] == "sys"

def test_gemini_thinking_fallback_is_remembered():
    calls = []
    def h(req):
        b = json.loads(req.content); calls.append(b["generationConfig"])
        if "thinkingConfig" in b["generationConfig"]:
            return httpx.Response(400, json={"error": {"message": "Budget 0 is invalid. This model only works in thinking mode."}})
        return httpx.Response(200, json=gem_ok("ok"))
    c = client(h)
    assert c.complete(GEM, GEM.base_url, "K", "pro", "s", "t") == "ok"
    assert len(calls) == 2
    c.complete(GEM, GEM.base_url, "K", "pro", "s", "t")
    assert len(calls) == 3          # second call goes straight to the working parameter set

def test_openai_reasoning_model_fallback():
    def h(req):
        b = json.loads(req.content)
        if "max_tokens" in b:
            return httpx.Response(400, json={"error": {"message": "Unsupported parameter: 'max_tokens'. Use 'max_completion_tokens'."}})
        return httpx.Response(200, json={"choices": [{"message": {"content": "yo"}, "finish_reason": "stop"}]})
    assert client(h).complete(OAI, OAI.base_url, "K", "m", "s", "t") == "yo"

def test_anthropic():
    def h(req):
        assert req.headers["x-api-key"] == "K" and req.headers["anthropic-version"]
        return httpx.Response(200, json={"content": [{"type": "text", "text": "hi"}], "stop_reason": "end_turn"})
    assert client(h).complete(ANT, ANT.base_url, "K", "claude-x", "s", "t") == "hi"

@pytest.mark.parametrize("status,msg,kind", [
    (401, "bad key", "auth"),
    (400, "API key not valid. Please pass a valid API key.", "auth"),
    (404, "models/x is not found for API version v1beta", "model"),
    (429, "quota", "rate"),
    (400, "User location is not supported for the API use.", "region"),
])
def test_error_mapping(status, msg, kind):
    c = client(lambda r: httpx.Response(status, json={"error": {"message": msg}}, headers={"retry-after": "0"}))
    with pytest.raises(AIError) as e:
        c.complete(GEM, GEM.base_url, "K", "m", "s", "t")
    assert e.value.kind == kind

def test_truncated_output_is_never_returned():
    def h(req):
        return httpx.Response(200, json={"choices": [{"message": {"content": "half a sent"}, "finish_reason": "length"}]})
    with pytest.raises(AIError) as e:
        client(h).complete(OAI, OAI.base_url, "K", "m", "s", "t")
    assert e.value.kind == "truncated"

def test_gemini_safety_block():
    c = client(lambda r: httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}}))
    with pytest.raises(AIError) as e:
        c.complete(GEM, GEM.base_url, "K", "m", "s", "t")
    assert e.value.kind == "blocked"

def test_network_error_message():
    def h(req): raise httpx.ConnectError("boom")
    with pytest.raises(AIError) as e:
        client(h).complete(GEM, GEM.base_url, "K", "m", "s", "t")
    assert e.value.kind == "network"

def test_missing_key_and_model():
    c = client(lambda r: httpx.Response(200, json=gem_ok()))
    with pytest.raises(AIError) as e: c.complete(GEM, GEM.base_url, "", "m", "s", "t")
    assert e.value.kind == "config"
    with pytest.raises(AIError) as e: c.complete(GEM, GEM.base_url, "K", "", "s", "t")
    assert e.value.kind == "config"

def test_list_models_filters_and_test_connection():
    def h(req):
        if req.method == "GET":
            return httpx.Response(200, json={"models": [
                {"name": "models/gemini-2.5-pro", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-flash-lite-latest", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-2.5-flash-lite", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/text-embedding-004", "supportedGenerationMethods": ["embedContent"]},
                {"name": "models/imagen-3", "supportedGenerationMethods": ["generateContent"]},
            ]})
        return httpx.Response(200, json=gem_ok("OK"))
    c = client(h)
    assert c.list_models(GEM, GEM.base_url, "K") == ["gemini-2.5-flash-lite", "gemini-2.5-pro", "gemini-flash-lite-latest"]
    r = c.test(GEM, GEM.base_url, "K", "")
    assert r.ok and r.model == "gemini-flash-lite-latest"          # auto-picked fast model, nothing hard-coded
    assert [l for l, _ in r.lines] == ["ok", "ok", "ok"]

def test_test_connection_bad_key_stops_early():
    c = client(lambda r: httpx.Response(401, json={"error": {"message": "nope"}}))
    r = c.test(OAI, OAI.base_url, "bad", "")
    assert not r.ok and r.lines[0][0] == "error" and "API key" in r.lines[0][1]

def test_openai_style_listing():
    c = client(lambda r: httpx.Response(200, json={"data": [{"id": "llama-3.1-8b-instant"}, {"id": "whisper-large-v3"}, {"id": "llama-3.3-70b-versatile"}]}))
    assert c.list_models(OAI, OAI.base_url, "K") == ["llama-3.1-8b-instant", "llama-3.3-70b-versatile"]

def test_suggest_fast_model():
    assert suggest_fast_model(["gemini-2.5-pro", "gemini-2.5-flash-lite", "gemini-flash-lite-latest"]) == "gemini-flash-lite-latest"
    assert suggest_fast_model(["gpt-5", "gpt-5-mini", "gpt-5-nano"]) == "gpt-5-nano"
    assert suggest_fast_model(["claude-opus-x", "claude-haiku-x"]) == "claude-haiku-x"
    assert suggest_fast_model(["weird-model"]) == "weird-model"
    assert suggest_fast_model([]) == ""
