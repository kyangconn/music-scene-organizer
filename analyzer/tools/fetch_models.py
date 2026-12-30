"""Explicit, one-time fetch of MTG models. The organizer itself is offline."""

import argparse
import hashlib
import sys
from pathlib import Path
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from mso_analyzer.export import atomic_write
from mso_analyzer.models import DIRECTORY, FILES, STYLE


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="only verify already installed files")
    args = parser.parse_args()
    print("MTG / Universitat Pompeu Fabra · CC BY-NC-SA 4.0 · https://essentia.upf.edu/models.html")
    for name, digest in FILES.items():
        target = DIRECTORY / name
        if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == digest:
            print("OK", name)
            continue
        if args.verify:
            raise SystemExit(f"Missing or invalid model file: {target}")
        group = ("feature-extractors/discogs-effnet" if name.startswith(STYLE)
                 else "classification-heads/mtg_jamendo_moodtheme")
        url = f"https://essentia.upf.edu/models/{group}/{name}"
        print("Downloading", url, flush=True)
        with urlopen(url, timeout=180) as response:
            data = response.read(20_000_000)
        if hashlib.sha256(data).hexdigest() != digest:
            raise SystemExit(f"Digest mismatch for {name}, refusing to install.")
        atomic_write(target, data)


if __name__ == "__main__":
    main()
