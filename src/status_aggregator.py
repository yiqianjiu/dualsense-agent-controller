from __future__ import annotations

import threading
import time
from typing import Any, Callable

from src import platform as os_control
from src.adapters.antigravity import AntigravityAdapter
from src.adapters.base import AgentAdapter, AgentState, STATE_PRIORITY, STATE_RGB
from src.adapters.codex import CodexAdapter
from src.adapters.dsh import DshAdapter
from src.adapters.generic import GenericDesktopAdapter


def build_adapter(agent_cfg: dict[str, Any]) -> AgentAdapter:
    kind = str(agent_cfg.get("adapter", "generic")).lower()
    if kind == "antigravity":
        return AntigravityAdapter(agent_cfg)
    if kind == "codex":
        return CodexAdapter(agent_cfg)
    if kind == "dsh":
        return DshAdapter(agent_cfg)
    return GenericDesktopAdapter(agent_cfg)


class StatusAggregator:
    """Polls active Agent windows and aggregates global RGB state (Orange > Red > Green > Blue)."""

    def __init__(
        self,
        get_config: Callable[[], dict[str, Any]],
        on_feedback: Callable[[tuple[int, int, int], int], None],
        on_state_alert: Callable[[AgentState], None],
    ) -> None:
        self._get_config = get_config
        self._on_feedback = on_feedback
        self._on_state_alert = on_state_alert

        self._lock = threading.RLock()
        self._adapters: list[AgentAdapter] = []
        self._window_map: dict[str, int] = {}
        self._states: dict[str, AgentState] = {}
        self._active_agent_id: str | None = None
        self._global_state: AgentState = AgentState.IDLE
        self._prev_fg_id: str | None = None
        self._fg_done_since: dict[str, float] = {}

        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self.reload_adapters()

    def reload_adapters(self) -> None:
        cfg = self._get_config()
        with self._lock:
            self._adapters = [build_adapter(a) for a in cfg.get("agents", []) if a.get("enabled", True)]
            self._states = {a.id: AgentState.IDLE for a in self._adapters}

    @property
    def active_agent_id(self) -> str | None:
        with self._lock:
            return self._active_agent_id

    @property
    def global_state(self) -> AgentState:
        with self._lock:
            return self._global_state

    def get_snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "active_agent_id": self._active_agent_id,
                "global_state": self._global_state,
                "states": dict(self._states),
                "online_ids": set(self._window_map.keys()),
                "adapters": list(self._adapters),
            }

    def get_active_adapter(self) -> AgentAdapter | None:
        with self._lock:
            for a in self._adapters:
                if a.id == self._active_agent_id:
                    return a
            return None

    def get_all_online_adapters(self) -> list[tuple[AgentAdapter, int]]:
        with self._lock:
            res: list[tuple[AgentAdapter, int]] = []
            for a in self._adapters:
                hwnd = self._window_map.get(a.id)
                if hwnd:
                    res.append((a, hwnd))
            return res

    def cycle_agent(self, direction: int) -> AgentAdapter | None:
        """Switch foreground window to previous/next open Agent."""
        online = self.get_all_online_adapters()
        if not online:
            return None
        with self._lock:
            cur_id = self._active_agent_id
        ids = [a.id for a, _ in online]
        if cur_id in ids:
            idx = (ids.index(cur_id) + direction) % len(online)
        else:
            idx = 0
        target_adapter, hwnd = online[idx]
        if os_control.focus_window(hwnd):
            with self._lock:
                self._active_agent_id = target_adapter.id
            self._push_feedback()
            return target_adapter
        return None

    def mark_active_viewed(self) -> None:
        adapter = self.get_active_adapter()
        if adapter:
            adapter.mark_viewed()
            with self._lock:
                self._states[adapter.id] = adapter._state
            self._recompute_and_push(allow_alert=False)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, name="StatusAggregator", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=2.0)

    def _recompute_and_push(self, allow_alert: bool = True) -> None:
        prev_global = self._global_state
        with self._lock:
            best = AgentState.IDLE
            for st in self._states.values():
                if STATE_PRIORITY[st] > STATE_PRIORITY[best]:
                    best = st
            self._global_state = best
            active_led = 0
            for a in self._adapters:
                if a.id == self._active_agent_id:
                    active_led = a.player_led
                    break
        self._on_feedback(STATE_RGB[best], active_led)
        if allow_alert and best != prev_global and best in (AgentState.NEEDS_INPUT, AgentState.DONE_UNREAD):
            self._on_state_alert(best)

    def _push_feedback(self) -> None:
        with self._lock:
            best = self._global_state
            active_led = 0
            for a in self._adapters:
                if a.id == self._active_agent_id:
                    active_led = a.player_led
                    break
        self._on_feedback(STATE_RGB[best], active_led)

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                windows = os_control.list_visible_windows()
                fg = os_control.get_foreground_window_info()

                with self._lock:
                    adapters = list(self._adapters)

                new_map: dict[str, int] = {}
                new_active: str | None = None

                for a in adapters:
                    if fg and a.matches_window(fg):
                        new_active = a.id
                        new_map[a.id] = fg.hwnd
                        continue
                    for w in windows:
                        if a.matches_window(w):
                            new_map[a.id] = w.hwnd
                            break

                now = time.monotonic()
                new_states: dict[str, AgentState] = {}
                for a in adapters:
                    hwnd = new_map.get(a.id)
                    is_fg = (new_active == a.id)
                    st = a.poll_state(hwnd, is_fg)
                    if st == AgentState.DONE_UNREAD:
                        if is_fg:
                            # User just clicked/switched into this finished window -> clear green immediately
                            if self._prev_fg_id != a.id:
                                a.mark_viewed()
                                st = a._state
                                self._fg_done_since.pop(a.id, None)
                            else:
                                # Already watching in foreground -> hold green for 60s then auto-clear
                                since = self._fg_done_since.setdefault(a.id, now)
                                if (now - since) >= 60.0:
                                    a.mark_viewed()
                                    st = a._state
                                    self._fg_done_since.pop(a.id, None)
                        else:
                            self._fg_done_since.pop(a.id, None)
                    else:
                        self._fg_done_since.pop(a.id, None)
                    new_states[a.id] = st
                self._prev_fg_id = new_active

                with self._lock:
                    self._window_map = new_map
                    self._active_agent_id = new_active
                    self._states = new_states

                self._recompute_and_push(allow_alert=True)
            except Exception:
                pass

            interval = float(self._get_config().get("general", {}).get("poll_interval_sec", 1.5))
            self._stop_event.wait(max(0.6, interval))
