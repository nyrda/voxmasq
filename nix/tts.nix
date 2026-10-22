{
  pkgs,
  # The worker's pinned llama.cpp source and Mesa's Vulkan drivers, so the
  # speech tool and the recognizer use the same llama.cpp.
  llama,
  driverFiles,
}:
let
  model = pkgs.callPackage ./tts-model.nix { };
  llamaTts = pkgs.stdenv.mkDerivation {
    pname = "llama-tts-vulkan";
    version = "0-unstable-fcac190";
    src = llama;
    nativeBuildInputs = [
      pkgs.cmake
      pkgs.ninja
      pkgs.shaderc
    ];
    buildInputs = [
      pkgs.spirv-headers
      pkgs.vulkan-headers
      pkgs.vulkan-loader
    ];
    cmakeFlags = [
      "-DGGML_NATIVE=OFF"
      "-DGGML_VULKAN=ON"
      "-DBUILD_SHARED_LIBS=OFF"
      "-DLLAMA_BUILD_TESTS=OFF"
    ];
    ninjaFlags = [ "llama-tts" ];
    installPhase = ''
      runHook preInstall
      install -Dm755 bin/llama-tts $out/bin/llama-tts
      runHook postInstall
    '';
    meta.platforms = [ "x86_64-linux" ];
  };
in
# A test tool: speaks text with Qwen3-TTS 1.7B and writes a WAV that
# `voxmasq demo --sample` accepts. It is not part of the app's packages.
pkgs.writeShellApplication {
  name = "voxmasq-tts";
  runtimeInputs = [
    llamaTts
    pkgs.sox
  ];
  text = ''
    model=${model}
    export VK_ADD_DRIVER_FILES=''${VK_ADD_DRIVER_FILES:+$VK_ADD_DRIVER_FILES:}${driverFiles}
  ''
  + builtins.readFile ./tts.sh;
}
