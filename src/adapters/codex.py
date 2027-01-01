from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from src import platform as os_control
from src.adapters.base import AgentState
from src.adapters.generic import GenericDesktopAdapter
from src.platform import IS_MACOS, PRIMARY_MOD

CODEX_SESSIONS_DIR = Path.home() / ".codex" / "sessions"


def _read_tail_events(path: Path, tail_bytes: int = 16384) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    try:
        size = path.stat().st_size
        if size <= 0:
            return events
        with path.open("rb") as f:
            if size > tail_bytes:
                f.seek(size - tail_bytes)
            chunk = f.read().decode("utf-8", errors="ignore")
        for ln in chunk.splitlines():
            ln = ln.strip()
            if ln.startswith("{") and ln.endswith("}"):
                try:
                    events.append(json.loads(ln))
                except Exception:
                    continue
    except Exception:
        pass
    return events


class CodexAdapter(GenericDesktopAdapter):
    """Deep adapter for OpenAI Codex desktop client using .codex/sessions incremental tail."""

    def __init__(self, agent_cfg: dict[str, Any]) -> None:
        super().__init__(agent_cfg)
        self._latest_file: Path | None = None
        self._last_scan_ts: float = 0.0
        self._last_mtime: float = 0.0
        self._last_ordinal: int = -1
        self._viewed_ordinal: int = -1
        self._was_running: bool = False

    def _find_latest_session_file(self, now: float) -> Path | None:
        if self._latest_file and (now - self._last_scan_ts) < 6.0:
            if self._latest_file.exists():
                return self._latest_file
        self._last_scan_ts = now
        if not CODEX_SESSIONS_DIR.exists():
            return None
        latest_path: Path | None = None
        latest_mtime = 0.0
        try:
            # Walk only recent year/month/day directories in reverse sorted order for minimal I/O
            for year_dir in sorted(CODEX_SESSIONS_DIR.iterdir(), reverse=True)[:2]:
                if not year_dir.is_dir():
                    continue
                for month_dir in sorted(year_dir.iterdir(), reverse=True)[:2]:
                    if not month_dir.is_dir():
                        continue
                    for day_dir in sorted(month_dir.iterdir(), reverse=True)[:3]:
                        if not day_dir.is_dir():
                            continue
                        for f in day_dir.glob("rollout-*.jsonl"):
                            try:
                                mt = f.stat().st_mtime
                                if mt > latest_mtime:
                                    latest_mtime = mt
                                    latest_path = f
                            except OSError:
                                continue
                    if latest_path:
                        break
                if latest_path:
                    break
        except OSError:
            return None
        self._latest_file = latest_path
        return latest_path

    def poll_state(self, hwnd: int | None, is_foreground: bool) -> AgentState:
        if hwnd is None:
            self._state = AgentState.IDLE
            self._was_running = False
            return self._state

        now = time.time()
        sf = self._find_latest_session_file(now)
        if not sf:
            return self._state

        try:
            mtime = sf.stat().st_mtime
        except OSError:
            return self._state

        if mtime != self._last_mtime or self._state == AgentState.RUNNING:
            self._last_mtime = mtime
            events = _read_tail_events(sf)
            if not events:
                return self._state
            last = events[-1]
            ordinal = int(last.get("ordinal", -1))
            age = now - mtime

            # Inspect last few events for explicit approval / completion / running signals
            for ev in reversed(events[-5:]):
                etype = str(ev.get("type", "")).lower()
                payload = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
                ptype = str(payload.get("type", "")).lower()

                if any(k in ptype or k in etype for k in ("approval", "ask_user", "request_user_input", "elicitation")):
                    self._state = AgentState.NEEDS_INPUT
                    self._was_running = True
                    self._last_ordinal = ordinal
                    return self._state

                if ptype in ("task_complete", "turn_aborted"):
                    if self._was_running and ordinal != self._viewed_ordinal:
                        self._state = AgentState.DONE_UNREAD
                        self._was_running = False
                        self._last_ordinal = ordinal
                        return self._state
                    if self._state == AgentState.RUNNING:
                        self._state = AgentState.DONE_UNREAD
                        self._was_running = False
                        self._last_ordinal = ordinal
                        return self._state
                    self._state = AgentState.IDLE
                    return self._state

                if ptype in ("task_started", "agent_reasoning", "exec_command_begin", "patch_apply_begin") or age < 15.0:
                    self._state = AgentState.RUNNING
                    self._was_running = True
                    self._last_ordinal = ordinal
                    return self._state

        return self._state

    def mark_viewed(self) -> None:
        self._viewed_ordinal = self._last_ordinal
        if self._state == AgentState.DONE_UNREAD:
            self._state = AgentState.IDLE

    def execute(self, action: str, payload: dict[str, Any] | None = None) -> bool:
        if action == "jump_bottom":
            self.mark_viewed()
            fallback_jb = ("cmd", "down") if IS_MACOS else ("ctrl", "end")
            if self.cfg.get("action_hotkeys", {}).get(action):
                return self.run_configured_action(action, fallback_jb)
            fg = os_control.get_foreground_window_info()
            if fg and self.matches_window(fg):
                return os_control.scroll_window_to_bottom(fg.hwnd)
            return self.run_configured_action(action, fallback_jb)

        if action == "stop_current":
            if self.cfg.get("action_hotkeys", {}).get(action):
                return self.run_configured_action(action, ("esc",))
            if IS_MACOS:
                os_control.send_hotkey("esc")
                time.sleep(0.16)
                os_control.send_hotkey("esc")
                return True
            os_control.send_hotkey("esc")
            return True

        defaults: dict[str, tuple[str, ...]] = {
            "approve": ("enter",),
            "reject": ("esc",),
            "send_message": (PRIMARY_MOD, "enter"),
            "stop_current": ("esc",),
            "new_chat": (PRIMARY_MOD, "n"),
            "prev_session": (PRIMARY_MOD, "alt", "oem_4"),
            "next_session": (PRIMARY_MOD, "alt", "oem_6"),
            "node_jump_up": ("alt", "up"),
            "node_jump_down": ("alt", "down"),
        }
        if action in defaults:
            if action == "send_message":
                self.mark_viewed()
            return self.run_configured_action(action, defaults[action])
        return super().execute(action, payload)
