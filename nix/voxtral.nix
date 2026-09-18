{ pkgs }:
let
  upstream = pkgs.callPackage ./voxtral-upstream.nix { };
in
pkgs.stdenv.mkDerivation {
  pname = "voxtral-cpp-vulkan-live";
  version = "0-unstable-b2b2397";
  inherit (upstream) src;
  patches = [
    ../native/patches/vulkan-cache.patch
    ../native/patches/streaming.patch
  ];
  postPatch = ''
    cp ${../native/worker.cpp} src/live-worker.cpp
  '';
  nativeBuildInputs = [
    pkgs.cmake
    pkgs.ninja
    pkgs.pkg-config
  ];
  buildInputs = [
    upstream
    pkgs.vulkan-loader
    pkgs.vulkan-headers
  ];
  cmakeFlags = [
    "-DVOXTRAL_USE_SYSTEM_GGML=ON"
    "-DVOXTRAL_NATIVE_OPT=OFF"
    "-DBUILD_SHARED_LIBS=OFF"
  ];
  meta.mainProgram = "voxtral";
  meta.platforms = pkgs.lib.platforms.linux;
}
