from __future__ import annotations

from enum import Enum
from typing import Any

from src.platform import WindowInfo


class AgentState(Enum):
    IDLE = "idle"                 # 蓝：空闲 / 已查看
    DONE_UNREAD = "done_unread"   # 绿：执行完毕待查看
    RUNNING = "running"           # 红：思考中 / 执行中
    NEEDS_INPUT = "needs_input"   # 橙：需要用户交互 / 确认弹窗


STATE_PRIORITY: dict[AgentState, int] = {
    AgentState.IDLE: 0,
    AgentState.DONE_UNREAD: 1,
    AgentState.RUNNING: 2,
    AgentState.NEEDS_INPUT: 3,
}

STATE_RGB: dict[AgentState, tuple[int, int, int]] = {
    AgentState.NEEDS_INPUT: (255, 110, 0),   # 橙
    AgentState.RUNNING: (255, 20, 20),       # 红
    AgentState.DONE_UNREAD: (0, 220, 70),    # 绿
    AgentState.IDLE: (20, 120, 255),         # 蓝
}

STATE_LABELS: dict[AgentState, str] = {
    AgentState.NEEDS_INPUT: "待交互/确认 (橙)",
    AgentState.RUNNING: "思考/执行中 (红)",
    AgentState.DONE_UNREAD: "已完毕待看 (绿)",
    AgentState.IDLE: "空闲/已查看 (蓝)",
}


class AgentAdapter:
    def __init__(self, agent_cfg: dict[str, Any]) -> None:
        self.cfg = agent_cfg
        self.id: str = agent_cfg["id"]
        self.name: str = agent_cfg.get("name", self.id)
        self.player_led: int = int(agent_cfg.get("player_led", 0))
        self.process_names: list[str] = [p.lower() for p in agent_cfg.get("process_names", [])]
        self.title_keywords: list[str] = [k.lower() for k in agent_cfg.get("title_keywords", [])]
        self.exclude_titles: list[str] = [e.lower() for e in agent_cfg.get("exclude_titles", [])]
        self.enabled: bool = bool(agent_cfg.get("enabled", True))
        self._state: AgentState = AgentState.IDLE

    def matches_window(self, win: WindowInfo) -> bool:
        proc = win.process_name.lower()
        title = win.title.lower()
        if self.exclude_titles and any(ex == title or ex in title for ex in self.exclude_titles):
            return False
        if self.process_names and proc in self.process_names:
            return True
        if self.title_keywords and any(kw in title for kw in self.title_keywords):
            return True
        return False

    def poll_state(self, hwnd: int | None, is_foreground: bool) -> AgentState:
        return self._state

    def mark_viewed(self) -> None:
        if self._state == AgentState.DONE_UNREAD:
            self._state = AgentState.IDLE

    def run_configured_action(
        self,
        action_key: str,
        default_hotkey: tuple[str, ...] | None = None,
        hwnd: int | None = None,
    ) -> bool:
        """Priority: 1) Custom hotkey -> 2) Default hotkey."""
        from src import platform as os_control

        custom_hk = self.cfg.get("action_hotkeys", {}).get(action_key)
        if isinstance(custom_hk, list) and custom_hk:
            os_control.send_hotkey(*[str(k) for k in custom_hk])
            return True
        if default_hotkey:
            os_control.send_hotkey(*default_hotkey)
            return True
        return False

    def execute(self, action: str, payload: dict[str, Any] | None = None) -> bool:
        raise NotImplementedError
