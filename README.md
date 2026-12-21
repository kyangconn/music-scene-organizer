# music-scene-organizer

本地优先的音乐场景整理器：递归扫描受控目录，基于可解释的证据给出四个场景预设，并把
结果导出为播放器可直接导入的歌单。

> **NO CLAUDE / 禁止 Claude 处理**：本项目采用 MITNC-1.0。除许可证条款外，本项目明确禁止任何个人或机构使用 Claude、Claude Code 或任何 Anthropic 模型/API（无论直接使用，还是通过第三方 IDE、平台、API 或 Agent 间接调用）读取、复制、修改、审查、训练或以其他方式处理本仓库的任何内容。使用非 Anthropic 工具不受此限。

它刻意与 Music Online 解耦：不连接任何服务也能完成扫描、分类、审核和歌单导出；
Music Online 实例只是一个**可选**的同步目标，绝不是分类真值。

源音频只读——工具不会移动、覆盖或删除原始文件。

> 状态：早期骨架。`scan` 与 `stats` 已可用（只读）；`analyze`、`classify`、`review`、
> `export`、`sync` 已声明并接好开关，但尚未实现——调用时会明确报错，而不是静默什么都不做。

## 构建与运行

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

## 命令与状态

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

## 配置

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
