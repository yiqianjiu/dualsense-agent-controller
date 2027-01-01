from __future__ import annotations

import time
from typing import Any, Callable

from src.dualsense_bt import DualSenseState


class InputMapper:
    """Low-overhead edge detector, modifier combo engine, stick & touchpad processor."""

    def __init__(
        self,
        get_bindings: Callable[[], dict[str, dict[str, str]]],
        get_hardware_cfg: Callable[[], dict[str, Any]],
        on_action: Callable[[str], None],
        on_scroll: Callable[[int], None],
        on_cursor_move: Callable[[int, int], None],
        on_node_jump: Callable[[int], None],
        on_lock_changed: Callable[[bool], None],
    ) -> None:
        self._get_bindings = get_bindings
        self._get_hw = get_hardware_cfg
        self._on_action = on_action
        self._on_scroll = on_scroll
        self._on_cursor_move = on_cursor_move
        self._on_node_jump = on_node_jump
        self._on_lock_changed = on_lock_changed

        self._locked = False
        self._prev_buttons: set[str] = set()
        self._last_scroll_ts = 0.0
        self._last_touch_active = False
        self._last_touch_x = 0
        self._last_touch_y = 0
        self._touch_scroll_accum = 0.0

        # Right stick Y node-jump state (single tap = 1 node, hold = fast repeat)
        self._ry_dir = 0
        self._ry_hold_start = 0.0
        self._ry_last_repeat = 0.0

        # Modifier usage tracking to suppress accidental single-button fire if user bound it
        self._mod_consumed: set[str] = set()

    @property
    def locked(self) -> bool:
        return self._locked

    def set_locked(self, locked: bool) -> None:
        if self._locked != locked:
            self._locked = locked
            self._on_lock_changed(locked)

    def process(self, state: DualSenseState) -> None:
        now = time.monotonic()
        btns = state.buttons
        pressed = btns - self._prev_buttons
        released = self._prev_buttons - btns

        # 1. Mute button ALWAYS works to toggle lock/unlock
        if "mute" in pressed:
            self.set_locked(not self._locked)
            self._prev_buttons = set(btns)
            return

        if self._locked:
            self._prev_buttons = set(btns)
            self._last_touch_active = False
            self._ry_dir = 0
            return

        # 2. Active modifier layer detection
        l1_down = "l1" in btns
        r1_down = "r1" in btns
        if l1_down:
            layer = "l1"
        elif r1_down:
            layer = "r1"
        else:
            layer = "single"

        bindings = self._get_bindings()

        # Dispatch newly pressed non-modifier buttons
        for btn in pressed:
            if btn in ("l1", "r1", "ps", "mute"):
                continue
            action = bindings.get(layer, {}).get(btn, "")
            if action:
                if l1_down:
                    self._mod_consumed.add("l1")
                if r1_down:
                    self._mod_consumed.add("r1")
                self._on_action(action)

        # If user bound l1 or r1 as a single key (despite conflict warning), only trigger on release if unused as modifier
        for mod in ("l1", "r1"):
            if mod in released:
                if mod not in self._mod_consumed:
                    act = bindings.get("single", {}).get(mod, "")
                    if act:
                        self._on_action(act)
                self._mod_consumed.discard(mod)

        self._prev_buttons = set(btns)

        # 3. Continuous axes & touchpad
        hw = self._get_hw()
        deadzone = float(hw.get("stick_deadzone", 0.18))

        # Left stick Y -> smooth vertical scroll
        ly = state.ly
        if abs(ly) > deadzone and (now - self._last_scroll_ts) >= 0.025:
            mag = (abs(ly) - deadzone) / max(0.01, 1.0 - deadzone)
            speed = float(hw.get("scroll_speed", 1.0))
            delta = int((mag * mag * 140 + 28) * speed)
            if ly > 0:
                delta = -delta  # stick down -> scroll down (negative wheel delta)
            self._last_scroll_ts = now
            self._on_scroll(delta)

        # Right stick Y -> jump between user message nodes (tap = 1, hold = fast repeat)
        ry = state.ry
        new_dir = -1 if ry < -max(0.45, deadzone + 0.2) else (1 if ry > max(0.45, deadzone + 0.2) else 0)
        if new_dir != 0:
            if new_dir != self._ry_dir:
                self._ry_dir = new_dir
                self._ry_hold_start = now
                self._ry_last_repeat = now
                self._on_node_jump(new_dir)
            elif (now - self._ry_hold_start) >= 0.42 and (now - self._ry_last_repeat) >= 0.16:
                self._ry_last_repeat = now
                self._on_node_jump(new_dir)
        else:
            self._ry_dir = 0

        # Touchpad -> cursor fine control or scroll
        t0 = state.touch0
        if t0.active:
            if self._last_touch_active:
                dx = t0.x - self._last_touch_x
                dy = t0.y - self._last_touch_y
                # Filter occasional BT jump glitches
                if abs(dx) < 220 and abs(dy) < 220 and (dx != 0 or dy != 0):
                    mode = hw.get("touchpad_mode", "cursor")
                    if mode == "scroll":
                        speed = float(hw.get("scroll_speed", 1.0))
                        self._touch_scroll_accum += -dy * 1.4 * speed
                        if abs(self._touch_scroll_accum) >= 24:
                            step = int(self._touch_scroll_accum)
                            self._touch_scroll_accum -= step
                            self._on_scroll(step)
                    else:
                        sens = float(hw.get("cursor_sensitivity", 1.0))
                        mx = int(round(dx * 0.75 * sens))
                        my = int(round(dy * 0.75 * sens))
                        if mx != 0 or my != 0:
                            self._on_cursor_move(mx, my)
            self._last_touch_active = True
            self._last_touch_x = t0.x
            self._last_touch_y = t0.y
        else:
            self._last_touch_active = False
            self._touch_scroll_accum = 0.0
