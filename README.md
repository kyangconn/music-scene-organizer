# music-scene-organizer

本地优先的音乐场景整理器：递归扫描受控目录，基于可解释的证据给出四个场景预设，并把
结果导出为播放器可直接导入的歌单。

它刻意与 Music Online 解耦：不连接任何服务也能完成扫描、分类、审核和歌单导出；
Music Online 实例只是一个**可选**的同步目标，绝不是分类真值。

源音频只读——工具不会移动、覆盖或删除原始文件。

> 状态：早期骨架。已有命令行入口、配置开关与 `config` 命令；
> 扫描、分析、分类、审核、导出和同步按模块逐步加入。

## 构建与运行

```bash
make build      # 输出 bin/mso
./bin/mso help
./bin/mso config            # 打印当前生效的配置与所有开关
./bin/mso config --config config-example.yaml
```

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
│   ├── cli/          # 参数解析、命令分发、命令表
│   └── config/       # 配置结构、默认值、加载与校验
├── config-example.yaml
└── Makefile
```
