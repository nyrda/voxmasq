# The recording overlay: a small Rust program that draws on the CPU into
# shared memory. It installs into lib/voxmasq, as without Nix, with Inter's
# variable font and its license beside it, where the overlay looks first.
{
  lib,
  rustPlatform,
  inter,
  fontconfig,
  version,
}:
rustPlatform.buildRustPackage {
  pname = "voxmasq-overlay";
  inherit version;
  src = lib.cleanSourceWith {
    src = ../../native/overlay;
    filter = path: type: baseNameOf path != "target" && lib.cleanSourceFilter path type;
  };
  cargoLock.lockFile = ../../native/overlay/Cargo.lock;
  # Loaded only when Inter lacks a character, to find a fallback font. A Nix
  # store library is not on the loader's path, so its path is compiled in.
  env.VOXMASQ_FONTCONFIG = "${lib.getLib fontconfig}/lib/libfontconfig.so.1";
  # Tests run before the font is installed beside the program.
  preCheck = ''
    export VOXMASQ_OVERLAY_FONT=${inter}/share/fonts/truetype/InterVariable.ttf
  '';
  postInstall = ''
    mkdir -p $out/lib/voxmasq
    mv $out/bin/voxmasq-overlay $out/lib/voxmasq/voxmasq-overlay
    ln -s ../lib/voxmasq/voxmasq-overlay $out/bin/voxmasq-overlay
    install -Dm444 ${inter}/share/fonts/truetype/InterVariable.ttf -t $out/lib/voxmasq
    install -Dm444 ${inter.src}/LICENSE.txt $out/lib/voxmasq/LICENSE.Inter.txt
    # The crates are linked into the binary, so their licenses ship with it.
    for crate in "$cargoDeps"/*/; do
      for license in "$crate"LICENSE* "$crate"COPYING* "$crate"NOTICE*; do
        if [ -f "$license" ]; then
          install -Dm444 "$license" \
            "$out/share/doc/voxmasq-overlay/crates/$(basename "$crate")/$(basename "$license")"
        fi
      done
    done
    [ -n "$(ls $out/share/doc/voxmasq-overlay/crates)" ]
  '';
  passthru.program = "lib/voxmasq/voxmasq-overlay";
  meta = {
    description = "Voxmasq's recording overlay";
    mainProgram = "voxmasq-overlay";
    license = lib.licenses.mit;
    platforms = [ "x86_64-linux" ];
  };
}
