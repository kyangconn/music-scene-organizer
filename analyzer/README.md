# 本地自动分类

[Windows 单文件版](../README.md)包含模型和 FFmpeg。源码版有两种模式。

- `organize --auto` 在本机解码并逐首归类。每个提取到有效声音的文件进入一个场景，证据较弱也不需要填表。音频和标签不会上传。
- `organize` 保留旧版标签规则，适用于检查标签。它会留下待确认及四类以外的曲目，专辑多数只给建议。

## 从源码运行

### Linux

**已经跑过第二版时**，在原项目根目录解压第三版补丁，保留上次的模型和环境。下面的示例复用项目 `output-2/mso-state.db` 中的缓存，重跑会更新同名歌单及报告。若想保留上次的输出，可新建目录，单独复制已关闭的缓存数据库，再指定新目录。

```bash
unzip -o ~/mso-linux-scenes-v3.zip
bash run-linux.sh "/data/Shared/Music" "$PWD/output-2"
```

**从旧 Git 版本首次部署时**，依次解压第一版、第二版与第三版。

在已有仓库根目录解压以 `6df710c` 为基线的增量包。ZIP 内直接从 `analyzer/` 等相对路径开始，包含两个模型和类别文件。请先用 `git status --short` 确认本地改动，必要时备份。保留旧项目的 `analyzer/src/mso_analyzer/__main__.py` 等未改动文件。

```bash
unzip -o ~/mso-linux-6df710c.zip
unzip -o ~/mso-linux-refine-v2.zip
unzip -o ~/mso-linux-scenes-v3.zip
bash run-linux.sh --check
bash run-linux.sh "/data/Shared/Music" "$HOME/mso-output"
```

- 用实际曲库路径替换示例。第二个位置是可写的输出目录，必须在曲库之外。中断后重复运行相同命令即可续跑。无需图形环境。
- 需要 Bash、PATH 中的 `ffmpeg` 和 uv 或 Python 3.11+（含 venv、pip）。例如 Debian 12 上可用 `sudo apt install unzip ffmpeg python3-venv`。使用 uv 时可由它自动准备兼容 Python。首次安装 Python 依赖需要可用的包源，后续环境相同即可离线运行。增量 ZIP 已含模型，无需重复下载。
- 脚本使用独立的 `analyzer/.venv-linux`，不改动现有的 `.venv`。可用 `MSO_PYTHON=/absolute/path/to/python bash run-linux.sh --check` 直接使用已装好 audio 依赖的解释器。脚本从 `analyzer/src` 加载源码，读取本地模型，`--check` 会核对文件并加载两个 ONNX 模型。
- 若从单纯的 Git 检出运行而没有模型，先在 `analyzer` 中运行下文的 `tools/fetch_models.py`。启动脚本要求完整模型，不会静默降级。脚本沿用当前工作目录的 `mso.yaml`，并显式开启 `--auto --refine --state --m3u8 --xspf --sampler --side-paths --share-summary`。
- 本地报告 `scenes.html` 的试听链接指向分析机器上的文件。若只想公开分布统计，上传 `share-summary.json` 即可。它包含各场景的总数、无标签数、弱证据数、分段或标签分歧数、异常计数等。至少 5 个有效样本才会输出对应指标均值。分歧率不能当作误判率。

### 其他安装方式

在 `analyzer` 目录使用标准 CPython 3.11 或更新版本和可在 PATH 中找到的 FFmpeg。安装为可编辑项目，以便从仓库读取模型。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[audio]"
.\.venv\Scripts\python.exe tools\fetch_models.py
.\.venv\Scripts\python.exe -m mso_analyzer organize --root "D:\Music" --out "D:\Music - Scenes" --auto --m3u8 --xspf
```

已安装 uv 时也可以运行以下命令。

```powershell
uv run --extra audio python tools/fetch_models.py
uv run --extra audio mso-analyze organize --root "D:\Music" --out "D:\Music - Scenes" --auto --m3u8
uv run --extra audio mso-desktop
```

安装脚本从 MTG 官方站点下载约 21 MB 的模型和类别文件，写入 `analyzer/models` 并校验 SHA-256。`--verify` 仅做离线校验。没有模型时使用 DSP，结果标为弱证据。安装不完整或校验失败时会报错。扫描、分析和导出全程离线。

## 输出与开关

| 选项 | 行为 |
| --- | --- |
| `--root`、`--out` | 每次递归扫描一个目录，跳过链接与 Windows 目录联接。输出默认在工作目录下的 `out`，必须位于源目录外 |
| `--auto` | 启用本地声学分析和缓存。也可在 Python 配置中指定 `analyzer: {enabled: true, mode: local}` |
| `--refine` | 在自动模式下对不稳定或分数接近的曲目增加片段，必要时分析整首。Linux 启动脚本默认传入该选项 |
| `--sampler` | 导出精选歌单，最多 12 首，轮换四种场景。前两轮偏清晰样本，第三轮尝试展示不同倾向。HTML 中可按每首约 20 秒速听，普通歌单播放整曲 |
| `--side-paths` | 导出未定风格歌单，收集明确的 8-bit/Chiptune 以及弱证据的同人、术曲等曲目。两份附加列表都保留原有场景归属 |
| `--state`、`--no-state` | 使用或关闭 SQLite 缓存。相对的 `state.path` 基于输出目录，默认 `mso-state.db` |
| `--m3u8`、`--xspf` | 独立选择歌单格式。默认写在 `playlists` 下。各自的 `export.<格式>.output_dir` 相对于输出目录，也可指定绝对路径 |
| `--path-mode relative` | 同盘相对路径，跨盘回退绝对路径。也可指定 `absolute` |
| `--json` | UTF-8 输出完整决策、标签原判、音频指标、片段倾向、异常和输出路径，进度写入标准错误流 |
| `--share-summary` | 单独写 `share-summary.json`，只输出固定字段和汇总数字，不含歌名、艺人、路径和原始错误消息 |
| `--pending-playlist` | 额外导出尚无结论的曲目，主要适用于标签模式。自动模式的弱证据曲目仍在场景歌单内 |
| `--auto-threshold`、`--review-margin` | 调整旧标签规则门槛，不改变自动模式的音频分配 |
| `--config` | 显式指定 YAML，默认查找工作目录的 `mso.yaml`。命令行选项优先。Go 的多根扫描参数仅供 Go 扫描器使用 |

自动模式生成 `scenes.html` 和 `scene-report.md`，标签模式生成 `needs-review.md`。报告包含原文件的绝对路径，移动曲库后请重新生成。只刷新本次启用的格式。首次不创建空歌单，原有场景变空时清除其旧曲目。整批均无法分析时保留旧歌单并报告失败。

## 分配策略

1. FFmpeg 在长曲目约 20%、50%、80% 处取样，每段最多 6.2 秒。短文件或时长未知时最多分析开头 18.6 秒。取样全静音、过短或解码失败时，单列异常并继续处理其余文件。
2. [acoustics.py](src/mso_analyzer/acoustics.py) 测量节奏感、低频冲击、频谱变化和明亮度。持续的低音即使能量很强，也需要明显的起音才会有较高冲击分。
3. [models.py](src/mso_analyzer/models.py) 采用 16 kHz 单声道、512 点 Hann 窗、256 点帧移、96 个 Slaney Mel 频带和每块 128 帧的输入。参考 [MTG 的模型说明](https://essentia.upf.edu/reference/std_TensorflowPredictEffnetDiscogs.html) 和 [MusiCNN 输入处理](https://github.com/MTG/essentia/blob/master/src/algorithms/spectral/tensorflowinputmusicnn.cpp)。每个片段单独生成输入块。
4. [routing.py](src/mso_analyzer/routing.py) 对节奏与音色、模型风格、模型情绪分别赋予 48%、32%、20% 的权重。震撼场景结合起音、变化、亮度、重型风格和情绪，低频在声学子分中占 22%。整曲结果中，仅在连续五段的左右两对一致、中段对邻段场景的领先不足 0.06 时，参考两侧各 20% 的分数做一次平滑。隔段采样不平滑，缺少时间信息的旧缓存仅在片段总长与曲长吻合时尝试。报告展示的短段首选与最终场景可不同。
5. [preferences.py](src/mso_analyzer/preferences.py) 取一条最相关的偏好与声音得分混合，不叠加重复线索。细分风格优先，专辑仅在单曲声音有相应支持时使用。没有按艺人归类。普通 Trance 偏漫游，Psy、Uplifting 分别处理。Future Bass 按节奏与情绪分流，普通 Dubstep 不强制归入震撼。Hardstyle、Nightcore、核类、Melodic Dubstep、Deadstep 和 Deathstep 是明确的震撼线索。模型不能直接识别所有细分风格，也无法验证听者主观感受。无标签时主要依赖声音。House、Electronic、OST 等宽泛标签不直接投票。
6. 报告将段落变化与存疑分开。前者指片段的首选场景不同。若移除单个片段可改变首选、前两名分差小于 0.085、最高分低于 0.39、有效声音少于 4 秒、偏好和强声音证据有分歧或缺少模型，则标为存疑。标记不阻止导出。
7. 缓存键包含绝对路径、文件大小、修改时间和提取版本。只保存元数据和特征，不缓存音频。每首分析完即提交，停止后可续跑。改名、换路径或更改时间戳会重新分析。

### 补充分析

启用 `--refine` 后，优先复用同一文件已有的最完整缓存。即使偏好规则给出明确结论，声音本身的分差、稳定性和冲突仍可触发补充分析。前两名分差小于 0.15 等情形会自动加测。对于有三段有效缓存且时长至少 65 秒的曲目，补充约 10%、30%、40%、60%、70%、90% 处各一段。加测后若分差仍低于 0.04 或去掉一段会改变首选，则逐段分析整曲。完整分析不重复计入前面的片段。较短或采样缺失的候选直接走整曲分析。时长未知或不超过 18.6 秒时保留初次结果，超过 20 分钟不执行整曲分析。

各轮特征分别缓存。加测失败时保留已有分类并在报告中记录。分享摘要的 `extra_pass` 和 `full_pass` 统计最终采用加测片段或整曲结果的数量，二者互斥。`unstable` 统计移除单个片段可能影响首选的数量。`refinement_errors` 单列补充分析异常。

遇到 ID3v2 标签之后直接跟着 M4A 容器的文件时，程序会用容器起点重新定位音频数据。只读处理不会改变扩展名或修复播放器自身对异常封装的兼容性。

## 打包与验证

```powershell
uv run --extra audio --extra build python tools/build_windows.py
uv run --extra audio python -m unittest discover -s tests
uv run --extra audio python tools/smoke.py --count 1376
```

Windows 打包脚本将本机 FFmpeg、推理环境、模型、报告和桌面窗口打包到 `../bin/MusicScene.exe`。可双击、拖入文件夹，或用 `MusicScene.exe --batch "D:\Music" --out "D:\Music - Scenes" --xspf` 无窗口处理。桌面入口独立于 YAML，默认生成 M3U8 和 HTML，可另选 XSPF。

压力测试使用临时生成的载波、脉冲、扫频和噪声信号。1,376 个有效文件里 786 个没有流派，另有一个故意损坏的文件。脚本核对每个有效文件恰好进入一张 M3U8、缓存复用、异常隔离、源文件哈希及修改时间。使用 `--keep <新目录>` 可保留诊断文件。

## 模型与第三方组件

- [Discogs-EffNet](https://essentia.upf.edu/models/feature-extractors/discogs-effnet/) 使用 `discogs-effnet-bsdynamic-1`，输出 400 类音乐风格和 1280 维嵌入。
- [MTG-Jamendo mood/theme](https://essentia.upf.edu/models/classification-heads/mtg_jamendo_moodtheme/) 使用 `mtg_jamendo_moodtheme-discogs-effnet-1`，基于上述嵌入输出 56 种情绪和主题。
- 模型来自 Universitat Pompeu Fabra 的 Music Technology Group，权重及标签文件未经修改。[MTG 模型页](https://essentia.upf.edu/models.html) 列出 [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) 条款。参考 Pablo Alonso-Jiménez、Xavier Serra 和 Dmitry Bogdanov 在 ISMIR 2022 发表的 *Music Representation Learning Based on Editorial Metadata from Discogs*。
- 本机构建的 Windows 程序供个人离线使用。FFmpeg 作为独立进程运行，打包取自本机 PATH。模型、FFmpeg、Mutagen、ONNX Runtime 等组件各自保留原许可。

## 旧版实验记录

以下为原曲库的历史数据。旧版 CLAP、MERT 和 DSP 线性探针实验没有进入当前自动流程。

| 方法 | 结果 | 判读 |
| --- | --- | --- |
| CLAP zero-shot（四预设文本提示） | 与标签一致率 31%（4 类随机 = 25%） | 失败。`Ambient` 被判成 `bass_impact` p=0.69，是独立的声学失败 |
| CLAP embedding + 线性探针 | macro-F1 0.405 | 最好的一个，仍不足 |
| MERT embedding + 线性探针 | macro-F1 0.287 | ≈ 随机 |
| 廉价 DSP 特征 + 线性探针 | macro-F1 0.243 | ≈ 随机 |
| 无监督聚类（CLAP/MERT/DSP） | ARI ≈ 0.01，轮廓系数 0.01–0.03 | 未发现结构 |
| MERT：Dubstep vs Classical 检索 | AUC 0.582（中心化后 0.580） | 不合常理，**疑似管道问题而非模型问题** |

旧实验使用标签策略作参考。Electronic 这个标签可以涵盖从氛围电子到强节奏的多种听感。模型和标签的吻合程度无法衡量个人偏好。旧版 MERT 的中间层提取也存在疑问。当前自动分类不要求人工标注，尚无真实曲库的听感准确率。
