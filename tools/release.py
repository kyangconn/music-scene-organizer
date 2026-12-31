"""Assemble uploadable, self-contained project snapshots without CI or GitHub access."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata as metadata
import io
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from mso_analyzer import __version__
from mso_analyzer.model_files import FILES, ensure

NAME = f"MusicScene-{__version__}"
DIST = ROOT / "dist" / f"v{__version__}"
COMMON = ("LICENSE", "THIRD_PARTY.md")
# An explicit allowlist prevents local files, media and caches from entering either asset.
MODULES = """
__init__ __main__ acoustics cli config decoder desktop export genres inspect_library
model_files models organize preferences presets report routing sampler summary tags
text_report workspace wrapped
""".split()


def checked_source(relative: str) -> bytes:
    source = ROOT / relative
    if not source.resolve().is_relative_to(ROOT) or source.is_symlink():
        raise ValueError(f"Refusing redirected release input: {relative}")
    data = source.read_bytes()
    return data if relative.startswith("models/") else data.replace(b"\r\n", b"\n")


def linux_contents() -> dict[str, bytes]:
    paths = [
        *COMMON,
        "run-linux.sh",
        "config-example.yaml",
        "src/mso_analyzer/report.html",
        *(f"src/mso_analyzer/{module}.py" for module in MODULES),
        *(f"models/{name}" for name in FILES),
    ]
    files = {path: checked_source(path) for path in paths}
    files["README.txt"] = checked_source("docs/linux.txt")
    # Export only runtime requirements. Pip and uv both verify the locked hashes.
    files["requirements-linux.txt"] = subprocess.check_output(
        [
            "uv",
            "export",
            "--frozen",
            "--no-dev",
            "--extra",
            "audio",
            "--no-emit-project",
            "--format",
            "requirements-txt",
            "--no-header",
        ],
        cwd=ROOT,
    ).replace(b"\r\n", b"\n")
    return files


def build_linux(out: Path) -> Path:
    files = linux_contents()
    path = out / f"{NAME}-linux.tar.gz"
    with tarfile.open(path, "w:gz") as tar:
        for name, body in files.items():
            info = tarfile.TarInfo(f"{NAME}/{name}")
            info.size = len(body)
            info.mode = 0o755 if name == "run-linux.sh" else 0o644
            tar.addfile(info, io.BytesIO(body))
    with tarfile.open(path) as tar:
        if len(tar.getmembers()) != len(files):
            raise ValueError("Incomplete Linux archive")
        for name, body in files.items():
            if tar.extractfile(f"{NAME}/{name}").read() != body:
                raise ValueError(f"Linux archive verification failed for {name}")
    return path


def runtime_notices() -> bytes:
    chunks = []

    def append(title, body):
        chunks.append(f"\n{'=' * 72}\n{title}\n\n".encode() + body + b"\n")

    home = Path(sys.base_prefix)
    append("CPython and bundled components", (home / "LICENSE.txt").read_bytes())
    tk = next((home / "tcl").glob("tk*/license.terms"), None)
    if tk is None:
        raise FileNotFoundError("Build using a CPython installation with Tcl/Tk license.terms")
    append("Tcl/Tk", tk.read_bytes())

    for package in (
        "tinytag",
        "PyYAML",
        "numpy",
        "onnxruntime",
        "flatbuffers",
        "protobuf",
        "packaging",
        "PyInstaller",
    ):
        dist = metadata.distribution(package)
        notices = [
            p
            for p in dist.files or []
            if any(word in p.name.lower() for word in ("license", "notice", "copying"))
        ]
        if not notices:
            raise ValueError(f"No license found for {package}")
        for item in notices:
            append(f"{package} {dist.version} / {item}", item.read_binary())
    return b"".join(chunks)


def build_windows(out: Path) -> Path:
    from build_windows import build
    from PyInstaller.archive.readers import CArchiveReader

    exe = build()
    archive = CArchiveReader(str(exe))
    contents = {p.replace("\\", "/") for p in archive.toc}
    required = {"mso_analyzer/report.html", *(f"models/{name}" for name in FILES)}
    if not required.issubset(contents):
        raise ValueError(f"Missing embedded files: {required - contents}")
    if any(p.lower().endswith((".db", ".mp3", ".flac", "ffmpeg.exe")) for p in contents):
        raise ValueError("Unexpected media, local database or decoder in Windows executable")
    path = out / f"{NAME}-windows-x64.zip"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.write(exe, "MusicScene.exe", compress_type=zipfile.ZIP_STORED)
        z.writestr("README.txt", checked_source("docs/windows.txt"))
        for name in COMMON:
            z.writestr(name, checked_source(name))
        z.writestr("RUNTIME-LICENSES.txt", runtime_notices())
    with zipfile.ZipFile(path) as z:
        if z.testzip() is not None:
            raise ValueError("Windows archive verification failed")
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=["linux", "windows", "all"], default="all")
    target = parser.parse_args().target
    if target != "linux" and sys.platform != "win32":
        parser.error("Use --target linux here. A Windows release requires a Windows x64 host.")
    ensure(ROOT / "models")
    out = DIST / target
    out.mkdir(parents=True, exist_ok=True)
    artifacts = []
    if target in ("linux", "all"):
        artifacts.append(build_linux(out))
    if target in ("windows", "all"):
        artifacts.append(build_windows(out))
    lines = []
    for item in artifacts:
        with item.open("rb") as handle:
            checksum = hashlib.file_digest(handle, "sha256").hexdigest()
        lines.append(f"{checksum}  {item.name}\n")
    (out / "SHA256SUMS").write_text("".join(lines), encoding="ascii", newline="\n")
    print("".join(lines), end="")
    print(f"Upload these files and SHA256SUMS from {out}")


if __name__ == "__main__":
    main()
