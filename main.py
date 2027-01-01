from __future__ import annotations

import json
import queue
import sys
import threading
from typing import Any

from src import platform as os_control
from src.adapters.base import AgentState, STATE_LABELS, STATE_RGB
from src.config_store import ConfigStore, is_autostart_enabled, set_autostart
from src.dualsense_bt import DualSenseBluetooth, DualSenseState
from src.input_mapper import InputMapper
from src.status_aggregator import StatusAggregator
from src.ui.settings_window import (
    open_settings_window,
    run_cheatsheet_blocking,
    run_settings_blocking,
    toggle_cheatsheet_window,
)
from src.ui.tray import TrayController


class GamepadAgentApp:
    def __init__(self) -> None:
        self.store = ConfigStore()
        self._cfg: dict[str, Any] = self.store.get()
        self._cfg_lock = threading.RLock()
        self.store.subscribe(self._on_config_reloaded)

        self._last_rgb: tuple[int, int, int] = STATE_RGB[AgentState.IDLE]
        self._last_player_led: int = 0
        self._stop_wake_listener: Any = None
        self._action_queue: queue.Queue[str | None] = queue.Queue(maxsize=32)
        self._action_worker = threading.Thread(target=self._action_loop, name="ActionWorker", daemon=True)

        self.ds = DualSenseBluetooth(
            on_state=self._on_gamepad_state,
            on_connection_change=self._on_bt_connection_change,
        )
        self.aggregator = StatusAggregator(
            get_config=self._get_cfg,
            on_feedback=self._on_aggregator_feedback,
            on_state_alert=self._on_state_alert,
        )
        self.mapper = InputMapper(
            get_bindings=lambda: self.store.get_effective_bindings(self.aggregator.active_agent_id),
            get_hardware_cfg=lambda: self._get_cfg().get("hardware", {}),
            on_action=self._on_action,
            on_scroll=self._on_scroll,
            on_cursor_move=os_control.move_mouse_rel,
            on_node_jump=self._on_node_jump,
            on_lock_changed=self._on_lock_changed,
        )
        self.tray = TrayController(
            get_status_text=self._format_status_menu,
            is_locked=lambda: self.mapper.locked,
            is_autostart=is_autostart_enabled,
            on_open_settings=self._open_settings,
            on_open_cheatsheet=lambda: toggle_cheatsheet_window(self.store, self.aggregator.active_agent_id),
            on_toggle_lock=lambda: self.mapper.set_locked(not self.mapper.locked),
            on_toggle_autostart=self._toggle_autostart,
            on_quit=self.shutdown,
            needs_permission=(lambda: not os_control.check_permissions(prompt=False)) if os_control.IS_MACOS else None,
            on_open_accessibility=os_control.open_accessibility_settings if os_control.IS_MACOS else None,
        )

    def _get_cfg(self) -> dict[str, Any]:
        with self._cfg_lock:
            return self._cfg

    def _on_config_reloaded(self, new_cfg: dict[str, Any]) -> None:
        with self._cfg_lock:
            self._cfg = new_cfg
        self.aggregator.reload_adapters()
        bri = float(new_cfg.get("hardware", {}).get("led_brightness", 0.65))
        self.ds.set_feedback(brightness=bri)

    def _rumble(self, count: int = 1, duration_ms: int = 85) -> None:
        hw = self._get_cfg().get("hardware", {})
        if not hw.get("vibration_enabled", True):
            return
        strength = float(hw.get("vibration_strength", 0.55))
        self.ds.pulse_rumble(strength=strength, duration_ms=duration_ms, count=count)

    def _on_bt_connection_change(self, connected: bool) -> None:
        if connected:
            bri = float(self._get_cfg().get("hardware", {}).get("led_brightness", 0.65))
            self.ds.set_feedback(
                rgb=self._last_rgb,
                player_led=self._last_player_led,
                mute_led=self.mapper.locked,
                brightness=bri,
            )
            self._rumble(count=1, duration_ms=75)
        self._refresh_tray_visual()

    def _on_gamepad_state(self, state: DualSenseState) -> None:
        self.mapper.process(state)

    def _on_aggregator_feedback(self, rgb: tuple[int, int, int], player_led: int) -> None:
        self._last_rgb = rgb
        self._last_player_led = player_led
        bri = float(self._get_cfg().get("hardware", {}).get("led_brightness", 0.65))
        self.ds.set_feedback(rgb=rgb, player_led=player_led, mute_led=self.mapper.locked, brightness=bri)
        self._refresh_tray_visual()

    def _on_state_alert(self, new_state: AgentState) -> None:
        # PRD 4.2.4: Orange -> gentle double rumble; Green -> double short rumble
        if new_state == AgentState.NEEDS_INPUT:
            self._rumble(count=2, duration_ms=95)
        elif new_state == AgentState.DONE_UNREAD:
            self._rumble(count=2, duration_ms=65)

    def _on_lock_changed(self, locked: bool) -> None:
        self.ds.set_feedback(mute_led=locked)
        self._rumble(count=1, duration_ms=70)
        self._refresh_tray_visual()

    def _on_scroll(self, delta: int) -> None:
        os_control.mouse_wheel(delta)
        self.aggregator.mark_active_viewed()

    def _on_node_jump(self, direction: int) -> None:
        adapter = self.aggregator.get_active_adapter()
        action = "node_jump_up" if direction < 0 else "node_jump_down"
        if adapter:
            adapter.execute(action)
            self.aggregator.mark_active_viewed()
        else:
            os_control.send_hotkey("pgup" if direction < 0 else "pgdn")

    def _on_action(self, action: str) -> None:
        try:
            self._action_queue.put_nowait(action)
        except queue.Full:
            pass

    def _action_loop(self) -> None:
        while True:
            action = self._action_queue.get()
            if action is None:
                return
            try:
                self._dispatch_action(action)
            except Exception:
                pass

    def _dispatch_action(self, action: str) -> None:
        if action == "toggle_lock":
            self.mapper.set_locked(not self.mapper.locked)
            return
        if action in ("prev_agent", "next_agent"):
            direction = -1 if action == "prev_agent" else 1
            self.aggregator.cycle_agent(direction)
            return
        if action == "alt_tab":
            os_control.switch_to_previous_app()
            return
        if action == "open_cheatsheet":
            toggle_cheatsheet_window(self.store, self.aggregator.active_agent_id)
            return
        if action == "mark_viewed":
            self.aggregator.mark_active_viewed()
            return
        if action == "mouse_left":
            os_control.mouse_click("left")
            self.aggregator.mark_active_viewed()
            return
        if action == "mouse_right":
            os_control.mouse_click("right")
            return

        # Quick phrase lookup
        for phrase in self._get_cfg().get("phrases", []):
            if phrase.get("id") == action:
                adapter = self.aggregator.get_active_adapter()
                if adapter:
                    ok = adapter.execute("paste_phrase", phrase)
                else:
                    ok = os_control.paste_text_lossless(
                        str(phrase.get("text", "")), bool(phrase.get("auto_send", True))
                    )
                if ok:
                    self.aggregator.mark_active_viewed()
                return

        adapter = self.aggregator.get_active_adapter()
        if not adapter:
            return
        ok = adapter.execute(action)
        if not ok:
            return
        if action in ("send_message", "clear_input"):
            self._rumble(count=1, duration_ms=65)
            if action == "send_message":
                self.aggregator.mark_active_viewed()
        elif action == "jump_bottom":
            self.aggregator.mark_active_viewed()
        elif action == "stop_current":
            self._rumble(count=2, duration_ms=85)

    def _format_status_menu(self) -> str:
        bt = f"已连 ({self.ds.battery_pct}%)" if self.ds.connected else "等待蓝牙连接"
        lock_s = " [已锁定]" if self.mapper.locked else ""
        st = STATE_LABELS.get(self.aggregator.global_state, "")
        return f"手柄: {bt}{lock_s} | {st}"

    def _refresh_tray_visual(self) -> None:
        self.tray.update_visual(self._last_rgb, self.mapper.locked, self._format_status_menu())

    def _open_settings(self) -> None:
        open_settings_window(
            store=self.store,
            get_status_snapshot=self.aggregator.get_snapshot,
            on_test_rumble=lambda s: self.ds.pulse_rumble(strength=s, duration_ms=90, count=1),
            on_autostart_changed=lambda _en: self._refresh_tray_visual(),
        )

    def _toggle_autostart(self) -> None:
        new_val = not is_autostart_enabled()
        set_autostart(new_val)
        cfg = self.store.get()
        cfg.setdefault("general", {})["autostart"] = new_val
        self.store.update(cfg)

    def _handle_ipc(self, cmd: str) -> str:
        if cmd == "CONFIG_RELOADED":
            new_cfg = self.store.load()
            self._on_config_reloaded(new_cfg)
            self._refresh_tray_visual()
            return "OK"
        if cmd.startswith("TEST_RUMBLE:"):
            try:
                strength = float(cmd.split(":", 1)[1])
            except ValueError:
                strength = 0.55
            self.ds.pulse_rumble(strength=strength, duration_ms=90, count=1)
            return "OK"
        if cmd == "GET_PERM":
            return "1" if os_control.check_permissions(prompt=False) else "0"
        if cmd == "GET_SNAPSHOT":
            snap = self.aggregator.get_snapshot()
            payload = {
                "active_agent_id": snap.get("active_agent_id"),
                "online_ids": list(snap.get("online_ids", set())),
                "states": {k: v.value for k, v in snap.get("states", {}).items()},
            }
            return json.dumps(payload, ensure_ascii=False)
        return ""

    def run(self, open_settings_on_start: bool = False) -> None:
        if os_control.IS_MACOS and not os_control.check_permissions(prompt=False):
            os_control.check_permissions(prompt=True)
        self._action_worker.start()
        self._stop_wake_listener = os_control.start_wake_listener(
            on_wake=self._open_settings,
            on_ipc=self._handle_ipc,
        )
        self.ds.start()
        self.aggregator.start()
        if open_settings_on_start:
            threading.Timer(0.6, self._open_settings).start()
        self.tray.run_blocking()

    def shutdown(self) -> None:
        try:
            self._action_queue.put_nowait(None)
        except Exception:
            pass
        if callable(self._stop_wake_listener):
            try:
                self._stop_wake_listener()
            except Exception:
                pass
            self._stop_wake_listener = None
        self.aggregator.stop()
        self.ds.stop()
        self.tray.stop()


def _run_ui_subprocess_if_requested(argv: list[str]) -> bool:
    if "--ui-cheatsheet" in argv:
        agent_id: str | None = None
        if "--agent" in argv:
            idx = argv.index("--agent")
            if idx + 1 < len(argv):
                agent_id = argv[idx + 1]
        run_cheatsheet_blocking(ConfigStore(), agent_id)
        return True

    if "--ui-settings" in argv:
        store = ConfigStore()

        def _fetch_snapshot() -> dict[str, Any]:
            raw = os_control.send_ipc_command("GET_SNAPSHOT")
            if not raw:
                return {"online_ids": set(), "states": {}}
            try:
                data = json.loads(raw)
                states = {
                    k: AgentState(v)
                    for k, v in data.get("states", {}).items()
                    if v in {s.value for s in AgentState}
                }
                return {
                    "active_agent_id": data.get("active_agent_id"),
                    "online_ids": set(data.get("online_ids", [])),
                    "states": states,
                }
            except Exception:
                return {"online_ids": set(), "states": {}}

        run_settings_blocking(
            store=store,
            get_status_snapshot=_fetch_snapshot,
            on_test_rumble=lambda s: os_control.send_ipc_command(f"TEST_RUMBLE:{s:.2f}"),
            on_autostart_changed=lambda _en: os_control.send_ipc_command("CONFIG_RELOADED"),
            on_saved=lambda: os_control.send_ipc_command("CONFIG_RELOADED"),
        )
        return True

    return False


def main() -> None:
    if _run_ui_subprocess_if_requested(sys.argv):
        return
    open_ui = "--settings" in sys.argv
    lock_handle = os_control.acquire_single_instance()
    if lock_handle is None:
        if open_ui:
            os_control.signal_existing_open_settings()
        return
    app = GamepadAgentApp()
    try:
        app.run(open_settings_on_start=open_ui)
    except KeyboardInterrupt:
        app.shutdown()


if __name__ == "__main__":
    main()
