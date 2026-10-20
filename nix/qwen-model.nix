{ pkgs }:
let
  revision = "36a678687ba7d07a74ca70ccb0e36902e005fb80";
  file = name: sha256: {
    inherit name;
    path = pkgs.fetchurl {
      inherit name sha256;
      url = "https://huggingface.co/ggml-org/Qwen3-ASR-1.7B-GGUF/resolve/${revision}/${name}";
    };
  };
in
# The worker takes a directory with one decoder GGUF and one mmproj-* encoder GGUF.
pkgs.linkFarm "qwen3-asr-1.7b-gguf" [
  (file "Qwen3-ASR-1.7B-Q8_0.gguf" "58e22d0532d4eacaf034cfac17a6fed159f37c41390c710186783be439d1fc57")
  (file "mmproj-Qwen3-ASR-1.7B-bf16.gguf" "8882e9ddab3186f9aa71b1417c847177913e1466655ac944cf86e9b846735d62")
]
