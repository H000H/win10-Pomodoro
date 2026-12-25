#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""番茄计时：一个不在磁盘留下文件或缓存的 Windows 桌面小工具。

功能只有两个：
1. 设定分钟数（默认 25），开始倒计时；点击“结束”立即停止并冻结显示剩余时间。
2. 计时中每满 10 分钟弹出一次原生置顶提醒，计时完成时弹出完成提醒。
"""

import sys

# 必须在导入其它模块之前设置：禁止写入任何 .pyc / __pycache__ 字节码缓存。
sys.dont_write_bytecode = True

import ctypes
from ctypes import wintypes
import math
import threading
import time
import tkinter as tk
from windows_toasts import Toast, WindowsToaster

APP_TITLE = "番茄计时"
DEFAULT_MINUTES = 25
MIN_MINUTES = 1
MAX_MINUTES = 600
PERIODIC_SECONDS = 10 * 60
TICK_MS = 200

# 配色
BG = "#FBF6F0"
TEXT = "#2F2A26"
STOPPED_FG = "#6B5D52"
MUTED = "#8C7F74"
ACCENT = "#E2553A"
ACCENT_ACTIVE = "#C9452D"
ACCENT_DISABLED_BG = "#F2C9BF"
ACCENT_DISABLED_FG = "#FFF7F4"
SECONDARY = "#EFE6DC"
SECONDARY_ACTIVE = "#E2D5C7"
SECONDARY_DISABLED_BG = "#F4EEE7"
SECONDARY_DISABLED_FG = "#C4B8AC"
TRACK = "#EEE3D8"
BORDER = "#DCCFC1"
ERROR = "#B83A2A"
WHITE = "#FFFFFF"

FONT_UI = "Microsoft YaHei UI"
FONT_NUM = "Segoe UI"

# Windows 原生消息框参数
_MB_OK = 0x00000000
_MB_ICONINFORMATION = 0x00000040
_MB_TOPMOST = 0x00040000
_MB_SETFOREGROUND = 0x00010000
_MB_FLAGS = _MB_OK | _MB_ICONINFORMATION | _MB_TOPMOST | _MB_SETFOREGROUND
_WM_CLOSE = 0x0010

if sys.platform == "win32":
    _USER32 = ctypes.WinDLL("user32", use_last_error=True)
    _KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    _USER32.MessageBoxW.argtypes = [
        wintypes.HWND,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.UINT,
    ]
    _USER32.MessageBoxW.restype = ctypes.c_int
    _USER32.EnumThreadWindows.argtypes = [wintypes.DWORD, _WNDENUMPROC, wintypes.LPARAM]
    _USER32.EnumThreadWindows.restype = wintypes.BOOL
    _USER32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _USER32.GetClassNameW.restype = ctypes.c_int
    _USER32.IsWindowVisible.argtypes = [wintypes.HWND]
    _USER32.IsWindowVisible.restype = wintypes.BOOL
    _USER32.PostMessageW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    _USER32.PostMessageW.restype = wintypes.BOOL
    _KERNEL32.GetCurrentThreadId.argtypes = []
    _KERNEL32.GetCurrentThreadId.restype = wintypes.DWORD


def enable_dpi_awareness():
    """让窗口在高分屏上保持清晰（必须在创建 Tk 根窗口前调用）。"""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

def send_notification(title: str, message: str, app_name: str = "Python 程序"):
    """
    在 Windows 10 消息中心发送一条提醒。
    可在 .pyw 文件的其他位置调用此函数。

    参数:
        title: 通知标题
        message: 通知正文
        app_name: 显示在消息中心的应用名称
    """
    toaster = WindowsToaster(app_name)
    toast = Toast()
    toast.text_fields = [title, message]
    toaster.show_toast(toast)

def ceil_seconds(value):
    """向上取整到秒，并消除浮点累计误差（如 1500.0000000000018 → 1500）。"""
    return max(0, math.ceil(round(value, 6)))


def format_mmss(seconds):
    """把秒数格式化为 MM:SS（超过 99 分钟时分钟位自然变宽）。"""
    total = max(0, int(seconds))
    minutes, secs = divmod(total, 60)
    return f"{minutes:02d}:{secs:02d}"


def parse_minutes(text):
    """解析分钟输入；仅接受 1–600 的整数，不合法时返回 None。"""
    cleaned = text.strip()
    if not cleaned.isascii() or not cleaned.isdigit():
        return None
    value = int(cleaned)
    if MIN_MINUTES <= value <= MAX_MINUTES:
        return value
    return None


class CountdownTimer:
    """纯计时逻辑，不依赖界面，时钟和提醒接收器均可注入以便测试。"""

    def __init__(self, total_seconds, sink, clock=time.monotonic):
        self.total_seconds = int(total_seconds)
        self.sink = sink
        self.clock = clock
        self.running = False
        self.finished = False
        self.deadline = 0.0
        self.remaining = self.total_seconds
        self.period_mark = 0

    def _now(self, now):
        return self.clock() if now is None else now

    def reset(self, total_seconds):
        if self.running:
            raise RuntimeError("计时进行中不能重置时长")
        self.total_seconds = int(total_seconds)
        self.finished = False
        self.remaining = self.total_seconds
        self.period_mark = 0
        self.deadline = 0.0

    def start(self, now=None):
        now = self._now(now)
        self.running = True
        self.finished = False
        self.deadline = now + self.total_seconds
        self.period_mark = 0
        self.remaining = self.total_seconds

    def remaining_seconds(self, now=None):
        if not self.running:
            return self.remaining
        now = self._now(now)
        return ceil_seconds(self.deadline - now)

    def tick(self, now=None):
        """推进到当前时刻；返回 True 表示本次推进中计时完成。"""
        if not self.running:
            return False

        now = self._now(now)
        # 统一按微秒精度取整，避免浮点累计误差让 600.0 秒被算成 599.999999999 秒。
        left = round(self.deadline - now, 6)

        # 完成判定优先：整 10 分钟与结束时刻重合时，只发完成提醒。
        if left <= 0:
            self.running = False
            self.finished = True
            self.remaining = 0
            self.sink.finish(self.total_seconds // 60)
            return True

        elapsed = self.total_seconds - left
        due_mark = int(elapsed // PERIODIC_SECONDS)
        # 只有在严格早于结束时刻的整 10 分钟节点才发周期提醒。
        max_mark = (self.total_seconds - 1) // PERIODIC_SECONDS
        if due_mark > max_mark:
            due_mark = max_mark

        if due_mark > self.period_mark:
            # 若电脑休眠导致跳过多个节点，只提醒最近一个应到节点，不集中补弹。
            self.period_mark = due_mark
            self.sink.periodic(
                due_mark * 10,
                ceil_seconds(left),
                self.total_seconds // 60,
            )
        return False

    def stop(self, now=None):
        """结束计时并返回冻结后的剩余秒数。"""
        if not self.running:
            return self.remaining
        now = self._now(now)
        self.remaining = ceil_seconds(self.deadline - now)
        self.running = False
        return self.remaining


class NativeNotifier:
    """在独立线程中显示 Windows 原生置顶消息框。

    - 不阻塞 Tk 主循环；
    - 同一时刻只保留一个提醒框，新提醒会关闭旧提醒并顶置显示；
    - 线程设为守护线程，主窗口退出时不会阻止进程结束。
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._pending = None
        self._generation = 0
        self._worker_tid = None
        self._tid_ready = threading.Event()
        self._closed = False
        self._thread = threading.Thread(
            target=self._run, name="native-reminder", daemon=True
        )
        self._thread.start()
        self._tid_ready.wait(timeout=2.0)

    # ---- 对外接口（计时线程调用，立即返回） ----

    def periodic(self, elapsed_minutes, remaining_seconds, total_minutes):
        message = (
            f"已计时 {elapsed_minutes} 分钟，剩余 {format_mmss(remaining_seconds)}。\n\n"
            "点击“确定”继续专注。"
        )
        self._post("番茄计时提醒", message)

    def finish(self, total_minutes):
        message = f"设定的 {total_minutes} 分钟已结束。\n\n点击“确定”关闭提醒。"
        self._post("计时完成", message)

    def dismiss(self):
        """取消尚未显示或正在显示的提醒（点击“结束”、重新开始、关闭窗口时调用）。"""
        with self._lock:
            if self._closed:
                return
            self._generation += 1
            self._pending = None
        self._close_current_dialog()

    def close(self):
        with self._lock:
            self._closed = True
            self._generation += 1
            self._pending = None
        self._wake.set()
        self._close_current_dialog()
        self._thread.join(timeout=0.5)

    # ---- 内部实现 ----

    def _post(self, title, message):
        with self._lock:
            if self._closed:
                return
            self._generation += 1
            self._pending = (title, message)
        self._wake.set()
        # 若已有旧提醒框停留，关闭它，让工作线程立刻显示最新一条。
        self._close_current_dialog()

    def _run(self):
        self._worker_tid = int(_KERNEL32.GetCurrentThreadId())
        self._tid_ready.set()

        while True:
            self._wake.wait()
            self._wake.clear()

            with self._lock:
                note = self._pending
                self._pending = None
                closed = self._closed
                generation = self._generation

            if closed:
                return
            if note is None:
                continue

            # 取到通知后若又来了更新/取消，则丢弃这一条过时内容。
            with self._lock:
                if self._closed or generation != self._generation:
                    continue

            title, message = note
            _USER32.MessageBoxW(None, message, title, _MB_FLAGS)
            # MessageBoxW 返回后再循环：有新通知就显示，没有则继续等待。

    def _close_current_dialog(self):
        """关闭本通知线程当前打开的消息框（仅匹配对话框类 #32770）。"""
        tid = self._worker_tid
        if not tid:
            return

        def _enum_proc(hwnd, _lparam):
            class_name = ctypes.create_unicode_buffer(16)
            if _USER32.GetClassNameW(hwnd, class_name, 16) > 0:
                if class_name.value == "#32770" and _USER32.IsWindowVisible(hwnd):
                    _USER32.PostMessageW(hwnd, _WM_CLOSE, 0, 0)
            return True

        callback = _WNDENUMPROC(_enum_proc)
        _USER32.EnumThreadWindows(tid, callback, 0)


def make_tomato_icon():
    """在内存中画一个 32×32 的番茄小图标，不依赖也不生成任何图标文件。"""
    size = 32
    icon = tk.PhotoImage(width=size, height=size)

    # 果实：带高光与右下暗部的椭圆
    for y in range(size):
        for x in range(size):
            nx = (x + 0.5 - 16.0) / 13.2
            ny = (y + 0.5 - 19.5) / 10.2
            radius_sq = nx * nx + ny * ny
            if radius_sq > 1.0:
                continue
            if ((nx + 0.38) / 0.52) ** 2 + ((ny + 0.36) / 0.46) ** 2 <= 1.0:
                color = "#FF9B82"
            elif radius_sq > 0.62 and nx > 0.18 and ny > -0.05:
                color = "#C6442F"
            else:
                color = "#E2553A"
            icon.put(color, (x, y))

    # 茎
    for y in range(5, 11):
        for x in range(15, 18):
            icon.put("#4E875A" if x < 17 else "#3F754C", (x, y))

    # 叶片
    leaves = (
        (14, 9), (13, 8), (12, 8), (11, 7), (10, 7), (9, 6),
        (11, 9), (10, 9), (12, 10), (15, 10), (16, 11), (17, 11),
        (18, 10), (19, 8), (20, 8), (21, 7), (22, 7), (23, 6),
        (20, 9), (21, 9), (19, 11), (18, 9),
    )
    for x, y in leaves:
        icon.put("#4E875A", (x, y))

    return icon


class PomodoroApp:
    """主窗口与交互控制。"""

    def __init__(self, root):
        self.root = root
        self.root.withdraw()
        self.root.title(APP_TITLE)
        self.root.configure(bg=BG)
        self.root.resizable(False, False)

        self._scale = max(1.0, self.root.winfo_fpixels("1i") / 96.0)
        self._after_id = None
        self._ui_ready = False

        self._icon = make_tomato_icon()
        self.root.iconphoto(True, self._icon)

        self.var_minutes = tk.StringVar(value=str(DEFAULT_MINUTES))
        self._build_ui()

        self.notifier = NativeNotifier()
        self.timer = CountdownTimer(DEFAULT_MINUTES * 60, self.notifier)

        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.bind("<Return>", self._on_return)

        self._ui_ready = True
        self.var_minutes.trace_add("write", self._on_minutes_changed)
        self._on_minutes_changed()

        self._center_window()
        self.root.deiconify()

    # ---- 界面构建 ----

    def _px(self, value):
        return max(1, int(round(value * self._scale)))

    def _build_ui(self):
        px = self._px

        container = tk.Frame(self.root, bg=BG, padx=px(30), pady=px(20))
        container.pack(fill="both", expand=True)

        tk.Label(
            container,
            text=APP_TITLE,
            font=(FONT_UI, 13, "bold"),
            bg=BG,
            fg=TEXT,
        ).pack(pady=(px(1), px(0)))

        self.count_label = tk.Label(
            container,
            text=format_mmss(DEFAULT_MINUTES * 60),
            font=(FONT_NUM, 46, "bold"),
            bg=BG,
            fg=TEXT,
        )
        self.count_label.pack(pady=(px(4), px(2)))

        self.bar_width = px(304)
        self.bar_height = px(7)
        self.progress = tk.Canvas(
            container,
            width=self.bar_width,
            height=self.bar_height,
            bg=BG,
            highlightthickness=0,
            bd=0,
        )
        self.progress.pack(pady=(px(4), px(0)))
        self.progress.create_rectangle(
            0, 0, self.bar_width, self.bar_height, fill=TRACK, width=0
        )
        self._bar_fill = self.progress.create_rectangle(
            0, 0, self.bar_width, self.bar_height, fill=ACCENT, width=0
        )

        self.status_label = tk.Label(
            container,
            text="准备开始",
            font=(FONT_UI, 10),
            bg=BG,
            fg=MUTED,
        )
        self.status_label.pack(pady=(px(12), px(0)))

        input_row = tk.Frame(container, bg=BG)
        input_row.pack(pady=(px(18), px(14)))

        tk.Label(
            input_row,
            text="计时时长",
            font=(FONT_UI, 10),
            bg=BG,
            fg=STOPPED_FG,
        ).pack(side="left")

        self.spin = tk.Spinbox(
            input_row,
            from_=MIN_MINUTES,
            to=MAX_MINUTES,
            increment=1,
            textvariable=self.var_minutes,
            width=5,
            justify="center",
            font=(FONT_NUM, 12, "bold"),
            bg=WHITE,
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=ACCENT,
            buttonbackground=SECONDARY,
            disabledbackground=BG,
            disabledforeground=TEXT,
            wrap=False,
        )
        self.spin.pack(side="left", padx=px(10), ipady=px(4))

        tk.Label(
            input_row,
            text="分钟",
            font=(FONT_UI, 10),
            bg=BG,
            fg=STOPPED_FG,
        ).pack(side="left")

        button_row = tk.Frame(container, bg=BG)
        button_row.pack(fill="x")

        common_button = dict(
            font=(FONT_UI, 11, "bold"),
            relief="flat",
            bd=0,
            highlightthickness=0,
            padx=px(10),
            pady=px(9),
            takefocus=True,
        )
        self.start_btn = tk.Button(
            button_row,
            text="开始",
            command=self.on_start,
            bg=ACCENT,
            fg=WHITE,
            activebackground=ACCENT_ACTIVE,
            activeforeground=WHITE,
            disabledforeground=ACCENT_DISABLED_FG,
            cursor="hand2",
            **common_button,
        )
        self.start_btn.pack(side="left", expand=True, fill="x", padx=(0, px(6)))

        self.stop_btn = tk.Button(
            button_row,
            text="结束",
            command=self.on_stop,
            bg=SECONDARY_DISABLED_BG,
            fg=TEXT,
            activebackground=SECONDARY_ACTIVE,
            activeforeground=TEXT,
            disabledforeground=SECONDARY_DISABLED_FG,
            state=tk.DISABLED,
            cursor="arrow",
            **common_button,
        )
        self.stop_btn.pack(side="left", expand=True, fill="x", padx=(px(6), 0))

        self._bind_hover(self.start_btn, ACCENT, ACCENT_ACTIVE)
        self._bind_hover(self.stop_btn, SECONDARY, SECONDARY_ACTIVE)

    def _bind_hover(self, button, normal_bg, hover_bg):
        def on_enter(_event):
            if str(button.cget("state")) != tk.DISABLED:
                button.configure(bg=hover_bg)

        def on_leave(_event):
            if str(button.cget("state")) != tk.DISABLED:
                button.configure(bg=normal_bg)

        button.bind("<Enter>", on_enter, add="+")
        button.bind("<Leave>", on_leave, add="+")

    def _center_window(self):
        self.root.update_idletasks()
        width = self.root.winfo_reqwidth()
        height = self.root.winfo_reqheight()
        x = max(0, (self.root.winfo_screenwidth() - width) // 2)
        y = max(0, (self.root.winfo_screenheight() - height) // 2 - self._px(36))
        self.root.geometry(f"+{x}+{y}")

    # ---- 显示状态 ----

    def _set_status(self, text, color):
        self.status_label.configure(text=text, fg=color)

    def _render_remaining(self, remaining):
        self.count_label.configure(text=format_mmss(remaining))
        total = max(1, self.timer.total_seconds)
        fraction = min(1.0, max(0.0, remaining / total))
        self.progress.coords(
            self._bar_fill,
            0,
            0,
            int(round(self.bar_width * fraction)),
            self.bar_height,
        )

    def _set_running_ui(self, running):
        if running:
            self.spin.configure(state=tk.DISABLED)
            self.start_btn.configure(
                state=tk.DISABLED,
                bg=ACCENT_DISABLED_BG,
                cursor="arrow",
                disabledforeground=ACCENT_DISABLED_FG,
            )
            self.stop_btn.configure(
                state=tk.NORMAL,
                bg=SECONDARY,
                fg=TEXT,
                cursor="hand2",
            )
        else:
            self.spin.configure(state=tk.NORMAL)
            self.start_btn.configure(
                state=tk.NORMAL,
                bg=ACCENT,
                fg=WHITE,
                cursor="hand2",
            )
            self.stop_btn.configure(
                state=tk.DISABLED,
                bg=SECONDARY_DISABLED_BG,
                cursor="arrow",
            )

    # ---- 计时调度 ----

    def _cancel_tick(self):
        if self._after_id is not None:
            try:
                self.root.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None

    def _schedule_tick(self):
        self._cancel_tick()
        self._after_id = self.root.after(TICK_MS, self._on_tick)

    def _on_tick(self):
        self._after_id = None
        if not self.timer.running:
            return

        finished = self.timer.tick()
        if finished:
            self._show_completed()
            return

        self._render_remaining(self.timer.remaining_seconds())
        self._after_id = self.root.after(TICK_MS, self._on_tick)

    # ---- 事件处理 ----

    def _on_minutes_changed(self, *_args):
        if not self._ui_ready or self.timer.running:
            return
        minutes = parse_minutes(self.var_minutes.get())
        if minutes is None:
            return
        self.timer.reset(minutes * 60)
        self._render_remaining(self.timer.total_seconds)
        self._set_status("准备开始", MUTED)
        self.spin.configure(highlightbackground=BORDER, highlightcolor=ACCENT)

    def _on_return(self, _event=None):
        if not self.timer.running:
            self.on_start()

    def on_start(self):
        if self.timer.running:
            return

        minutes = parse_minutes(self.var_minutes.get())
        if minutes is None:
            self._set_status(
                f"请输入 {MIN_MINUTES}–{MAX_MINUTES} 的整数分钟", ERROR
            )
            self.spin.configure(highlightbackground=ERROR, highlightcolor=ERROR)
            self.spin.focus_set()
            self.root.bell()
            return

        self.spin.configure(highlightbackground=BORDER, highlightcolor=ACCENT)
        # 清掉上一次会话仍停留的提醒或待显示提醒。
        self.notifier.dismiss()

        self.timer.reset(minutes * 60)
        self.timer.start()
        self._set_running_ui(True)
        self._render_remaining(self.timer.total_seconds)
        self._set_status("计时中…", ACCENT_ACTIVE)
        self._schedule_tick()

    def on_stop(self):
        if not self.timer.running:
            return

        remaining = self.timer.stop()
        self._cancel_tick()
        self.notifier.dismiss()

        if remaining <= 0:
            # 截止时刻已到但最后一个刷新周期还没跑到时点击“结束”，按完成处理。
            self.timer.finished = True
            self._show_completed()
            self.notifier.finish(self.timer.total_seconds // 60)
            return

        self._set_running_ui(False)
        self._render_remaining(remaining)
        self._set_status(f"已结束，剩余 {format_mmss(remaining)}", STOPPED_FG)

    def _show_completed(self):
        self._cancel_tick()
        self.timer.running = False
        self.timer.remaining = 0
        self._set_running_ui(False)
        self._render_remaining(0)
        self._set_status("计时完成", ACCENT_ACTIVE)
        send_notification("番茄计时","计时完成","番茄时间")

    def on_close(self):
        self._cancel_tick()
        self.notifier.close()
        self.root.destroy()


def main():
    enable_dpi_awareness()
    root = tk.Tk()
    PomodoroApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()


