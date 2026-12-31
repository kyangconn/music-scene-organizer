# 命令与配置

## 运行方式

Windows 和 Linux 发布包的操作见 [README](../README.md)。以下示例面向源码用户，在项目根目录执行。使用 uv 时，在命令前加 `uv run --frozen --no-dev --extra audio`。普通 Python 用户可使用 3.11 及以上版本的虚拟环境。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[audio]"
mso models --download
mso models --verify
```

PowerShell 中用 `python -m venv .venv` 创建环境，执行 `.\.venv\Scripts\Activate.ps1` 激活。只需要扫描、统计和标签整理时，可用 `python -m pip install -e .` 并省略模型步骤。`mso-analyze` 是旧版命令的兼容名称。

| 命令 | 用途 |
| --- | --- |
| `mso --version` | 显示程序版本 |
| `mso scan --root ./music --list` | 列出音乐文件、总数量和字节数。`--min-file-age-seconds 30` 可跳过刚修改的文件 |
| `mso stats --root ./music --top 0 --json` | 显示所有流派、艺人、年份、覆盖率及异常，默认只列前 25 项 |
| `mso vocabulary --root ./music` | 检查原始标签如何匹配词典 |
| `mso models --download` | 从 MTG 下载缺失或校验失败的模型和标签表。原文件校验通过时直接复用 |
| `mso models --verify` | 离线检查模型，不下载 |
| `mso organize --root ./music --out ./out --m3u8` | 只按标签整理，允许待确认和四类之外的结果 |
| `mso organize --root ./music --out ./out --auto --refine --m3u8` | 逐首分析声音，缓存进度并生成歌单及 HTML 报告 |
| `mso-desktop` | 启动图形界面，可选 XSPF。只使用窗口中的目录选项，不读取 YAML |

`scan`、`stats` 支持 `--no-recursive` 和 `--json`。每次指定一个目录，默认递归，跳过子目录中的符号链接和 Windows 目录联接。支持扫描 FLAC、MP3、M4A、OGG、Opus、WAV、AIFF、WMA、AAC、APE、DSF、WavPack 等文件。实际可读性受文件容器、标签和本机解码器影响。AAC、APE、DSF、WV 等格式的标签回退读取也需要 FFmpeg。

## 整理命令的选项

`organize` 读取当前工作目录的 `mso.yaml`，或通过 `--config 文件路径` 指定配置，模板见 [config-example.yaml](../config-example.yaml)。命令行优先。路径相对于当前工作目录，配置中的缓存文件和歌单子目录相对于 `--out`。请让输出、缓存和歌单位于音乐目录外。原 Go 配置中的无效字段会被拒绝，升级时请对照新模板。

| 选项 | 行为 |
| --- | --- |
| `--root`、`--out` | 曲库根目录和输出目录。输出默认在 `./out`，整理始终递归 |
| `--auto` | 启用本地声学分析，默认打开缓存。需要 audio 依赖和 FFmpeg |
| `--refine` | 对分数接近、移除一个片段后结果变化、标签与声音有分歧的曲目增加采样 |
| `--state`、`--no-state` | 打开或关闭磁盘缓存，默认文件名为 `mso-state.db` |
| `--m3u8`、`--xspf` | 两种格式可分别启用，目录默认是 `playlists`。默认相对路径，Windows 跨盘时回退绝对路径 |
| `--path-mode absolute` | 两种歌单都用绝对路径 |
| `--sampler`、`--side-paths` | 导出精选试听或未定风格列表。需要启用自动模式和至少一种歌单格式 |
| `--pending-playlist` | 导出标签模式下的待确认列表，需启用歌单格式 |
| `--auto-threshold`、`--review-margin` | 调整标签模式的最低证据占比及领先分差 |
| `--json` | 向标准输出写入含路径及逐曲依据的 UTF-8 JSON。进度写入标准错误 |
| `--share-summary` | 在输出目录生成固定字段的计数和均值，不写入单曲标识、路径或原始错误信息 |

## 下载、离线运行与缓存

- Linux 源码用户可先运行 `bash run-linux.sh --setup` 下载模型。发布包已内置模型。`--check` 会准备 Python 环境并离线校验模型。Linux 脚本首次安装 Python 依赖需要包源，已有环境可用 `MSO_PYTHON` 指定解释器。
- 在源码树运行时模型默认放在根目录的 `models/`。安装 wheel 时使用 `$XDG_DATA_HOME/mso/models`，未设置时回退到 `~/.local/share/mso/models`。Windows 使用 `%LOCALAPPDATA%\mso\models`。可用 `MSO_MODEL_DIR` 统一指定另一个目录。
- Windows 程序优先读取 `MSO_FFMPEG`，然后查找与程序同目录的 `ffmpeg.exe` 和 PATH。源码用户可设置 `MSO_FFMPEG` 为可执行文件路径。
- 模型文件全部缺失时，直接调用 Python 自动分类可使用较弱的 DSP 模式，报告会标明。安装不完整或校验异常会报错。Linux 启动脚本要求完整模型。
- 同一绝对路径、大小、修改时间和特征提取版本命中缓存。中途停止可重跑同一命令，程序逐首保存，尽量使用已有的最完整特征。旧版 V3 缓存可继续使用。需要强制重读标签时请使用新输出目录或 `--no-state`。
- 每种已开启的歌单独立刷新。同名场景变空时会清空旧歌单中的条目。全部文件无法分析时保留原有歌单并返回失败。停止或失败后请查看当前运行的日志。

## 如何理解分类

FFmpeg 将音频转为 16 kHz 单声道信号。默认在约 20%、50%、80% 处各取最多 6.2 秒。需要时再补六段。整曲分析限制在 20 分钟内，超出上限的歌曲仍可通过片段归类。相邻短片段只在整曲时间连续时做有限平滑。

[声学评分](../src/mso_analyzer/routing.py) 综合节奏、音色、风格与情绪。[偏好规则](../src/mso_analyzer/preferences.py) 再考虑标签和明确的曲名或专辑线索。艺人不参与场景判断。预设 ID 保持稳定，`bass_impact` 代表「震撼我自己」，低频能量只是其中一项证据。四类没有数量配额。

主歌单包含所有成功分析的曲目。音频损坏、采样过短或全静音时会列出异常。只有补充分析失败时保留上一轮结果。自动模式的 Markdown 详情在 `scene-report.md`，标签模式在 `needs-review.md`。分类分数未经个人听感校准，不能当作正确率。

## 常见问题

- **没有找到音频**　检查路径是否存在、文件是否可读，先运行 `mso scan --root ./music --list`。
- **无法试听**　报告引用原机文件。请在曲库所在电脑打开本地 HTML，或将歌单导入支持该格式的播放器。服务器生成的报告不会把音频传回浏览器。
- **模型校验失败**　检查模型目录是否可写，显式运行 `mso models --download`。不要把不匹配的文件改名后直接替换。
- **退出状态**　0 表示命令成功，个别文件仍可能异常。1 表示没有可用曲目。2 表示参数、环境或处理失败。130 表示用户中断。
