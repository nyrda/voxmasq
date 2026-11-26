{ pkgs }:
pkgs.fetchurl {
  name = "voxmasq-jfk-sample.wav";
  # A standalone public speech fixture; no dependency on the source project's runtime.
  url = "https://raw.githubusercontent.com/NVIDIA/NeMo-Speech.cpp/ffa38cb2408f1e832a36d46fef5e3e1e80d07e6c/test_files/asr/wav/test/jfk.wav";
  sha256 = "59dfb9a4acb36fe2a2affc14bacbee2920ff435cb13cc314a08c13f66ba7860e";
}
