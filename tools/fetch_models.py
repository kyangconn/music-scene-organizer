"""Compatibility entry point for the original model setup command."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from mso_analyzer.cli import main

if __name__ == "__main__":
    raise SystemExit(main(["models", *(sys.argv[1:] or ["--download"])]))
