# music-scene-organizer

本地优先的音乐场景整理器：递归扫描受控目录，基于可解释的证据给出四个场景预设，并把
结果导出为播放器可直接导入的歌单。

> **NO CLAUDE / 禁止 Claude 处理**：本项目采用 MITNC-1.0。除许可证条款外，本项目明确禁止任何个人或机构使用 Claude、Claude Code 或任何 Anthropic 模型/API（无论直接使用，还是通过第三方 IDE、平台、API 或 Agent 间接调用）读取、复制、修改、审查、训练或以其他方式处理本仓库的任何内容。使用非 Anthropic 工具不受此限。

## 直接整理曲库

### Linux 桌面或无界面服务器

已运行过第一版的 Linux 用户可直接在项目根目录解压 `mso-linux-refine-v2.zip`。保留原来的模型和输出目录，再次运行脚本，程序会复用 `mso-state.db` 中的标签和三段音频特征，自动补充分析有分歧的曲目。

在仓库根目录执行以下命令。增量包以 Git 提交 `6df710c` 为基线，需覆盖解压到已有项目的根目录。先确认本地没有需要保留的同名改动。

```bash
bash run-linux.sh "/data/Shared/Music" "$HOME/mso-output"
```

将第一个目录改成实际曲库位置。第二个目录可以省略，默认在曲库旁边创建「原目录名 - Scenes」。脚本会检查 FFmpeg，首次运行时通过 uv 或 Python 3.11+ 的 venv 和 pip 创建独立环境，校验模型，然后自动生成 M3U8、XSPF、报告与缓存。无需桌面、GPU 或 Go。详细依赖和验证方法见 [Linux 使用说明](analyzer/README.md#linux)。

**用公开链接分享结果时，建议只上传输出目录中的 `share-summary.json`。** 它只含汇总数字。HTML、Markdown、歌单、完整 JSON 和缓存会保留本地路径或曲目信息。

### Windows

**Windows 用户可以把音乐文件夹拖到 `bin\MusicScene.exe` 上。** 也可以双击程序，选好音乐目录和输出目录，点击「自动整理并导出 M3U8」。本机构建的单文件版包含解码器、两个模型和 CPU 推理环境。只需复制这一个文件到曲库所在的 Windows x64 机器。程序运行时不需要联网、Python、GPU 或 Music Online。

默认在曲库旁边生成 `原目录名 - Scenes`。例如 `D:\Music` 对应 `D:\Music - Scenes`。

| 输出 | 用途 |
| --- | --- |
| `playlists/*.m3u8` | 将非空场景歌单导入播放器即可。窗口还能勾选 XSPF |
| `scenes.html` | 本地查看场景分布、筛选、搜索、试听和分类依据 |
| `mso-state.db` | 保存标签和音频特征。中途停止后，选择原来的输出目录即可续跑 |

**不需要先标注。** 程序逐首分析前、中、后段。宽泛的 House、Electronic、OST 标签不直接投票。即使一首曲目完全没有流派标签，程序也会根据声音选出最匹配的场景。新版报告把「段落变化」与「存疑」分开，前者反映编曲变化，后者反映整体归属不够稳定。两种曲目均已入单。损坏、过短或取样全部静音的文件单列异常。

| 场景 | 主要线索 |
| --- | --- |
| 静谧心流 `calm_flow` | 舒缓、变化较少，偏 Ambient 和 Downtempo |
| 律动跃迁 `kinetic_pulse` | 鼓点突出，节奏推进感强 |
| 星云漫游 `cosmic_drift` | 空间感、合成器质感，偏 Trance 和 Progressive House |
| 低频震域 `bass_impact` | 有冲击力的低频与较重的节奏 |

程序只读源音频。请给每个曲库保留独立输出目录，重跑会刷新启用格式的同名歌单和报告。报告含本地路径，浏览器试听取决于格式支持。四种场景是基于预训练模型和声学特征的启发式映射，没有用你的真实听感验证过，得分不代表正确率。

源码、模型下载与出处、命令行自动处理、验证方法见 [分析器说明](analyzer/README.md)。可执行文件和模型是本地产物，不纳入 Git。下文的 Go 命令仍用于只读扫描与统计。

## Go 工具的构建与运行

```bash
make build      # 输出 bin/mso
./bin/mso help
./bin/mso config            # 打印当前生效的配置与所有开关
./bin/mso config --config config-example.yaml
./bin/mso scan              # 扫描配置里的 roots（只读）
./bin/mso scan --list       # 额外列出每个文件
./bin/mso scan --json       # 机器可读结果，便于后续流水线
./bin/mso stats             # 读取内嵌标签，汇总覆盖率与流派/艺术家/年份分布
./bin/mso stats --top 0 --json   # 全量分布，机器可读
```

## Go 命令与状态

`mso help` 只把已实现的命令列在 `Commands` 下；已声明但未实现的命令单独列出并标注开关。

| 命令 | 开关 | 状态 |
| --- | --- | --- |
| `config` | — | 可用：打印生效配置与能力表 |
| `scan` | `roots` | 可用：只读扫描，输出汇总 / `--list` / `--json` |
| `stats` | `roots` | 可用：标签覆盖率与流派/艺术家/年份分布 |
| `analyze` | `analyzer.enabled` | 未实现 |
| `classify` | `classify.enabled` | 未实现 |
| `review` | `review.enabled` | 未实现 |
| `export` | `export.m3u8.enabled`、`export.xspf.enabled`、`export.pending_playlist` | 未实现 |
| `sync` | `sync.enabled` | 未实现 |
| （无命令） | `state.enabled` | 未实现：本地状态库 |

## 扫描

`scan` 只做发现：读取受控目录、按扩展名和文件年龄过滤、汇总数量与体积。
它**不写任何状态**，也**不修改源文件**——不移动、不改名、不覆盖、不删除。

- 每个 root 可单独选择是否递归；`recursive: false` 只看顶层。
- 默认不跟随符号链接，避免扫描越出 root；开启后按解析后的真实路径去重，循环链接不会重复扫描。
- 默认跳过 30 秒内修改过的文件，避免读到仍在拷贝中的文件；`scan.min_file_age_seconds: 0` 关闭。
- 无法读取的子目录不会中断扫描：计入 `issues` 并在结尾列出，其余曲目照常返回。
- 每个 root 在扫描前必须是存在的目录，否则直接报错——配置错误要吵闹，运行期 I/O 问题才收集。

## 统计

`stats` 在 `scan` 的基础上读取内嵌标签（FLAC/Vorbis、MP3/ID3、MP4、OGG），只读不改写，
输出标签覆盖率与流派、艺术家、年份分布。

- 只读取文件头，不解码音频：1376 首 / 72 GiB 的实测耗时约 9 秒。
- 读不到标签的文件与读取失败的文件分开计数，后者逐条列在 `Issues` 里，不影响其余文件。
- 流派值按原样统计，只在 `/ ; \ |` 处拆分——空格分隔的 `Drum & Bass` 这类名字不会被拆坏。
  `Drum And BassDrumstepElectronic` 这种没有分隔符的拼接值需要后面的规范化层处理，统计层
  不猜。
- 大小写不同的写法（`Ambient` / `ambient`）合并计数，展示首次出现的拼写。
- `3/12` 这类位置写法会被还原成 `3` + 总数 `12`，因为底层标签库只做纯整数解析。

## Go 工具配置

配置文件按顺序查找，取第一个存在的：`./mso.yaml`、`./mso.yml`、
`$XDG_CONFIG_HOME/mso/config.yaml`（未设置时为 `~/.config/mso/config.yaml`）。
用 `--config <path>` 可显式指定；显式路径不存在会直接报错，而不是退回默认值。
模板见 [config-example.yaml](./config-example.yaml)。

两条硬性约定：

- **默认全部关闭**：所有可选能力（歌单导出、analyzer、Music Online 同步）默认关闭，
  默认配置只读取你登记的目录。
- **未知键直接报错**：开关名写错不会被静默忽略，而会让加载失败。

| 开关 | 默认值 | 说明 |
| --- | --- | --- |
| `roots` | 空 | 受控扫描目录；只读，递归默认开启，重叠的根目录会被拒绝 |
| `state.enabled` / `state.path` | `false` / `mso-state.db` | 本地嵌入式状态库（增量扫描、分类结果、人工选择、错误记录） |
| `scan.extensions` | 常见音频扩展名 | 接受的扩展名，小写；缺少前导点会自动补齐 |
| `scan.follow_symlinks` | `false` | 是否跟随符号链接；关闭以免扫描越出根目录 |
| `scan.min_file_age_seconds` | `30` | 跳过刚修改过的文件，避免扫描仍在拷贝的文件；`0` 表示不等待 |
| `analyzer.enabled` / `mode` / `endpoint` | `false` / `disabled` / 空 | 可选 DSP/模型证据来源；关闭或离线时扫描与分类照常工作 |
| `classify.enabled` | `false` | 场景预设规则分类 |
| `classify.auto_threshold` / `review_margin` | `0.65` / `0.12` | 自动归类的最低分与进入待确认的分差 |
| `review.enabled` | `false` | 人工确认流程 |
| `export.m3u8.*` / `export.xspf.*` | `false` | 每种歌单格式独立开关，含 `output_dir` 与 `path_mode`（`relative`/`absolute`） |
| `export.pending_playlist` | `false` | 是否额外导出“待确认”歌单 |
| `sync.enabled` / `endpoint` | `false` / 空 | 可选同步到 Music Online 实例；凭证不写进配置文件 |

## 开发

```bash
make test       # go test ./...
make lint       # gofmt + go vet
make build      # 编译到 bin/（可用 VERSION=x.y.z 注入版本号）
```

约定见 [agents.md](./agents.md)。

## 目录结构

```
.
├── cmd/mso/          # 命令行入口（保持极薄）
├── internal/
│   ├── buildinfo/    # 版本信息（发布构建用 -ldflags 注入）
│   ├── cli/          # 参数解析、命令分发、能力表
│   ├── config/       # 配置结构、默认值、加载与校验
│   ├── scan/         # 只读的音频文件发现
│   ├── stats/        # 标签覆盖率与分布聚合
│   └── tags/         # 内嵌标签读取（含测试用小型 fixture）
├── config-example.yaml
└── Makefile
```

## 许可证

本项目采用 [MIT + NO CLAUDE License (MITNC-1.0)](LICENSE) © 2026 Kangyang Ji，SPDX 标识符为 `LicenseRef-MITNC-1.0`。该许可证基于 MIT，属于 source-available，并非 OSI 定义的开源许可证。
