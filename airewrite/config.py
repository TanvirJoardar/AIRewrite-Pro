"""Settings on disk (%APPDATA%/AIRewrite/config.json). API keys go to Windows Credential Manager."""
from __future__ import annotations

import base64
import copy
import json
import logging
import os
import sys
import tempfile
from pathlib import Path

from . import prompts
from .branding import APP_ID

log = logging.getLogger(__name__)

SCHEMA_VERSION = 2

# v1 shipped these three built-in prompts. If a user's saved modes are still exactly these (never edited),
# upgrade them to the current built-in modes automatically; if they customised anything, leave it alone.
_V1_FIX_PROMPT = ("Fix grammar, spelling, punctuation and capitalization. Keep the same language, tone, meaning "
                  "and wording - change only what is wrong.")


def data_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    p = base / APP_ID
    p.mkdir(parents=True, exist_ok=True)
    return p


def log_dir() -> Path:
    p = data_dir() / "logs"
    p.mkdir(parents=True, exist_ok=True)
    return p


def defaults() -> dict:
    return {
        "version": SCHEMA_VERSION,
        "provider": "gemini",
        "providers": {},  # provider id -> {"model": str, "base_url": str}
        "target_language": "English",
        "fallback_language": "",
        "autostart": True,
        "hotkeys_enabled": True,
        "toast": True,
        "toast_position": "cursor",  # cursor | top | bottom
        "restore_clipboard": True,
        "chooser_enabled": True,
        "chooser_hotkey": "Alt+C",
        "chooser_trigger": "hotkey",  # hotkey | selection | auto_detect
        "chooser_delay": 0.5,
        "chooser_show_hotkeys": True,
        "chooser_position": "above",  # above | cursor | center | top | bottom
        "cache": True,
        "max_chars": 8000,
        "first_run_done": False,
        "modes": prompts.default_modes(),
    }


class SecretStore:
    """Windows Credential Manager via `keyring`; falls back to an obfuscated file if unavailable."""

    SERVICE = APP_ID

    def __init__(self, fallback_path: Path | None = None):
        self._fallback_path = fallback_path or data_dir() / "secrets.json"
        self._use_keyring = True
        try:
            import keyring  # noqa: F401
        except Exception:  # pragma: no cover
            self._use_keyring = False

    # -- fallback file -------------------------------------------------
    def _read_fb(self) -> dict:
        try:
            return json.loads(self._fallback_path.read_text("utf-8"))
        except Exception:
            return {}

    def _write_fb(self, d: dict) -> None:
        self._fallback_path.write_text(json.dumps(d), "utf-8")

    def get(self, name: str) -> str:
        if self._use_keyring:
            try:
                import keyring

                v = keyring.get_password(self.SERVICE, name)
                if v:
                    return v
            except Exception as e:
                log.warning("keyring unavailable (%s) - using fallback file", type(e).__name__)
                self._use_keyring = False
        raw = self._read_fb().get(name, "")
        try:
            return base64.b64decode(raw).decode() if raw else ""
        except Exception:
            return ""

    def set(self, name: str, value: str) -> None:
        if self._use_keyring:
            try:
                import keyring

                if value:
                    keyring.set_password(self.SERVICE, name, value)
                else:
                    try:
                        keyring.delete_password(self.SERVICE, name)
                    except Exception:
                        pass
                return
            except Exception as e:
                log.warning("keyring unavailable (%s) - using fallback file", type(e).__name__)
                self._use_keyring = False
        d = self._read_fb()
        if value:
            d[name] = base64.b64encode(value.encode()).decode()
        else:
            d.pop(name, None)
        self._write_fb(d)


class Config:
    def __init__(self, path: Path | None = None, secrets: SecretStore | None = None):
        self.path = path or data_dir() / "config.json"
        self.secrets = secrets or SecretStore()
        self.data: dict = defaults()

    # -- persistence ---------------------------------------------------
    def load(self) -> "Config":
        d = defaults()
        try:
            loaded = json.loads(self.path.read_text("utf-8"))
            if isinstance(loaded, dict):
                for k, v in loaded.items():
                    d[k] = v
        except FileNotFoundError:
            pass
        except Exception:
            log.exception("config.json unreadable - using defaults")
        if not isinstance(d.get("modes"), list) or not d["modes"]:
            d["modes"] = prompts.default_modes()
        if int(d.get("version", 1)) < 2:
            ids = [m.get("id") for m in d["modes"]]
            fix = next((m for m in d["modes"] if m.get("id") == "fix"), {})
            if ids == ["fix", "translate", "professional"] and fix.get("prompt") == _V1_FIX_PROMPT:
                d["modes"] = prompts.default_modes()
            d["version"] = SCHEMA_VERSION
        self.data = d
        return self

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=2, ensure_ascii=False)
        os.replace(tmp, self.path)  # atomic: never leaves a half-written file

    def snapshot(self) -> dict:
        return copy.deepcopy(self.data)

    # -- accessors -----------------------------------------------------
    def __getitem__(self, k):
        return self.data[k]

    def __setitem__(self, k, v):
        self.data[k] = v

    def get(self, k, default=None):
        return self.data.get(k, default)

    def provider_cfg(self, pid: str) -> dict:
        return self.data["providers"].setdefault(pid, {"model": "", "base_url": ""})

    def get_key(self, pid: str) -> str:
        return self.secrets.get(pid)

    def set_key(self, pid: str, key: str) -> None:
        self.secrets.set(pid, key.strip())

    def mode(self, mode_id: str) -> dict | None:
        return next((m for m in self.data["modes"] if m.get("id") == mode_id), None)

    def import_legacy_env(self) -> None:
        """Migrate the old GEMINI_API_KEY (from the original script's .env) on first run."""
        key = os.environ.get("GEMINI_API_KEY", "").strip()
        if key and key != "your_api_key_here" and not self.get_key("gemini"):
            self.set_key("gemini", key)
