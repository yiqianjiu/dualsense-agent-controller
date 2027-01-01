from __future__ import annotations

import copy
import json
import os
import sys
import threading
import winreg
from pathlib import Path
from typing import Any, Callable

if getattr(sys, "frozen", False):
    APP_DIR = Path(sys.executable).resolve().parent
    RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR))
else:
    APP_DIR = Path(__file__).resolve().parent.parent
    RESOURCE_DIR = APP_DIR

DEFAULT_CONFIG_PATH = RESOURCE_DIR / "config.default.json"
USER_CONFIG_PATH = APP_DIR / "config.json"

RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAME = "GamepadAgentController"

MODIFIER_LAYERS = ("single", "l1", "r1")
MODIFIER_BUTTONS = {
    "l1": ("l1",),
    "r1": ("r1",),
}

ACTION_LABELS: dict[str, str] = {
    "": "（未绑定）",
    "approve": "批准 / 同意 / 确认",
    "reject": "拒绝 / 取消 / Esc",
    "send_message": "发送当前会话消息",
    "stop_current": "中断/停止当前任务",
    "option_up": "弹窗选项上移",
    "option_down": "弹窗选项下移",
    "prev_agent": "切换到上一个 Agent",
    "next_agent": "切换到下一个 Agent",
    "new_chat": "新建会话",
    "prev_session": "上一个侧边栏会话",
    "next_session": "下一个侧边栏会话",
    "mouse_left": "鼠标左键点击",
    "mouse_right": "鼠标右键点击",
    "mark_viewed": "标记当前 Agent 为已查看",
    "toggle_lock": "一键锁定 / 解锁手柄",
    "jump_bottom": "跳到对话最底部",
    "clear_input": "清空当前输入框",
    "toggle_maximize": "窗口最大化 / 还原（或侧边栏）",
    "alt_tab": "Alt+Tab 秒切上一个窗口",
    "open_cheatsheet": "弹出键位速查表",
    "reference_history": "引用会话历史信息",
}

BUTTON_LABELS: dict[str, str] = {
    "circle": "○ (Circle)",
    "cross": "× (Cross)",
    "triangle": "△ (Triangle)",
    "square": "□ (Square)",
    "dpad_up": "十字键 ↑",
    "dpad_down": "十字键 ↓",
    "dpad_left": "十字键 ←",
    "dpad_right": "十字键 →",
    "l1": "L1",
    "r1": "R1",
    "l2": "L2",
    "r2": "R2",
    "l3": "L3 (左摇杆按压)",
    "r3": "R3 (右摇杆按压)",
    "create": "Create (左菜单)",
    "options": "Options (右菜单)",
    "mute": "Mute (静音键)",
    "touchpad_click": "触控板按压",
}

LAYER_LABELS: dict[str, str] = {
    "single": "单键",
    "l1": "L1 + 键",
    "r1": "R1 + 键",
}


def detect_binding_conflicts(bindings: dict[str, dict[str, str]]) -> list[str]:
    """Check for modifier prefix conflicts and invalid self-modifier bindings."""
    warnings: list[str] = []
    single = bindings.get("single", {})

    for mod_btn, layers in MODIFIER_BUTTONS.items():
        if single.get(mod_btn):
            used_combos = []
            for layer in layers:
                for btn, act in bindings.get(layer, {}).items():
                    if act:
                        used_combos.append(f"{LAYER_LABELS[layer]}({BUTTON_LABELS.get(btn, btn)})")
            if used_combos:
                warnings.append(
                    f"修饰键冲突：单键 [{BUTTON_LABELS[mod_btn]}] 已绑定“{single[mod_btn]}”，"
                    f"同时它又作为组合键前缀被用于 {', '.join(used_combos[:3])}，按下组合键时可能误触发单键动作。"
                )

    for layer in ("l1", "r1"):
        layer_map = bindings.get(layer, {})
        for btn, act in layer_map.items():
            if not act:
                continue
            if (layer == "l1" and btn == "l1") or (layer == "r1" and btn == "r1"):
                warnings.append(f"无效组合：[{LAYER_LABELS[layer]}] 不能把修饰键自身 [{BUTTON_LABELS[btn]}] 作为目标键。")

    return warnings


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


class ConfigStore:
    def __init__(self, user_path: Path = USER_CONFIG_PATH, default_path: Path = DEFAULT_CONFIG_PATH) -> None:
        self.user_path = user_path
        self.default_path = default_path
        self._lock = threading.RLock()
        self._listeners: list[Callable[[dict[str, Any]], None]] = []
        self._data: dict[str, Any] = {}
        self.load()

    def load(self) -> dict[str, Any]:
        with self._lock:
            default_cfg = json.loads(self.default_path.read_text(encoding="utf-8"))
            if self.user_path.exists():
                try:
                    user_cfg = json.loads(self.user_path.read_text(encoding="utf-8"))
                    self._data = _deep_merge(default_cfg, user_cfg)
                    # Preserve user list fields cleanly when present
                    for list_key in ("phrases", "agents"):
                        if list_key in user_cfg and isinstance(user_cfg[list_key], list):
                            self._data[list_key] = copy.deepcopy(user_cfg[list_key])
                except Exception:
                    self._data = default_cfg
            else:
                self._data = default_cfg
                self.save(notify=False)
            return copy.deepcopy(self._data)

    def get(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._data)

    def update(self, new_data: dict[str, Any]) -> None:
        with self._lock:
            self._data = copy.deepcopy(new_data)
            self.save(notify=True)

    def save(self, notify: bool = True) -> None:
        with self._lock:
            tmp = self.user_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self.user_path)
            snapshot = copy.deepcopy(self._data)
        if notify:
            for cb in list(self._listeners):
                try:
                    cb(snapshot)
                except Exception:
                    pass

    def subscribe(self, callback: Callable[[dict[str, Any]], None]) -> None:
        with self._lock:
            if callback not in self._listeners:
                self._listeners.append(callback)

    def get_effective_bindings(self, agent_id: str | None) -> dict[str, dict[str, str]]:
        with self._lock:
            base = copy.deepcopy(self._data.get("default_bindings", {}))
            if not agent_id:
                return base
            for ag in self._data.get("agents", []):
                if ag.get("id") == agent_id:
                    custom = ag.get("bindings", {})
                    for layer in MODIFIER_LAYERS:
                        if layer in custom and isinstance(custom[layer], dict):
                            base.setdefault(layer, {}).update(custom[layer])
                    break
            return base

    def get_action_label(self, action_id: str) -> str:
        if action_id in ACTION_LABELS:
            return ACTION_LABELS[action_id]
        with self._lock:
            for p in self._data.get("phrases", []):
                if p.get("id") == action_id:
                    return f"常用语：{p.get('name', action_id)}"
        return action_id or "（未绑定）"


def set_autostart(enabled: bool) -> bool:
    """Register or remove HKCU Run entry without requiring admin privileges."""
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_SET_VALUE)
        with key:
            if enabled:
                if getattr(sys, "frozen", False):
                    cmd = f'"{sys.executable}"'
                else:
                    py_exe = Path(sys.executable)
                    pythonw = py_exe.with_name("pythonw.exe")
                    exe = str(pythonw if pythonw.exists() else py_exe)
                    main_py = str(APP_DIR / "main.py")
                    cmd = f'"{exe}" "{main_py}"'
                winreg.SetValueEx(key, RUN_VALUE_NAME, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, RUN_VALUE_NAME)
                except FileNotFoundError:
                    pass
        return True
    except Exception:
        return False


def is_autostart_enabled() -> bool:
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_READ)
        with key:
            val, _ = winreg.QueryValueEx(key, RUN_VALUE_NAME)
            return bool(val)
    except Exception:
        return False
