"""Build a portable Windows executable for local use, without network access."""

import shutil
import subprocess
import sys
from pathlib import Path

here = Path(__file__).resolve().parents[1]
build = here / "build"
binary = shutil.which("ffmpeg")
if sys.platform != "win32" or not binary:
    raise SystemExit("Build on Windows with ffmpeg.exe on PATH.")
subprocess.run([sys.executable, str(here / "tools/fetch_models.py"), "--verify"], check=True)
subprocess.run([
    sys.executable, "-m", "PyInstaller", "--noconfirm", "--onefile", "--windowed",
    "--name", "MusicScene", "--distpath", str(here.parent / "bin"),
    "--specpath", str(build), "--workpath", str(build),
    "--paths", str(here / "src"), "--add-data", f"{here / 'models'}:models",
    "--add-data", f"{here / 'src/mso_analyzer/report.html'}:mso_analyzer",
    "--add-binary", f"{binary}:.", str(here / "launcher.py"),
], check=True)
