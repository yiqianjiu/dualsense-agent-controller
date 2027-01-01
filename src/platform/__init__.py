from __future__ import annotations

import sys

IS_MACOS = sys.platform == "darwin"
IS_WINDOWS = sys.platform == "win32"
PRIMARY_MOD = "cmd" if IS_MACOS else "ctrl"

if IS_MACOS:
    from src.platform.macos import (  # noqa: F401
        WindowInfo,
        acquire_single_instance,
        check_permissions,
        click_screen_pos,
        click_window_relative,
        focus_window,
        get_cursor_pos,
        get_foreground_window_info,
        get_window_rect,
        get_window_title,
        is_autostart_enabled,
        list_visible_windows,
        mouse_click,
        mouse_wheel,
        move_mouse_rel,
        open_accessibility_settings,
        paste_text_lossless,
        scroll_window_step,
        scroll_window_to_bottom,
        send_hotkey,
        send_ipc_command,
        set_autostart,
        signal_existing_open_settings,
        start_wake_listener,
        switch_to_previous_app,
        toggle_window_maximize,
    )
elif IS_WINDOWS:
    from src.platform.win32 import (  # noqa: F401
        WindowInfo,
        acquire_single_instance,
        check_permissions,
        click_screen_pos,
        click_window_relative,
        focus_window,
        get_cursor_pos,
        get_foreground_window_info,
        get_window_rect,
        get_window_title,
        is_autostart_enabled,
        list_visible_windows,
        mouse_click,
        mouse_wheel,
        move_mouse_rel,
        open_accessibility_settings,
        paste_text_lossless,
        scroll_window_step,
        scroll_window_to_bottom,
        send_hotkey,
        send_ipc_command,
        set_autostart,
        signal_existing_open_settings,
        start_wake_listener,
        switch_to_previous_app,
        toggle_window_maximize,
    )
else:
    raise RuntimeError(f"Unsupported platform: {sys.platform}")
