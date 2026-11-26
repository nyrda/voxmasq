{
  pkgs,
  # "vulkan" for any GPU with a Vulkan driver, the default; "cuda" for #qwen-cuda.
  backend ? "vulkan",
  # Turing through Blackwell, plus PTX for newer GPUs and translation layers.
  cudaArchitectures ? [
    "75-real"
    "80-real"
    "86-real"
    "89-real"
    "90-real"
    "120-real"
    "75-virtual"
  ],
}:
let
  inherit (pkgs) lib;
  cuda = pkgs.cudaPackages;
  isCuda = backend == "cuda";
  # The llama.cpp pin and patches that native/qwen/CMakeLists.txt reads too.
  pin = lib.importJSON ../../native/llama.cpp/source.json;
  # The same archive CMake downloads, checked against the same SHA-256.
  llama = pkgs.fetchurl {
    inherit (pin) url sha256;
  };
in
assert lib.elem backend [
  "vulkan"
  "cuda"
];
(if isCuda then cuda.backendStdenv else pkgs.stdenv).mkDerivation {
  pname = "qwen-llama-${backend}-live";
  version = "0-unstable-${builtins.substring 0 7 pin.rev}";
  src = lib.fileset.toSource {
    root = ../../native;
    fileset = lib.fileset.unions [
      ../../native/qwen
      ../../native/llama.cpp
    ];
  };
  cmakeDir = "../qwen";
  nativeBuildInputs = [
    pkgs.cmake
    pkgs.ninja
  ]
  ++ lib.optionals (!isCuda) [ pkgs.shaderc ]
  ++ lib.optionals isCuda [
    cuda.cuda_nvcc
    pkgs.autoAddDriverRunpath
  ];
  buildInputs =
    lib.optionals (!isCuda) [
      pkgs.spirv-headers
      pkgs.vulkan-headers
      pkgs.vulkan-loader
    ]
    ++ lib.optionals isCuda [
      cuda.cuda_cccl
      cuda.cuda_cudart
      cuda.libcublas
    ];
  # The same CMake build and install as without Nix: CMake verifies and patches
  # the archive, and installs the worker, its libraries, and the ggml backend
  # modules into lib/voxmasq. bin/qwen-live-worker links to it; the worker
  # finds the modules through /proc/self/exe, which resolves the link.
  installPhase = ''
    runHook preInstall
    cmake --install . --component worker
    mkdir -p $out/bin
    ln -s ../lib/voxmasq/qwen-live-worker $out/bin/qwen-live-worker
    runHook postInstall
  '';
  cmakeFlags = [
    "-DGGML_NATIVE=OFF"
    "-DLLAMA_CPP_ARCHIVE=${llama}"
  ]
  ++ lib.optionals (!isCuda) [ "-DGGML_VULKAN=ON" ]
  ++ lib.optionals isCuda [
    "-DGGML_CUDA=ON"
    "-DCMAKE_CUDA_ARCHITECTURES=${lib.concatStringsSep ";" cudaArchitectures}"
  ];
  passthru = {
    # The unpatched pinned archive, for the #tts tool's llama-tts.
    inherit llama;
    worker = "lib/voxmasq/qwen-live-worker";
  }
  // lib.optionalAttrs (!isCuda) {
    # Mesa needs a glibc at least as new as its own, so a system Mesa newer
    # than this nixpkgs fails to load in the worker. These Vulkan drivers come
    # from the worker's nixpkgs and load besides the system's, such as
    # NVIDIA's; llama.cpp keeps one device per GPU.
    driverFiles = lib.concatMapStringsSep ":" (name: "${pkgs.mesa}/share/vulkan/icd.d/${name}") [
      "radeon_icd.x86_64.json"
      "intel_icd.x86_64.json"
      "intel_hasvk_icd.x86_64.json"
      "nouveau_icd.x86_64.json"
    ];
  };
  meta.mainProgram = "qwen-live-worker";
  meta.platforms = [ "x86_64-linux" ];
}
