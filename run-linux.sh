#!/usr/bin/env bash
# Headless Linux entry point. Paths passed by the caller are relative to their cwd.
set -euo pipefail

usage() {
    echo '用法  bash run-linux.sh "音乐目录" ["输出目录"]'
    echo '检查  bash run-linux.sh --check'
    echo '自动补充分析，生成四个主场景、精选试听、未定风格、报告、缓存和分享摘要。'
}

if [[ ${1:-} == -h || ${1:-} == --help ]]; then usage; exit 0; fi
if (( $# < 1 || $# > 2 )); then usage >&2; exit 2; fi
app="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/analyzer" && pwd -P)"
env_dir="$app/.venv-linux"
python="${MSO_PYTHON:-$env_dir/bin/python}"
if [[ ! -f "$app/src/mso_analyzer/__main__.py" ]]; then
    echo '缺少原项目文件，请在 music-scene-organizer 仓库根目录解压增量包。' >&2
    exit 2
fi
if [[ "$1" != --check && ! -d "$1" ]]; then
    echo "找不到音乐目录 $1" >&2
    exit 2
fi
if ! command -v ffmpeg >/dev/null; then
    echo '未找到 ffmpeg，请先用发行版的包管理器安装 FFmpeg。' >&2
    exit 2
fi

export PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1
export PYTHONPATH="$app/src" OPENBLAS_NUM_THREADS=1
if [[ -z "${MSO_PYTHON:-}" ]]; then
    if [[ ! -x "$python" ]]; then
        if command -v uv >/dev/null; then
            uv venv --python '>=3.11,<3.14' "$env_dir"
        else
            if ! python3 -c 'import sys; assert sys.version_info >= (3,11)' 2>/dev/null; then
                echo '需要 uv 或带 venv 和 pip 的 Python 3.11 以上版本。' >&2
                exit 2
            fi
            python3 -m venv "$env_dir"
        fi
    fi
    if [[ ! -f "$env_dir/.mso-ready" || "$app/pyproject.toml" -nt "$env_dir/.mso-ready" ]] ||
       ! "$python" -c 'import yaml, mutagen, numpy, onnxruntime' >/dev/null 2>&1; then
        if command -v uv >/dev/null; then
            uv pip install --python "$python" -r "$app/pyproject.toml" --extra audio
        else
            "$python" -m pip install -e "$app[audio]"
        fi
        touch "$env_dir/.mso-ready"
    fi
fi
"$python" "$app/tools/fetch_models.py" --verify
if [[ "$1" == --check ]]; then
    "$python" -c 'from mso_analyzer import cli, routing; print("OK", routing.Analyzer().name)'
    exit 0
fi

root="$(cd -- "$1" && pwd -P)"
out="${2:-$root - Scenes}"
exec "$python" -m mso_analyzer organize --root "$root" --out "$out" \
    --auto --refine --state --m3u8 --xspf --sampler --side-paths --share-summary
