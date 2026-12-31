# Third-party notices

The repository [LICENSE](LICENSE) covers the project's own code. Third-party code, model weights, metadata and runtimes retain their respective licenses. No additional project restrictions are applied to those materials.

## Models included in the release archives

Music Technology Group, Universitat Pompeu Fabra (MTG). The following ONNX models and JSON class lists are distributed unchanged for noncommercial use under [Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International](https://creativecommons.org/licenses/by-nc-sa/4.0/). [MTG's model catalog](https://essentia.upf.edu/models.html) includes licensing contact information. No endorsement is implied.

| Title | Original release |
| --- | --- |
| Discogs-EffNet, dynamic batch size | [discogs-effnet-bsdynamic-1](https://essentia.upf.edu/models/feature-extractors/discogs-effnet/) |
| MTG-Jamendo Mood and Theme, Discogs-EffNet head | [mtg_jamendo_moodtheme-discogs-effnet-1](https://essentia.upf.edu/models/classification-heads/mtg_jamendo_moodtheme/) |

Pablo Alonso-Jiménez, Xavier Serra and Dmitry Bogdanov, *Music Representation Learning Based on Editorial Metadata from Discogs*, ISMIR 2022.

The models produce style and mood estimates. The scene names, preferences and score combinations belong to this project. The application does not include Essentia's C++ or TensorFlow runtime.

## Runtime components

| Component | License and upstream |
| --- | --- |
| Python | [PSF License and included licenses](https://docs.python.org/3/license.html) |
| Tcl / Tk | [Tcl/Tk license](https://www.tcl-lang.org/software/tcltk/license.html) |
| TinyTag | [MIT](https://github.com/tinytag/tinytag) |
| PyYAML | [MIT](https://pyyaml.org/) |
| NumPy | [BSD 3-Clause and bundled notices](https://numpy.org/doc/stable/license.html) |
| ONNX Runtime | [MIT and bundled notices](https://github.com/microsoft/onnxruntime) |
| FlatBuffers, protobuf, packaging | [FlatBuffers](https://github.com/google/flatbuffers), [protobuf](https://github.com/protocolbuffers/protobuf), [packaging](https://github.com/pypa/packaging) |
| PyInstaller bootloader | [PyInstaller exception](https://pyinstaller.org/en/stable/license.html) |

The Windows archive includes the runtime notices collected at build time. Linux installs Python packages in a local environment. Install [FFmpeg](https://ffmpeg.org/download.html) separately. It is invoked as a command-line program. Its [licensing terms](https://ffmpeg.org/legal.html) depend on the chosen build.

[Mutagen](https://mutagen.readthedocs.io/) is a development-only dependency for constructing test files. It is excluded from the application archives.
