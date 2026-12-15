"""The job pipeline: hotkey -> copy selection -> AI -> paste -> done.  Free of any Qt / Windows imports so it's unit-testable."""
from __future__ import annotations

import logging
import re
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass

from . import prompts
from .providers import PROVIDER_BY_ID, AIClient, AIError

log = logging.getLogger(__name__)


@dataclass
class Status:
    kind: str  # working | success | error | info
    text: str
    detail: str = ""
    action: str = ""  # "open_settings" -> UI may offer to open Settings


def clean_output(original: str, result: str) -> str:
    """Remove chatty wrappers some models add, and restore the original leading/trailing whitespace."""
    out = result.strip()
    m = re.match(r"^```[\w-]*\n(.*?)\n?```$", out, re.S)
    if m and "```" not in original:
        out = m.group(1).strip()
    pairs = {'"': '"', "'": "'", "\u201c": "\u201d", "\u00ab": "\u00bb"}
    o = original.strip()
    if len(out) > 1 and out[0] in pairs and out[-1] == pairs[out[0]] and not (o[:1] in pairs and o[-1:] == pairs.get(o[:1])):
        out = out[1:-1].strip()
    lead = original[: len(original) - len(original.lstrip())]
    trail = original[len(original.rstrip()):]
    return f"{lead}{out}{trail}"


class Engine:
    def __init__(self, cfg, client: AIClient, io, on_status):
        self.cfg, self.client, self.io, self.on_status = cfg, client, io, on_status
        self._busy = threading.Lock()
        self._cache: "OrderedDict[tuple, str]" = OrderedDict()

    # -- helpers -----------------------------------------------------------
    def _emit(self, kind: str, text: str, detail: str = "", action: str = "") -> None:
        try:
            self.on_status(Status(kind, text, detail, action))
        except Exception:
            log.exception("status callback failed")

    def active(self):
        pid = self.cfg["provider"]
        p = PROVIDER_BY_ID.get(pid) or PROVIDER_BY_ID["gemini"]
        pc = self.cfg.provider_cfg(p.id)
        base = (pc.get("base_url") or "").strip() or p.base_url
        return p, base, self.cfg.get_key(p.id), (pc.get("model") or "").strip()

    def is_configured(self) -> bool:
        p, base, key, model = self.active()
        return bool(model) and (bool(key) or not p.needs_key)

    # -- core (also used by the in-app "Try it" page) ------------------------
    def process(self, mode: dict, text: str) -> str:
        p, base, key, model = self.active()
        target, fallback = self.cfg["target_language"], self.cfg["fallback_language"]
        system = prompts.render_prompt(mode, target, fallback)
        ck = (p.id, model, system, text)
        if self.cfg["cache"] and ck in self._cache:
            self._cache.move_to_end(ck)
            return self._cache[ck]
        raw = self.client.complete(p, base, key, model, system, text)
        out = clean_output(text, raw)
        if self.cfg["cache"]:
            self._cache[ck] = out
            while len(self._cache) > 64:
                self._cache.popitem(last=False)
        return out

    # -- hotkey entry point --------------------------------------------------
    def trigger(self, mode_id: str) -> None:
        self._trigger(mode_id)

    def trigger_selected(self, mode_id: str, text: str, foreground: int) -> bool:
        return self._trigger(mode_id, text, foreground)

    @property
    def busy(self) -> bool:
        return self._busy.locked()

    def _trigger(self, mode_id: str, selection: str | None = None, foreground: int | None = None) -> bool:
        mode = self.cfg.mode(mode_id)
        if not mode:
            return False
        if not self._busy.acquire(blocking=False):
            self._emit("info", "Still working on the previous request...")
            return False
        threading.Thread(target=self._job, args=(mode, selection, foreground), name=f"job-{mode_id}", daemon=True).start()
        return True

    def _job(self, mode: dict, selection: str | None = None, foreground: int | None = None) -> None:
        t0 = time.perf_counter()
        needs_restore = selection is not None
        try:
            p, base, key, model = self.active()
            if (p.needs_key and not key) or not model:
                self._emit("error", "Setup needed", "Add your API key and press Test connection.", "open_settings")
                return
            hotkey = mode.get("hotkey", "")
            self._emit("working", "Reading your selection...")
            self.client.warm_async(base)  # opens the HTTPS connection while we copy
            fg = foreground if foreground is not None else self.io.foreground()
            if selection is None:
                text = self.io.copy_selection()
                needs_restore = True  # from here on we may have replaced the user's clipboard
            else:
                text = selection
                needs_restore = True  # chooser copied the selection before opening its menu
            if not text or not text.strip():
                self._emit("error", "No text selected", f"Select some text first, then press {hotkey}.")
                return
            limit = int(self.cfg["max_chars"])
            if len(text) > limit:
                self._emit("error", "Selection too long", f"{len(text):,} characters - the limit is {limit:,} (change it in Settings > General).")
                return
            verb = prompts.render_verb(mode, self.cfg["target_language"])
            self._emit("working", f"{verb}...", f"{p.name} - {model}")
            result = self.process(mode, text)
            if result.strip() == text.strip():
                self._emit("success", "Already good - no changes needed", f"{time.perf_counter() - t0:.1f}s")
                return
            if selection is not None:
                activate = getattr(self.io, "activate", None)
                if activate:
                    activate(fg)
                    end = time.perf_counter() + 0.5
                    while self.io.foreground() != fg and time.perf_counter() < end:
                        time.sleep(0.01)
            if self.io.foreground() != fg:
                self.io.set_clipboard(result)
                needs_restore = False
                self._emit("info", "Window changed - result copied", "Press Ctrl+V where you want it.")
                return
            needs_restore = False  # paste() restores the clipboard itself
            self.io.paste(result)
            dt = time.perf_counter() - t0
            log.info("%s done in %.2fs (%d chars, %s)", mode.get("id"), dt, len(text), model)
            self._emit("success", "Done", f"{dt:.1f}s - Ctrl+Z to undo")
        except AIError as e:
            log.warning("AI error [%s]: %s | %s", e.kind, e.message, e.detail)
            action = "open_settings" if e.kind in ("auth", "model", "config") else ""
            self._emit("error", e.message, "", action)
        except Exception as e:  # never crash the tray app
            log.exception("job failed")
            self._emit("error", "Something went wrong", f"{type(e).__name__}: {e}")
        finally:
            if needs_restore:
                try:
                    self.io.restore()
                except Exception:
                    log.exception("clipboard restore failed")
            self._busy.release()
