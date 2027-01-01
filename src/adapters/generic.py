from __future__ import annotations

from typing import Any

from src import win_control
from src.adapters.base import AgentAdapter


class GenericDesktopAdapter(AgentAdapter):
    """Generic desktop client adapter using standard Windows hotkeys & lossless clipboard paste."""

    def execute(self, action: str, payload: dict[str, Any] | None = None) -> bool:
        payload = payload or {}
        default_hotkeys: dict[str, tuple[str, ...]] = {
            "approve": ("enter",),
            "reject": ("esc",),
            "send_message": ("enter",),
            "stop_current": ("esc",),
            "option_up": ("up",),
            "option_down": ("down",),
            "new_chat": ("ctrl", "n"),
            "prev_session": ("ctrl", "pgup"),
            "next_session": ("ctrl", "pgdn"),
            "jump_bottom": ("ctrl", "end"),
            "node_jump_up": ("pgup",),
            "node_jump_down": ("pgdn",),
        }
        if action in default_hotkeys:
            if action in ("send_message", "jump_bottom"):
                self.mark_viewed()
            return self.run_configured_action(action, default_hotkeys[action])
        if action == "clear_input":
            import time

            if self.cfg.get("action_hotkeys", {}).get(action):
                return self.run_configured_action(action, None)
            win_control.send_hotkey("ctrl", "a")
            time.sleep(0.025)
            win_control.send_hotkey("backspace")
            return True
        if action == "toggle_maximize":
            if self.cfg.get("action_hotkeys", {}).get(action):
                return self.run_configured_action(action, None)
            return win_control.toggle_window_maximize()
        if action == "mouse_left":
            win_control.mouse_click("left")
            return True
        if action == "mouse_right":
            win_control.mouse_click("right")
            return True
        if action == "paste_phrase":
            import time

            text = str(payload.get("text", ""))
            auto_send = bool(payload.get("auto_send", True))
            if text:
                ok = win_control.paste_text_lossless(text, auto_send=False)
                if ok and auto_send:
                    time.sleep(0.06)
                    self.execute("send_message")
                return ok
            return False
        if action == "mark_viewed":
            self.mark_viewed()
            return True
        return False
