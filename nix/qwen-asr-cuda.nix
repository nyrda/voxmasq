{
  pkgs,
  # The ROCm runtime; the CUDA build shares its pinned source, patches, and worker.
  qwenRuntime,
  # Turing through Blackwell, plus PTX for newer GPUs and translation layers.
  cudaCapabilities ? [
    "75"
    "80"
    "86"
    "89"
    "90"
    "120"
  ],
}:
let
  cuda = pkgs.cudaPackages;
  toolkit = pkgs.symlinkJoin {
    name = "qwen-asr-cuda-toolkit";
    paths = [
      cuda.cuda_cudart
      cuda.cuda_cccl
      cuda.libcublas.include
      cuda.libcublas.lib
    ];
  };
  lowest = builtins.head cudaCapabilities;
  gencode =
    pkgs.lib.concatMapStringsSep " " (
      capability: "-gencode=arch=compute_${capability},code=sm_${capability}"
    ) cudaCapabilities
    + " -gencode=arch=compute_${lowest},code=compute_${lowest}";
  nvccFlags = "-O3 -std=c++17 -I${toolkit}/include ${gencode}";
in
cuda.backendStdenv.mkDerivation {
  pname = "qwen-asr-cuda-live";
  inherit (qwenRuntime)
    version
    src
    patches
    postPatch
    installPhase
    meta
    ;
  nativeBuildInputs = [
    cuda.cuda_nvcc
    pkgs.autoAddDriverRunpath
    pkgs.removeReferencesTo
  ];
  # nvlink records its command line in the GPU code; dropping those paths keeps
  # the toolkit and compiler out of the runtime closure.
  postFixup = ''
    remove-references-to -t ${toolkit} -t ${cuda.cuda_nvcc} $out/bin/qwen-live-worker
  '';
  # Cachix uploads a path's whole closure, so the cached worker must not
  # reference NVIDIA's libraries; the app finds them through libraryPath.
  disallowedReferences = [
    toolkit
    cuda.cuda_nvcc
    (pkgs.lib.getLib cuda.cuda_cudart)
    (pkgs.lib.getLib cuda.libcublas)
  ];
  passthru.libraryPath = pkgs.lib.makeLibraryPath [
    cuda.cuda_cudart
    cuda.libcublas
  ];
  buildPhase = ''
    runHook preBuild
    # Upstream's CUDA rules add -arch=$(CUDA_ARCH); the lowest capability keeps
    # it consistent with the -gencode list that builds every target.
    make cuda -j$NIX_BUILD_CORES \
      CUDA_PATH=${toolkit} NVCC=nvcc CUDA_ARCH=sm_${lowest} \
      CUDA_CFLAGS="-Wall -Wextra -O3 -march=x86-64-v3 -I${toolkit}/include" \
      NVCCFLAGS="${nvccFlags}" \
      CUDA_LDFLAGS="-L${toolkit}/lib -lcublas -lm -lpthread"
    cc -O2 -Wall -Wextra -march=x86-64-v3 -DUSE_CUDA \
      -I. -I${toolkit}/include -c qwen_worker.c -o qwen_worker.o
    # The shared CUDA runtime keeps NVIDIA's code out of the worker binary; it
    # and cuBLAS come from nixpkgs, which the nix-community cache provides.
    nvcc ${nvccFlags} -arch=sm_${lowest} -cudart shared -o qwen-live-worker qwen_worker.o \
      $(ls build/cuda/sm_${lowest}/*.o | grep -v '/main\.o$') \
      -L${toolkit}/lib -lcublas -lm -lpthread
    runHook postBuild
  '';
}
