from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from src import platform as os_control
from src.adapters.base import AgentState
from src.adapters.generic import GenericDesktopAdapter
from src.platform import IS_MACOS, PRIMARY_MOD

BRAIN_DIR = Path.home() / ".gemini" / "antigravity" / "brain"


def _read_last_json_line(path: Path, tail_bytes: int = 16384) -> dict[str, Any] | None:
    try:
        size = path.stat().st_size
        if size <= 0:
            return None
        with path.open("rb") as f:
            if size > tail_bytes:
                f.seek(size - tail_bytes)
            chunk = f.read().decode("utf-8", errors="ignore")
        lines = [ln.strip() for ln in chunk.splitlines() if ln.strip()]
        for ln in reversed(lines):
            if ln.startswith("{") and ln.endswith("}"):
                try:
                    return json.loads(ln)
                except Exception:
                    continue
    except Exception:
        return None
    return None


class AntigravityAdapter(GenericDesktopAdapter):
    """Deep adapter for Antigravity desktop client with near-zero-CPU transcript state sensing."""

    def __init__(self, agent_cfg: dict[str, Any]) -> None:
        super().__init__(agent_cfg)
        self._active_transcript: Path | None = None
        self._last_scan_ts: float = 0.0
        self._last_mtime: float = 0.0
        self._last_step_index: int = -1
        self._viewed_step_index: int = -1
        self._was_running: bool = False

    def _find_latest_transcript(self, now: float) -> Path | None:
        # Rescan brain directory at most once every 6 seconds to keep disk I/O tiny
        if self._active_transcript and (now - self._last_scan_ts) < 6.0:
            if self._active_transcript.exists():
                return self._active_transcript
        self._last_scan_ts = now
        if not BRAIN_DIR.exists():
            return None
        latest_path: Path | None = None
        latest_mtime = 0.0
        try:
            with os.scandir(BRAIN_DIR) as it:
                for entry in it:
                    if not entry.is_dir():
                        continue
                    tp = Path(entry.path) / ".system_generated" / "logs" / "transcript.jsonl"
                    try:
                        st = tp.stat()
                        if st.st_mtime > latest_mtime:
                            latest_mtime = st.st_mtime
                            latest_path = tp
                    except OSError:
                        continue
        except OSError:
            return None
        self._active_transcript = latest_path
        return latest_path

    def poll_state(self, hwnd: int | None, is_foreground: bool) -> AgentState:
        if hwnd is None:
            self._state = AgentState.IDLE
            self._was_running = False
            return self._state

        now = time.time()
        tp = self._find_latest_transcript(now)
        if not tp:
            return self._state

        try:
            mtime = tp.stat().st_mtime
        except OSError:
            return self._state

        # Only parse tail when mtime changed or currently running (to detect completion timeout)
        if mtime != self._last_mtime or self._state == AgentState.RUNNING:
            self._last_mtime = mtime
            rec = _read_last_json_line(tp)
            if rec:
                step_idx = int(rec.get("step_index", -1))
                rec_type = str(rec.get("type", "")).upper()
                status = str(rec.get("status", "")).upper()
                tool_calls = rec.get("tool_calls") or []
                age = now - mtime

                # Check if waiting for user input / approval
                asking_user = any(
                    isinstance(tc, dict) and str(tc.get("name", "")).lower() in ("ask_question", "notify_user")
                    for tc in tool_calls
                )
                if status in ("WAITING", "PENDING", "WAITING_FOR_USER", "NEEDS_APPROVAL") or (
                    asking_user and status != "DONE"
                ):
                    self._state = AgentState.NEEDS_INPUT
                    self._was_running = True
                    self._last_step_index = step_idx
                    return self._state

                # Check if actively thinking / executing
                is_active_step = (
                    status in ("RUNNING", "IN_PROGRESS", "GENERATING", "STARTED")
                    or (rec_type != "PLANNER_RESPONSE" and age < 18.0)
                    or (rec_type == "PLANNER_RESPONSE" and bool(tool_calls) and age < 18.0)
                )
                if is_active_step:
                    self._state = AgentState.RUNNING
                    self._was_running = True
                    self._last_step_index = step_idx
                    return self._state

                # Finished final response (PLANNER_RESPONSE + DONE + no pending tool_calls)
                if rec_type == "PLANNER_RESPONSE" and status == "DONE" and not tool_calls:
                    if self._was_running and step_idx != self._viewed_step_index:
                        self._state = AgentState.DONE_UNREAD
                        self._was_running = False
                        self._last_step_index = step_idx
                        return self._state
                    if self._state == AgentState.RUNNING:
                        self._state = AgentState.DONE_UNREAD
                        self._was_running = False
                        self._last_step_index = step_idx
                        return self._state

        return self._state

    def mark_viewed(self) -> None:
        self._viewed_step_index = self._last_step_index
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

        ag_defaults: dict[str, tuple[str, ...]] = {
            "approve": ("enter",),
            "reject": ("esc",),
            "send_message": (PRIMARY_MOD, "enter"),
            "stop_current": ("ctrl", "c") if IS_MACOS else ("ctrl", "d"),
            "new_chat": (PRIMARY_MOD, "shift", "l"),
            "prev_session": ("alt", "up"),
            "next_session": ("alt", "down"),
            "node_jump_up": (PRIMARY_MOD, "alt", "oem_4"),
            "node_jump_down": (PRIMARY_MOD, "alt", "oem_6"),
            "reference_history": (PRIMARY_MOD, "l"),
        }
        if action in ag_defaults:
            if action == "send_message":
                self.mark_viewed()
            return self.run_configured_action(action, ag_defaults[action])
        return super().execute(action, payload)
