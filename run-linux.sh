#!/usr/bin/env bash
# Start a local scene classification job or prepare its isolated environment.
set -euo pipefail

usage() {
  cat <<'EOF'
Music Scene Organizer
  bash run-linux.sh "音乐目录" ["输出目录"]
  bash run-linux.sh --check    检查依赖、FFmpeg 与本地模型
  bash run-linux.sh --setup    从源码安装时下载并校验缺失的模型

首次运行会在程序目录建立 .venv-linux 并安装 Python 依赖。
指定 MSO_PYTHON 可使用已有解释器。除 --setup 外不会下载模型。
EOF
}

if [[ ${1:-} == --help || ${1:-} == -h ]]; then usage; exit 0; fi
if (( $# < 1 || $# > 2 )); then usage >&2; exit 2; fi

app="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
if [[ ! -f "$app/src/mso_analyzer/__main__.py" ]]; then
    echo "请完整解压 Linux 包，保留 run-linux.sh 和 src 的相对位置。" >&2
    exit 2
fi
case "$1" in
    --check|--setup)
        if (( $# != 1 )); then usage >&2; exit 2; fi ;;
    *)
        if [[ ! -d "$1" ]]; then echo "找不到音乐目录 $1" >&2; exit 2; fi
        root="$(cd -- "$1" && pwd -P)"
        out="${2:-$root - Scenes}"
        if [[ "$app/" == "$root/"* || "$root" == / ]]; then
            echo '程序目录须在曲库之外，以免在曲库中创建运行环境。' >&2
            exit 2
        fi ;;
esac
if [[ -n "${MSO_FFMPEG:-}" ]]; then
    if [[ ! -x "$MSO_FFMPEG" ]]; then echo "请检查 MSO_FFMPEG 文件路径。" >&2; exit 2; fi
elif ! command -v ffmpeg >/dev/null; then
    echo "请先安装 FFmpeg，或用 MSO_FFMPEG 指定可执行文件路径。" >&2
    exit 2
fi

export PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1
export PYTHONPATH="$app/src" OPENBLAS_NUM_THREADS=1
env_dir="$app/.venv-linux"
python="${MSO_PYTHON:-$env_dir/bin/python}"
if [[ -z "${MSO_PYTHON:-}" ]]; then
    if [[ ! -x "$python" ]]; then
        if command -v uv >/dev/null; then
            uv venv --python '>=3.11,<3.14' "$env_dir"
        else
            if ! python3 -c 'import sys; sys.exit(sys.version_info < (3,11))' 2>/dev/null; then
                echo "请安装 uv，或安装 Python 3.11 及以上版本和 venv、pip。" >&2
                exit 2
            fi
            python3 -m venv "$env_dir"
        fi
    fi
    deps="$app/requirements-linux.txt"
    if [[ ! -f "$deps" ]]; then deps="$app/pyproject.toml"; fi
    if [[ ! -f "$env_dir/.mso-ready" || "$deps" -nt "$env_dir/.mso-ready" ]] ||
       ! "$python" -c 'import yaml, tinytag, numpy, onnxruntime' >/dev/null 2>&1; then
        if command -v uv >/dev/null; then
            install=(uv pip install --python "$python")
        else
            install=("$python" -m pip install)
        fi
        if [[ "$deps" == *.txt ]]; then
            "${install[@]}" --require-hashes -r "$deps"
        elif command -v uv >/dev/null; then
            "${install[@]}" -r "$deps" --extra audio
        else
            "${install[@]}" -e "$app[audio]"
        fi
        touch "$env_dir/.mso-ready"
    fi
fi

if [[ "$1" == --setup ]]; then
    "$python" -m mso_analyzer models --download
fi
if [[ "$1" == --check || "$1" == --setup ]]; then
    "$python" -m mso_analyzer models --verify
    "$python" -c 'from mso_analyzer import __version__, routing, decoder; print("OK", __version__, decoder.ffmpeg(), routing.Analyzer().name)'
    exit 0
fi

"$python" -m mso_analyzer models --verify
exec "$python" -m mso_analyzer organize --root "$root" --out "$out" \
    --auto --refine --state --m3u8 --xspf --sampler --side-paths --share-summary
