# Third-party sources

Voxmasq's own code is MIT-licensed. Dependencies retain their upstream licenses.

| Component | Pinned source | License |
| --- | --- | --- |
| voxtral.cpp | [b2b239724afd9b29d87259351fd6d1eba674f631](https://github.com/andrijdavid/voxtral.cpp/tree/b2b239724afd9b29d87259351fd6d1eba674f631) | [MIT](native/LICENSE.voxtral.cpp), copyright Andrij David |
| ggml | [5cecdad692d868e28dbd2f7c468504770108f30c](https://github.com/ggml-org/ggml/tree/5cecdad692d868e28dbd2f7c468504770108f30c) | [MIT](native/LICENSE.ggml) |
| Voxtral Mini 4B Realtime 2602 | [Mistral model card](https://huggingface.co/mistralai/Voxtral-Mini-4B-Realtime-2602) | [Apache 2.0](native/LICENSE.model) |
| Q4_K GGUF conversion | [andrijdavid revision edbd87e314ba357e2b57e9e572da6238ba78eaeb](https://huggingface.co/andrijdavid/Voxtral-Mini-4B-Realtime-2602-GGUF/tree/edbd87e314ba357e2b57e9e572da6238ba78eaeb) | Quantized derivative of the model above |

The model's weights are converted and quantized by the GGUF publisher. Voxmasq
fetches that file unchanged with a fixed checksum. It does not commit model
weights to this repository.

The pinned voxtral.cpp source is the andrijdavid fork at the commit above.
That fork is the C++ implementation the native worker builds against;
Voxmasq does not track other ports. Voxmasq modifies it through two
maintained patches: GPU-safe cache access and incremental streaming
inference. `native/worker.cpp` adds the private pipe protocol. Upstream
source trees are fetched by Nix rather than vendored.

The optional benchmark sample is an 11-second excerpt of John F. Kennedy's 1961
inaugural address. Its existing test-file source and checksum are pinned in
`nix/sample.nix`. It is fetched only for explicit validation, not installed with
the app.

Python, PipeWire, Vulkan, and their dependencies are supplied by the pinned
nixpkgs input. Their package metadata and source distributions contain the
respective license information.
