# mso-analyzer

Local-first analysis for `music-scene-organizer`: read a music library's tags,
normalise the mess real libraries contain, and decide one of the four scene
presets — or abstain and hand the question to a human, grouped so one answer
settles a whole album.

Read-only. Nothing below `--root` is created, moved, or rewritten.

## Why Python

The rest of the project is Go, and stays Go for what Go is good at: a single
static binary, no cgo, deterministic scanning and export. This layer is Python
because the work here is tag interpretation and (next) audio analysis:

- real libraries store **multiple genre values per file** (this one: 180 files,
  mostly FLAC Vorbis comments). `mutagen` returns all of them; the pure-Go tag
  library collapses them to one and silently loses data;
- DSP and model work lives in `librosa` / `torchaudio` / `torch`, with no
  realistic Go equivalent for training;
- keeping this behind the HTTP analyzer contract means one analyzer serves both
  this tool and a Music Online instance.

## Install and run

```bash
cd analyzer
uv run mso-analyze organize --root /data/Shared/Music --out out --m3u8 --pending-playlist
```

Without `uv`, with the dependencies already present:

```bash
PYTHONPATH=src python3 -m mso_analyzer organize --root /data/Shared/Music --out out --m3u8
```

Outputs:

- `out/playlists/<preset>.m3u8` — one playlist per decided preset (only when
  `--m3u8` or `export.m3u8.enabled` is on);
- `out/needs-review.md` — the human decision sheet: undecided tracks grouped by
  album, largest first, so an OST costs one decision instead of twenty;
- `--json` — every per-track decision with the evidence behind it.

## Switches

Mirrors the Go tool's configuration; a `mso.yaml` in the working directory (or
`--config`) is read for the same keys, and flags override it.

| Flag | Config key | Default |
| --- | --- | --- |
| `--m3u8/--no-m3u8` | `export.m3u8.enabled` | off |
| `--path-mode` | `export.m3u8.path_mode` | `relative` |
| `--pending-playlist` | `export.pending_playlist` | off |
| `--xspf` | `export.xspf.enabled` | off — **declared, not implemented**; enabling it fails loudly |
| `--auto-threshold` | `classify.auto_threshold` | `0.65` |
| `--review-margin` | `classify.review_margin` | `0.12` |

## How a track is decided

1. **Normalise** raw genre values: split concatenated values against the known
   vocabulary (`DubstepElectronicHouse` → dubstep + electronic + house), fold
   spelling variants (`Drum And Bass` = `Drum & Bass`), and set aside noise
   (`1–4 Wochen`, `Alliteration`) and origin tags (`Soundtrack`, `Touhou`,
   `Vocaloid` — they say where a track is from, not how it sounds).
2. **Score** the four presets: anchored genres weigh 1.0, generic family genres
   (`Electronic`, `House`) weigh 0.6.
3. **Decide or abstain**: a winner needs the configured share of the evidence
   and the configured distance from the runner-up, otherwise the track goes to
   review.
4. **Album majority**: an undecided track in an album whose decided tracks agree
   inherits that preset — the OST case.

Genre ids, aliases, and vocabulary are in `src/mso_analyzer/genres.py`; the
preset anchors are in `src/mso_analyzer/presets.py`.

## 音频证据的验证记录（重要）

在这套曲库（1376 首）上实测了四条声学路线，**全部未达标**，记录在此避免重复踩坑：

| 方法 | 结果 | 判读 |
| --- | --- | --- |
| CLAP zero-shot（四预设文本提示） | 与标签一致率 31%（4 类随机 = 25%） | 失败。`Ambient` 被判成 `bass_impact` p=0.69，是独立的声学失败 |
| CLAP embedding + 线性探针 | macro-F1 0.405 | 最好的一个，仍不足 |
| MERT embedding + 线性探针 | macro-F1 0.287 | ≈ 随机 |
| 廉价 DSP 特征 + 线性探针 | macro-F1 0.243 | ≈ 随机 |
| 无监督聚类（CLAP/MERT/DSP） | ARI ≈ 0.01，轮廓系数 0.01–0.03 | 未发现结构 |
| MERT：Dubstep vs Classical 检索 | AUC 0.582（中心化后 0.580） | 不合常理，**疑似管道问题而非模型问题** |

两点必须分清：

1. **评测用的"真值"来自标签策略，不是声学事实。**`Electronic` → `kinetic_pulse` 是库主的规定，
   而这 136 首在声学上可能横跨氛围电子到炸场。用这种标签评测，测的是"模型同不同意策略"，
   不是"模型听不听得出区别"。这条实验因此不能作为声学方法的判决。
2. **MERT 的用法很可能有错。**该 checkpoint 通过 `trust_remote_code` 加载后只暴露
   `last_hidden_state`，拿不到中间层；而 Dubstep 与 Classical 的 AUC 只有 0.58 本身就不合常理。
   换用有良好支持的模型（如 MAEST / effnet-discogs 这类 Discogs 流派分类头）之前，
   不应下"声学方法不可行"的结论。

真正需要的下一步是一个**人工小样本 gold set**（约 40–60 首，覆盖四类），用它评测，
而不是继续用标签代理自我循环。

## Not implemented yet

Audio analysis (DSP features and model labels, behind `analyzer.enabled`) and
XSPF export. Both are declared switches that fail loudly rather than silently
doing nothing.
