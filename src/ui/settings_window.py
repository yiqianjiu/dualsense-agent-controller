from __future__ import annotations

import copy
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any, Callable

from src import platform as os_control
from src.adapters.base import STATE_LABELS
from src.config_store import (
    ACTION_LABELS,
    BUTTON_LABELS,
    ConfigStore,
    LAYER_LABELS,
    MODIFIER_LAYERS,
    detect_binding_conflicts,
    is_autostart_enabled,
    set_autostart,
)

UI_FONT = "PingFang SC" if sys.platform == "darwin" else "Microsoft YaHei UI"

# Interactive button hitboxes on the 520x310 PS5 DualSense schematic canvas
CANVAS_BUTTONS: list[tuple[str, int, int, int, int, str]] = [
    ("l2", 70, 18, 138, 44, "L2"),
    ("r2", 382, 18, 450, 44, "R2"),
    ("l1", 70, 50, 138, 74, "L1"),
    ("r1", 382, 50, 450, 74, "R1"),
    ("create", 142, 82, 178, 108, "Create"),
    ("touchpad_click", 188, 78, 332, 152, "触控板\n(滑动/按压)"),
    ("options", 342, 82, 386, 108, "Options"),
    ("dpad_up", 94, 108, 126, 136, "↑"),
    ("dpad_down", 94, 166, 126, 194, "↓"),
    ("dpad_left", 64, 137, 94, 165, "←"),
    ("dpad_right", 126, 137, 156, 165, "→"),
    ("triangle", 394, 104, 428, 136, "△"),
    ("cross", 394, 170, 428, 202, "×"),
    ("square", 360, 137, 394, 169, "□"),
    ("circle", 428, 137, 462, 169, "○"),
    ("l3", 162, 192, 214, 240, "左摇杆\nL3"),
    ("r3", 306, 192, 358, 240, "右摇杆\nR3"),
    ("mute", 232, 208, 288, 236, "Mute\n锁定"),
]

_UI_LOCK = threading.Lock()
_SETTINGS_OPEN = False
_SETTINGS_ROOT: tk.Tk | None = None
_CHEATSHEET_OPEN = False
_CHEATSHEET_WIN: tk.Tk | tk.Toplevel | None = None
_SETTINGS_PROC: subprocess.Popen | None = None
_CHEATSHEET_PROC: subprocess.Popen | None = None


def _build_subprocess_cmd(mode_flag: str, extra_args: list[str] | None = None) -> list[str]:
    if getattr(sys, "frozen", False):
        cmd = [sys.executable, mode_flag]
    else:
        main_py = str(Path(__file__).resolve().parent.parent.parent / "main.py")
        cmd = [sys.executable, main_py, mode_flag]
    if extra_args:
        cmd.extend(extra_args)
    return cmd


def _build_cheatsheet_content(win: tk.Tk | tk.Toplevel, store: ConfigStore, active_agent_id: str | None) -> None:
    import tkinter.font as tkfont

    cfg = store.get()
    bindings = store.get_effective_bindings(active_agent_id)
    title_name = active_agent_id or "全局默认"

    header = ttk.Label(
        win,
        text=f"当前生效键位速查（配置：{title_name}）",
        font=(UI_FONT, 12, "bold"),
    )
    header.pack(anchor="w", padx=16, pady=(12, 6))

    text_font = tkfont.Font(root=win, family=UI_FONT, size=10)
    txt = tk.Text(win, font=text_font, wrap="word", padx=12, pady=10, spacing1=2, spacing3=2)
    txt.pack(fill="both", expand=True, padx=16, pady=(0, 10))

    lines: list[str] = []
    lines.append("【硬件指示与固定轴】")
    lines.append("  • RGB 灯条（全局状态）：橙=待交互确认  >  红=思考/执行中  >  绿=完毕待看  >  蓝=全部空闲")
    lines.append("  • 5 颗白灯（当前焦点）：1颗=Antigravity，2颗=Codex，3颗=DSH，4/5颗=自定义软件")
    lines.append("  • 左摇杆（上下）：上下平滑滚动对话/日志")
    lines.append("  • 右摇杆（上下）：跨会话节点跳转（轻推跳1条，持续推住快速切换）")
    tp_mode = "鼠标光标微调" if cfg.get("hardware", {}).get("touchpad_mode", "cursor") == "cursor" else "上下滚轮"
    lines.append(f"  • 触控板滑动：{tp_mode}；按压：鼠标左键（L1+按压=右键）")
    lines.append("")

    for layer in MODIFIER_LAYERS:
        layer_map = bindings.get(layer, {})
        active_items = [(b, a) for b, a in layer_map.items() if a]
        if not active_items:
            continue
        lines.append(f"【{LAYER_LABELS[layer]}】")
        for btn, act in active_items:
            b_label = BUTTON_LABELS.get(btn, btn)
            a_label = store.get_action_label(act)
            prefix = "" if layer == "single" else f"{LAYER_LABELS[layer].replace(' + 键', '')} + "
            lines.append(f"  • {prefix}{b_label:<18} →  {a_label}")
        lines.append("")

    txt.insert("1.0", "\n".join(lines))
    txt.configure(state="disabled")
    close_btn = ttk.Button(win, text="关闭 (Esc / × / R1+Create)", command=win.destroy)
    close_btn.pack(pady=(0, 12))
    win.bind("<Escape>", lambda _e: win.destroy())

    # Dynamically size window using actual DPI-scaled font metrics so all lines fit with zero clipping
    win.update_idletasks()
    screen_w = win.winfo_screenwidth()
    screen_h = win.winfo_screenheight()
    line_h = max(24, text_font.metrics("linespace") + 5)
    max_line_px = max((text_font.measure(ln) for ln in lines), default=600)
    chrome_h = header.winfo_reqheight() + close_btn.winfo_reqheight() + 90
    req_w = min(screen_w - 80, max(820, max_line_px + 90))
    req_h = min(screen_h - 70, len(lines) * line_h + chrome_h)
    pos_x = max(20, (screen_w - req_w) // 2)
    pos_y = max(20, (screen_h - req_h) // 2)
    win.geometry(f"{req_w}x{req_h}+{pos_x}+{pos_y}")
    win.lift()
    win.focus_force()


def run_cheatsheet_blocking(store: ConfigStore, active_agent_id: str | None = None) -> None:
    """Run cheatsheet window on the caller's main thread (used by macOS on-demand subprocess)."""
    root = tk.Tk()
    root.title("PS5 手柄键位速查表")
    root.resizable(True, True)
    _build_cheatsheet_content(root, store, active_agent_id)
    root.mainloop()


def open_cheatsheet_window(
    store: ConfigStore,
    active_agent_id: str | None = None,
    parent: tk.Misc | None = None,
) -> None:
    """Open cheatsheet safely: as Toplevel inside SettingsUI, subprocess on macOS, or Tk thread on Windows."""
    global _CHEATSHEET_OPEN, _CHEATSHEET_WIN, _CHEATSHEET_PROC

    def _create_toplevel(master: tk.Misc) -> None:
        global _CHEATSHEET_OPEN, _CHEATSHEET_WIN
        with _UI_LOCK:
            if _CHEATSHEET_WIN is not None:
                try:
                    _CHEATSHEET_WIN.lift()
                    _CHEATSHEET_WIN.focus_force()
                    return
                except Exception:
                    _CHEATSHEET_WIN = None
            _CHEATSHEET_OPEN = True
        win = tk.Toplevel(master)
        win.title("PS5 手柄键位速查表")
        win.transient(master)
        with _UI_LOCK:
            _CHEATSHEET_WIN = win

        def _on_destroy(_e=None) -> None:
            global _CHEATSHEET_OPEN, _CHEATSHEET_WIN
            if _e is not None and _e.widget is not win:
                return
            with _UI_LOCK:
                if _CHEATSHEET_WIN is win:
                    _CHEATSHEET_WIN = None
                _CHEATSHEET_OPEN = False

        win.bind("<Destroy>", _on_destroy)
        _build_cheatsheet_content(win, store, active_agent_id)

    if parent is not None:
        _create_toplevel(parent)
        return

    if os_control.IS_MACOS:
        with _UI_LOCK:
            if _CHEATSHEET_PROC is not None and _CHEATSHEET_PROC.poll() is None:
                os_control.focus_window(_CHEATSHEET_PROC.pid)
                return
            extra = ["--agent", active_agent_id] if active_agent_id else []
            _CHEATSHEET_PROC = subprocess.Popen(_build_subprocess_cmd("--ui-cheatsheet", extra))
        return

    with _UI_LOCK:
        if _CHEATSHEET_OPEN:
            return
        if _SETTINGS_OPEN and _SETTINGS_ROOT is not None:
            settings_root = _SETTINGS_ROOT
            settings_root.after(0, lambda: _create_toplevel(settings_root))
            return
        _CHEATSHEET_OPEN = True

    def _run() -> None:
        global _CHEATSHEET_OPEN, _CHEATSHEET_WIN
        root = tk.Tk()
        root.title("PS5 手柄键位速查表")
        root.resizable(True, True)
        with _UI_LOCK:
            _CHEATSHEET_WIN = root
        try:
            _build_cheatsheet_content(root, store, active_agent_id)
            root.mainloop()
        finally:
            with _UI_LOCK:
                if _CHEATSHEET_WIN is root:
                    _CHEATSHEET_WIN = None
                _CHEATSHEET_OPEN = False

    threading.Thread(target=_run, name="CheatsheetUI", daemon=True).start()


def toggle_cheatsheet_window(store: ConfigStore, active_agent_id: str | None = None) -> None:
    """Open cheatsheet if closed, or close it if already open (works even while SettingsUI is open)."""
    global _CHEATSHEET_PROC
    if os_control.IS_MACOS:
        with _UI_LOCK:
            proc = _CHEATSHEET_PROC
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                except Exception:
                    pass
                _CHEATSHEET_PROC = None
                return
        open_cheatsheet_window(store, active_agent_id)
        return

    with _UI_LOCK:
        win = _CHEATSHEET_WIN
        is_open = _CHEATSHEET_OPEN
    if is_open and win is not None:
        try:
            win.after(0, win.destroy)
            return
        except Exception:
            pass
    open_cheatsheet_window(store, active_agent_id)


def run_settings_blocking(
    store: ConfigStore,
    get_status_snapshot: Callable[[], dict[str, Any]],
    on_test_rumble: Callable[[float], None],
    on_autostart_changed: Callable[[bool], None],
    on_saved: Callable[[], None] | None = None,
) -> None:
    """Run Settings Center on the caller's main thread (used directly by macOS subprocess)."""
    _launch_settings_tk(store, get_status_snapshot, on_test_rumble, on_autostart_changed, on_saved)


def open_settings_window(
    store: ConfigStore,
    get_status_snapshot: Callable[[], dict[str, Any]],
    on_test_rumble: Callable[[float], None],
    on_autostart_changed: Callable[[bool], None],
) -> None:
    """Create lightweight Tkinter settings window on demand; destroy/exit frees all GUI resources."""
    global _SETTINGS_OPEN, _SETTINGS_PROC
    if os_control.IS_MACOS:
        with _UI_LOCK:
            if _SETTINGS_PROC is not None and _SETTINGS_PROC.poll() is None:
                os_control.focus_window(_SETTINGS_PROC.pid)
                return
            _SETTINGS_PROC = subprocess.Popen(_build_subprocess_cmd("--ui-settings"))
        return

    with _UI_LOCK:
        if _SETTINGS_OPEN:
            return
        _SETTINGS_OPEN = True

    threading.Thread(
        target=_launch_settings_tk,
        args=(store, get_status_snapshot, on_test_rumble, on_autostart_changed, None),
        name="SettingsUI",
        daemon=True,
    ).start()


def _launch_settings_tk(
    store: ConfigStore,
    get_status_snapshot: Callable[[], dict[str, Any]],
    on_test_rumble: Callable[[float], None],
    on_autostart_changed: Callable[[bool], None],
    on_saved: Callable[[], None] | None = None,
) -> None:
    global _SETTINGS_OPEN, _SETTINGS_ROOT
    if True:
        root = tk.Tk()
        with _UI_LOCK:
            _SETTINGS_ROOT = root
        root.title("手柄自定义适配 Agent — 设置中心")
        root.geometry("880x600")
        root.minsize(820, 560)

        working_cfg = store.get()
        selected_btn = tk.StringVar(value="circle")
        selected_scope = tk.StringVar(value="__default__")
        selected_layer = tk.StringVar(value="single")
        selected_action = tk.StringVar(value="")
        conflict_text = tk.StringVar(value="当前配置无按键冲突。")

        def _action_choices() -> list[tuple[str, str]]:
            items = [(k, v) for k, v in ACTION_LABELS.items()]
            for p in working_cfg.get("phrases", []):
                items.append((p["id"], f"常用语：{p.get('name', p['id'])}"))
            return items

        def _get_scope_bindings() -> dict[str, dict[str, str]]:
            scope = selected_scope.get()
            if scope == "__default__":
                return working_cfg.setdefault("default_bindings", {})
            for ag in working_cfg.get("agents", []):
                if ag["id"] == scope:
                    return ag.setdefault("bindings", {})
            return working_cfg.setdefault("default_bindings", {})

        def _refresh_conflicts() -> list[str]:
            scope = selected_scope.get()
            if scope == "__default__":
                eff = copy.deepcopy(working_cfg.get("default_bindings", {}))
            else:
                eff = copy.deepcopy(working_cfg.get("default_bindings", {}))
                for ag in working_cfg.get("agents", []):
                    if ag["id"] == scope:
                        for ly in MODIFIER_LAYERS:
                            eff.setdefault(ly, {}).update(ag.get("bindings", {}).get(ly, {}))
            warns = detect_binding_conflicts(eff)
            if warns:
                conflict_text.set("⚠ " + " | ".join(warns))
                conflict_lbl.configure(foreground="#C84000")
            else:
                conflict_text.set("✓ 当前配置无按键冲突。")
                conflict_lbl.configure(foreground="#1A7F37")
            return warns

        notebook = ttk.Notebook(root)
        notebook.pack(fill="both", expand=True, padx=10, pady=(10, 6))

        # ==================== TAB 1: Gamepad Keymap ====================
        tab_keys = ttk.Frame(notebook, padding=10)
        notebook.add(tab_keys, text=" 1. 手柄键位配置 ")

        top_bar = ttk.Frame(tab_keys)
        top_bar.pack(fill="x", pady=(0, 8))

        ttk.Label(top_bar, text="配置对象：").pack(side="left")
        scope_map: dict[str, str] = {}
        scope_combo = ttk.Combobox(top_bar, state="readonly", width=24)
        scope_combo.pack(side="left", padx=(4, 16))

        def _refresh_scope_combo() -> None:
            cur_id = selected_scope.get()
            scope_map.clear()
            scope_map["全局默认"] = "__default__"
            for ag in working_cfg.get("agents", []):
                scope_map[f"{ag['name']}（专属覆盖）"] = ag["id"]
            labels = list(scope_map.keys())
            scope_combo["values"] = labels
            matched_lbl = next((lbl for lbl, sid in scope_map.items() if sid == cur_id), "全局默认")
            scope_combo.set(matched_lbl)
            selected_scope.set(scope_map[matched_lbl])

        _refresh_scope_combo()

        ttk.Label(top_bar, text="修饰层：").pack(side="left")
        layer_rev = {v: k for k, v in LAYER_LABELS.items()}
        layer_combo = ttk.Combobox(top_bar, state="readonly", width=16, values=list(LAYER_LABELS.values()))
        layer_combo.set(LAYER_LABELS["single"])
        layer_combo.pack(side="left", padx=(4, 16))

        ttk.Button(
            top_bar,
            text="查看键位速查表",
            command=lambda: open_cheatsheet_window(
                store, None if selected_scope.get() == "__default__" else selected_scope.get(), parent=root
            ),
        ).pack(side="right")

        body_keys = ttk.Frame(tab_keys)
        body_keys.pack(fill="both", expand=True)

        canvas = tk.Canvas(body_keys, width=520, height=310, bg="#F4F6F9", highlightthickness=1, highlightbackground="#D0D7DE")
        canvas.pack(side="left", padx=(0, 12), pady=4)

        # Draw PS5 controller silhouette
        canvas.create_oval(36, 70, 180, 275, fill="#FFFFFF", outline="#B6C0CC", width=2)
        canvas.create_oval(340, 70, 484, 275, fill="#FFFFFF", outline="#B6C0CC", width=2)
        canvas.create_rectangle(110, 74, 410, 224, fill="#FFFFFF", outline="#FFFFFF")
        canvas.create_line(110, 74, 410, 74, fill="#B6C0CC", width=2)
        canvas.create_line(175, 224, 345, 224, fill="#B6C0CC", width=2)
        canvas.create_text(260, 286, text="点击上方任意按键即可在右侧修改绑定", fill="#57606A", font=(UI_FONT, 9))

        rect_ids: dict[str, int] = {}

        def _redraw_canvas_highlights() -> None:
            bmap = _get_scope_bindings().get(selected_layer.get(), {})
            cur = selected_btn.get()
            for btn_id, rid in rect_ids.items():
                has_act = bool(bmap.get(btn_id))
                if btn_id == cur:
                    canvas.itemconfigure(rid, fill="#1F6FEB", outline="#0A3069", width=2)
                elif has_act:
                    canvas.itemconfigure(rid, fill="#DDF4FF", outline="#54AEFF", width=1)
                else:
                    canvas.itemconfigure(rid, fill="#EAECEF", outline="#B6C0CC", width=1)

        right_panel = ttk.LabelFrame(body_keys, text="当前选中按键", padding=12)
        right_panel.pack(side="left", fill="both", expand=True, pady=4)

        sel_btn_lbl = ttk.Label(right_panel, text="", font=(UI_FONT, 11, "bold"))
        sel_btn_lbl.pack(anchor="w", pady=(0, 8))

        ttk.Label(right_panel, text="绑定动作：").pack(anchor="w")
        action_combo = ttk.Combobox(right_panel, state="readonly", width=28)
        action_combo.pack(fill="x", pady=(4, 12))

        action_id_by_label: dict[str, str] = {}
        label_by_action_id: dict[str, str] = {}

        def _reload_action_dropdown() -> None:
            action_id_by_label.clear()
            label_by_action_id.clear()
            labels = []
            for aid, lbl in _action_choices():
                action_id_by_label[lbl] = aid
                label_by_action_id[aid] = lbl
                labels.append(lbl)
            action_combo["values"] = labels

        def _sync_right_panel() -> None:
            _reload_action_dropdown()
            btn = selected_btn.get()
            layer = selected_layer.get()
            prefix = "" if layer == "single" else f"{LAYER_LABELS[layer].replace(' + 键', '')} + "
            sel_btn_lbl.configure(text=f"{prefix}{BUTTON_LABELS.get(btn, btn)}")
            cur_act = _get_scope_bindings().get(layer, {}).get(btn, "")
            action_combo.set(label_by_action_id.get(cur_act, "（未绑定）"))
            _redraw_canvas_highlights()
            _refresh_conflicts()

        def _on_select_btn(btn_id: str) -> None:
            selected_btn.set(btn_id)
            _sync_right_panel()

        for btn_id, x1, y1, x2, y2, label in CANVAS_BUTTONS:
            rid = canvas.create_rectangle(x1, y1, x2, y2, fill="#EAECEF", outline="#B6C0CC", width=1)
            tid = canvas.create_text((x1 + x2) // 2, (y1 + y2) // 2, text=label, font=(UI_FONT, 8))
            rect_ids[btn_id] = rid
            canvas.tag_bind(rid, "<Button-1>", lambda _e, b=btn_id: _on_select_btn(b))
            canvas.tag_bind(tid, "<Button-1>", lambda _e, b=btn_id: _on_select_btn(b))

        def _on_action_picked(_e=None) -> None:
            lbl = action_combo.get()
            aid = action_id_by_label.get(lbl, "")
            layer_map = _get_scope_bindings().setdefault(selected_layer.get(), {})
            if aid:
                layer_map[selected_btn.get()] = aid
            else:
                layer_map.pop(selected_btn.get(), None)
            _redraw_canvas_highlights()
            _refresh_conflicts()

        action_combo.bind("<<ComboboxSelected>>", _on_action_picked)

        def _clear_btn() -> None:
            _get_scope_bindings().setdefault(selected_layer.get(), {}).pop(selected_btn.get(), None)
            _sync_right_panel()

        ttk.Button(right_panel, text="清除该键绑定", command=_clear_btn).pack(anchor="w", pady=(0, 12))

        conflict_lbl = ttk.Label(tab_keys, textvariable=conflict_text, wraplength=820, font=(UI_FONT, 9))
        conflict_lbl.pack(anchor="w", pady=(6, 0))

        def _on_scope_or_layer_change(_e=None) -> None:
            selected_scope.set(scope_map.get(scope_combo.get(), "__default__"))
            selected_layer.set(layer_rev.get(layer_combo.get(), "single"))
            _sync_right_panel()

        scope_combo.bind("<<ComboboxSelected>>", _on_scope_or_layer_change)
        layer_combo.bind("<<ComboboxSelected>>", _on_scope_or_layer_change)

        # ==================== TAB 2: Quick Phrases ====================
        tab_phrases = ttk.Frame(notebook, padding=10)
        notebook.add(tab_phrases, text=" 2. 快捷常用语 ")

        phrase_list = tk.Listbox(tab_phrases, width=28, height=16, font=(UI_FONT, 10))
        phrase_list.pack(side="left", fill="y", padx=(0, 12))

        p_form = ttk.LabelFrame(tab_phrases, text="编辑常用语", padding=12)
        p_form.pack(side="left", fill="both", expand=True)

        p_name_var = tk.StringVar()
        p_autosend_var = tk.BooleanVar(value=True)
        ttk.Label(p_form, text="短名称：").pack(anchor="w")
        ttk.Entry(p_form, textvariable=p_name_var).pack(fill="x", pady=(2, 8))
        ttk.Label(p_form, text="发送文本内容：").pack(anchor="w")
        p_text_box = tk.Text(p_form, height=6, font=(UI_FONT, 10))
        p_text_box.pack(fill="x", pady=(2, 8))
        ttk.Checkbutton(p_form, text="粘贴后自动按回车发送", variable=p_autosend_var).pack(anchor="w", pady=(0, 10))

        def _refresh_phrase_list(select_idx: int = 0) -> None:
            phrase_list.delete(0, "end")
            for p in working_cfg.get("phrases", []):
                phrase_list.insert("end", f"{p.get('name', '')} ({p['id']})")
            if working_cfg.get("phrases"):
                idx = min(select_idx, len(working_cfg["phrases"]) - 1)
                phrase_list.selection_set(idx)
                _load_phrase(idx)

        def _load_phrase(idx: int) -> None:
            phrases = working_cfg.get("phrases", [])
            if 0 <= idx < len(phrases):
                p = phrases[idx]
                p_name_var.set(p.get("name", ""))
                p_text_box.delete("1.0", "end")
                p_text_box.insert("1.0", p.get("text", ""))
                p_autosend_var.set(bool(p.get("auto_send", True)))

        def _on_phrase_select(_e=None) -> None:
            sel = phrase_list.curselection()
            if sel:
                _load_phrase(sel[0])

        phrase_list.bind("<<ListboxSelect>>", _on_phrase_select)

        def _save_current_phrase() -> None:
            sel = phrase_list.curselection()
            if not sel:
                return
            idx = sel[0]
            p = working_cfg["phrases"][idx]
            p["name"] = p_name_var.get().strip() or p["id"]
            p["text"] = p_text_box.get("1.0", "end").strip()
            p["auto_send"] = bool(p_autosend_var.get())
            _refresh_phrase_list(idx)
            _sync_right_panel()

        def _add_phrase() -> None:
            phrases = working_cfg.setdefault("phrases", [])
            used = {p["id"] for p in phrases}
            n = 1
            while f"phrase_{n}" in used:
                n += 1
            phrases.append({"id": f"phrase_{n}", "name": f"常用语 {n}", "text": "", "auto_send": True})
            _refresh_phrase_list(len(phrases) - 1)
            _sync_right_panel()

        def _del_phrase() -> None:
            sel = phrase_list.curselection()
            if not sel:
                return
            idx = sel[0]
            working_cfg["phrases"].pop(idx)
            _refresh_phrase_list(max(0, idx - 1))
            _sync_right_panel()

        p_btns = ttk.Frame(p_form)
        p_btns.pack(anchor="w")
        ttk.Button(p_btns, text="更新当前条", command=_save_current_phrase).pack(side="left", padx=(0, 8))
        ttk.Button(p_btns, text="新增常用语", command=_add_phrase).pack(side="left", padx=(0, 8))
        ttk.Button(p_btns, text="删除选中", command=_del_phrase).pack(side="left")

        # ==================== TAB 3: Agents & Custom Apps ====================
        tab_agents = ttk.Frame(notebook, padding=10)
        notebook.add(tab_agents, text=" 3. Agent 与软件管理 ")

        cols = ("name", "proc", "led", "status")
        agent_tree = ttk.Treeview(tab_agents, columns=cols, show="headings", height=12)
        agent_tree.heading("name", text="软件 / Agent 名称")
        agent_tree.heading("proc", text="进程名")
        agent_tree.heading("led", text="白色指示灯")
        agent_tree.heading("status", text="当前实时状态")
        agent_tree.column("name", width=180)
        agent_tree.column("proc", width=180)
        agent_tree.column("led", width=100, anchor="center")
        agent_tree.column("status", width=220)
        agent_tree.pack(fill="both", expand=True, pady=(0, 8))

        def _refresh_agent_tree() -> None:
            for item in agent_tree.get_children():
                agent_tree.delete(item)
            snap = get_status_snapshot()
            online_ids = snap.get("online_ids", set())
            states = snap.get("states", {})
            for ag in working_cfg.get("agents", []):
                aid = ag["id"]
                if aid in online_ids:
                    st_str = STATE_LABELS.get(states.get(aid), "在线")
                else:
                    st_str = "未打开"
                agent_tree.insert(
                    "",
                    "end",
                    iid=aid,
                    values=(
                        ag.get("name", aid),
                        ", ".join(ag.get("process_names", [])),
                        f"{ag.get('player_led', 0)} 颗灯",
                        st_str,
                    ),
                )

        def _add_custom_app_dialog() -> None:
            dlg = tk.Toplevel(root)
            dlg.title("从当前运行窗口新增桌面软件")
            dlg.geometry("540x360")
            dlg.transient(root)
            dlg.grab_set()

            ttk.Label(dlg, text="双击或选择下方正在运行的桌面窗口，将其添加为可控制目标：").pack(anchor="w", padx=12, pady=(10, 6))
            win_list = tk.Listbox(dlg, font=(UI_FONT, 9))
            win_list.pack(fill="both", expand=True, padx=12, pady=(0, 8))

            wins = os_control.list_visible_windows()
            seen_procs: set[str] = set()
            filtered: list[os_control.WindowInfo] = []
            for w in wins:
                if w.process_name.lower() not in seen_procs:
                    seen_procs.add(w.process_name.lower())
                    filtered.append(w)
                    win_list.insert("end", f"[{w.process_name}]  {w.title[:50]}")

            def _confirm_pick(_e=None) -> None:
                sel = win_list.curselection()
                if not sel:
                    return
                w = filtered[sel[0]]
                used_leds = {int(a.get("player_led", 0)) for a in working_cfg.get("agents", [])}
                next_led = next((i for i in range(1, 6) if i not in used_leds), 5)
                base_id = w.process_name.lower().replace(".exe", "")
                new_id = base_id
                idx = 2
                existing_ids = {a["id"] for a in working_cfg.get("agents", [])}
                while new_id in existing_ids:
                    new_id = f"{base_id}_{idx}"
                    idx += 1
                working_cfg.setdefault("agents", []).append(
                    {
                        "id": new_id,
                        "name": base_id.capitalize(),
                        "adapter": "generic",
                        "process_names": [w.process_name],
                        "title_keywords": [base_id],
                        "player_led": next_led,
                        "enabled": True,
                        "bindings": {},
                    }
                )
                _refresh_agent_tree()
                _refresh_scope_combo()
                dlg.destroy()

            win_list.bind("<Double-Button-1>", _confirm_pick)
            ttk.Button(dlg, text="添加选中软件", command=_confirm_pick).pack(pady=(0, 10))

        def _remove_selected_agent() -> None:
            sel = agent_tree.selection()
            if not sel:
                return
            aid = sel[0]
            if aid in ("antigravity", "codex", "dsh"):
                messagebox.showinfo("提示", "内置核心 Agent（Antigravity / Codex / DSH）不可删除。", parent=root)
                return
            working_cfg["agents"] = [a for a in working_cfg.get("agents", []) if a["id"] != aid]
            _refresh_agent_tree()
            _refresh_scope_combo()
            _sync_right_panel()

        def _calibrate_selected_agent() -> None:
            sel = agent_tree.selection()
            if not sel:
                messagebox.showinfo("提示", "请先在上方列表中选中一个 Agent / 软件。", parent=root)
                return
            aid = sel[0]
            ag_cfg = next((a for a in working_cfg.get("agents", []) if a["id"] == aid), None)
            if not ag_cfg:
                return

            cal_actions = [
                ("stop_current", "中断/停止当前任务"),
                ("jump_bottom", "跳转到当前会话底部"),
                ("clear_input", "清空当前输入框"),
                ("reference_history", "引用会话历史信息"),
                ("toggle_maximize", "窗口最大化/还原（可改为侧边栏热键）"),
                ("node_jump_up", "向上跳转会话节点"),
                ("node_jump_down", "向下跳转会话节点"),
                ("new_chat", "新建会话"),
                ("prev_session", "上一个侧边栏会话"),
                ("next_session", "下一个侧边栏会话"),
                ("send_message", "发送当前会话"),
                ("approve", "批准 / 同意 / 确认"),
                ("reject", "拒绝 / 取消"),
            ]

            dlg = tk.Toplevel(root)
            dlg.title(f"自定义客户端快捷键 — {ag_cfg.get('name', aid)}")
            dlg.geometry("680x380")
            dlg.transient(root)
            dlg.grab_set()

            left_list = tk.Listbox(dlg, width=28, font=(UI_FONT, 9))
            left_list.pack(side="left", fill="y", padx=(12, 8), pady=12)

            right_box = ttk.LabelFrame(dlg, text="自定义键盘快捷键", padding=12)
            right_box.pack(side="left", fill="both", expand=True, padx=(0, 12), pady=12)

            cur_act_lbl = ttk.Label(right_box, text="", font=(UI_FONT, 10, "bold"))
            cur_act_lbl.pack(anchor="w", pady=(0, 8))

            hk_var = tk.StringVar()

            ttk.Label(right_box, text="键盘快捷键（用 + 连接，如 ctrl+alt+oem_4 或 ctrl+enter）：").pack(anchor="w")
            ttk.Entry(right_box, textvariable=hk_var, width=34).pack(anchor="w", pady=(4, 12))

            status_var = tk.StringVar(value="提示：修改后记得点击主界面右下角「保存并立即生效」。")
            ttk.Label(right_box, textvariable=status_var, wraplength=340, foreground="#57606A").pack(anchor="w", pady=(0, 14))

            def _fmt_item(akey: str, alabel: str) -> str:
                if akey in ag_cfg.get("action_hotkeys", {}):
                    return f"[自定义] {alabel}"
                return f"[默认] {alabel}"

            def _refresh_cal_list(keep_idx: int = 0) -> None:
                left_list.delete(0, "end")
                for ak, al in cal_actions:
                    left_list.insert("end", _fmt_item(ak, al))
                left_list.selection_set(keep_idx)
                _load_cal_item(keep_idx)

            def _cur_key() -> tuple[int, str, str]:
                s = left_list.curselection()
                idx = s[0] if s else 0
                return idx, cal_actions[idx][0], cal_actions[idx][1]

            def _load_cal_item(idx: int) -> None:
                ak, al = cal_actions[idx]
                cur_act_lbl.configure(text=f"当前动作：{al} ({ak})")
                hk = ag_cfg.get("action_hotkeys", {}).get(ak)
                hk_var.set("+".join(hk) if isinstance(hk, list) else "")

            left_list.bind("<<ListboxSelect>>", lambda _e: _load_cal_item(_cur_key()[0]))

            def _find_target_win():
                procs = [p.lower() for p in ag_cfg.get("process_names", [])]
                kws = [k.lower() for k in ag_cfg.get("title_keywords", [])]
                excl = [e.lower() for e in ag_cfg.get("exclude_titles", [])]
                for w in os_control.list_visible_windows():
                    tl = w.title.lower()
                    if any(ex == tl or ex in tl for ex in excl):
                        continue
                    if w.process_name.lower() in procs or any(k in tl for k in kws):
                        return w
                return None

            def _apply_hk() -> None:
                idx, ak, _ = _cur_key()
                raw = [k.strip().lower() for k in hk_var.get().split("+") if k.strip()]
                hks = ag_cfg.setdefault("action_hotkeys", {})
                if raw:
                    hks[ak] = raw
                    status_var.set(f"已设置快捷键：{' + '.join(raw)}")
                else:
                    hks.pop(ak, None)
                    status_var.set("已清空自定义快捷键，恢复默认。")
                _refresh_cal_list(idx)

            def _test_cal_action() -> None:
                _, ak, al = _cur_key()
                target_win = _find_target_win()
                if not target_win:
                    messagebox.showwarning("未找到窗口", f"请先打开 {ag_cfg.get('name', aid)} 客户端窗口再测试。", parent=dlg)
                    return
                from src.status_aggregator import build_adapter

                os_control.focus_window(target_win.hwnd)
                dlg.after(200, lambda: build_adapter(ag_cfg).execute(ak))
                status_var.set(f"已向 {ag_cfg.get('name', aid)} 发送测试动作：{al}")

            def _clear_cal() -> None:
                idx, ak, _ = _cur_key()
                ag_cfg.get("action_hotkeys", {}).pop(ak, None)
                status_var.set("已恢复默认快捷键。")
                _refresh_cal_list(idx)

            btn_row = ttk.Frame(right_box)
            btn_row.pack(anchor="w")
            ttk.Button(btn_row, text="应用热键", command=_apply_hk).pack(side="left", padx=(0, 6))
            ttk.Button(btn_row, text="立即测试", command=_test_cal_action).pack(side="left", padx=(0, 6))
            ttk.Button(btn_row, text="恢复默认", command=_clear_cal).pack(side="left")

            _refresh_cal_list(0)

        ag_bar = ttk.Frame(tab_agents)
        ag_bar.pack(fill="x")
        ttk.Button(ag_bar, text="+ 从运行窗口新增软件", command=_add_custom_app_dialog).pack(side="left", padx=(0, 8))
        ttk.Button(ag_bar, text="自定义选中客户端快捷键", command=_calibrate_selected_agent).pack(side="left", padx=(0, 8))
        ttk.Button(ag_bar, text="删除自定义软件", command=_remove_selected_agent).pack(side="left", padx=(0, 8))
        ttk.Button(ag_bar, text="刷新状态", command=_refresh_agent_tree).pack(side="left")

        # ==================== TAB 4: Hardware & General ====================
        tab_hw = ttk.Frame(notebook, padding=14)
        notebook.add(tab_hw, text=" 4. 硬件反馈与基础设置 ")

        hw = working_cfg.setdefault("hardware", {})
        vib_en_var = tk.BooleanVar(value=bool(hw.get("vibration_enabled", True)))
        vib_str_var = tk.DoubleVar(value=float(hw.get("vibration_strength", 0.55)))
        led_bri_var = tk.DoubleVar(value=float(hw.get("led_brightness", 0.65)))
        deadzone_var = tk.DoubleVar(value=float(hw.get("stick_deadzone", 0.18)))
        scroll_var = tk.DoubleVar(value=float(hw.get("scroll_speed", 1.0)))
        cursor_var = tk.DoubleVar(value=float(hw.get("cursor_sensitivity", 1.0)))
        tp_mode_var = tk.StringVar(value=str(hw.get("touchpad_mode", "cursor")))
        autostart_var = tk.BooleanVar(value=is_autostart_enabled())

        ttk.Checkbutton(tab_hw, text="启用轻震动反馈", variable=vib_en_var).grid(row=0, column=0, sticky="w", pady=6)
        ttk.Button(tab_hw, text="测试震动", command=lambda: on_test_rumble(float(vib_str_var.get()))).grid(row=0, column=1, sticky="w", padx=12)

        def _add_scale(row: int, label: str, var: tk.DoubleVar, lo: float, hi: float) -> None:
            ttk.Label(tab_hw, text=label).grid(row=row, column=0, sticky="w", pady=6)
            ttk.Scale(tab_hw, from_=lo, to=hi, variable=var, length=260).grid(row=row, column=1, sticky="w", padx=12)

        _add_scale(1, "震动强度：", vib_str_var, 0.15, 1.0)
        _add_scale(2, "RGB 灯条亮度：", led_bri_var, 0.15, 1.0)
        _add_scale(3, "摇杆防漂移死区：", deadzone_var, 0.08, 0.35)
        _add_scale(4, "左摇杆滚动速度：", scroll_var, 0.4, 2.5)
        _add_scale(5, "触控板光标灵敏度：", cursor_var, 0.4, 2.5)

        ttk.Label(tab_hw, text="触控板滑动模式：").grid(row=6, column=0, sticky="w", pady=8)
        tp_frame = ttk.Frame(tab_hw)
        tp_frame.grid(row=6, column=1, sticky="w", padx=12)
        ttk.Radiobutton(tp_frame, text="鼠标光标微调（推荐）", value="cursor", variable=tp_mode_var).pack(side="left", padx=(0, 14))
        ttk.Radiobutton(tp_frame, text="上下滚轮滚动", value="scroll", variable=tp_mode_var).pack(side="left")

        ttk.Checkbutton(tab_hw, text="开机自动启动（最小化到系统托盘）", variable=autostart_var).grid(row=7, column=0, columnspan=2, sticky="w", pady=12)

        if os_control.IS_MACOS:
            trusted = os_control.check_permissions(prompt=False)
            perm_text = "✓ 已获得 macOS 辅助功能权限" if trusted else "⚠ 尚未授予 macOS 辅助功能权限（按键模拟将无法生效）"
            perm_color = "#1A7F37" if trusted else "#C84000"
            ttk.Label(tab_hw, text=perm_text, foreground=perm_color).grid(row=8, column=0, sticky="w", pady=6)
            ttk.Button(tab_hw, text="打开辅助功能设置", command=os_control.open_accessibility_settings).grid(
                row=8, column=1, sticky="w", padx=12
            )

        # ==================== Bottom Save Bar ====================
        bottom = ttk.Frame(root, padding=(12, 4, 12, 10))
        bottom.pack(fill="x")

        def _apply_and_save() -> None:
            warns = _refresh_conflicts()
            if warns:
                ok = messagebox.askyesno(
                    "检测到按键冲突",
                    "当前键位存在以下冲突，可能导致误触发：\n\n" + "\n".join(warns) + "\n\n仍要强行保存吗？",
                    parent=root,
                )
                if not ok:
                    return
            working_cfg["hardware"].update(
                {
                    "vibration_enabled": bool(vib_en_var.get()),
                    "vibration_strength": round(float(vib_str_var.get()), 2),
                    "led_brightness": round(float(led_bri_var.get()), 2),
                    "stick_deadzone": round(float(deadzone_var.get()), 2),
                    "scroll_speed": round(float(scroll_var.get()), 2),
                    "cursor_sensitivity": round(float(cursor_var.get()), 2),
                    "touchpad_mode": tp_mode_var.get(),
                }
            )
            working_cfg.setdefault("general", {})["autostart"] = bool(autostart_var.get())
            set_autostart(bool(autostart_var.get()))
            on_autostart_changed(bool(autostart_var.get()))
            store.update(working_cfg)
            if on_saved is not None:
                on_saved()
            messagebox.showinfo("已保存", "配置已热更新并立即生效！", parent=root)

        ttk.Button(bottom, text="保存并立即生效", command=_apply_and_save).pack(side="right", padx=(8, 0))
        ttk.Button(bottom, text="关闭窗口（返回托盘）", command=root.destroy).pack(side="right")

        _sync_right_panel()
        _refresh_phrase_list(0)
        _refresh_agent_tree()

        try:
            root.mainloop()
        finally:
            with _UI_LOCK:
                if _SETTINGS_ROOT is root:
                    _SETTINGS_ROOT = None
                _SETTINGS_OPEN = False
