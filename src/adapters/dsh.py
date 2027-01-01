from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from src import platform as os_control
from src.adapters.base import AgentState
from src.adapters.generic import GenericDesktopAdapter
from src.platform import PRIMARY_MOD

DSH_LEDGER = Path.home() / ".dsh" / "storages" / "cost-meter" / "ledger.json"
DSH_HEARTBEAT = Path.home() / ".dsh" / ".workbuddy-host-heartbeat.json"


class DshAdapter(GenericDesktopAdapter):
    """Deep adapter for DeepSeek Harness (DSH) desktop client."""

    def __init__(self, agent_cfg: dict[str, Any]) -> None:
        super().__init__(agent_cfg)
        self._last_ledger_mtime: float = 0.0
        self._last_active_ts: float = 0.0
        self._was_running: bool = False
        self._viewed_mtime: float = 0.0

    def poll_state(self, hwnd: int | None, is_foreground: bool) -> AgentState:
        if hwnd is None:
            self._state = AgentState.IDLE
            self._was_running = False
            return self._state

        now = time.time()
        title = os_control.get_window_title(hwnd).lower()

        # Check explicit title cues for approval / waiting prompts
        if any(k in title for k in ("确认", "批准", "等待", "approval", "confirm")):
            self._state = AgentState.NEEDS_INPUT
            self._was_running = True
            return self._state

        # Low-overhead activity sensing via DSH cost-meter ledger updates
        try:
            if DSH_LEDGER.exists():
                mt = DSH_LEDGER.stat().st_mtime
                if self._last_ledger_mtime == 0.0:
                    self._last_ledger_mtime = mt
                    self._viewed_mtime = mt
                elif mt != self._last_ledger_mtime:
                    self._last_ledger_mtime = mt
                    self._last_active_ts = now
                    self._was_running = True
                    self._state = AgentState.RUNNING
                    return self._state
        except OSError:
            pass

        # Transition RUNNING -> DONE_UNREAD after activity settles (>8s quiet)
        if self._state == AgentState.RUNNING and (now - self._last_active_ts) >= 8.0:
            if self._last_ledger_mtime != self._viewed_mtime:
                self._state = AgentState.DONE_UNREAD
                self._was_running = False
            else:
                self._state = AgentState.IDLE
                self._was_running = False

        return self._state

    def mark_viewed(self) -> None:
        self._viewed_mtime = self._last_ledger_mtime
        if self._state == AgentState.DONE_UNREAD:
            self._state = AgentState.IDLE

    def execute(self, action: str, payload: dict[str, Any] | None = None) -> bool:
        if action == "stop_current":
            if self.cfg.get("action_hotkeys", {}).get(action):
                return self.run_configured_action(action, ("esc",))
            os_control.send_hotkey("esc")
            time.sleep(0.16)
            os_control.send_hotkey("esc")
            return True

        if action in ("node_jump_up", "node_jump_down"):
            if self.cfg.get("action_hotkeys", {}).get(action):
                return self.run_configured_action(action, ("pgup" if action == "node_jump_up" else "pgdn",))
            fg = os_control.get_foreground_window_info()
            if fg and self.matches_window(fg):
                return os_control.scroll_window_step(fg.hwnd, 960 if action == "node_jump_up" else -960)
            return False

        defaults: dict[str, tuple[str, ...]] = {
            "approve": ("enter",),
            "reject": ("esc",),
            "send_message": ("enter",),
            "new_chat": (PRIMARY_MOD, "n"),
            "prev_session": ("ctrl", "shift", "tab"),
            "next_session": ("ctrl", "tab"),
            "node_jump_up": ("alt", "up"),
            "node_jump_down": ("alt", "down"),
        }
        if action in defaults:
            if action == "send_message":
                self.mark_viewed()
            return self.run_configured_action(action, defaults[action])
        return super().execute(action, payload)
