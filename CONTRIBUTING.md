# Contributing to DualSense Agent Controller

Thank you for your interest in contributing! This project follows a strict **lightweight & low-overhead** philosophy (~35 MB RAM, <0.5% idle CPU, zero heavy frameworks).

## Adding a New Desktop Agent Adapter

All desktop clients share the unified `AgentAdapter` interface in `src/adapters/base.py`. To add support for another desktop Agent (e.g., Cursor, Claude Code, Windsurf):

1. Create `src/adapters/<your_agent>.py` subclassing `GenericDesktopAdapter`.
2. Override `poll_state(self, hwnd: int | None, is_foreground: bool) -> AgentState` using a low-overhead signal (e.g., incremental log file `mtime` + tail parse, or window title cues—avoid heavy polling).
3. Override `execute(self, action: str, payload: dict | None = None) -> bool` with the client's native hotkeys.
4. Register your adapter in `build_adapter()` inside `src/status_aggregator.py` and add its default preset in `config.default.json`.

## Cross-Platform Contributions (macOS / Linux)

Windows-specific code is isolated to:
- `src/win_control.py` (window enumeration/focus, key/mouse injection, lossless clipboard)
- `src/config_store.py` (`set_autostart` / `is_autostart_enabled`)
- `main.py` (single-instance lock & wake signal)

PRs that abstract these behind a clean `src/platform/` interface for macOS or Linux are very welcome!

## Code Guidelines

- Keep runtime dependencies minimal (currently only `hidapi`, `pystray`, `pillow`).
- Avoid busy-wait loops; keep HID reads blocking and state polling ≥ 0.6s.
- Verify `python -m compileall main.py src` passes with zero errors before opening a PR.
