from __future__ import annotations

import struct
import sys
import threading
import time
import zlib
from dataclasses import dataclass, field
from typing import Callable

import hid

SONY_VID = 0x054C
DUALSENSE_PID = 0x0CE6
BT_HID_SERVICE_HINT = "00001124"

# Player LED bitmasks (left-to-right 1..5 LEDs for intuitive Agent index display)
PLAYER_LED_MASKS = {
    0: 0x00,
    1: 0x01,
    2: 0x03,
    3: 0x07,
    4: 0x0F,
    5: 0x1F,
}


@dataclass(slots=True)
class TouchPoint:
    active: bool = False
    x: int = 0
    y: int = 0


@dataclass(slots=True)
class DualSenseState:
    connected: bool = False
    report_id: int = 0
    lx: float = 0.0  # -1.0 .. 1.0
    ly: float = 0.0  # -1.0 .. 1.0 (up is negative)
    rx: float = 0.0
    ry: float = 0.0
    l2_analog: float = 0.0  # 0.0 .. 1.0
    r2_analog: float = 0.0
    buttons: set[str] = field(default_factory=set)
    touch0: TouchPoint = field(default_factory=TouchPoint)
    touch1: TouchPoint = field(default_factory=TouchPoint)
    battery_pct: int = -1
    charging: bool = False


def _norm_axis(val: int) -> float:
    return (val - 128) / 128.0


def _decode_dpad(nibble: int, btns: set[str]) -> None:
    if nibble in (0, 1, 7):
        btns.add("dpad_up")
    if nibble in (1, 2, 3):
        btns.add("dpad_right")
    if nibble in (3, 4, 5):
        btns.add("dpad_down")
    if nibble in (5, 6, 7):
        btns.add("dpad_left")


def parse_input_report(data: bytes) -> DualSenseState | None:
    if not data:
        return None
    rid = data[0]
    st = DualSenseState(connected=True, report_id=rid)

    if rid == 0x31 and len(data) >= 55:
        # Full Bluetooth report (78 bytes): payload shifted +1 vs USB 0x01
        st.lx = _norm_axis(data[2])
        st.ly = _norm_axis(data[3])
        st.rx = _norm_axis(data[4])
        st.ry = _norm_axis(data[5])
        st.l2_analog = data[6] / 255.0
        st.r2_analog = data[7] / 255.0

        b0, b1, b2 = data[9], data[10], data[11]
        _decode_dpad(b0 & 0x0F, st.buttons)
        if b0 & 0x10:
            st.buttons.add("square")
        if b0 & 0x20:
            st.buttons.add("cross")
        if b0 & 0x40:
            st.buttons.add("circle")
        if b0 & 0x80:
            st.buttons.add("triangle")

        if b1 & 0x01:
            st.buttons.add("l1")
        if b1 & 0x02:
            st.buttons.add("r1")
        if b1 & 0x04:
            st.buttons.add("l2")
        if b1 & 0x08:
            st.buttons.add("r2")
        if b1 & 0x10:
            st.buttons.add("create")
        if b1 & 0x20:
            st.buttons.add("options")
        if b1 & 0x40:
            st.buttons.add("l3")
        if b1 & 0x80:
            st.buttons.add("r3")

        if b2 & 0x01:
            st.buttons.add("ps")
        if b2 & 0x02:
            st.buttons.add("touchpad_click")
        if b2 & 0x04:
            st.buttons.add("mute")

        # Touchpad point 0 & 1
        t0_active = (data[34] & 0x80) == 0
        if t0_active:
            st.touch0 = TouchPoint(
                active=True,
                x=data[35] | ((data[36] & 0x0F) << 8),
                y=((data[36] & 0xF0) >> 4) | (data[37] << 4),
            )
        t1_active = (data[38] & 0x80) == 0
        if t1_active:
            st.touch1 = TouchPoint(
                active=True,
                x=data[39] | ((data[40] & 0x0F) << 8),
                y=((data[40] & 0xF0) >> 4) | (data[41] << 4),
            )

        bat = data[54]
        level = min(10, bat & 0x0F)
        st.battery_pct = min(100, level * 10 + 5 if level < 10 else 100)
        st.charging = ((bat >> 4) & 0x0F) in (1, 2)
        return st

    if rid == 0x01 and len(data) >= 10:
        # Short Bluetooth fallback report before 0x05 feature report switch
        st.lx = _norm_axis(data[1])
        st.ly = _norm_axis(data[2])
        st.rx = _norm_axis(data[3])
        st.ry = _norm_axis(data[4])
        b0, b1, b2 = data[5], data[6], data[7]
        st.l2_analog = data[8] / 255.0
        st.r2_analog = data[9] / 255.0

        _decode_dpad(b0 & 0x0F, st.buttons)
        if b0 & 0x10:
            st.buttons.add("square")
        if b0 & 0x20:
            st.buttons.add("cross")
        if b0 & 0x40:
            st.buttons.add("circle")
        if b0 & 0x80:
            st.buttons.add("triangle")
        if b1 & 0x01:
            st.buttons.add("l1")
        if b1 & 0x02:
            st.buttons.add("r1")
        if b1 & 0x04:
            st.buttons.add("l2")
        if b1 & 0x08:
            st.buttons.add("r2")
        if b1 & 0x10:
            st.buttons.add("create")
        if b1 & 0x20:
            st.buttons.add("options")
        if b1 & 0x40:
            st.buttons.add("l3")
        if b1 & 0x80:
            st.buttons.add("r3")
        if b2 & 0x01:
            st.buttons.add("ps")
        if b2 & 0x02:
            st.buttons.add("touchpad_click")
        return st

    return None


def build_bt_output_report(
    rgb: tuple[int, int, int] = (20, 120, 255),
    player_led_count: int = 0,
    mute_led: bool = False,
    rumble_right: int = 0,
    rumble_left: int = 0,
    brightness: float = 0.65,
    init_lightbar_takeover: bool = False,
) -> bytes:
    """Build 78-byte DualSense Bluetooth Output Report (0x31) per hid-playstation spec."""
    buf = bytearray(78)
    buf[0] = 0x31
    buf[1] = 0x02  # BT output tag
    # common[0] -> buf[2]: valid_flag0 (0x03 = compatible rumble motors)
    buf[2] = 0x03
    # common[1] -> buf[3]: valid_flag1 (0x01=mute_led | 0x04=lightbar | 0x10=player_leds)
    buf[3] = 0x01 | 0x04 | 0x10
    # common[2..3] -> buf[4..5]: right/left rumble motors
    buf[4] = max(0, min(255, int(rumble_right)))
    buf[5] = max(0, min(255, int(rumble_left)))
    # common[8] -> buf[10]: mute button orange LED
    buf[10] = 0x01 if mute_led else 0x00

    # common[38] -> buf[40]: valid_flag2 (0x02 = LIGHTBAR_SETUP_CONTROL_ENABLE)
    # common[39..40] -> buf[41..42]: reserved3[2]
    # common[41] -> buf[43]: lightbar_setup (0x02 = LIGHT_OUT, releases firmware default blue takeover)
    if init_lightbar_takeover:
        buf[40] = 0x02
        buf[43] = 0x02

    # common[42] -> buf[44]: player LED brightness (0x00=high, 0x01=med, 0x02=low)
    buf[44] = 0x00
    # common[43] -> buf[45]: player LEDs (0x20 = instant on without fade)
    mask = PLAYER_LED_MASKS.get(player_led_count, 0x00)
    buf[45] = (0x20 | mask) if mask else 0x00

    # common[44..46] -> buf[46..48]: lightbar RGB
    scale = max(0.05, min(1.0, float(brightness)))
    buf[46] = max(0, min(255, int(rgb[0] * scale)))
    buf[47] = max(0, min(255, int(rgb[1] * scale)))
    buf[48] = max(0, min(255, int(rgb[2] * scale)))

    crc = zlib.crc32(b"\xa2" + bytes(buf[:74])) & 0xFFFFFFFF
    struct.pack_into("<I", buf, 74, crc)
    return bytes(buf)


def find_dualsense_bt_path() -> bytes | None:
    """Find Sony DualSense Bluetooth HID path strictly by VID/PID, ignoring virtual controllers."""
    candidates = hid.enumerate(SONY_VID, DUALSENSE_PID)
    if not candidates:
        return None
    if sys.platform == "darwin":
        # macOS hidapi reports bus_type == 2 (HID_API_BUS_BLUETOOTH) and interface_number == -1
        for info in candidates:
            if info.get("bus_type") == 2 and info.get("usage_page") == 0x0001 and info.get("usage") == 0x0005:
                return info["path"]
        for info in candidates:
            if info.get("bus_type") == 2 or info.get("interface_number") == -1:
                return info["path"]
        return None
    # Prefer Bluetooth HID service path (00001124) with Game Pad usage
    for info in candidates:
        path_str = info["path"].decode("utf-8", errors="ignore").lower()
        if BT_HID_SERVICE_HINT in path_str and info.get("usage_page") == 0x0001 and info.get("usage") == 0x0005:
            return info["path"]
    for info in candidates:
        path_str = info["path"].decode("utf-8", errors="ignore").lower()
        if BT_HID_SERVICE_HINT in path_str:
            return info["path"]
    return None


class DualSenseBluetooth:
    """Lightweight blocking-read Bluetooth HID driver with auto-reconnect and feedback control."""

    def __init__(
        self,
        on_state: Callable[[DualSenseState], None] | None = None,
        on_connection_change: Callable[[bool], None] | None = None,
    ) -> None:
        self._on_state = on_state
        self._on_connection_change = on_connection_change
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._dev_lock = threading.Lock()
        self._dev: hid.device | None = None
        self._connected = False

        # Desired output feedback state (dirty-flagged to avoid redundant HID writes)
        self._rgb: tuple[int, int, int] = (20, 120, 255)
        self._player_led: int = 0
        self._mute_led: bool = False
        self._brightness: float = 0.65
        self._rumble_right: int = 0
        self._rumble_left: int = 0
        self._rumble_until: float = 0.0
        self._pulse_queue: list[tuple[float, int, int]] = []
        self._last_battery_pct: int = -1

    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def battery_pct(self) -> int:
        return self._last_battery_pct

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="DualSenseBT", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=2.0)
        self._close_device()

    def set_feedback(
        self,
        rgb: tuple[int, int, int] | None = None,
        player_led: int | None = None,
        mute_led: bool | None = None,
        brightness: float | None = None,
    ) -> None:
        changed = False
        with self._dev_lock:
            if rgb is not None and rgb != self._rgb:
                self._rgb = rgb
                changed = True
            if player_led is not None and player_led != self._player_led:
                self._player_led = player_led
                changed = True
            if mute_led is not None and mute_led != self._mute_led:
                self._mute_led = mute_led
                changed = True
            if brightness is not None and abs(brightness - self._brightness) > 0.01:
                self._brightness = brightness
                changed = True
        if changed:
            self._write_output_locked()

    def pulse_rumble(self, strength: float = 0.5, duration_ms: int = 85, count: int = 1, gap_ms: int = 80) -> None:
        """Trigger non-blocking short rumble pulse(s)."""
        if not self._connected or strength <= 0:
            return
        amp = max(25, min(255, int(strength * 200)))

        def _worker() -> None:
            for i in range(count):
                if self._stop_event.is_set() or not self._connected:
                    return
                with self._dev_lock:
                    self._rumble_right = amp
                    self._rumble_left = int(amp * 0.45)
                self._write_output_locked()
                time.sleep(duration_ms / 1000.0)
                with self._dev_lock:
                    self._rumble_right = 0
                    self._rumble_left = 0
                self._write_output_locked()
                if i + 1 < count:
                    time.sleep(gap_ms / 1000.0)

        threading.Thread(target=_worker, name="RumblePulse", daemon=True).start()

    def _open_device(self) -> bool:
        path = find_dualsense_bt_path()
        if not path:
            return False
        dev = hid.device()
        try:
            dev.open_path(path)
            dev.set_nonblocking(False)
            # Trigger Bluetooth full report mode (0x31) by reading calibration Feature Report 0x05
            try:
                dev.get_feature_report(0x05, 41)
            except Exception:
                pass
            with self._dev_lock:
                self._dev = dev
                self._connected = True
            # First take over lightbar from firmware default blue, then apply desired RGB & player LEDs
            self._write_output_locked(init_lightbar_takeover=True)
            time.sleep(0.05)
            self._write_output_locked(init_lightbar_takeover=False)
            if self._on_connection_change:
                self._on_connection_change(True)
            return True
        except Exception:
            try:
                dev.close()
            except Exception:
                pass
            return False

    def _close_device(self) -> None:
        was_connected = False
        with self._dev_lock:
            was_connected = self._connected
            self._connected = False
            if self._dev is not None:
                try:
                    self._dev.close()
                except Exception:
                    pass
                self._dev = None
        if was_connected and self._on_connection_change:
            self._on_connection_change(False)

    def _write_output_locked(self, init_lightbar_takeover: bool = False) -> None:
        with self._dev_lock:
            if not self._dev or not self._connected:
                return
            payload = build_bt_output_report(
                rgb=self._rgb,
                player_led_count=self._player_led,
                mute_led=self._mute_led,
                rumble_right=self._rumble_right,
                rumble_left=self._rumble_left,
                brightness=self._brightness,
                init_lightbar_takeover=init_lightbar_takeover,
            )
            try:
                self._dev.write(payload)
            except Exception:
                pass

    def _run_loop(self) -> None:
        empty_timeouts = 0
        last_idle_slice: bytes | None = None
        last_bat_byte: int = -1
        while not self._stop_event.is_set():
            if not self._connected:
                if not self._open_device():
                    self._stop_event.wait(2.0)
                    continue
                empty_timeouts = 0
                last_idle_slice = None

            try:
                dev = self._dev
                if dev is None:
                    self._close_device()
                    continue
                raw = dev.read(78, timeout_ms=250)
                if not raw:
                    empty_timeouts += 1
                    # If silent for >5s while BT might have dropped, verify enumeration
                    if empty_timeouts >= 20:
                        empty_timeouts = 0
                        if not find_dualsense_bt_path():
                            self._close_device()
                    continue
                empty_timeouts = 0
                raw_bytes = bytes(raw)
                # Fast-path zero-allocation skip when controller is completely idle & unchanged
                if raw_bytes[0] == 0x31 and len(raw_bytes) >= 55:
                    # Buttons/dpad idle (b0==0x08, b1==0, b2==0), sticks near center, no touch
                    if (
                        raw_bytes[9] == 0x08
                        and raw_bytes[10] == 0
                        and raw_bytes[11] == 0
                        and (raw_bytes[34] & 0x80) != 0
                        and 122 <= raw_bytes[2] <= 134
                        and 122 <= raw_bytes[3] <= 134
                        and 122 <= raw_bytes[4] <= 134
                        and 122 <= raw_bytes[5] <= 134
                    ):
                        bat = raw_bytes[54]
                        if bat != last_bat_byte:
                            last_bat_byte = bat
                            lvl = min(10, bat & 0x0F)
                            self._last_battery_pct = min(100, lvl * 10 + 5 if lvl < 10 else 100)
                        idle_sig = raw_bytes[9:12]
                        if last_idle_slice == idle_sig:
                            continue
                        last_idle_slice = idle_sig
                    else:
                        last_idle_slice = None

                state = parse_input_report(raw_bytes)
                if state:
                    if state.battery_pct >= 0:
                        self._last_battery_pct = state.battery_pct
                    if state.report_id == 0x01:
                        # Retry full report switch once if controller reverted to 0x01
                        try:
                            dev.get_feature_report(0x05, 41)
                        except Exception:
                            pass
                    if self._on_state:
                        self._on_state(state)
            except Exception:
                self._close_device()
                self._stop_event.wait(1.5)
