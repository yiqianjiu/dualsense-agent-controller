from __future__ import annotations

import ctypes
import sys
import threading
import time
import winreg
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# Enable Per-Monitor V2 DPI awareness so GetWindowRect, GetCursorPos, SetCursorPos, and ImageGrab
# all share exact physical pixel coordinates across scaled & multi-monitor setups.
try:
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
    except Exception:
        pass

# Constants
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_WHEEL = 0x0800
SW_MAXIMIZE = 3
SW_RESTORE = 9
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAME = "GamepadAgentController"
MUTEX_NAME = "Global\\GamepadAgentControllerSingleInstanceMutex"
WAKE_EVENT_NAME = "Global\\GamepadAgentOpenSettingsEvent"
EVENT_MODIFY_STATE = 0x0002
WAIT_OBJECT_0 = 0x00000000

VK_MAP: dict[str, int] = {
    "backspace": 0x08,
    "tab": 0x09,
    "enter": 0x0D,
    "shift": 0x10,
    "ctrl": 0x11,
    "alt": 0x12,
    "esc": 0x1B,
    "space": 0x20,
    "pgup": 0x21,
    "pgdn": 0x22,
    "end": 0x23,
    "home": 0x24,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "delete": 0x2E,
    "win": 0x5B,
    "cmd": 0x11,
    "f1": 0x70,
    "f2": 0x71,
    "f3": 0x72,
    "f4": 0x73,
    "f5": 0x74,
    "f6": 0x75,
    "f7": 0x76,
    "f8": 0x77,
    "f9": 0x78,
    "f10": 0x79,
    "f11": 0x7A,
    "f12": 0x7B,
    "oem_4": 0xDB,  # [
    "oem_6": 0xDD,  # ]
    "oem_2": 0xBF,  # /
    "oem_period": 0xBE,
    "oem_comma": 0xBC,
}
for _c in "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ":
    VK_MAP[_c.lower()] = ord(_c)

ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUT_UNION)]


user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
user32.SendInput.restype = wintypes.UINT
kernel32.GlobalAlloc.argtypes = (wintypes.UINT, ctypes.c_size_t)
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalLock.argtypes = (wintypes.HGLOBAL,)
kernel32.GlobalLock.restype = wintypes.LPVOID
kernel32.GlobalUnlock.argtypes = (wintypes.HGLOBAL,)
kernel32.GlobalUnlock.restype = wintypes.BOOL
user32.GetClipboardData.argtypes = (wintypes.UINT,)
user32.GetClipboardData.restype = wintypes.HANDLE
user32.SetClipboardData.argtypes = (wintypes.UINT, wintypes.HANDLE)
user32.SetClipboardData.restype = wintypes.HANDLE


@dataclass(slots=True)
class WindowInfo:
    hwnd: int
    process_name: str
    title: str
    pid: int = 0


def _get_process_name_by_hwnd(hwnd: int) -> str:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return ""
    hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not hproc:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(512)
        size = wintypes.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(size)):
            return Path(buf.value).name
        return ""
    finally:
        kernel32.CloseHandle(hproc)


def get_window_title(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def get_foreground_window_info() -> WindowInfo | None:
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    return WindowInfo(
        hwnd=hwnd,
        process_name=_get_process_name_by_hwnd(hwnd),
        title=get_window_title(hwnd),
    )


def list_visible_windows() -> list[WindowInfo]:
    results: list[WindowInfo] = []
    EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _cb(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        title = get_window_title(hwnd)
        if not title.strip():
            return True
        rc = wintypes.RECT()
        if user32.GetWindowRect(hwnd, ctypes.byref(rc)):
            if (rc.right - rc.left) < 200 or (rc.bottom - rc.top) < 120:
                return True
        proc = _get_process_name_by_hwnd(hwnd)
        if proc:
            results.append(WindowInfo(hwnd=hwnd, process_name=proc, title=title))
        return True

    user32.EnumWindows(EnumWindowsProc(_cb), 0)
    return results


def switch_to_previous_app() -> bool:
    send_hotkey("alt", "tab")
    return True


def toggle_window_maximize(hwnd: int | None = None) -> bool:
    """Toggle foreground (or given) window between maximized and restored states."""
    target = hwnd or user32.GetForegroundWindow()
    if not target or not user32.IsWindow(target):
        return False
    cmd = SW_RESTORE if user32.IsZoomed(target) else SW_MAXIMIZE
    return bool(user32.ShowWindow(target, cmd))


def focus_window(hwnd: int) -> bool:
    """Reliably restore and bring a desktop window to the foreground."""
    if not hwnd or not user32.IsWindow(hwnd):
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    fg = user32.GetForegroundWindow()
    if fg == hwnd:
        return True

    cur_tid = kernel32.GetCurrentThreadId()
    fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    tgt_tid = user32.GetWindowThreadProcessId(hwnd, None)

    attached_fg = False
    attached_tgt = False
    try:
        if fg_tid and fg_tid != cur_tid:
            attached_fg = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
        if tgt_tid and tgt_tid != cur_tid:
            attached_tgt = bool(user32.AttachThreadInput(cur_tid, tgt_tid, True))
        user32.BringWindowToTop(hwnd)
        ok = bool(user32.SetForegroundWindow(hwnd))
        if not ok:
            send_hotkey("alt")
            ok = bool(user32.SetForegroundWindow(hwnd))
        return ok
    finally:
        if attached_tgt:
            user32.AttachThreadInput(cur_tid, tgt_tid, False)
        if attached_fg:
            user32.AttachThreadInput(cur_tid, fg_tid, False)


def _send_inputs(items: list[INPUT]) -> None:
    if not items:
        return
    arr = (INPUT * len(items))(*items)
    user32.SendInput(len(items), arr, ctypes.sizeof(INPUT))


_EXTENDED_VKS = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2E, 0x5B}


def _make_key_input(vk: int, keyup: bool = False) -> INPUT:
    scan = user32.MapVirtualKeyW(vk, 0)
    flags = KEYEVENTF_EXTENDEDKEY if vk in _EXTENDED_VKS else 0
    if keyup:
        flags |= KEYEVENTF_KEYUP
    return INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags))


def send_hotkey(*keys: str) -> None:
    vks = [VK_MAP[k.lower()] for k in keys if k.lower() in VK_MAP]
    if not vks:
        return
    if len(vks) == 1:
        _send_inputs([_make_key_input(vks[0], False), _make_key_input(vks[0], True)])
        return
    mods, main_vk = vks[:-1], vks[-1]
    _send_inputs([_make_key_input(vk, False) for vk in mods])
    time.sleep(0.012)
    _send_inputs([_make_key_input(main_vk, False)])
    time.sleep(0.012)
    _send_inputs([_make_key_input(main_vk, True)] + [_make_key_input(vk, True) for vk in reversed(mods)])


def click_screen_pos(x: int, y: int, button: str = "left") -> bool:
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.025)
    mouse_click(button)
    return True


def scroll_window_step(hwnd: int, delta: int) -> bool:
    """Scroll the main conversation pane by a fixed step delta and restore cursor."""
    rect = get_window_rect(hwnd)
    if not rect:
        return False
    old_x, old_y = get_cursor_pos()
    left, top, right, bottom = rect
    tx = int(left + (right - left) * 0.55)
    ty = int(top + (bottom - top) * 0.45)
    user32.SetCursorPos(tx, ty)
    time.sleep(0.015)
    mouse_wheel(delta)
    time.sleep(0.015)
    user32.SetCursorPos(old_x, old_y)
    return True


def scroll_window_to_bottom(hwnd: int) -> bool:
    """Scroll the main conversation pane to the bottom without needing input focus there."""
    rect = get_window_rect(hwnd)
    if not rect:
        return False
    old_x, old_y = get_cursor_pos()
    left, top, right, bottom = rect
    tx = int(left + (right - left) * 0.55)
    ty = int(top + (bottom - top) * 0.45)
    user32.SetCursorPos(tx, ty)
    time.sleep(0.02)
    for _ in range(5):
        mouse_wheel(-2400)
        time.sleep(0.025)
    user32.SetCursorPos(old_x, old_y)
    return True


def move_mouse_rel(dx: int, dy: int) -> None:
    if dx == 0 and dy == 0:
        return
    _send_inputs([INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(dx=int(dx), dy=int(dy), dwFlags=MOUSEEVENTF_MOVE))])


def mouse_click(button: str = "left") -> None:
    if button == "right":
        down, up = MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP
    else:
        down, up = MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP
    _send_inputs(
        [
            INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(dwFlags=down)),
            INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(dwFlags=up)),
        ]
    )


def mouse_wheel(delta: int) -> None:
    if delta == 0:
        return
    _send_inputs(
        [
            INPUT(
                type=INPUT_MOUSE,
                mi=MOUSEINPUT(mouseData=ctypes.c_uint32(int(delta)).value, dwFlags=MOUSEEVENTF_WHEEL),
            )
        ]
    )


def get_cursor_pos() -> tuple[int, int]:
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return int(pt.x), int(pt.y)


def get_window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    if not hwnd or not user32.IsWindow(hwnd):
        return None
    rc = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rc)):
        return None
    return int(rc.left), int(rc.top), int(rc.right), int(rc.bottom)


def click_window_relative(hwnd: int, rx: float, ry: float, button: str = "left") -> bool:
    """Click a relative (0.0..1.0) anchor point inside the given window."""
    rect = get_window_rect(hwnd)
    if not rect:
        return False
    left, top, right, bottom = rect
    w = max(1, right - left)
    h = max(1, bottom - top)
    x = int(left + w * max(0.0, min(1.0, float(rx))))
    y = int(top + h * max(0.0, min(1.0, float(ry))))
    user32.SetCursorPos(x, y)
    time.sleep(0.025)
    mouse_click(button)
    return True


def _open_clipboard_retry(retries: int = 5, delay: float = 0.015) -> bool:
    for _ in range(retries):
        if user32.OpenClipboard(None):
            return True
        time.sleep(delay)
    return False


def _get_clipboard_text() -> str | None:
    if not _open_clipboard_retry():
        return None
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return None
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return None
        try:
            return ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def _set_clipboard_text(text: str) -> bool:
    if not _open_clipboard_retry():
        return False
    try:
        user32.EmptyClipboard()
        encoded = (text + "\0").encode("utf-16-le")
        hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
        if not hmem:
            return False
        ptr = kernel32.GlobalLock(hmem)
        if not ptr:
            return False
        try:
            ctypes.memmove(ptr, encoded, len(encoded))
        finally:
            kernel32.GlobalUnlock(hmem)
        return bool(user32.SetClipboardData(CF_UNICODETEXT, hmem))
    finally:
        user32.CloseClipboard()


def paste_text_lossless(text: str, auto_send: bool = True) -> bool:
    """Inject UTF-8/Chinese text via clipboard without losing user's previous clipboard text."""
    backup = _get_clipboard_text()
    if not _set_clipboard_text(text):
        return False
    time.sleep(0.03)
    send_hotkey("ctrl", "v")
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
                    main_py = str(_app_dir() / "main.py")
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


def acquire_single_instance() -> int | None:
    handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        return None
    return handle


def signal_existing_open_settings() -> None:
    ev = kernel32.OpenEventW(EVENT_MODIFY_STATE, False, WAKE_EVENT_NAME)
    if ev:
        try:
            kernel32.SetEvent(ev)
        finally:
            kernel32.CloseHandle(ev)


def start_wake_listener(
    on_wake: Callable[[], None],
    on_ipc: Callable[[str], str] | None = None,
) -> Callable[[], None]:
    stop_event = threading.Event()
    wake_event = kernel32.CreateEventW(None, False, False, WAKE_EVENT_NAME)

    def _wait_loop() -> None:
        while not stop_event.is_set() and wake_event:
            res = kernel32.WaitForSingleObject(wake_event, 1000)
            if res == WAIT_OBJECT_0 and not stop_event.is_set():
                on_wake()

    threading.Thread(target=_wait_loop, name="WakeListener", daemon=True).start()

    def _stop() -> None:
        stop_event.set()
        if wake_event:
            try:
                kernel32.CloseHandle(wake_event)
            except Exception:
                pass

    return _stop


def send_ipc_command(cmd: str, timeout: float = 1.0) -> str:
    return ""


def check_permissions(prompt: bool = False) -> bool:
    return True


def open_accessibility_settings() -> None:
    return None
