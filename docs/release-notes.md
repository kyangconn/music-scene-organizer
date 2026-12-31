## Music Scene Organizer v0.3.0

用本机的音乐目录生成四张场景歌单，支持离线分析、断点续跑和浏览器精选试听。没有流派标签也能自动归类。原文件只读。

### 下载与使用

- **Windows x64** 下载 `MusicScene-0.3.0-windows-x64.zip`，完整解压后双击 `MusicScene.exe`。可把音乐文件夹直接拖到图标上。
- **Linux** 下载 `MusicScene-0.3.0-linux.tar.gz`。准备 uv 或 Python 3.11+ 和 venv、pip，首次运行需要安装 Python 依赖。
- 两个包均带模型。请另行安装 [FFmpeg](https://ffmpeg.org/download.html)。Windows 也可以把 `ffmpeg.exe` 放在主程序旁，或通过窗口选择。
- `SHA256SUMS` 用于核对两个下载文件。自动生成的 Source code 压缩包需要另行下载模型。

```bash
tar -xzf MusicScene-0.3.0-linux.tar.gz
cd MusicScene-0.3.0
bash run-linux.sh --check
bash run-linux.sh "$HOME/Music" "$HOME/Music-Scenes"
```

完成后打开输出目录中的 `scenes.html` 或将 `playlists` 下的歌单导入播放器。请勿公开包含私人路径和歌名的原始报告。

### 已知限制与许可

分类体现作者的听歌偏好。曲目可能包含多种风格，平静类也可能出现人声。浏览器试听取决于原曲路径和格式支持。Windows 程序未签名。

程序由作者与 OpenAI Codex 协作完成。源码按 [MITNC-1.0](https://github.com/kyangconn/music-scene-organizer/blob/v0.3.0/LICENSE) 提供。附带的 MTG 模型使用 [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/)，限非商业使用。详见 [第三方声明](https://github.com/kyangconn/music-scene-organizer/blob/v0.3.0/THIRD_PARTY.md)。
