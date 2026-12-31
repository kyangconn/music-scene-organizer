# 开发与手动发布

发布过程完全在本地执行，工具不会推送 Git、创建标签或上传文件。

## 项目结构

| 路径 | 职责 |
| --- | --- |
| `src/mso_analyzer/cli.py`、`config.py`、`text_report.py` | 命令分发、配置与文本结果 |
| `desktop.py`、`workspace.py` | 桌面交互、任务编排、SQLite 缓存 |
| `inspect_library.py`、`tags.py`、`genres.py` | 只读扫描、统计、标签读取与规范化 |
| `acoustics.py`、`model_files.py`、`models.py` | 解码、模型安装校验与本地推理 |
| `presets.py`、`preferences.py`、`routing.py` | 标签规则、个人偏好、声学评分与补充分析 |
| `export.py`、`sampler.py`、`report.py`、`report.html`、`summary.py` | 歌单、交互式报告与可分享摘要 |
| `tests/`、`tools/` | 单元测试、合成音频、打包脚本 |

## 准备与验证

在项目根目录使用 uv 和 Python 3.11+。确保 `ffmpeg -version` 可执行。Windows 构建推荐使用带 Tcl/Tk 的 64 位标准 CPython。安装命令会下载依赖和缺失的模型，测试本身只用本地合成数据。

```bash
uv sync --frozen --extra audio --group release
uv run --frozen --extra audio mso models --download
uv run --frozen --extra audio mso models --verify
uv run --frozen ruff check src tests tools
uv run --frozen ruff format --check src tests tools
uv run --frozen --extra audio python -W error -m unittest discover -s tests
uv run --frozen --extra audio python tools/smoke.py --count 32
```

冒烟测试会生成临时测试信号和损坏文件，连续运行两次，检查输出唯一性、异常隔离、缓存与原文件内容。需要保留测试结果时可追加 `--keep 新目录`。不要指定真实曲库。Mutagen 仅用于构建测试数据。

## 本地构建

1. 在 `src/mso_analyzer/__init__.py` 设置版本，更新 `CHANGELOG.md`、README 下载示例和发布说明。修改依赖或版本后运行 `uv lock` 并检查差异。
2. 确认根目录 `models/` 中的四个原版文件校验通过。若更换模型，必须核对来源、许可、文件摘要、输入输出和缓存版本。
3. 在 Windows x64 上执行下方命令，一次构建两个平台的发布文件。

```bash
uv run --frozen --extra audio --group release python tools/release.py
```

单独打 Linux 包可用 `uv run --frozen --extra audio python tools/release.py --target linux`。单独打 Windows 包则在上面双平台命令末尾追加 `--target windows`。输出目录按目标区分，不会自动清理以前版本。单目标运行生成的校验文件只包含该目标。

完整构建在 `dist/v0.3.0/all/` 生成三个文件。

- `MusicScene-0.3.0-windows-x64.zip` 包含单文件程序、安装说明与运行时许可。
- `MusicScene-0.3.0-linux.tar.gz` 包含 Bash 入口、运行源码、模型、依赖哈希与安装说明。
- `SHA256SUMS` 对应上述两个压缩包。在同一目录使用 `sha256sum -c SHA256SUMS`，或用 PowerShell 的 `Get-FileHash` 对照。

**发布前请在独立目录解压验证。** Windows 下检查文件夹拖放、FFmpeg 缺失提示和批处理退出码。Linux 下运行 `bash run-linux.sh --check`，用小样本检查歌单和报告，并确认重复运行命中缓存。新建或改名的应用模块须同步更新 `tools/release.py` 的 Linux 文件清单。

## 在 GitHub 手动上传

1. 检查 `git status` 与 `git diff --cached`。只提交源码、文档、测试和锁文件。推送准备发布的提交。不要从 `bin/` 或个人输出目录选文件。
2. 打开 [新建 Release](https://github.com/kyangconn/music-scene-organizer/releases/new)，选择或创建标签 `v0.3.0`，确认 Target 指向刚推送的提交。
3. 将 [发布说明](release-notes.md) 填入描述，把 `dist/v0.3.0/all/` 里的两个压缩包和校验文件一起拖入附件区。先保存草稿，确认内容、版本及附件，再发布。
4. 使用无登录窗口检查 [Releases 页面](https://github.com/kyangconn/music-scene-organizer/releases)，下载附件并核对 SHA-256。GitHub 自动生成的 Source code 不含模型。

参考 [GitHub 关于手动管理发布的说明](https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository)。
