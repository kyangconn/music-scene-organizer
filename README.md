# music-scene-organizer

本地优先的音乐场景整理器：递归扫描受控目录，基于可解释的证据给出四个场景预设，并把
结果导出为播放器可直接导入的歌单。

它刻意与 Music Online 解耦：不连接任何服务也能完成扫描、分类、审核和歌单导出；
Music Online 实例只是一个**可选**的同步目标，绝不是分类真值。

源音频只读——工具不会移动、覆盖或删除原始文件。

> 状态：早期骨架。当前只有命令行入口（`help` / `version`），
> 配置开关、扫描、分析、分类、审核、导出和同步按模块逐步加入。

## 构建与运行

```bash
make build      # 输出 bin/mso
./bin/mso help
./bin/mso version
```

## 开发

```bash
make test       # go test ./...
make lint       # gofmt + go vet
make build      # 编译到 bin/
```

约定见 [agents.md](./agents.md)。

## 目录结构

```
.
├── cmd/mso/          # 命令行入口（保持极薄）
├── internal/         # 各功能模块，随后续提交逐步拆出
└── Makefile
```
