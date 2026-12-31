"""Local desktop launcher and non-interactive batch entry point."""

from __future__ import annotations

import argparse
import os
import queue
import sys
import threading
import time
import webbrowser
from pathlib import Path

from . import __version__, decoder, export, report
from .workspace import Workspace, safe_output


class Stopped(Exception):
    pass


def default_out(root: Path) -> Path:
    path = root.expanduser().resolve()
    if path.parent == path:
        drive = path.drive.rstrip(":").split("\\")[-1]
        return Path.home() / "Music Scenes" / (drive or "Library")
    return path.with_name(path.name + " - Scenes")


def _path(value: str) -> Path:
    """Accept both plain paths and Windows Explorer's Copy as path format."""
    value = value.strip()
    if value.startswith('"') and value.endswith('"'):
        value = value[1:-1]
    if not value.strip():
        raise ValueError("请先选择目录。")
    return Path(value).expanduser()


def _directories(root: Path, out: Path) -> tuple[Path, Path]:
    root = root.expanduser()
    if not root.is_dir():
        raise ValueError(f"找不到音乐目录，请检查路径。\n{root}")
    out = safe_output(root, out.expanduser())
    for directory in (out, safe_output(root, out / "playlists")):
        if directory.exists() and not directory.is_dir():
            raise ValueError(f"输出位置已被文件占用，请另选目录。\n{directory}")
    return root, out


def _model_status() -> str:
    try:
        from . import models
    except ImportError:
        return "缺少音频依赖，请安装项目的 audio 扩展"
    found = sum((models.DIRECTORY / name).is_file() for name in models.FILES)
    if not found:
        return "仅使用 DSP 声学分析 · 未安装模型"
    if found < len(models.FILES):
        return "模型文件不完整，请补齐后再运行"
    return "Discogs + Jamendo 本地模型 · DSP"


def _set_ffmpeg(filename: str) -> None:
    path = _path(filename)
    if (
        path.name.casefold() not in {"ffmpeg.exe", "ffmpeg"}
        or not path.is_file()
        or not os.access(path, os.X_OK)
    ):
        raise ValueError("请选择可执行的 ffmpeg.exe 或 ffmpeg 文件。")
    # No permanent PATH or registry changes. The decoder reads this override.
    os.environ["MSO_FFMPEG"] = str(path.resolve())


def _ffmpeg_ready() -> bool:
    try:
        decoder.ffmpeg()
        return True
    except (OSError, ValueError, RuntimeError):
        return False


def _step(stage: str, done: int, total: int) -> str:
    if not total:
        return stage
    return f"{stage}    {done:,} / {total:,} 首    ·    {done * 100 // total}%"


def process(root: Path, out: Path, xspf: bool, notify=lambda *args: None):
    """Run from a worker or the CLI. Keep previously exported files on cancellation."""
    root, out = _directories(root, out)
    notify("正在查找音频", 0, 0, str(root))
    ws = Workspace(
        root, out, state=out / "mso-state.db", progress=lambda *args: notify("正在读取标签", *args)
    )
    if not ws.tracks:
        raise ValueError("没有找到支持的音频文件，请检查曲库目录。")
    notify("准备音频分析", 0, 0, _model_status())
    phase = 0

    def progress(done, total, name):
        nonlocal phase
        if done == 0:
            phase += 1
        notify("补充分析" if phase > 1 else "分析声音", done, total, name)

    ws.autosort(progress, refine=True)
    notify("生成本地报告和歌单", 0, 0, str(out))
    settings = export.ExportSettings(m3u8=True, xspf=xspf, output_dir=out / "playlists")
    written = (
        ws.export(settings, include_sampler=True, side_paths=True) if ws.library.entries else []
    )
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
    app.title(f"音乐场景整理器  ·  v{__version__}")
    app.resizable(True, False)
    paper, ink, accent, muted, warn = "#f7f6f0", "#193933", "#126357", "#536860", "#9c451e"
    app.configure(bg=paper)
    panel = tk.Frame(app, bg=paper, padx=28, pady=22)
    panel.pack(fill="both", expand=True)
    panel.columnconfigure(0, weight=1)
    font = "Microsoft YaHei UI" if sys.platform == "win32" else "sans-serif"
    source = tk.StringVar(value=str(root or ""))
    suggested = str(default_out(root)) if root and root.is_dir() else ""
    target = tk.StringVar(value=str(out or suggested))
    extra = tk.BooleanVar(value=xspf)
    events = queue.SimpleQueue()
    cancel = threading.Event()
    running = closing = False
    started = 0.0
    page = None
    controls = []

    def label(text, row, size=10, color=ink, pad=(0, 0), bold=False, **kwargs):
        widget = tk.Label(
            panel,
            text=text,
            bg=paper,
            fg=color,
            anchor="w",
            font=(font, size, "bold" if bold else "normal"),
            **kwargs,
        )
        widget.grid(row=row, column=0, columnspan=2, sticky="ew", pady=pad)
        return widget

    def button(parent, text, fn, primary=False):
        return tk.Button(
            parent,
            text=text,
            command=fn,
            font=(font, 10, "bold"),
            bg=accent if primary else "#e1ebe4",
            fg="white" if primary else ink,
            activebackground=ink,
            activeforeground="white",
            relief="flat",
            bd=0,
            cursor="hand2",
            padx=14,
            pady=7,
        )

    label(f"MUSIC SCENES    /    v{__version__}", 0, 9, accent, bold=True)
    label("自动整理曲库", 1, 19, pad=(9, 2), bold=True)
    label("生成四个场景歌单、精选试听和未定风格列表。全程在本地处理，原文件只读。", 2, color=muted)

    def suggest(folder):
        nonlocal suggested
        if not target.get().strip() or target.get() == suggested:
            suggested = str(default_out(folder))
            target.set(suggested)

    def choose(var):
        chosen = filedialog.askdirectory(
            parent=app,
            title="选择音乐目录" if var is source else "选择输出目录",
            mustexist=var is source,
        )
        if chosen:
            var.set(str(Path(chosen)))
            if var is source:
                suggest(Path(chosen))

    for row, title, var in (
        (3, "音乐目录   ·   包括子文件夹", source),
        (5, "输出目录   ·   歌单、报告和缓存", target),
    ):
        label(title, row, pad=(15, 5), bold=True)
        entry = tk.Entry(
            panel,
            textvariable=var,
            width=53,
            font=(font, 10),
            relief="flat",
            bg="#ffffff",
            fg=ink,
            highlightthickness=1,
            highlightbackground="#d5ded6",
            highlightcolor=accent,
        )
        entry.grid(row=row + 1, column=0, sticky="nsew", ipady=5)
        picker = button(panel, "浏览…", lambda v=var: choose(v))
        picker.grid(row=row + 1, column=1, padx=(10, 0))
        controls.extend([entry, picker])

    option = tk.Checkbutton(
        panel,
        text="同时导出 XSPF",
        variable=extra,
        fg=ink,
        bg=paper,
        activebackground=paper,
        font=(font, 10),
    )
    option.grid(row=7, column=0, sticky="w", pady=(10, 4))
    controls.append(option)
    label(_model_status(), 8, 9, muted, (2, 8))
    status = label("就绪", 9, pad=(8, 6), bold=True)
    elapsed = tk.Label(panel, bg=paper, fg=muted, font=(font, 9))
    elapsed.grid(row=9, column=1, sticky="e", pady=(8, 6))
    style = ttk.Style()
    if "clam" in style.theme_names():
        style.theme_use("clam")
    style.configure(
        "Horizontal.TProgressbar",
        background=accent,
        troughcolor="#dfe6de",
        borderwidth=0,
        thickness=8,
        lightcolor=accent,
        darkcolor=accent,
    )
    bar = ttk.Progressbar(panel, maximum=100)
    bar.grid(row=10, column=0, columnspan=2, sticky="ew")
    detail = label("再次运行时复用缓存，更新同名歌单和报告。", 11, 9, muted, (6, 16), width=1)
    actions = tk.Frame(panel, bg=paper)
    actions.grid(row=12, column=0, columnspan=2, sticky="ew")

    def show_error(exc):
        status.configure(text="未完成", fg=warn)
        detail.configure(text="修正问题后可直接重试。已缓存的分析进度会保留。")
        messagebox.showerror("整理未完成", str(exc) or type(exc).__name__, parent=app)

    def locate():
        filename = filedialog.askopenfilename(
            parent=app,
            title="选择本机的 FFmpeg 解码器",
            filetypes=[("FFmpeg", "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg")],
        )
        if not filename:
            return False
        try:
            _set_ffmpeg(filename)
            decoder.ffmpeg()
        except (OSError, ValueError, RuntimeError) as exc:
            show_error(exc)
            return False
        status.configure(text="解码器已就绪", fg=ink)
        detail.configure(text="本次运行使用 " + filename)
        locate_button.configure(text="更换 FFmpeg…")
        return True

    locate_button = button(panel, "更换 FFmpeg…", locate)
    locate_button.configure(bg=paper, fg=accent, padx=2, pady=0, font=(font, 9, "bold"))
    locate_button.grid(row=8, column=0, columnspan=2, sticky="e", pady=(2, 8))
    controls.append(locate_button)
    if not _ffmpeg_ready():
        locate_button.configure(text="选择 FFmpeg…")
        status.configure(text="需要 FFmpeg 解码器", fg=warn)
        detail.configure(text="可选择本机的 ffmpeg.exe，或把它放在本程序旁边。")
    elif root and not root.is_dir():
        status.configure(text="找不到音乐目录", fg=warn)
        detail.configure(text="请检查路径，或点击「浏览」选择音乐目录。")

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
            events.put(("error", exc))

    def start():
        nonlocal running, started, page
        if running or closing:
            return
        if not source.get().strip():
            choose(source)
        if not source.get().strip():
            return
        try:
            folder = _path(source.get())
            suggest(folder)
            folder, destination = _directories(folder, _path(target.get()))
            if not _ffmpeg_ready() and not locate():
                return
        except (OSError, ValueError, RuntimeError) as exc:
            show_error(exc)
            return

        running, started = True, time.monotonic()
        if page and page.parent != destination:
            page = None
        cancel.clear()
        for control in controls + [run, view, reveal]:
            control.configure(state="disabled")
        view.pack_forget()
        reveal.pack_forget()
        stop.pack(side="left")
        stop.configure(text="停止并保留进度", state="normal")
        run.configure(text="正在整理…")
        status.configure(text="准备扫描", fg=ink)
        detail.configure(text=str(folder))
        bar["value"] = 0
        threading.Thread(
            target=worker, args=(folder, destination, extra.get()), daemon=True
        ).start()

    def request_stop():
        if running:
            cancel.set()
            stop.configure(text="正在停止…", state="disabled")
            status.configure(text="正在停止，请稍候…")

    def poll():
        nonlocal running, page
        if running:
            seconds = int(time.monotonic() - started)
            elapsed.configure(text=f"{seconds // 60:02d}:{seconds % 60:02d}")
        while not events.empty():
            what, data = events.get()
            if what == "step":
                # Cached libraries can produce thousands of updates per second.
                if cancel.is_set() or not events.empty():
                    continue
                stage, i, n, name = data
                status.configure(text=_step(stage, i, n))
                if not n and str(bar["mode"]) != "indeterminate":
                    bar.configure(mode="indeterminate")
                    bar.start()
                elif n:
                    bar.stop()
                    bar.configure(mode="determinate", value=i * 100 / n)
                detail.configure(text=name if len(name) < 52 else "…" + name[-51:])
                continue

            running = False
            if closing:
                app.destroy()
                return
            bar.stop()
            bar.configure(mode="determinate", value=100 if what == "done" else 0)
            stop.pack_forget()
            view.pack(side="left")
            reveal.pack(side="left", padx=8)
            for control in controls:
                control.configure(state="normal")
            run.configure(text="自动整理并导出 M3U8", state="normal")
            if what == "done":
                page, count, failed, hits = data
                status.configure(
                    text=f"已归类 {count:,} 首   ·   缓存命中 {hits:,} 首   ·   异常 {failed:,} 首",
                    fg=ink if count else warn,
                )
                detail.configure(
                    text="打开报告试听并查看分类依据。"
                    if count
                    else "没有可用音频，原歌单已保留。请查看异常报告。"
                )
            elif what == "stop":
                status.configure(text="已停止")
                detail.configure(text="下次选择相同的输出目录即可继续。")
            else:
                show_error(data)
            if page and page.is_file():
                view.configure(state="normal")
                reveal.configure(state="normal")
        app.after(120, poll)

    def close():
        nonlocal closing
        closing = True
        if running:
            request_stop()
        else:
            app.destroy()

    def open_result(directory=False):
        path = page.parent if directory else page
        try:
            if sys.platform == "win32":
                os.startfile(path)
            elif not webbrowser.open(path.as_uri()):
                raise OSError("找不到可用的浏览器。")
        except (OSError, webbrowser.Error) as exc:
            messagebox.showerror("无法打开", f"{path}\n{exc}", parent=app)

    run = button(actions, "自动整理并导出 M3U8", start, True)
    run.pack(side="right")
    stop = button(actions, "停止并保留进度", request_stop)
    view = button(actions, "打开报告", open_result)
    view.pack(side="left")
    reveal = button(actions, "输出目录", lambda: open_result(True))
    reveal.pack(side="left", padx=8)
    view.configure(state="disabled")
    reveal.configure(state="disabled")
    app.protocol("WM_DELETE_WINDOW", close)
    app.update_idletasks()
    app.minsize(app.winfo_reqwidth(), app.winfo_reqheight())
    poll()
    if root and root.is_dir():
        # A dropped directory enters the same guarded start action as a click.
        app.after_idle(start)
    app.mainloop()
    return 0


def _emit(stream, text: str) -> None:
    # PyInstaller windowed executables can have neither standard stream.
    if stream is None:
        return
    try:
        if hasattr(stream, "buffer") and not stream.isatty():
            stream.buffer.write((text + "\n").encode("utf-8", errors="replace"))
            stream.buffer.flush()
        else:
            print(text, file=stream, flush=True)
    except (OSError, UnicodeError):
        # A closed status pipe must not abort an in-progress export.
        pass


def _batch_progress(stage, done, total, name):
    if done in (0, 1, total) or done % 50 == 0:
        _emit(sys.stderr, _step(stage, done, total) + (f"    {name}" if name else ""))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="自动整理曲库并导出 M3U8 与本地 HTML 报告")
    parser.add_argument("--version", action="version", version=f"MusicScene {__version__}")
    parser.add_argument("root", nargs="?", type=_path, help="音乐目录，传入后自动开始")
    parser.add_argument("--out", type=_path, help="输出目录，默认与音乐目录同级")
    parser.add_argument("--xspf", action="store_true", help="同步导出 XSPF")
    parser.add_argument("--batch", action="store_true", help="无需窗口，完成后退出")
    try:
        args = parser.parse_args(argv)
        if not args.batch:
            return window(args.root, args.out, args.xspf)
        if args.root is None:
            raise ValueError("--batch 需要指定音乐目录。")
        page, count, failed, hits = process(
            args.root,
            args.out or default_out(args.root),
            args.xspf,
            _batch_progress,
        )
        _emit(sys.stdout, f"已归类 {count} 首，缓存命中 {hits} 首，异常 {failed} 首。\n{page}")
        return 0 if count else 1
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        # Do not invoke Tk or raise an unhandled PyInstaller dialog in batch mode.
        _emit(sys.stderr, f"MusicScene · {str(exc) or type(exc).__name__}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
