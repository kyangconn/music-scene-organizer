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

## Not implemented yet

Audio analysis (DSP features and model labels, behind `analyzer.enabled`) and
XSPF export. Both are declared switches that fail loudly rather than silently
doing nothing.
