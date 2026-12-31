# Music Scene Organizer · 音乐场景整理器

把一整个音乐文件夹整理成四张本地歌单。即使文件没有流派标签，也能通过声音特征和预训练模型归类。**原曲只读，分析在本机运行，歌单可直接交给播放器。**

[下载发布包](https://github.com/kyangconn/music-scene-organizer/releases) · [从源码运行](#从源码运行) · [命令与配置](docs/usage.md) · [手动构建和发布](docs/release.md)

这套分类来自作者的个人听歌习惯，偏电子音乐、游戏配乐和同人音乐。作者负责场景定义、试听反馈和实际曲库测试，**OpenAI Codex 完成了主要代码实现、测试和工程整理**。分类是偏好估计，偶尔会把一首歌放进你意想不到的歌单。

![音乐场景整理器本地报告，展示四类场景、精选试听与分段判断](docs/report-preview.png)

*界面截图使用模拟曲库，曲目、分数和分布均为示例。*

## 第一次使用

从 [Releases](https://github.com/kyangconn/music-scene-organizer/releases) 选择与你的系统对应的附件，完整解压。两个发布包都带模型，均需单独准备 [FFmpeg](https://ffmpeg.org/download.html)。如果还没有发布附件，或者下载了 GitHub 自动生成的 Source code，请按下方源码步骤操作。

| 系统 | 下载文件 | 还需要什么 |
| --- | --- | --- |
| Windows x64 | `MusicScene-0.3.0-windows-x64.zip` | FFmpeg。无需安装 Python 或 GPU 驱动 |
| Linux | `MusicScene-0.3.0-linux.tar.gz` | FFmpeg、uv 或 Python 3.11+（带 venv 和 pip）。首次安装依赖需连接包源 |

### Windows

1. 从 [FFmpeg 的 Windows 下载入口](https://ffmpeg.org/download.html#build-windows) 选择一个 Windows 构建。解压后将 `bin` 中的 `ffmpeg.exe` 放到 `MusicScene.exe` 旁边。已经将 FFmpeg 加入 PATH 的用户可跳过这一步。
2. 双击 `MusicScene.exe`，选择音乐目录和输出目录，点击「自动整理并导出 M3U8」。也可以直接把整个音乐文件夹拖到程序图标上。
3. 完成后点击「打开报告」。想让播放器接管播放，就导入输出目录下的 `playlists/*.m3u8`。需要 XSPF 时可在窗口勾选。

### Linux

以下示例假设压缩包在当前目录、音乐在 `$HOME/Music`。在 Debian 12 或 Ubuntu 24.04 上，缺少依赖时可先运行 `sudo apt install ffmpeg python3-venv`。

```bash
tar -xzf MusicScene-0.3.0-linux.tar.gz
cd MusicScene-0.3.0
bash run-linux.sh --check
bash run-linux.sh "$HOME/Music" "$HOME/Music-Scenes"
```

脚本首次运行会在程序目录创建 `.venv-linux`，检查 Python 依赖和两个模型。后续可离线运行。没有桌面环境也能生成 M3U8、XSPF 和报告。

### 先听几首

在原曲库所在的电脑上打开输出目录里的 **`scenes.html`**，选择「精选试听」→「速听精选」。每首约 20 秒，最多 12 首，约四分钟可以听一轮。切换筛选会停止连播。浏览器不支持某个音频格式时，可用本地播放器打开 `playlists/sampler.m3u8` 听整曲。

## 会得到什么

| 场景 | 主要倾向 | 歌单文件名 |
| --- | --- | --- |
| 星云漫游境 | 空间感、旋律铺陈、常规 Trance 和偏氛围的 Future Bass | `cosmic_drift` |
| 动感跃动曲 | 节奏推动、舞曲、Drum & Bass 和偏律动的 Future Bass | `kinetic_pulse` |
| 平静纯音乐 | 安静、舒缓、器乐与环境音乐。未单独检测人声，可能含演唱作品 | `calm_flow` |
| 震撼我自己 | Hardstyle、Nightcore、核类、Melodic Dubstep 与其他有冲击力的作品 | `bass_impact` |

每首成功分析的曲目只进一张主歌单。分数接近的也会归类，报告用「存疑」标记。「段落变化」表示不同片段倾向不同场景。「精选试听」和「未定风格」是附加列表，后者集中展示 8-bit 及部分难归类的同人、术曲等。首次运行时空歌单不生成。

程序只保存引用原曲的歌单、报告和特征缓存。输出目录须在音乐目录之外，建议每个曲库单独使用一个。再次运行会复用 `mso-state.db`，刷新同名报告及启用格式的同名歌单。曲库迁移后请重新运行。

**分享前请检查文件。** HTML、Markdown、歌单、完整 JSON 和缓存可能含有曲名、艺人或绝对路径。Linux 脚本另生成只含汇总数字的 `share-summary.json`，可用于反馈问题。

## 从源码运行

安装 [uv](https://docs.astral.sh/uv/) 和 FFmpeg，进入本仓库根目录。第一次安装依赖和下载模型需要网络。可先用仅扫描或统计的方式了解自己的曲库。

```bash
git clone https://github.com/kyangconn/music-scene-organizer.git
cd music-scene-organizer
uv run --frozen --no-dev mso scan --root "./tests/fixtures"
uv run --frozen --no-dev mso stats --root "./tests/fixtures" --top 10
uv run --frozen --no-dev --extra audio mso models --download
uv run --frozen --no-dev --extra audio mso-desktop
```

最后一条命令需要系统支持 Tk。无界面用户可以替换成下面这条命令，先把 `./music` 改为自己的音乐目录。

```bash
uv run --frozen --no-dev --extra audio mso organize --root "./music" --out "./out" --auto --refine --m3u8 --xspf --sampler --side-paths --share-summary
```

也可以使用普通 Python 虚拟环境，见[命令与配置](docs/usage.md)。测试文件是很短的合成静音，仅用于验证扫描和标签读取。

## 许可与开发

- 项目源码按 [MIT + NO CLAUDE License (MITNC-1.0)](LICENSE) 提供，含针对 Anthropic / Claude 的使用限制。使用或分发前请阅读完整条款。
- 发布包包含 MTG 的两个原版模型，按 [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) 提供，限非商业使用。模型来源及依赖许可见 [THIRD_PARTY.md](THIRD_PARTY.md)。
- [开发与手动发布](docs/release.md) · [更新记录](CHANGELOG.md) · [报告问题](https://github.com/kyangconn/music-scene-organizer/issues)
