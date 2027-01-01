from __future__ import annotations

import ctypes
import fcntl
import os
import plistlib
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import Quartz
from AppKit import (
    NSApplicationActivateIgnoringOtherApps,
    NSPasteboard,
    NSPasteboardTypeString,
    NSRunningApplication,
    NSScreen,
    NSWorkspace,
)

# macOS LaunchAgent identifier & paths
LAUNCH_AGENT_LABEL = "com.yiqianjiu.dualsense-agent-controller"
LAUNCH_AGENT_PLIST = Path.home() / "Library" / "LaunchAgents" / f"{LAUNCH_AGENT_LABEL}.plist"
_UID = os.getuid()
_LOCK_PATH = Path(f"/tmp/dualsense-agent-controller-{_UID}.lock")
_SOCK_PATH = Path(f"/tmp/dualsense-agent-controller-{_UID}.sock")

# macOS Virtual Keycodes (Carbon/HIToolbox Events.h)
KEYCODE_MAP: dict[str, int] = {
    "a": 0x00,
    "s": 0x01,
    "d": 0x02,
    "f": 0x03,
    "h": 0x04,
    "g": 0x05,
    "z": 0x06,
    "x": 0x07,
    "c": 0x08,
    "v": 0x09,
    "b": 0x0B,
    "q": 0x0C,
    "w": 0x0D,
    "e": 0x0E,
    "r": 0x0F,
    "y": 0x10,
    "t": 0x11,
    "1": 0x12,
    "2": 0x13,
    "3": 0x14,
    "4": 0x15,
    "6": 0x16,
    "5": 0x17,
    "9": 0x19,
    "7": 0x1A,
    "8": 0x1C,
    "0": 0x1D,
    "oem_6": 0x1E,  # ]
    "o": 0x1F,
    "u": 0x20,
    "oem_4": 0x21,  # [
    "i": 0x22,
    "p": 0x23,
    "enter": 0x24,
    "return": 0x24,
    "l": 0x25,
    "j": 0x26,
    "k": 0x28,
    "oem_comma": 0x2B,
    "oem_2": 0x2C,  # /
    "n": 0x2D,
    "m": 0x2E,
    "oem_period": 0x2F,
    "tab": 0x30,
    "space": 0x31,
    "backspace": 0x33,
    "esc": 0x35,
    "cmd": 0x37,
    "command": 0x37,
    "meta": 0x37,
    "win": 0x37,
    "shift": 0x38,
    "alt": 0x3A,
    "option": 0x3A,
    "ctrl": 0x3B,
    "control": 0x3B,
    "f5": 0x60,
    "f6": 0x61,
    "f7": 0x62,
    "f3": 0x63,
    "f8": 0x64,
    "f9": 0x65,
    "f11": 0x67,
    "f10": 0x6D,
    "f12": 0x6F,
    "home": 0x73,
    "pgup": 0x74,
    "delete": 0x75,
    "f4": 0x76,
    "end": 0x77,
    "f2": 0x78,
    "pgdn": 0x79,
    "f1": 0x7A,
    "left": 0x7B,
    "right": 0x7C,
    "down": 0x7D,
    "up": 0x7E,
}

MODIFIER_FLAGS: dict[str, int] = {
    "cmd": Quartz.kCGEventFlagMaskCommand,
    "command": Quartz.kCGEventFlagMaskCommand,
    "meta": Quartz.kCGEventFlagMaskCommand,
    "win": Quartz.kCGEventFlagMaskCommand,
    "ctrl": Quartz.kCGEventFlagMaskControl,
    "control": Quartz.kCGEventFlagMaskControl,
    "alt": Quartz.kCGEventFlagMaskAlternate,
    "option": Quartz.kCGEventFlagMaskAlternate,
    "shift": Quartz.kCGEventFlagMaskShift,
}

_WIN_CACHE_LOCK = threading.Lock()
_WIN_META_CACHE: dict[int, tuple[int, str, str, tuple[int, int, int, int]]] = {}
_SAVED_RESTORE_BOUNDS: dict[int, tuple[int, int, int, int]] = {}
_CUR_FG_PID: int = 0
_PREV_FG_PID: int = 0
_SELF_PID: int = os.getpid()


@dataclass(slots=True)
class WindowInfo:
    hwnd: int
    process_name: str
    title: str
    pid: int = 0


def _refresh_window_table(include_offscreen: bool = False) -> list[WindowInfo]:
    opts = Quartz.kCGWindowListExcludeDesktopElements
    if include_offscreen:
        opts |= Quartz.kCGWindowListOptionAll
    else:
        opts |= Quartz.kCGWindowListOptionOnScreenOnly

    raw_list = Quartz.CGWindowListCopyWindowInfo(opts, Quartz.kCGNullWindowID) or []
    results: list[WindowInfo] = []
    cache_update: dict[int, tuple[int, str, str, tuple[int, int, int, int]]] = {}

    for w in raw_list:
        if w.get("kCGWindowLayer", 0) != 0:
            continue
        bounds = w.get("kCGWindowBounds") or {}
        width = int(bounds.get("Width", 0))
        height = int(bounds.get("Height", 0))
        if width < 200 or height < 120:
            continue
        wid = int(w.get("kCGWindowNumber", 0))
        pid = int(w.get("kCGWindowOwnerPID", 0))
        owner = str(w.get("kCGWindowOwnerName", "") or "")
        title = str(w.get("kCGWindowName", "") or "")
        if not owner:
            continue
        # Fallback to owner name when Screen Recording permission hides window titles
        display_title = title if title.strip() else owner
        x = int(bounds.get("X", 0))
        y = int(bounds.get("Y", 0))
        rect = (x, y, x + width, y + height)
        cache_update[wid] = (pid, owner, display_title, rect)
        results.append(WindowInfo(hwnd=wid, process_name=owner, title=display_title, pid=pid))

    with _WIN_CACHE_LOCK:
        _WIN_META_CACHE.update(cache_update)
    return results


def list_visible_windows() -> list[WindowInfo]:
    return _refresh_window_table(include_offscreen=False)


def get_window_title(hwnd: int) -> str:
    # Fast path: query single window metadata via CGWindowListCopyWindowInfo
    raw = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionIncludingWindow, int(hwnd))
    if raw:
        w = raw[0]
        title = str(w.get("kCGWindowName", "") or "")
        if title.strip():
            return title
        return str(w.get("kCGWindowOwnerName", "") or "")
    with _WIN_CACHE_LOCK:
        meta = _WIN_META_CACHE.get(int(hwnd))
        if meta:
            return meta[2]
    return ""


def get_foreground_window_info() -> WindowInfo | None:
    global _CUR_FG_PID, _PREV_FG_PID
    front = NSWorkspace.sharedWorkspace().frontmostApplication()
    if front is None:
        return None
    pid = int(front.processIdentifier())
    owner = str(front.localizedName() or "")
    if pid > 0 and pid != _SELF_PID and pid != _CUR_FG_PID:
        if _CUR_FG_PID > 0:
            _PREV_FG_PID = _CUR_FG_PID
        _CUR_FG_PID = pid
    # Find frontmost on-screen layer-0 window belonging to this PID
    wins = _refresh_window_table(include_offscreen=False)
    for w in wins:
        if w.pid == pid:
            return w
    return WindowInfo(hwnd=pid, process_name=owner, title=owner, pid=pid)


def get_window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    raw = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionIncludingWindow, int(hwnd))
    if raw:
        b = raw[0].get("kCGWindowBounds") or {}
        w = int(b.get("Width", 0))
        h = int(b.get("Height", 0))
        if w > 0 and h > 0:
            x = int(b.get("X", 0))
            y = int(b.get("Y", 0))
            return (x, y, x + w, y + h)
    with _WIN_CACHE_LOCK:
        meta = _WIN_META_CACHE.get(int(hwnd))
        if meta:
            return meta[3]
    return None


def _pid_for_hwnd(hwnd: int) -> int:
    with _WIN_CACHE_LOCK:
        meta = _WIN_META_CACHE.get(int(hwnd))
        if meta:
            return meta[0]
    raw = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionIncludingWindow, int(hwnd))
    if raw:
        return int(raw[0].get("kCGWindowOwnerPID", 0))
    return int(hwnd)


def _focus_pid(pid: int) -> bool:
    """Reliably bring a macOS application process to the foreground (macOS 14+ compatible)."""
    global _CUR_FG_PID, _PREV_FG_PID
    if pid <= 0:
        return False
    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    if app is None:
        return False
    if app.isHidden():
        app.unhide()

    # Primary: System Events frontmost (bypasses macOS 14+ background activateWithOptions restrictions)
    ok = False
    try:
        script = f'tell application "System Events" to set frontmost of first process whose unix id is {pid} to true'
        res = subprocess.run(["osascript", "-e", script], capture_output=True, timeout=2.0)
        ok = res.returncode == 0
    except Exception:
        ok = False

    # Fallback: launch/activate by bundle ID or NSRunningApplication
    if not ok:
        bundle_id = app.bundleIdentifier()
        if bundle_id:
            try:
                res = subprocess.run(["open", "-b", str(bundle_id)], capture_output=True, timeout=2.0)
                ok = res.returncode == 0
            except Exception:
                pass
    if not ok:
        ok = bool(app.activateWithOptions_(NSApplicationActivateIgnoringOtherApps))

    if ok and pid != _SELF_PID and pid != _CUR_FG_PID:
        if _CUR_FG_PID > 0:
            _PREV_FG_PID = _CUR_FG_PID
        _CUR_FG_PID = pid
    return ok


def focus_window(hwnd: int) -> bool:
    """Bring the application owning hwnd to the foreground cleanly."""
    pid = _pid_for_hwnd(hwnd)
    return _focus_pid(pid)


def switch_to_previous_app() -> bool:
    """Instant Alt+Tab / Cmd+Tab style toggle back to the previously active application."""
    fg = get_foreground_window_info()
    cur_pid = fg.pid if fg else _CUR_FG_PID

    # 1. Try tracked previous foreground PID if still running
    if _PREV_FG_PID > 0 and _PREV_FG_PID != cur_pid and _PREV_FG_PID != _SELF_PID:
        if NSRunningApplication.runningApplicationWithProcessIdentifier_(_PREV_FG_PID) is not None:
            return _focus_pid(_PREV_FG_PID)

    # 2. Fallback: pick the next window behind the current app in real-time WindowServer z-order
    for w in list_visible_windows():
        if w.pid > 0 and w.pid != cur_pid and w.pid != _SELF_PID:
            return _focus_pid(w.pid)
    return False


def _visible_frame_quartz_for_rect(rect: tuple[int, int, int, int]) -> tuple[int, int, int, int] | None:
    """Return Quartz (x, y, w, h) visible frame of the monitor containing rect's center."""
    screens = NSScreen.screens()
    if not screens:
        return None
    primary_h = float(screens[0].frame().size.height)
    cx = (rect[0] + rect[2]) * 0.5
    cy = (rect[1] + rect[3]) * 0.5

    chosen = screens[0]
    for s in screens:
        sf = s.frame()
        sx = float(sf.origin.x)
        sy = primary_h - float(sf.origin.y + sf.size.height)
        sw = float(sf.size.width)
        sh = float(sf.size.height)
        if sx <= cx <= sx + sw and sy <= cy <= sy + sh:
            chosen = s
            break

    vf = chosen.visibleFrame()
    vx = int(round(float(vf.origin.x)))
    vw = int(round(float(vf.size.width)))
    vh = int(round(float(vf.size.height)))
    vy = int(round(primary_h - float(vf.origin.y + vf.size.height)))
    return vx, vy, vw, vh


def toggle_window_maximize(hwnd: int | None = None) -> bool:
    """Toggle foreground (or target) window between full visible screen frame and restored frame."""
    fg = get_foreground_window_info()
    target_hwnd = hwnd or (fg.hwnd if fg else 0)
    if not target_hwnd:
        return False
    pid = _pid_for_hwnd(target_hwnd)
    rect = get_window_rect(target_hwnd)
    if not rect:
        return False
    vframe = _visible_frame_quartz_for_rect(rect)
    if not vframe:
        return False

    sx, sy, sw, sh = vframe
    cur_x, cur_y, cur_r, cur_b = rect
    cur_w, cur_h = cur_r - cur_x, cur_b - cur_y
    is_max = abs(cur_w - sw) <= 60 and abs(cur_h - sh) <= 80

    if is_max:
        if pid in _SAVED_RESTORE_BOUNDS:
            nx, ny, nw, nh = _SAVED_RESTORE_BOUNDS.pop(pid)
        else:
            # Window started already maximized: restore to a comfortable centered 78%x82% size on this monitor
            nw = max(800, int(sw * 0.78))
            nh = max(600, int(sh * 0.82))
            nx = sx + (sw - nw) // 2
            ny = sy + (sh - nh) // 2
    else:
        _SAVED_RESTORE_BOUNDS[pid] = (cur_x, cur_y, cur_w, cur_h)
        nx, ny, nw, nh = sx, sy, sw, sh

    script = (
        f'tell application "System Events"\n'
        f'  set p to first process whose unix id is {pid}\n'
        f'  tell window 1 of p\n'
        f'    set position to {{{nx}, {ny}}}\n'
        f'    set size to {{{nw}, {nh}}}\n'
        f'  end tell\n'
        f'end tell'
    )
    try:
        res = subprocess.run(["osascript", "-e", script], capture_output=True, timeout=2.5)
        return res.returncode == 0
    except Exception:
        return False


def send_hotkey(*keys: str) -> None:
    """Send single key or modifier+key combination via Quartz CGEvent."""
    lowered = [k.lower() for k in keys if k]
    if not lowered:
        return

    flags = 0
    main_keys: list[str] = []
    for k in lowered:
        if k in MODIFIER_FLAGS:
            flags |= MODIFIER_FLAGS[k]
        elif k in KEYCODE_MAP:
            main_keys.append(k)

    # Pure modifier tap (rare)
    if not main_keys:
        code = KEYCODE_MAP.get(lowered[-1])
        if code is None:
            return
        ev_down = Quartz.CGEventCreateKeyboardEvent(None, code, True)
        ev_up = Quartz.CGEventCreateKeyboardEvent(None, code, False)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev_down)
        time.sleep(0.01)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev_up)
        return

    main_code = KEYCODE_MAP[main_keys[-1]]
    ev_down = Quartz.CGEventCreateKeyboardEvent(None, main_code, True)
    ev_up = Quartz.CGEventCreateKeyboardEvent(None, main_code, False)
    Quartz.CGEventSetFlags(ev_down, flags)
    Quartz.CGEventSetFlags(ev_up, flags)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev_down)
    time.sleep(0.025)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev_up)


def get_cursor_pos() -> tuple[int, int]:
    ev = Quartz.CGEventCreate(None)
    loc = Quartz.CGEventGetLocation(ev)
    return int(round(loc.x)), int(round(loc.y))


def _clamp_cursor(x: float, y: float) -> tuple[float, float]:
    min_x, min_y = 0.0, 0.0
    max_x, max_y = 1440.0, 900.0
    try:
        screens = NSScreen.screens()
        if screens:
            xs = [s.frame().origin.x for s in screens]
            xe = [s.frame().origin.x + s.frame().size.width for s in screens]
            ys = [s.frame().origin.y for s in screens]
            ye = [s.frame().origin.y + s.frame().size.height for s in screens]
            min_x, max_x = min(xs), max(xe) - 1.0
            min_y, max_y = min(ys), max(ye) - 1.0
    except Exception:
        pass
    return max(min_x, min(max_x, x)), max(min_y, min(max_y, y))


def _move_cursor_abs(x: float, y: float) -> None:
    cx, cy = _clamp_cursor(x, y)
    ev = Quartz.CGEventCreateMouseEvent(
        None,
        Quartz.kCGEventMouseMoved,
        (cx, cy),
        Quartz.kCGMouseButtonLeft,
    )
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)


def move_mouse_rel(dx: int, dy: int) -> None:
    if dx == 0 and dy == 0:
        return
    cx, cy = get_cursor_pos()
    _move_cursor_abs(cx + dx, cy + dy)


def mouse_click(button: str = "left") -> None:
    x, y = get_cursor_pos()
    if button == "right":
        down_t, up_t, btn = Quartz.kCGEventRightMouseDown, Quartz.kCGEventRightMouseUp, Quartz.kCGMouseButtonRight
    else:
        down_t, up_t, btn = Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp, Quartz.kCGMouseButtonLeft
    ev_down = Quartz.CGEventCreateMouseEvent(None, down_t, (x, y), btn)
    ev_up = Quartz.CGEventCreateMouseEvent(None, up_t, (x, y), btn)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev_down)
    time.sleep(0.015)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev_up)


def mouse_wheel(delta: int) -> None:
    """Scroll vertically; positive delta scrolls up, negative scrolls down (matching Win32)."""
    if delta == 0:
        return
    # Windows sends ~28..168 per tick; scale to smooth pixel scroll on macOS
    pixels = int(round(delta * 0.45))
    if pixels == 0:
        pixels = 1 if delta > 0 else -1
    ev = Quartz.CGEventCreateScrollWheelEvent(None, Quartz.kCGScrollEventUnitPixel, 1, pixels)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)


def click_screen_pos(x: int, y: int, button: str = "left") -> bool:
    _move_cursor_abs(float(x), float(y))
    time.sleep(0.025)
    mouse_click(button)
    return True


def click_window_relative(hwnd: int, rx: float, ry: float, button: str = "left") -> bool:
    rect = get_window_rect(hwnd)
    if not rect:
        return False
    left, top, right, bottom = rect
    w = max(1, right - left)
    h = max(1, bottom - top)
    x = int(left + w * max(0.0, min(1.0, float(rx))))
    y = int(top + h * max(0.0, min(1.0, float(ry))))
    return click_screen_pos(x, y, button)


def scroll_window_step(hwnd: int, delta: int) -> bool:
    rect = get_window_rect(hwnd)
    if not rect:
        return False
    old_x, old_y = get_cursor_pos()
    left, top, right, bottom = rect
    tx = int(left + (right - left) * 0.55)
    ty = int(top + (bottom - top) * 0.45)
    _move_cursor_abs(float(tx), float(ty))
    time.sleep(0.015)
    mouse_wheel(delta)
    time.sleep(0.015)
    _move_cursor_abs(float(old_x), float(old_y))
    return True


def scroll_window_to_bottom(hwnd: int) -> bool:
    rect = get_window_rect(hwnd)
    if not rect:
        return False
    old_x, old_y = get_cursor_pos()
    left, top, right, bottom = rect
    tx = int(left + (right - left) * 0.55)
    ty = int(top + (bottom - top) * 0.45)
    _move_cursor_abs(float(tx), float(ty))
    time.sleep(0.02)
    for _ in range(5):
        mouse_wheel(-2400)
        time.sleep(0.025)
    _move_cursor_abs(float(old_x), float(old_y))
    return True


def _get_clipboard_text() -> str | None:
    try:
        pb = NSPasteboard.generalPasteboard()
        val = pb.stringForType_(NSPasteboardTypeString)
        return str(val) if val is not None else None
    except Exception:
        try:
            res = subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=1.5)
            return res.stdout if res.returncode == 0 else None
        except Exception:
            return None


def _set_clipboard_text(text: str) -> bool:
    try:
        pb = NSPasteboard.generalPasteboard()
        pb.clearContents()
        return bool(pb.setString_forType_(text, NSPasteboardTypeString))
    except Exception:
        try:
            res = subprocess.run(["pbcopy"], input=text, text=True, timeout=1.5)
            return res.returncode == 0
        except Exception:
            return False


def paste_text_lossless(text: str, auto_send: bool = True) -> bool:
    """Inject UTF-8/Chinese text via NSPasteboard + Cmd+V without losing previous clipboard text."""
    backup = _get_clipboard_text()
    if not _set_clipboard_text(text):
        return False
    time.sleep(0.035)
    send_hotkey("cmd", "v")
    time.sleep(0.09)
    if auto_send:
        send_hotkey("enter")
    if backup is not None:
        time.sleep(0.08)
        _set_clipboard_text(backup)
    return True


def _app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent.parent


def set_autostart(enabled: bool) -> bool:
    """Create or remove ~/Library/LaunchAgents plist for login autostart."""
    try:
        if enabled:
            LAUNCH_AGENT_PLIST.parent.mkdir(parents=True, exist_ok=True)
            if getattr(sys, "frozen", False):
                prog_args = [str(Path(sys.executable).resolve())]
            else:
                prog_args = [str(Path(sys.executable).resolve()), str(_app_dir() / "main.py")]
            plist_data = {
                "Label": LAUNCH_AGENT_LABEL,
                "ProgramArguments": prog_args,
                "WorkingDirectory": str(_app_dir()),
                "RunAtLoad": True,
                "KeepAlive": False,
                "ProcessType": "Interactive",
            }
            with LAUNCH_AGENT_PLIST.open("wb") as f:
                plistlib.dump(plist_data, f)
        else:
            if LAUNCH_AGENT_PLIST.exists():
                LAUNCH_AGENT_PLIST.unlink()
        return True
    except Exception:
        return False


def is_autostart_enabled() -> bool:
    return LAUNCH_AGENT_PLIST.exists()


def acquire_single_instance() -> Any | None:
    """Acquire non-blocking flock so only one controller daemon runs per user."""
    try:
        fd = os.open(str(_LOCK_PATH), os.O_CREAT | os.O_RDWR, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        os.ftruncate(fd, 0)
        os.write(fd, str(os.getpid()).encode("ascii"))
        return fd
    except OSError:
        return None


def send_ipc_command(cmd: str, timeout: float = 1.0) -> str:
    if not _SOCK_PATH.exists():
        return ""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            s.connect(str(_SOCK_PATH))
            s.sendall(cmd.encode("utf-8"))
            s.shutdown(socket.SHUT_WR)
            chunks: list[bytes] = []
            while True:
                buf = s.recv(4096)
                if not buf:
                    break
                chunks.append(buf)
            return b"".join(chunks).decode("utf-8", errors="ignore")
    except Exception:
        return ""


def signal_existing_open_settings() -> None:
    send_ipc_command("OPEN_SETTINGS")


def start_wake_listener(
    on_wake: Callable[[], None],
    on_ipc: Callable[[str], str] | None = None,
) -> Callable[[], None]:
    stop_event = threading.Event()
    try:
        if _SOCK_PATH.exists():
            _SOCK_PATH.unlink()
    except OSError:
        pass

    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(_SOCK_PATH))
    srv.listen(8)
    srv.settimeout(1.0)

    def _listen() -> None:
        while not stop_event.is_set():
            try:
                conn, _ = srv.accept()
                with conn:
                    raw = conn.recv(4096).decode("utf-8", errors="ignore").strip()
                    if not raw:
                        continue
                    if raw == "OPEN_SETTINGS":
                        on_wake()
                        conn.sendall(b"OK")
                    elif on_ipc is not None:
                        resp = on_ipc(raw) or ""
                        if resp:
                            conn.sendall(resp.encode("utf-8"))
            except socket.timeout:
                continue
            except OSError:
                break

    threading.Thread(target=_listen, name="WakeListener", daemon=True).start()

    def _stop() -> None:
        stop_event.set()
        try:
            srv.close()
        except Exception:
            pass
        try:
            if _SOCK_PATH.exists():
                _SOCK_PATH.unlink()
        except OSError:
            pass

    return _stop


def check_permissions(prompt: bool = False) -> bool:
    """Check macOS Accessibility trust; optionally trigger system prompt."""
    try:
        app_svc = ctypes.cdll.LoadLibrary(
            "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices"
        )
        if not prompt:
            app_svc.AXIsProcessTrusted.restype = ctypes.c_bool
            return bool(app_svc.AXIsProcessTrusted())

        # Trigger macOS native Accessibility permission dialog via AXIsProcessTrustedWithOptions
        cf = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        cf.CFDictionaryCreate.restype = ctypes.c_void_p
        cf.CFDictionaryCreate.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.c_long,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        app_svc.AXIsProcessTrustedWithOptions.restype = ctypes.c_bool
        app_svc.AXIsProcessTrustedWithOptions.argtypes = [ctypes.c_void_p]

        key_ptr = ctypes.c_void_p.in_dll(app_svc, "kAXTrustedCheckOptionPrompt")
        val_ptr = ctypes.c_void_p.in_dll(cf, "kCFBooleanTrue")
        keys = (ctypes.c_void_p * 1)(key_ptr.value)
        vals = (ctypes.c_void_p * 1)(val_ptr.value)
        opts = cf.CFDictionaryCreate(None, keys, vals, 1, None, None)
        try:
            return bool(app_svc.AXIsProcessTrustedWithOptions(opts))
        finally:
            if opts:
                cf.CFRelease(opts)
    except Exception:
        return True


def open_accessibility_settings() -> None:
    try:
        subprocess.Popen(
            ["open", "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"]
        )
    except Exception:
        pass
