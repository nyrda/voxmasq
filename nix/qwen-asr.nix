{
  pkgs,
  # wave32 RDNA 3, 3.5 and 4 GPUs; the ROCm backend rejects wave64 devices.
  gpuTargets ? [
    "gfx1100"
    "gfx1101"
    "gfx1102"
    "gfx1150"
    "gfx1151"
    "gfx1200"
    "gfx1201"
  ],
}:
let
  rocm = pkgs.symlinkJoin {
    name = "qwen-asr-rocm";
    paths = with pkgs.rocmPackages; [
      clr
      rocblas
      rocm-runtime
      rocm-device-libs
    ];
  };
  offload = pkgs.lib.concatMapStringsSep " " (target: "--offload-arch=${target}") gpuTargets;
  hipFlags = "-O3 -std=c++17 --rocm-path=${rocm} --rocm-device-lib-path=${rocm}/amdgcn/bitcode ${offload}";
in
pkgs.stdenv.mkDerivation {
  pname = "qwen-asr-rocm-live";
  version = "0-unstable-9246942";
  src = pkgs.fetchzip {
    url = "https://github.com/antirez/qwen-asr/archive/924694251d9e0f18e5d86bbd06aa3ab5f870002d.tar.gz";
    sha256 = "1jjy9ass8g995rc9mivn35k24z9gj97kghrimwxlmrqzy449pi1f";
  };
  patches = [
    ../native/patches/qwen-asr-q8-only-weights.patch
    ../native/patches/qwen-asr-partial-hypothesis.patch
    ../native/patches/qwen-asr-release-host-weights.patch
  ];
  postPatch = ''
    cp ${../native/qwen-worker.c} qwen_worker.c
  '';
  buildPhase = ''
    runHook preBuild
    # Build the library objects with upstream's ROCm rules, then link the worker
    # in place of the CLI entry point.
    make rocm -j$NIX_BUILD_CORES \
      ROCM_PATH=${rocm} HIPCC=${rocm}/bin/hipcc GPU_ARCH=${builtins.head gpuTargets} \
      ROCM_CFLAGS="-Wall -Wextra -O3 -march=x86-64-v3" HIPFLAGS="${hipFlags}"
    cc -O2 -Wall -Wextra -march=x86-64-v3 -D__HIP_PLATFORM_AMD__ -DUSE_ROCM \
      -I. -I${rocm}/include -c qwen_worker.c -o qwen_worker.o
    ${rocm}/bin/hipcc ${hipFlags} -o qwen-live-worker qwen_worker.o \
      $(ls build/rocm/${builtins.head gpuTargets}/*.o | grep -v '/main\.o$') \
      -L${rocm}/lib -Wl,-rpath,${rocm}/lib -lrocblas -lamdhip64 -lm -lpthread
    runHook postBuild
  '';
  installPhase = ''
    runHook preInstall
    install -Dm755 qwen-live-worker $out/bin/qwen-live-worker
    runHook postInstall
  '';
  meta.mainProgram = "qwen-live-worker";
  meta.platforms = [ "x86_64-linux" ];
}
