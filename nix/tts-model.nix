{ pkgs }:
let
  revision = "ca27d74bc954b73dadab5b71ca265d87fc861a7c";
  file = name: sha256: {
    inherit name;
    path = pkgs.fetchurl {
      inherit name sha256;
      url = "https://huggingface.co/ggml-org/Qwen3-TTS-12Hz-1.7B-Base-GGUF/resolve/${revision}/${name}";
    };
  };
in
# llama-tts takes the talker GGUF with -m and the speaker encoder, code
# predictor, and vocoder GGUF with -mm.
pkgs.linkFarm "qwen3-tts-1.7b-base-gguf" [
  (file "Qwen3-TTS-12Hz-1.7B-Base-Q8_0.gguf" "ac7931aeb2e7aad1a6ed6602d353a5679c9d096b18ce8204ac730a8408d572e1")
  (file "mmproj-Qwen3-TTS-12Hz-1.7B-Base-Q8_0.gguf" "6fd65188839bcd6ecc91b277ad471e22a0edfada4699a0fe82f1165c18cfcce2")
]
