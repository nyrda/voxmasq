{ pkgs }:
let
  model =
    size: revision: files:
    # The worker takes a directory with one decoder GGUF and one mmproj-* encoder GGUF.
    pkgs.linkFarm "qwen3-asr-${size}-gguf" (
      pkgs.lib.mapAttrsToList (name: sha256: {
        inherit name;
        path = pkgs.fetchurl {
          inherit name sha256;
          url = "https://huggingface.co/ggml-org/Qwen3-ASR-${pkgs.lib.toUpper size}-GGUF/resolve/${revision}/${name}";
        };
      }) files
    );
in
# Named as the qwen-local `model` setting.
{
  "1.7b" = model "1.7b" "36a678687ba7d07a74ca70ccb0e36902e005fb80" {
    "Qwen3-ASR-1.7B-Q8_0.gguf" = "58e22d0532d4eacaf034cfac17a6fed159f37c41390c710186783be439d1fc57";
    "mmproj-Qwen3-ASR-1.7B-bf16.gguf" =
      "8882e9ddab3186f9aa71b1417c847177913e1466655ac944cf86e9b846735d62";
  };
  "0.6b" = model "0.6b" "928ab958557df9aa2ef1c93e0e83c7ad0933fae2" {
    "Qwen3-ASR-0.6B-Q8_0.gguf" = "bca259818b50ca7c4c05e9bdb35a5dc04fa039653a6d6f3f0f331f96f6aa1971";
    "mmproj-Qwen3-ASR-0.6B-bf16.gguf" =
      "dae36c855f9a82a8916bea2238b24bda69a39d8da8b2f46dee7c103775656039";
  };
}
