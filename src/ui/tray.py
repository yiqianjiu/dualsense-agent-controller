from __future__ import annotations

import threading
from typing import Callable

import pystray
from PIL import Image, ImageDraw


def _make_tray_icon(rgb: tuple[int, int, int] = (20, 120, 255), locked: bool = False) -> Image.Image:
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    # Outer status ring
    draw.ellipse((4, 4, 60, 60), fill=(26, 30, 38, 255), outline=(*rgb, 255), width=6)
    # Minimal gamepad glyph
    draw.rounded_rectangle((16, 23, 48, 42), radius=9, fill=(235, 240, 248, 255))
    draw.ellipse((20, 28, 28, 36), fill=(40, 48, 60, 255))
    draw.ellipse((37, 28, 44, 35), fill=(*rgb, 255))
    if locked:
        draw.ellipse((42, 42, 60, 60), fill=(255, 120, 0, 255), outline=(255, 255, 255, 255), width=2)
    return img


class TrayController:
    def __init__(
        self,
        get_status_text: Callable[[], str],
        is_locked: Callable[[], bool],
        is_autostart: Callable[[], bool],
        on_open_settings: Callable[[], None],
        on_open_cheatsheet: Callable[[], None],
        on_toggle_lock: Callable[[], None],
        on_toggle_autostart: Callable[[], None],
        on_quit: Callable[[], None],
    ) -> None:
        self._get_status_text = get_status_text
        self._is_locked = is_locked
        self._is_autostart = is_autostart
        self._on_open_settings = on_open_settings
        self._on_open_cheatsheet = on_open_cheatsheet
        self._on_toggle_lock = on_toggle_lock
        self._on_toggle_autostart = on_toggle_autostart
        self._on_quit = on_quit

        self._rgb: tuple[int, int, int] = (20, 120, 255)
        self._locked_cached = False
        self._icon = pystray.Icon(
            "GamepadAgentController",
            _make_tray_icon(self._rgb, False),
            "手柄适配 Agent（就绪）",
            menu=pystray.Menu(
                pystray.MenuItem(lambda _i: self._get_status_text(), None, enabled=False),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("打开设置界面", lambda _i, _m: self._on_open_settings(), default=True),
                pystray.MenuItem("查看键位速查表", lambda _i, _m: self._on_open_cheatsheet()),
                pystray.MenuItem(
                    lambda _i: "解锁手柄 (Mute)" if self._is_locked() else "锁定手柄 (Mute)",
                    lambda _i, _m: self._on_toggle_lock(),
                ),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem(
                    "开机自动启动",
                    lambda _i, _m: self._on_toggle_autostart(),
                    checked=lambda _i: self._is_autostart(),
                ),
                pystray.MenuItem("退出程序", lambda _i, _m: self._on_quit()),
            ),
        )

    def update_visual(self, rgb: tuple[int, int, int], locked: bool, tooltip: str) -> None:
        if rgb != self._rgb or locked != self._locked_cached:
            self._rgb = rgb
            self._locked_cached = locked
            try:
                self._icon.icon = _make_tray_icon(rgb, locked)
            except Exception:
                pass
        try:
            self._icon.title = tooltip[:120]
        except Exception:
            pass

    def run_blocking(self) -> None:
        self._icon.run()

    def stop(self) -> None:
        try:
            self._icon.stop()
        except Exception:
            pass
