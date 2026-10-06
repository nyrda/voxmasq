# Third-party sources

Voxmasq's own code is MIT-licensed. Dependencies retain their upstream licenses.

| Component | Pinned source | License |
| --- | --- | --- |
| voxtral.cpp (`#voxtral` package) | [b2b239724afd9b29d87259351fd6d1eba674f631](https://github.com/andrijdavid/voxtral.cpp/tree/b2b239724afd9b29d87259351fd6d1eba674f631) | [MIT](native/LICENSE.voxtral.cpp), copyright Andrij David |
| ggml (`#voxtral` package) | [5cecdad692d868e28dbd2f7c468504770108f30c](https://github.com/ggml-org/ggml/tree/5cecdad692d868e28dbd2f7c468504770108f30c) | [MIT](native/LICENSE.ggml) |
| Voxtral Mini 4B Realtime 2602 (`#voxtral` package) | [Mistral model card](https://huggingface.co/mistralai/Voxtral-Mini-4B-Realtime-2602) | [Apache 2.0](native/LICENSE.model) |
| qwen-asr (default package) | [924694251d9e0f18e5d86bbd06aa3ab5f870002d](https://github.com/antirez/qwen-asr/tree/924694251d9e0f18e5d86bbd06aa3ab5f870002d) | [MIT](native/LICENSE.qwen-asr), copyright Salvatore Sanfilippo |
| Qwen3-ASR 1.7B (default package) | [Qwen revision 7278e1e70fe206f11671096ffdd38061171dd6e5](https://huggingface.co/Qwen/Qwen3-ASR-1.7B/tree/7278e1e70fe206f11671096ffdd38061171dd6e5) | [Apache 2.0](native/LICENSE.model) |
| Q4_K GGUF conversion (`#voxtral` package) | [andrijdavid revision edbd87e314ba357e2b57e9e572da6238ba78eaeb](https://huggingface.co/andrijdavid/Voxtral-Mini-4B-Realtime-2602-GGUF/tree/edbd87e314ba357e2b57e9e572da6238ba78eaeb) | Quantized derivative of the model above |

The model's weights are converted and quantized by the GGUF publisher. Voxmasq
fetches that file unchanged with a fixed checksum. It does not commit model
weights to this repository.

The pinned voxtral.cpp source is the andrijdavid fork at the commit above.
That fork is the C++ implementation the native worker builds against;
Voxmasq does not track other ports. Voxmasq modifies it through two
maintained patches: GPU-safe cache access and incremental streaming
inference. `native/worker.cpp` adds the private pipe protocol. Upstream
source trees are fetched by Nix rather than vendored.

The default package pins antirez's qwen-asr and applies three
maintained patches: `native/patches/qwen-asr-q8-only-weights.patch` keeps only
the 8-bit decoder weights on the GPU,
`native/patches/qwen-asr-partial-hypothesis.patch` reports the streaming
hypothesis after each chunk, and
`native/patches/qwen-asr-release-host-weights.patch` frees the host copies of
the weights once they are on the GPU. `native/qwen-worker.c` adds the
private pipe protocol. The Qwen3-ASR weights are fetched unchanged from Qwen's
repository with fixed checksums.

The optional benchmark sample is an 11-second excerpt of John F. Kennedy's 1961
inaugural address. Its existing test-file source and checksum are pinned in
`nix/sample.nix`. It is fetched only for explicit validation, not installed with
the app.

The experimental `#qwen-cuda` package builds the same qwen-asr source and
patches with NVIDIA's CUDA toolkit. Its worker links the CUDA runtime and
cuBLAS dynamically, so the binary in Voxmasq's cache contains no NVIDIA code.
Those libraries are unfree software under NVIDIA's license, packaged by
nixpkgs and served by the nix-community cache, or fetched from NVIDIA when
built locally.

Python, PipeWire, ROCm, Vulkan, and their dependencies are supplied by the pinned
nixpkgs input. Their package metadata and source distributions contain the
respective license information.
