# DualSense Agent Controller（PS5 手柄自定义适配 Agent）

<p align="center">
  <strong>靠在椅背上，用一只蓝牙 PS5 DualSense 手柄轻松监工并控制本机 Antigravity、Codex、DeepSeek Harness 等桌面 AI Agent。</strong>
</p>

<p align="center">
  <a href="./README.md">English</a> | 简体中文
</p>

---

## 项目亮点

- **全时后台、极致轻量化**：后台托盘常驻仅 **~34 MB 内存**、空闲 CPU **< 0.25%**（阻塞式 Raw HID 读取 + 静止帧零分配跳过 + 按需创建/关闭释放的原生 Tkinter 界面，拒绝 Electron 重型框架）。
- **DualSense 蓝牙直连（`VID=0x054C, PID=0x0CE6`）**：
  - 自动过滤虚拟手柄，通过 `0x05` 握手解锁 `Report ID 0x31` 完整报告（全按键、双摇杆、触控板、电量）；
  - 蓝牙休眠断连后按 PS 键自动无缝重连并恢复灯效。
- **无屏幕浮层、全硬件盲操反馈**：
  - **RGB 灯条（多 Agent 全局状态汇总）**：
    - **橙色**（最高优）：任意 Agent 等待你交互/确认弹窗
    - **红色**：至少一个 Agent 正在思考/执行中
    - **绿色**：已执行完毕待查看（切入窗口立刻消绿，前台默认提示 60 秒后自动回蓝）
    - **蓝色**：全部空闲/已查看
  - **5 颗白色玩家灯**：指示当前焦点 Agent（1 颗 = Antigravity，2 颗 = Codex/ChatGPT，3 颗 = DeepSeek Harness，4~5 颗 = 自定义软件）。
  - **静音键（Mute）一键锁定**：按一下橙灯亮起并锁死全部按键，放下手柄绝不误触批准或误发消息。
  - **克制精准的轻震动**：仅在状态提醒（橙/绿）、锁定、蓝牙重连、中断停止、发送会话、清空输入框时轻震确认。
- **零代码中文可视化配置中心**：
  - 带 PS5 手柄交互图示，点选任意按键即可在 `单键 / L1 组合 / R1 组合` 层改绑，内置**按键冲突自动检测**；
  - 支持管理无损剪贴板快捷常用语（粘贴后自动还原原剪贴板内容）；
  - 支持从当前运行窗口一键新增第 4、第 5 个任意桌面软件；
  - 支持 `R1 + Create` 一键弹出/关闭自适应高分屏的中文**键位速查表**。

---

## 默认键位总表

| 手柄输入 | 默认绑定动作 | 说明 |
| :--- | :--- | :--- |
| **左摇杆（上下）** | 上下平滑滚动对话/日志 | 带死区与加速曲线 |
| **右摇杆（上下）** | 跨会话节点跳转 | 轻推跳 1 条，持续推住快速连续切换 |
| **触控板滑动 / 按压** | 鼠标光标微调 / 左键点击 | `L1 + 按压` = 鼠标右键 |
| **○（Circle）** | 批准 / 同意 / 确认 | |
| **×（Cross）** | 拒绝 / 取消 / Esc | |
| **△（Triangle）** | 发送当前会话 | 自动适配各端 `Ctrl/Cmd+Enter` / `Enter` |
| **□（Square）** | 中断 / 停止当前任务 | Antigravity（Win `Ctrl+D` / macOS `Control+C`），DSH & macOS Codex 双按 `Esc`，Win Codex `Esc` |
| **十字键 ↑ / ↓** | 弹窗选项上下移动 | |
| **十字键 ← / →** | 循环切换已打开的 Agent 窗口 | 同步切换白色指示灯 |
| **L2 / R2** | 切换同一客户端侧边栏会话 | Antigravity `Alt/Option+↑/↓`，Codex `Ctrl/Cmd+Alt/Option+[/]` |
| **Options（右菜单）** | 新建会话 | |
| **Create（左菜单）** | 秒切上一个窗口 | Win `Alt+Tab` / macOS 自动追踪上一个应用 |
| **L3（左摇杆按压）** | 引用会话历史信息（`Ctrl/Cmd+L`） | 仅 Antigravity 专属生效 |
| **Mute（静音键）** | 一键锁定 / 解锁手柄 | 橙灯亮起防误触 |
| **L1 + Options** | 跳转到当前会话底部 | 同步标记已查看 |
| **L1 + Create** | 清空当前输入框 | `Ctrl/Cmd+A` → `Backspace` |
| **R1 + × / ○ / △** | 快捷常用语 1 ~ 3 | 无损剪贴板注入，支持自定义文本 |
| **R1 + Options** | 窗口最大化 / 还原 | 可在设置中自定义为侧边栏快捷键 |
| **R1 + Create** | 弹出 / 关闭键位速查表 | 再按一次或按 `×` 关闭 |

---

## 快速开始（macOS — Apple Silicon）

### 方式一：独立 App（无需安装 Python）
1. 前往 [Releases](https://github.com/yiqianjiu/dualsense-agent-controller/releases) 下载 `DualSenseAgentController-macOS-arm64.dmg`（或 `.zip`），将 **`DualSenseAgentController.app`** 拖入「应用程序（Applications）」。
2. 在 macOS 蓝牙中配对并连接 Sony PS5 DualSense 手柄。
3. 通过 Spotlight（`Cmd + 空格`）搜索 **`DualSenseAgentController`** 打开（纯菜单栏常驻，不占 Dock 图标）。
4. **首次运行授权**：在 **系统设置 → 隐私与安全性 → 辅助功能** 中开启 `DualSenseAgentController` 权限（首次切窗/最大化时允许控制 `System Events` 即可）。

### 方式二：源码运行（需 Python 3.11+）
```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python main.py
```

---

## 快速开始（Windows 10 / 11）

### 方式一：免安装单文件版（无需安装 Python）
前往 [Releases](https://github.com/yiqianjiu/dualsense-agent-controller/releases) 页面下载 `DualSenseAgentController.exe`，通过 Windows 蓝牙连上 PS5 手柄后直接双击运行即可。

### 方式二：源码运行（需 Python 3.11+）
1. 在 Windows 蓝牙中配对并连接 Sony PS5 DualSense 手柄；
2. 双击运行 **`install.bat`**（自动创建 `.venv` 并安装 `hidapi`、`pystray`、`pillow`）；
3. 双击 **`打开设置中心.bat`**（打开中文可视化设置界面并常驻托盘）或 **`启动手柄适配Agent.bat`**（直接静默常驻托盘）。

---

## 架构与扩展

详细需求与架构说明见 [docs/PRD.md](./docs/PRD.md)。如果你想为 Cursor、Claude Code、Windsurf 或 macOS/Linux 贡献适配器，欢迎阅读 [CONTRIBUTING.md](./CONTRIBUTING.md) 提交 PR！

---

## 开源协议与免责声明

本项目基于 **GNU GPL v3.0** 协议开源，详见 [LICENSE](./LICENSE)。

*免责声明：本项目为独立开源工具，与 Sony / PlayStation、Google / Antigravity、OpenAI / ChatGPT、DeepSeek 无任何官方隶属、授权或赞助关系。*
