"""Local Windows launcher. The single action runs analysis, cache and export."""

from __future__ import annotations

import argparse
import os
import queue
import sys
import threading
import time
import webbrowser
from pathlib import Path

from . import export, report
from .workspace import Workspace, safe_output


class Stopped(Exception):
    pass


def default_out(root: Path) -> Path:
    path = root.resolve()
    if path.parent == path:
        return Path.home() / "Music Scenes" / (path.drive.rstrip(":") or "Library")
    return path.with_name(path.name + " - Scenes")


def process(root: Path, out: Path, xspf: bool, notify=lambda *args: None):
    """Run from a worker or the CLI. Keep previously exported files on cancellation."""
    out = safe_output(root, out)
    playlists = safe_output(root, out / "playlists")
    notify("正在查找音频", 0, 0, str(root))
    ws = Workspace(root, out, state=out / "mso-state.db",
                   progress=lambda *args: notify("正在读取标签", *args))
    if not ws.tracks:
        raise ValueError("没有找到支持的音频文件，请检查曲库目录。")
    notify("正在加载本地模型", 0, len(ws.tracks), "")
    ws.autosort(lambda *args: notify("正在分析声音", *args), refine=True)
    notify("正在生成歌单", len(ws.tracks), len(ws.tracks), "")
    settings = export.ExportSettings(m3u8=True, xspf=xspf, output_dir=playlists)
    written = ws.export(settings, include_sampler=True, side_paths=True) if ws.library.entries else []
    page = out / "scenes.html"
    export.atomic_write(page, report.render(ws, written))
    return page, len(ws.library.entries), len(ws.errors), ws.audio_hits


def window(root: Path | None, out: Path | None, xspf: bool) -> int:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.SetProcessDPIAware()

    app = tk.Tk()
    app.title("音乐场景整理器")
    app.resizable(True, False)
    paper, ink, accent, muted = "#f7f6f0", "#193933", "#126357", "#61736d"
    app.configure(bg=paper)
    panel = tk.Frame(app, bg=paper, padx=30, pady=24)
    panel.pack(fill="both", expand=True)
    panel.columnconfigure(0, weight=1)
    font = "Microsoft YaHei UI" if sys.platform == "win32" else "sans-serif"
    source = tk.StringVar(value=str(root or ""))
    target = tk.StringVar(value=str(out or (default_out(root) if root else "")))
    extra = tk.BooleanVar(value=xspf)
    events = queue.SimpleQueue()
    cancel = threading.Event()
    page = None
    running = False

    def label(text, row, size=10, color=ink, pad=(0, 0), bold=False):
        widget = tk.Label(panel, text=text, bg=paper, fg=color, anchor="w",
                          font=(font, size, "bold" if bold else "normal"))
        widget.grid(row=row, column=0, columnspan=2, sticky="ew", pady=pad)
        return widget

    def button(parent, text, fn, primary=False):
        return tk.Button(parent, text=text, command=fn, font=(font, 10, "bold"),
                         bg=accent if primary else "#e1ebe4", fg="white" if primary else ink,
                         activebackground=ink, activeforeground="white",
                         relief="flat", bd=0, cursor="hand2", padx=15, pady=7)

    label("MUSIC   /   SCENES                                      本地处理   ·   原文件只读", 0, 9, accent, bold=True)
    label("按四种场景自动整理曲库", 1, 19, pad=(10, 2), bold=True)
    label("按声音和偏好自动归类，附带精选试听和未定风格列表。", 2, color=muted)
    controls = []

    def choose(var):
        chosen = filedialog.askdirectory(title="选择曲库" if var is source else "选择输出目录")
        if not chosen:
            return
        previous = default_out(Path(source.get())) if source.get() else None
        var.set(str(Path(chosen)))
        if var is source and (not target.get() or Path(target.get()) == previous):
            target.set(str(default_out(Path(chosen))))

    for row, title, var in ((3, "音乐目录   ·   包括子文件夹", source), (5, "输出目录   ·   歌单、报告和缓存", target)):
        label(title, row, pad=(18, 6), bold=True)
        entry = tk.Entry(panel, textvariable=var, width=51, font=(font, 10), relief="flat",
                         bg="#ffffff", fg=ink, highlightthickness=1,
                         highlightbackground="#d5ded6", highlightcolor=accent)
        entry.grid(row=row+1, column=0, sticky="nsew", ipady=5)
        picker = button(panel, "浏览…", lambda v=var: choose(v))
        picker.grid(row=row+1, column=1, padx=(10, 0))
        controls.extend([entry, picker])

    option = tk.Checkbutton(panel, text="同时导出 XSPF", variable=extra, fg=ink, bg=paper,
                            activebackground=paper, font=(font, 10))
    option.grid(row=7, column=0, sticky="w", pady=(12, 6))
    controls.append(option)
    status = label("就绪", 8, pad=(10, 6), bold=True)
    style = ttk.Style()
    style.theme_use("clam")
    style.configure("Horizontal.TProgressbar", background=accent, troughcolor="#dfe6de",
                    borderwidth=0, thickness=8, lightcolor=accent, darkcolor=accent)
    bar = ttk.Progressbar(panel, maximum=100)
    bar.grid(row=9, column=0, columnspan=2, sticky="ew")
    detail = label("再次运行时复用已分析的曲目，更新同名歌单。", 10, 9, muted, (6, 18))
    actions = tk.Frame(panel, bg=paper)
    actions.grid(row=11, column=0, columnspan=2, sticky="ew")
    started = 0.0

    def worker(folder, destination, with_xspf):
        def progress(stage, i, n, name):
            if cancel.is_set():
                raise Stopped()
            events.put(("step", (stage, i, n, name)))

        try:
            events.put(("done", process(folder, destination, with_xspf, progress)))
        except Stopped:
            events.put(("stop", None))
        except Exception as exc:
            events.put(("error", str(exc) or type(exc).__name__))

    def start():
        nonlocal running, started
        if running:
            cancel.set()
            run.configure(text="正在停止…", state="disabled")
            return
        if not source.get().strip():
            choose(source)
        if not source.get().strip():
            return
        folder = Path(source.get().strip().strip('"')).expanduser()
        if not folder.is_dir():
            messagebox.showerror("无法读取", "请选择一个存在的音乐目录。")
            return
        if not target.get().strip():
            target.set(str(default_out(folder)))
        destination = Path(target.get().strip().strip('"')).expanduser()
        running, started = True, time.monotonic()
        cancel.clear()
        for control in controls + [view, reveal]:
            control.configure(state="disabled")
        bar["value"] = 0
        run.configure(text="停止并保留进度")
        threading.Thread(target=worker, args=(folder, destination, extra.get()), daemon=True).start()

    def poll():
        nonlocal running, page
        while not events.empty():
            what, data = events.get()
            if what == "step":
                stage, i, n, name = data
                elapsed = int(time.monotonic() - started)
                status.configure(text=f"{stage}    {i} / {n}     ·     {elapsed} 秒" if n else stage)
                bar["value"] = i * 100 / max(n, 1)
                detail.configure(text=name if len(name) < 52 else "…" + name[-51:])
                continue
            running = False
            for control in controls:
                control.configure(state="normal")
            run.configure(text="自动整理并导出 M3U8", state="normal")
            if what == "done":
                page, count, failed, hits = data
                status.configure(text=f"已归类 {count} 首    ·    复用缓存 {hits} 首    ·    异常 {failed} 首")
                detail.configure(text="打开报告查看结果和分类依据。" if count else "没有可用音频，原歌单已保留。请查看异常报告。")
                view.configure(state="normal")
                reveal.configure(state="normal")
            elif what == "stop":
                status.configure(text="已停止")
                detail.configure(text="已完成的分析保存在输出目录，再次运行即可继续。")
            else:
                status.configure(text="未完成")
                detail.configure(text="请检查曲库和输出目录。")
                messagebox.showerror("整理未完成", data)
        app.after(120, poll)

    def close():
        if running:
            cancel.set()
            status.configure(text="正在停止，请稍候…")
            app.after(250, close)
        else:
            app.destroy()

    run = button(actions, "自动整理并导出 M3U8", start, True)
    run.pack(side="right")
    view = button(actions, "打开报告", lambda: webbrowser.open(page.as_uri()))
    view.pack(side="left")
    reveal = button(actions, "输出目录", lambda: os.startfile(page.parent) if sys.platform == "win32"
                    else webbrowser.open(page.parent.as_uri()))
    reveal.pack(side="left", padx=8)
    view.configure(state="disabled")
    reveal.configure(state="disabled")
    app.protocol("WM_DELETE_WINDOW", close)
    app.update_idletasks()
    app.minsize(app.winfo_reqwidth(), app.winfo_reqheight())
    poll()
    if root and root.is_dir():
        app.after(250, start)
    app.mainloop()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="自动整理曲库并导出 M3U8 与本地 HTML 报告")
    parser.add_argument("root", nargs="?", type=Path, help="音乐目录，传入后自动开始")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--xspf", action="store_true")
    parser.add_argument("--batch", action="store_true", help="无需窗口，完成后退出")
    args = parser.parse_args()
    if not args.batch:
        return window(args.root, args.out, args.xspf)
    if not args.root:
        parser.error("--batch requires a music directory")
    _, count, _, _ = process(args.root, args.out or default_out(args.root), args.xspf)
    return 0 if count else 1


if __name__ == "__main__":
    raise SystemExit(main())
