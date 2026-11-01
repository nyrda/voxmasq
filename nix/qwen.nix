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
in
assert lib.elem backend [
  "vulkan"
  "cuda"
];
(if isCuda then cuda.backendStdenv else pkgs.stdenv).mkDerivation {
  pname = "qwen-llama-${backend}-live";
  version = "0-unstable-fcac190";
  src = ../native/qwen;
  llama = pkgs.fetchzip {
    url = "https://github.com/ggml-org/llama.cpp/archive/fcac19079f3f2985fe74ed845f0880e7e9a8030a.tar.gz";
    hash = "sha256-fbcPJorwxAwcXR5i28zgS8iBSf3RJ8vKZ1tlqsnxlYc=";
  };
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
  # GGML_CPU_ALL_VARIANTS builds 13 x86 CPU backends, which doubled the worker's
  # build. The patch keeps the baseline, which any x86-64 processor loads, and
  # AVX2, which the CPU path needs to keep up with speech. ggml looks up its
  # backend modules, such as libggml-cpu-haswell.so, in GGML_BACKEND_DIR before
  # the executable's directory.
  preConfigure = ''
    cp -r --no-preserve=mode $llama llama.cpp-source
    patch -d llama.cpp-source -p1 < ${./qwen-cpu-variants.patch}
    cmakeFlagsArray+=("-DLLAMA_CPP_SOURCE_DIR=$PWD/llama.cpp-source" "-DGGML_BACKEND_DIR=$out/lib")
  '';
  installPhase = ''
    runHook preInstall
    cmake --install . --component worker
    runHook postInstall
  '';
  cmakeFlags = [
    "-DGGML_NATIVE=OFF"
  ]
  ++ lib.optionals (!isCuda) [ "-DGGML_VULKAN=ON" ]
  ++ lib.optionals isCuda [
    "-DGGML_CUDA=ON"
    "-DCMAKE_CUDA_ARCHITECTURES=${lib.concatStringsSep ";" cudaArchitectures}"
  ];
  passthru = lib.optionalAttrs (!isCuda) {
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
