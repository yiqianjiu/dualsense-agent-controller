from __future__ import annotations

import sys
import threading
from typing import Callable

import pystray
from PIL import Image, ImageDraw

if sys.platform == "darwin":
    try:
        from PyObjCTools import AppHelper as _AppHelper
    except Exception:
        _AppHelper = None
else:
    _AppHelper = None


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
        needs_permission: Callable[[], bool] | None = None,
        on_open_accessibility: Callable[[], None] | None = None,
    ) -> None:
        self._get_status_text = get_status_text
        self._is_locked = is_locked
        self._is_autostart = is_autostart
        self._on_open_settings = on_open_settings
        self._on_open_cheatsheet = on_open_cheatsheet
        self._on_toggle_lock = on_toggle_lock
        self._on_toggle_autostart = on_toggle_autostart
        self._on_quit = on_quit
        self._needs_permission = needs_permission
        self._on_open_accessibility = on_open_accessibility

        self._rgb: tuple[int, int, int] = (20, 120, 255)
        self._locked_cached = False
        menu_items: list[pystray.MenuItem] = [
            pystray.MenuItem(lambda _i: self._get_status_text(), None, enabled=False),
            pystray.Menu.SEPARATOR,
        ]
        if self._needs_permission is not None and self._on_open_accessibility is not None:
            menu_items.append(
                pystray.MenuItem(
                    "⚠ 授予辅助功能权限（打开系统设置）",
                    lambda _i, _m: self._on_open_accessibility(),
                    visible=lambda _i: bool(self._needs_permission and self._needs_permission()),
                )
            )
        menu_items.extend(
            [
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
            ]
        )
        self._icon = pystray.Icon(
            "GamepadAgentController",
            _make_tray_icon(self._rgb, False),
            "手柄适配 Agent（就绪）",
            menu=pystray.Menu(*menu_items),
        )

    def update_visual(self, rgb: tuple[int, int, int], locked: bool, tooltip: str) -> None:
        need_icon = rgb != self._rgb or locked != self._locked_cached
        if need_icon:
            self._rgb = rgb
            self._locked_cached = locked
            new_img = _make_tray_icon(rgb, locked)
        else:
            new_img = None
        tip = tooltip[:120]

        def _apply() -> None:
            if new_img is not None:
                try:
                    self._icon.icon = new_img
                except Exception:
                    pass
            try:
                self._icon.title = tip
            except Exception:
                pass

        if _AppHelper is not None:
            try:
                _AppHelper.callAfter(_apply)
                return
            except Exception:
                pass
        _apply()

    def run_blocking(self) -> None:
        self._icon.run()

    def stop(self) -> None:
        try:
            self._icon.stop()
        except Exception:
            pass
