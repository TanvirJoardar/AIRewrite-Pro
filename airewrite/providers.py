"""AI provider layer.

Design goals (so you never have to touch this when vendors change things):
  * Plain HTTPS + JSON, no vendor SDKs -> nothing to upgrade, tiny installer.
  * Only THREE wire formats cover everything: Gemini, Anthropic, and "OpenAI-compatible"
    (OpenAI, Groq, Cerebras, OpenRouter, Mistral, DeepSeek, xAI, Together, Ollama, LM Studio, custom ...).
  * Model names are never hard-coded: the model list is fetched live from the provider.
  * If a model rejects an optional parameter (temperature, max_tokens, thinking ...), the client
    automatically falls back to a safer parameter set and remembers what worked.
  * One persistent HTTP/2 connection pool + warm-up => no TLS handshake on the hot path.
"""
from __future__ import annotations

import logging
import re
import ssl
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import urlparse

import httpx

log = logging.getLogger(__name__)


# --------------------------------------------------------------------------- providers
@dataclass(frozen=True)
class ProviderInfo:
    id: str
    name: str
    kind: str  # "gemini" | "openai" | "anthropic"
    base_url: str
    key_url: str = ""
    needs_key: bool = True
    editable_url: bool = False
    note: str = ""


PROVIDERS: list[ProviderInfo] = [
    ProviderInfo("gemini", "Google Gemini", "gemini", "https://generativelanguage.googleapis.com",
                 "https://aistudio.google.com/apikey", note="Free tier available. Flash-Lite models are the fastest."),
    ProviderInfo("groq", "Groq", "openai", "https://api.groq.com/openai/v1",
                 "https://console.groq.com/keys", note="Extremely fast responses. Free tier available."),
    ProviderInfo("cerebras", "Cerebras", "openai", "https://api.cerebras.ai/v1",
                 "https://cloud.cerebras.ai/", note="Extremely fast responses."),
    ProviderInfo("openai", "OpenAI", "openai", "https://api.openai.com/v1",
                 "https://platform.openai.com/api-keys", note="Pick a 'mini' or 'nano' model for speed."),
    ProviderInfo("anthropic", "Anthropic Claude", "anthropic", "https://api.anthropic.com",
                 "https://console.anthropic.com/settings/keys", note="Pick a 'haiku' model for speed."),
    ProviderInfo("openrouter", "OpenRouter", "openai", "https://openrouter.ai/api/v1",
                 "https://openrouter.ai/keys", note="One key, hundreds of models."),
    ProviderInfo("mistral", "Mistral", "openai", "https://api.mistral.ai/v1", "https://console.mistral.ai/api-keys"),
    ProviderInfo("deepseek", "DeepSeek", "openai", "https://api.deepseek.com/v1", "https://platform.deepseek.com/api_keys"),
    ProviderInfo("xai", "xAI Grok", "openai", "https://api.x.ai/v1", "https://console.x.ai"),
    ProviderInfo("together", "Together AI", "openai", "https://api.together.xyz/v1",
                 "https://api.together.xyz/settings/api-keys"),
    ProviderInfo("ollama", "Ollama (on this PC)", "openai", "http://localhost:11434/v1", "", needs_key=False,
                 editable_url=True, note="Runs locally: private and free. Speed depends on your hardware."),
    ProviderInfo("lmstudio", "LM Studio (on this PC)", "openai", "http://localhost:1234/v1", "", needs_key=False,
                 editable_url=True, note="Runs locally: private and free."),
    ProviderInfo("custom", "Custom (OpenAI-compatible)", "openai", "https://", "", needs_key=True,
                 editable_url=True, note="Any server that speaks the OpenAI chat-completions API."),
]
PROVIDER_BY_ID = {p.id: p for p in PROVIDERS}


# --------------------------------------------------------------------------- errors
class AIError(Exception):
    """kind: auth | model | rate | network | timeout | server | blocked | empty | truncated |
    bad_request | region | config"""

    def __init__(self, kind: str, message: str, detail: str = ""):
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.detail = detail


def _extract_message(r: httpx.Response) -> str:
    try:
        j = r.json()
    except Exception:
        return (r.text or "").strip()[:300]
    if isinstance(j, list) and j:
        j = j[0]
    if isinstance(j, dict):
        err = j.get("error", j)
        if isinstance(err, dict):
            return str(err.get("message") or err.get("detail") or err)[:300]
        if isinstance(err, str):
            return err[:300]
        return str(j.get("message") or j.get("detail") or "")[:300]
    return str(j)[:300]


def _http_error(r: httpx.Response, provider: ProviderInfo, model: str) -> AIError:
    code = r.status_code
    msg = _extract_message(r)
    low = msg.lower()
    detail = f"HTTP {code}: {msg}"
    if "location is not supported" in low or "not available in your region" in low:
        return AIError("region", f"{provider.name} isn't available in your country/region.", detail)
    if code in (401, 403) or ("api key" in low and ("not valid" in low or "invalid" in low)):
        return AIError("auth", "Invalid API key (or no access). Check it in Settings > AI Provider.", detail)
    if code == 404 or (("model" in low) and any(s in low for s in ("not found", "does not exist", "decommissioned", "not supported"))):
        hint = " Check the Base URL too." if provider.editable_url else ""
        return AIError("model", f"Model '{model}' isn't available for this key. Pick another model in Settings.{hint}", detail)
    if code == 429:
        return AIError("rate", "Rate limit or quota reached. Wait a moment, or switch model/provider.", detail)
    if code == 413:
        return AIError("bad_request", "The selected text is too long for this model.", detail)
    if code >= 500:
        return AIError("server", f"{provider.name} is having problems (HTTP {code}). Try again shortly.", detail)
    return AIError("bad_request", f"The request was rejected: {msg or code}", detail)


# --------------------------------------------------------------------------- helpers
_EXCLUDE = re.compile(
    r"embed|whisper|tts|dall-e|moderation|image|audio|realtime|transcribe|rerank|guard|aqa|imagen|veo|speech|"
    r"video|computer-use|robotics|search-preview|lyria",
    re.I,
)
_FAST_PATTERNS = ["flash-lite", "nano", "instant", "haiku", "flash", "mini", "small", "8b", "turbo"]
_AVOID = re.compile(r"preview|exp|thinking|vision|-vl|audio|image|embed|live", re.I)


def suggest_fast_model(models: list[str]) -> str:
    """Pick a sensible *fast* model from a live list (no hard-coded names)."""
    if not models:
        return ""
    for pat in _FAST_PATTERNS:
        hits = [m for m in models if pat in m.lower()]
        good = [m for m in hits if not _AVOID.search(m)] or hits
        if good:
            latest = [m for m in good if "latest" in m.lower()]
            return latest[0] if latest else sorted(good)[-1]
    return sorted(models)[0]


def _ssl_context():
    """Use the Windows certificate store when available (fixes corporate proxies / antivirus HTTPS scanning)."""
    try:
        import truststore

        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:
        return ssl.create_default_context()


def _h2_available() -> bool:
    try:
        import h2  # noqa: F401

        return True
    except Exception:
        return False


@dataclass
class TestResult:
    ok: bool
    lines: list[tuple[str, str]] = field(default_factory=list)  # (level: ok|warn|error, text)
    models: list[str] = field(default_factory=list)
    model: str = ""
    first_ms: int = 0
    warm_ms: int = 0


# --------------------------------------------------------------------------- client
class AIClient:
    LAST_STEP = {"gemini": 2, "openai": 2, "anthropic": 1}

    def __init__(self, transport: httpx.BaseTransport | None = None):
        kwargs = dict(
            timeout=httpx.Timeout(30.0, connect=6.0),
            limits=httpx.Limits(max_keepalive_connections=4, keepalive_expiry=300),
            headers={"User-Agent": "AIRewrite/1.0"},
        )
        if transport is not None:
            kwargs["transport"] = transport
        else:
            kwargs["http2"] = _h2_available()
            kwargs["verify"] = _ssl_context()
        self._http = httpx.Client(**kwargs)
        self._steps: dict[tuple, int] = {}  # remembers which parameter set worked per model
        self._last_activity = 0.0
        self._lock = threading.Lock()

    # ---- connection warm-up ---------------------------------------------
    def warm(self, base_url: str) -> None:
        try:
            u = urlparse(base_url)
            if u.scheme and u.netloc:
                self._http.get(f"{u.scheme}://{u.netloc}/", timeout=4.0)
                self._last_activity = time.monotonic()
        except Exception:
            pass

    def warm_async(self, base_url: str) -> None:
        """Open the TLS connection in the background while the user is still releasing the hotkey."""
        if time.monotonic() - self._last_activity < 20:
            return
        threading.Thread(target=self.warm, args=(base_url,), daemon=True).start()

    # ---- low-level --------------------------------------------------------
    def _post(self, url: str, headers: dict, body: dict) -> httpx.Response:
        for attempt in (0, 1):
            try:
                r = self._http.post(url, headers=headers, json=body)
            except httpx.TimeoutException:
                raise AIError("timeout", "The AI took too long to answer. Try again.")
            except (httpx.NetworkError, httpx.RemoteProtocolError) as e:
                if attempt == 0:  # stale keep-alive connection: reconnect once
                    continue
                host = urlparse(url).netloc
                raise AIError("network", f"Can't reach {host}. Check your internet connection.", repr(e))
            if r.status_code in (429, 500, 502, 503, 504) and attempt == 0:
                try:
                    wait = min(float(r.headers.get("retry-after", "0.4")), 2.0)
                except ValueError:
                    wait = 0.4
                time.sleep(wait)
                continue
            self._last_activity = time.monotonic()
            return r
        raise AIError("network", "Network error.")  # pragma: no cover

    def _get(self, url: str, headers: dict) -> httpx.Response:
        try:
            r = self._http.get(url, headers=headers)
        except httpx.TimeoutException:
            raise AIError("timeout", "The server took too long to answer.")
        except httpx.HTTPError as e:
            raise AIError("network", f"Can't reach {urlparse(url).netloc}. Check the address and your internet connection.", repr(e))
        self._last_activity = time.monotonic()
        return r

    # ---- request building -------------------------------------------------
    @staticmethod
    def _build(p: ProviderInfo, base: str, key: str, model: str, system: str, text: str, n: int, step: int):
        base = base.rstrip("/")
        if p.kind == "gemini":
            m = model.removeprefix("models/")
            gc: dict = {"maxOutputTokens": n}
            if step == 0:
                gc.update(temperature=0, thinkingConfig={"thinkingBudget": 0})  # no "thinking" = much faster
            elif step == 1:
                gc.update(temperature=0)
            else:
                gc = {"maxOutputTokens": n * 2 + 2048}
            body = {
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": text}]}],
                "generationConfig": gc,
            }
            return f"{base}/v1beta/models/{m}:generateContent", {"x-goog-api-key": key}, body
        if p.kind == "anthropic":
            body = {"model": model, "max_tokens": n, "system": system,
                    "messages": [{"role": "user", "content": text}]}
            if step == 0:
                body["temperature"] = 0
            return f"{base}/v1/messages", {"x-api-key": key, "anthropic-version": "2023-06-01"}, body
        # OpenAI-compatible
        body = {"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": text}]}
        if step == 0:
            body.update(temperature=0, max_tokens=n)
        elif step == 1:  # reasoning models: new token parameter, no temperature, minimal reasoning
            body.update(max_completion_tokens=n + 1024, reasoning_effort="minimal")
        else:
            body.update(max_completion_tokens=n + 4096)
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        return f"{base}/chat/completions", headers, body

    @staticmethod
    def _parse(p: ProviderInfo, j: dict) -> str:
        if p.kind == "gemini":
            if (j.get("promptFeedback") or {}).get("blockReason"):
                raise AIError("blocked", "The provider blocked this text (safety filter).")
            cands = j.get("candidates") or []
            if not cands:
                raise AIError("empty", "The AI returned an empty answer.")
            c = cands[0]
            parts = (c.get("content") or {}).get("parts") or []
            out = "".join(x.get("text", "") for x in parts if not x.get("thought"))
            fin = c.get("finishReason", "")
            if fin == "MAX_TOKENS":
                raise AIError("truncated", "The answer was cut off (text too long for this model).")
            if not out.strip():
                if fin in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION"):
                    raise AIError("blocked", "The provider blocked this text (safety filter).")
                raise AIError("empty", "The AI returned an empty answer.")
            return out
        if p.kind == "anthropic":
            out = "".join(b.get("text", "") for b in j.get("content", []) if b.get("type") == "text")
            if j.get("stop_reason") == "max_tokens":
                raise AIError("truncated", "The answer was cut off (text too long for this model).")
            if not out.strip():
                raise AIError("empty", "The AI returned an empty answer.")
            return out
        ch = (j.get("choices") or [{}])[0]
        fin = ch.get("finish_reason")
        content = (ch.get("message") or {}).get("content")
        if isinstance(content, list):
            content = "".join(x.get("text", "") for x in content if isinstance(x, dict))
        if fin == "length":
            raise AIError("truncated", "The answer was cut off (text too long for this model).")
        if fin == "content_filter":
            raise AIError("blocked", "The provider blocked this text (safety filter).")
        if not content or not content.strip():
            raise AIError("empty", "The AI returned an empty answer.")
        return content

    # ---- public API -------------------------------------------------------
    def complete(self, p: ProviderInfo, base: str, key: str, model: str, system: str, text: str) -> str:
        if p.needs_key and not key:
            raise AIError("config", "No API key yet. Add one in Settings > AI Provider.")
        if not model:
            raise AIError("config", "No model selected. Open Settings > AI Provider and press Test connection.")
        n = min(16000, len(text) + 700)
        ck = (p.id, base, model)
        step = self._steps.get(ck, 0)
        last = self.LAST_STEP[p.kind]
        while True:
            url, headers, body = self._build(p, base, key, model, system, text, n, step)
            try:
                r = self._post(url, headers, body)
                if r.status_code >= 400:
                    raise _http_error(r, p, model)
                try:
                    out = self._parse(p, r.json())
                except ValueError:
                    raise AIError("bad_request", "The server sent an unreadable answer.", r.text[:200])
                self._steps[ck] = step
                return out
            except AIError as e:
                if e.kind in ("bad_request", "truncated", "empty") and step < last:
                    log.info("retrying with safer parameter set (%s -> %s): %s", step, step + 1, e.detail or e.kind)
                    step += 1
                    continue
                raise

    def list_models(self, p: ProviderInfo, base: str, key: str) -> list[str]:
        if p.needs_key and not key:
            raise AIError("config", "Enter your API key first.")
        base = base.rstrip("/")
        names: list[str] = []
        if p.kind == "gemini":
            token = ""
            for _ in range(5):
                url = f"{base}/v1beta/models?pageSize=1000" + (f"&pageToken={token}" if token else "")
                r = self._get(url, {"x-goog-api-key": key})
                if r.status_code >= 400:
                    raise _http_error(r, p, "")
                j = r.json()
                for m in j.get("models", []):
                    if "generateContent" in (m.get("supportedGenerationMethods") or []):
                        names.append(m["name"].removeprefix("models/"))
                token = j.get("nextPageToken", "")
                if not token:
                    break
        else:
            if p.kind == "anthropic":
                r = self._get(f"{base}/v1/models?limit=1000", {"x-api-key": key, "anthropic-version": "2023-06-01"})
            else:
                r = self._get(f"{base}/models", {"Authorization": f"Bearer {key}"} if key else {})
            if r.status_code >= 400:
                raise _http_error(r, p, "")
            j = r.json()
            data = j.get("data", j.get("models", [])) if isinstance(j, dict) else j
            for m in data:
                mid = m.get("id") or m.get("name") if isinstance(m, dict) else str(m)
                if mid:
                    names.append(mid)
        names = sorted({n for n in names if not _EXCLUDE.search(n)})
        return names

    def test(self, p: ProviderInfo, base: str, key: str, model: str) -> TestResult:
        """Validates key -> lists models -> auto-picks a fast one if none chosen -> measures real latency."""
        res = TestResult(ok=False)
        if p.needs_key and not key.strip():
            res.lines.append(("error", "Enter your API key first."))
            return res
        # 1) key + model list
        try:
            res.models = self.list_models(p, base, key)
            res.lines.append(("ok", f"Connected - API key accepted ({len(res.models)} models available)."))
        except AIError as e:
            if e.kind in ("auth", "network", "timeout", "region", "rate"):
                res.lines.append(("error", e.message))
                return res
            res.lines.append(("warn", "Connected, but this server doesn't list its models. Type the model name manually."))
        # 2) model
        if not model:
            model = suggest_fast_model(res.models)
            if model:
                res.lines.append(("ok", f"Picked a fast model for you: {model}"))
        if not model:
            res.lines.append(("error", "Choose or type a model name, then test again."))
            return res
        res.model = model
        # 3) real round-trip (first call includes any connection setup, second shows everyday speed)
        system = "Reply with exactly the single word: OK"
        try:
            t = time.perf_counter()
            self.complete(p, base, key, model, system, "ping")
            res.first_ms = int((time.perf_counter() - t) * 1000)
            t = time.perf_counter()
            self.complete(p, base, key, model, system, "ping")
            res.warm_ms = int((time.perf_counter() - t) * 1000)
        except AIError as e:
            res.lines.append(("error", e.message))
            return res
        res.lines.append(("ok", f"'{model}' answered in {res.first_ms} ms (typical speed ~{res.warm_ms} ms)."))
        res.ok = True
        return res
