# DualSense Agent Controller

<p align="center">
  <strong>Control local AI Agents (Antigravity, Codex, DeepSeek Harness, and more) from your chair using a Sony PS5 DualSense Bluetooth controller.</strong>
</p>

<p align="center">
  English | <a href="./README.zh-CN.md">简体中文</a>
</p>

---

## Why DualSense Agent Controller?

When supervising multiple local AI coding/workflow agents simultaneously, you don't always want to stay hunched over a keyboard and mouse. **DualSense Agent Controller** is an ultra-lightweight, always-on **Windows & macOS** background utility that turns your Bluetooth PS5 DualSense controller into a tactile, eyes-free remote control for AI agents.

### Key Highlights

- **Ultra-Lightweight Always-On Daemon**: ~34 MB RAM and <0.25% idle CPU via blocking Raw HID reads, idle-frame fast-path skipping, and on-demand Tkinter GUI (zero Electron/CEF overhead).
- **Direct Bluetooth DualSense Raw HID (`0x054C:0x0CE6`)**:
  - Automatically triggers `0x05` calibration handshake to unlock full `Report ID 0x31` (buttons, sticks, 2-point touchpad, battery level).
  - Auto-reconnects seamlessly after Bluetooth sleep/wake and restores LED state.
- **Tactile & Visual Blind-Control Feedback**:
  - **RGB Lightbar (Global Priority Status across all open Agents)**:
    - **Orange**: Any Agent needs your confirmation / input (highest priority)
    - **Red**: At least one Agent is thinking / running
    - **Green**: Finished & waiting for your review (auto-clears on window switch or after 60s in foreground)
    - **Blue**: All Agents idle / viewed
  - **5 White Player LEDs**: Show which Agent is currently focused (`1` = Antigravity, `2` = Codex/ChatGPT, `3` = DeepSeek Harness, `4–5` = custom desktop apps).
  - **Mute Button Hardware Lock**: Press once (orange LED on) to lock all inputs so putting the controller down never triggers accidental approvals.
  - **Curated Haptic Feedback**: Subtle short rumbles only on critical states (Orange/Green alerts, Lock, Stop, Send, Clear).
- **No-Code Visual Settings Center**:
  - Interactive PS5 controller diagram for click-to-rebind across `Single`, `L1 + Key`, and `R1 + Key` layers with built-in **binding conflict detection**.
  - Lossless clipboard Quick Phrases manager (preserves your existing clipboard text).
  - Add any desktop application directly from your currently open windows.
  - One-press toggleable **Keymap Cheatsheet** (`R1 + Create`, auto-scaled for HiDPI/3K/4K displays).

---

## Default Keymap

| Input | Default Action | Notes |
| :--- | :--- | :--- |
| **Left Stick (Y)** | Smooth vertical scroll | Nonlinear speed curve with deadzone |
| **Right Stick (Y)** | Jump between user prompt nodes | Tap = 1 node, hold = fast repeat |
| **Touchpad Slide / Click** | Fine mouse cursor / Left click | `L1 + Click` = Right click |
| **○ (Circle)** | Approve / Confirm | |
| **× (Cross)** | Reject / Cancel / Esc | |
| **△ (Triangle)** | Send message | Auto-adapts `Ctrl/Cmd+Enter` / `Enter` per Agent |
| **□ (Square)** | Stop current generation | Antigravity (Win `Ctrl+D` / macOS `Control+C`), DSH & macOS Codex `Esc Esc`, Win Codex `Esc` |
| **D-Pad ↑ / ↓** | Move dialog selection up / down | |
| **D-Pad ← / →** | Cycle open Agent windows | Switches focus & white player LEDs |
| **L2 / R2** | Switch sidebar conversation | Antigravity `Alt/Option+↑/↓`, Codex `Ctrl/Cmd+Alt/Option+[/]` |
| **Options** | New conversation | |
| **Create** | Switch to previous window | Win `Alt+Tab` / macOS previous-app toggle |
| **L3 (Left Stick Click)** | Reference chat history (`Ctrl/Cmd+L`) | Antigravity-only default binding |
| **Mute** | Lock / Unlock controller | Orange LED indicator |
| **L1 + Options** | Jump to conversation bottom | Auto-marks viewed |
| **L1 + Create** | Clear current input box | `Ctrl/Cmd+A` → `Backspace` |
| **R1 + × / ○ / △** | Quick Phrases 1–3 | Lossless clipboard paste |
| **R1 + Options** | Toggle window maximize / restore | Customizable per app |
| **R1 + Create** | Toggle Keymap Cheatsheet | Press again or `×` to close |

---

## Quick Start (macOS — Apple Silicon)

### Option 1: Standalone `.app` (No Python required)
1. Download `DualSenseAgentController-macOS-arm64.dmg` (or `.zip`) from [Releases](https://github.com/yiqianjiu/dualsense-agent-controller/releases) and drag **`DualSenseAgentController.app`** into **Applications**.
2. Pair your Sony PS5 DualSense controller via macOS Bluetooth.
3. Launch **`DualSenseAgentController`** from Spotlight (`Cmd + Space`) — it runs silently in the menu bar (`LSUIElement`) with on-demand subprocess GUI windows.
4. **First-run permission**: Enable **`DualSenseAgentController`** in **System Settings → Privacy & Security → Accessibility** (and allow `System Events` Automation on first window switch/maximize).

### Option 2: Run from Source (Python 3.11+)
```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python main.py
```

---

## Quick Start (Windows 10 / 11)

### Option 1: Standalone `.exe` (No Python required)
Download `DualSenseAgentController.exe` from the [Releases](https://github.com/yiqianjiu/dualsense-agent-controller/releases) page, pair your PS5 DualSense via Windows Bluetooth, and double-click to run.

### Option 2: Run from Source (Python 3.11+)
1. Pair your Sony PS5 DualSense controller via Windows Bluetooth.
2. Double-click `install.bat` (automatically creates `.venv` and installs `hidapi`, `pystray`, `pillow`).
3. Double-click `打开设置中心.bat` (opens Settings UI + tray) or `启动手柄适配Agent.bat` (silent tray mode).

---

## Roadmap & Cross-Platform Support

- **v1.0**: Native Windows 10/11 support with Antigravity, Codex (ChatGPT desktop), DeepSeek Harness (DSH), and generic custom desktop apps.
- **v1.1 (Current)**: Unified `src/platform/` abstraction + native **macOS (Apple Silicon)** support (Quartz/AppKit window control, CGEvent input, `NSPasteboard` lossless clipboard, `LaunchAgents` autostart, on-demand subprocess GUI, and automated `macos-latest` DMG/ZIP release pipeline).
- **Future**: Linux (X11/Wayland) platform backend. Contributions are welcome—see [CONTRIBUTING.md](./CONTRIBUTING.md)!

---

## License & Disclaimer

Licensed under the **GNU General Public License v3.0 (GPL-3.0)** — see [LICENSE](./LICENSE).

*Disclaimer: This is an independent open-source project and is not affiliated with, endorsed by, or sponsored by Sony Interactive Entertainment / PlayStation, Google / Antigravity, OpenAI / ChatGPT, or DeepSeek.*
