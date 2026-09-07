{ pkgs }:
let
  ggml = pkgs.fetchzip {
    url = "https://github.com/ggml-org/ggml/archive/5cecdad692d868e28dbd2f7c468504770108f30c.tar.gz";
    sha256 = "0xjnywxypy67mg4ilj087s3ygcffpry8ck9xj0rs6r227rnipsg2";
  };
in
pkgs.stdenv.mkDerivation {
  pname = "voxtral-cpp-vulkan";
  version = "0-unstable-b2b2397";
  src = pkgs.fetchzip {
    url = "https://github.com/andrijdavid/voxtral.cpp/archive/b2b239724afd9b29d87259351fd6d1eba674f631.tar.gz";
    sha256 = "11qzwp1sk56gncmqwzyngwf27kzm0gngwla8715adhqyp0wrdf0l";
  };
  nativeBuildInputs = [
    pkgs.cmake
    pkgs.ninja
    pkgs.pkg-config
    pkgs.glslang
    pkgs.shaderc
    pkgs.vulkan-headers
  ];
  buildInputs = [ pkgs.vulkan-loader ];
  cmakeFlags = [
    "-DFETCHCONTENT_SOURCE_DIR_GGML=${ggml}"
    "-DGGML_VULKAN=ON"
    "-DGGML_NATIVE=OFF"
    "-DVOXTRAL_NATIVE_OPT=OFF"
    "-DBUILD_SHARED_LIBS=OFF"
  ];
  enableParallelBuilding = true;
  meta.mainProgram = "voxtral";
  meta.platforms = pkgs.lib.platforms.linux;
}
