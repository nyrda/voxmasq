# Third-party sources

Voxmasq's own code is MIT-licensed. Dependencies retain their upstream licenses.

| Component | Pinned source | License |
| --- | --- | --- |
| llama.cpp, with ggml (default and `#qwen-cuda` packages) | [fcac19079f3f2985fe74ed845f0880e7e9a8030a](https://github.com/ggml-org/llama.cpp/tree/fcac19079f3f2985fe74ed845f0880e7e9a8030a) | [MIT](native/LICENSE.llama.cpp), copyright the ggml authors |
| qwen-asr, streaming method | [924694251d9e0f18e5d86bbd06aa3ab5f870002d](https://github.com/antirez/qwen-asr/tree/924694251d9e0f18e5d86bbd06aa3ab5f870002d) | [MIT](native/LICENSE.qwen-asr), copyright Salvatore Sanfilippo |
| Qwen3-ASR 1.7B | [Qwen model card](https://huggingface.co/Qwen/Qwen3-ASR-1.7B) | [Apache 2.0](native/LICENSE.model) |
| Q8_0 and bf16 GGUF conversion | [ggml-org revision 36a678687ba7d07a74ca70ccb0e36902e005fb80](https://huggingface.co/ggml-org/Qwen3-ASR-1.7B-GGUF/tree/36a678687ba7d07a74ca70ccb0e36902e005fb80) | Converted derivative of the model above |
| Qwen3-ASR 0.6B | [Qwen model card](https://huggingface.co/Qwen/Qwen3-ASR-0.6B) | [Apache 2.0](native/LICENSE.model) |
| Q8_0 and bf16 GGUF conversion | [ggml-org revision 928ab958557df9aa2ef1c93e0e83c7ad0933fae2](https://huggingface.co/ggml-org/Qwen3-ASR-0.6B-GGUF/tree/928ab958557df9aa2ef1c93e0e83c7ad0933fae2) | Converted derivative of the model above |
| Inter variable font, installed with the overlay | [Inter 4.1](https://github.com/rsms/inter/releases/tag/v4.1), from nixpkgs, the distribution, or, for the AppImage, the release archive at its pinned checksum | [SIL Open Font License 1.1](https://github.com/rsms/inter/blob/master/LICENSE.txt), copyright the Inter Project Authors |
| Qwen3-TTS 1.7B Base (`#tts` test tool only) | [Qwen model card](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-Base) | Apache 2.0 |
| Q8_0 GGUF conversion (`#tts` test tool only) | [ggml-org revision ca27d74bc954b73dadab5b71ca265d87fc861a7c](https://huggingface.co/ggml-org/Qwen3-TTS-12Hz-1.7B-Base-GGUF/tree/ca27d74bc954b73dadab5b71ca265d87fc861a7c) | Converted derivative of the model above |

The model's weights are converted and quantized by the GGUF publisher.
Voxmasq downloads the Q8_0 decoder and the bf16 audio encoder unchanged at
the pinned revisions and checks them against fixed checksums, see
`voxmasq/models.py`. It neither commits nor packages model weights.

The worker in `native/qwen/` is Voxmasq's own code. It links llama.cpp's shared
libraries, built from the archive at the commit above, which CMake or Nix
downloads with the checksum in `native/llama.cpp/source.json` rather than
vendoring. The one patch in `native/llama.cpp/patches/` only trims the CPU
backends ggml builds, and the worker calls llama.cpp unmodified. Its streaming method, the chunking, prefix rollback,
commits, and recovery, follows antirez's qwen-asr at the commit above, whose
license is kept in `native/LICENSE.qwen-asr`.

The optional benchmark sample is an 11-second excerpt of John F. Kennedy's 1961
inaugural address. Its existing test-file source and checksum are pinned in
`packaging/nix/sample.nix`. It is fetched only for explicit validation, not installed with
the app.

The `#tts` test tool builds llama.cpp's `llama-tts` from the same pinned commit,
unmodified, and fetches the Qwen3-TTS GGUF files above with fixed checksums.
It is not part of the app's packages and is not installed with them.

The experimental `#qwen-cuda` package builds the same worker with llama.cpp's
CUDA backend and NVIDIA's CUDA toolkit. Its worker links the CUDA runtime and
cuBLAS dynamically, so the worker binary contains no NVIDIA code.
Those libraries are unfree software under NVIDIA's license, packaged by
nixpkgs and served by the nix-community cache, or fetched from NVIDIA when
built locally.

The overlay in `native/overlay/` is Voxmasq's own code. Its Rust crates, such
as smithay-client-toolkit, tiny-skia, and swash, are pinned in
`native/overlay/Cargo.lock` and keep their own licenses: MIT, Apache 2.0,
BSD-2-Clause, BSD-3-Clause for tiny-skia, ISC for libloading, and Zlib. They
are linked statically into the one binary, so a package of it ships their
license files too. The Nix overlay package installs them under
`share/doc/voxmasq-overlay/crates`, one folder per crate, the AppImage under
`share/licenses/voxmasq-overlay/crates` with `crates.txt` naming each crate's
version and license, the AUR packages under
`/usr/share/licenses/PKGNAME/crates` with `crates.tsv` listing each crate's
declared license. DEB and RPM packages install the same crate notices in
`/usr/share/doc/voxmasq/crates` and llama.cpp notices alongside them.
The AUR packages also install llama.cpp's license with those of the code it
vendors, from its archive. Every package that ships Inter's font
file ships its license beside it as `LICENSE.Inter.txt`.

In the Nix packages, Python, PipeWire, Mesa's Vulkan drivers, the Vulkan
loader, and their dependencies are supplied by the pinned nixpkgs input. A
build from source uses the system's. Their package metadata and source distributions contain the
respective license information.

The AppImage bundles Python, PyGObject, websockets, tomlkit, GTK 4,
libadwaita, fontconfig, PipeWire's tools, `wl-clipboard`, libnotify, glibc,
and their dependencies from Arch Linux packages, unmodified. It lists
those packages with their versions in `share/licenses/bundled-packages.txt` and
carries their license files in `share/licenses`. It is assembled with
[sharun](https://github.com/pkgforge-dev/sharun), quick-sharun and
`anylinux.c` from [Anylinux-AppImages](https://github.com/pkgforge-dev/Anylinux-AppImages),
[appimagetool](https://github.com/pkgforge-dev/appimagetool),
[uruntime](https://github.com/VHSgunzo/uruntime), and
[DwarFS](https://github.com/mhx/dwarfs), at the versions and checksums pinned
in `packaging/appimage/make-appimage.sh`. The uruntime runtime and sharun are
part of the AppImage file itself.
