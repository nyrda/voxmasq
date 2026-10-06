{
  description = "Voxmasq: local and hosted streaming dictation for Linux";
  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
  # Prebuilt inference runtimes from CI, and NVIDIA's CUDA libraries for
  # #qwen-cuda from nix-community. Nix asks before trusting them and builds
  # from source when declined.
  nixConfig = {
    extra-substituters = [
      "https://nyrda.cachix.org"
      "https://nix-community.cachix.org"
    ];
    extra-trusted-public-keys = [
      "nyrda.cachix.org-1:IKefPxDzPCAByUwqWZvj/cjAcH++i/fkImbQexBNQts="
      "nix-community.cachix.org-1:mB9FSh9qf2dCimDSUo8Zy7bkq5CX+/rkCWyvRCYg3Fs="
    ];
  };
  outputs =
    { self, nixpkgs }:
    let
      systems = [ "x86_64-linux" ];
      eachSystem = nixpkgs.lib.genAttrs systems;
      version = (builtins.fromTOML (builtins.readFile ./pyproject.toml)).project.version;
      clean =
        path:
        nixpkgs.lib.cleanSourceWith {
          src = path;
          filter =
            path: type:
            builtins.baseNameOf path != "__pycache__"
            && !(nixpkgs.lib.hasSuffix ".pyc" path)
            && nixpkgs.lib.cleanSourceFilter path type;
        };
    in
    {
      homeManagerModules.default = import ./nix/home-manager.nix self;
      nixosModules.default = import ./nix/nixos.nix self;
      packages = eachSystem (
        system:
        let
          pkgs = import nixpkgs { inherit system; };
          python = pkgs.python3.withPackages (p: [
            p.websockets
            p.tomli-w
          ]);
          # The recording overlay runs as its own GTK process.
          overlayPython = pkgs.python3.withPackages (p: [
            p.pygobject3
            p.pycairo
          ]);
          # qwen-local, the default: ROCm runtime and Qwen3-ASR 1.7B weights.
          qwenRuntime = pkgs.callPackage ./nix/qwen-asr.nix { };
          qwenModel = pkgs.callPackage ./nix/qwen-asr-model.nix { };
          # Best-effort qwen-local on NVIDIA. The CUDA toolkit and cuBLAS are
          # unfree, so only this runtime uses a nixpkgs that allows them.
          qwenCudaRuntime = pkgs.callPackage ./nix/qwen-asr-cuda.nix {
            pkgs = import nixpkgs {
              inherit system;
              config.allowUnfree = true;
            };
            inherit qwenRuntime;
          };
          # voxtral-local, for GPUs without ROCm: Vulkan runtime and Q4_K weights.
          runtime = pkgs.callPackage ./nix/voxtral.nix { };
          model = pkgs.callPackage ./nix/voxtral-model.nix { };
          package =
            {
              withQwen ? true,
              withVoxtral ? false,
              qwen ? qwenRuntime,
            }:
            pkgs.stdenvNoCC.mkDerivation {
              pname = "voxmasq";
              inherit version;
              dontUnpack = true;
              nativeBuildInputs = [
                pkgs.makeWrapper
                pkgs.wrapGAppsHook4
                pkgs.gobject-introspection
              ];
              buildInputs = [
                pkgs.gtk4
                pkgs.gtk4-layer-shell
              ];
              # Only the overlay needs the GTK environment.
              dontWrapGApps = true;
              installPhase = ''
                mkdir -p $out/bin $out/lib/voxmasq $out/share/doc/voxmasq $out/share/systemd/user
                cp -r ${clean ./voxmasq} $out/lib/voxmasq/voxmasq
                cp ${./README.md} $out/share/doc/voxmasq/README.md
                cp ${./LICENSE} $out/share/doc/voxmasq/LICENSE
                cp ${./THIRD_PARTY.md} $out/share/doc/voxmasq/THIRD_PARTY.md
                mkdir -p $out/share/doc/voxmasq/native
                cp ${./native/LICENSE.model} $out/share/doc/voxmasq/native/LICENSE.model
                ${pkgs.lib.optionalString withQwen "cp ${./native/LICENSE.qwen-asr} $out/share/doc/voxmasq/native/LICENSE.qwen-asr"}
                ${pkgs.lib.optionalString withVoxtral ''
                  cp ${./native/LICENSE.voxtral.cpp} $out/share/doc/voxmasq/native/LICENSE.voxtral.cpp
                  cp ${./native/LICENSE.ggml} $out/share/doc/voxmasq/native/LICENSE.ggml
                ''}
                cp -r ${./docs} $out/share/doc/voxmasq/docs
                cp -r ${./examples} $out/share/doc/voxmasq/examples
                ${pkgs.lib.optionalString (withQwen && qwen ? libraryPath) ''
                  # The cached CUDA worker does not reference NVIDIA's libraries, so this
                  # wrapper adds them; a caller's LD_LIBRARY_PATH, such as ZLUDA's, wins.
                  makeWrapper ${qwen}/bin/qwen-live-worker $out/libexec/voxmasq/qwen-live-worker \
                    --suffix LD_LIBRARY_PATH : ${qwen.libraryPath}
                ''}
                makeWrapper ${python}/bin/python $out/bin/voxmasq \
                  --add-flags '-m voxmasq' \
                  --prefix PYTHONPATH : $out/lib/voxmasq \
                  --set VOXMASQ_DEFAULT_BACKEND ${
                    if withQwen then
                      "qwen-local"
                    else if withVoxtral then
                      "voxtral-local"
                    else
                      "voxtral-api"
                  } \
                  --set VOXMASQ_OVERLAY $out/bin/voxmasq-overlay \
                  ${pkgs.lib.optionalString withQwen "--set VOXMASQ_QWEN_MODEL ${qwenModel}"} \
                  ${pkgs.lib.optionalString withVoxtral "--set VOXMASQ_MODEL ${model}"} \
                  --prefix PATH : ${
                    pkgs.lib.makeBinPath (
                      [
                        pkgs.pipewire
                        pkgs.libnotify
                        pkgs.wl-clipboard
                      ]
                      ++ pkgs.lib.optional (withQwen && !(qwen ? libraryPath)) qwen
                      ++ pkgs.lib.optional withVoxtral runtime
                    )
                  } \
                  ${pkgs.lib.optionalString (withQwen && qwen ? libraryPath) "--prefix PATH : $out/libexec/voxmasq"}
                # gtk4-layer-shell must load before libwayland-client.
                makeWrapper ${overlayPython}/bin/python $out/bin/voxmasq-overlay \
                  --add-flags '-m voxmasq.overlay' \
                  --prefix PYTHONPATH : $out/lib/voxmasq \
                  --prefix LD_PRELOAD : ${pkgs.gtk4-layer-shell}/lib/libgtk4-layer-shell.so
                substitute ${./packaging/voxmasq.service} $out/share/systemd/user/voxmasq.service \
                  --replace-fail '@executable@' '%h/.nix-profile/bin/voxmasq'
              '';
              postFixup = ''
                wrapProgram $out/bin/voxmasq-overlay "''${gappsWrapperArgs[@]}"
              '';
              meta = {
                description = "Streaming dictation with local Qwen3-ASR or Voxtral, or hosted realtime APIs";
                mainProgram = "voxmasq";
                license = pkgs.lib.licenses.mit;
                platforms = systems;
              };
            };
        in
        {
          default = package { };
          voxmasq = package { };
          voxtral = package {
            withQwen = false;
            withVoxtral = true;
          };
          qwen-cuda = package { qwen = qwenCudaRuntime; };
          api = package { withQwen = false; };
          voxtral-runtime = runtime;
          voxtral-model = model;
          qwen-runtime = qwenRuntime;
          qwen-cuda-runtime = qwenCudaRuntime;
          qwen-model = qwenModel;
          sample = pkgs.callPackage ./nix/sample.nix { };
        }
      );
      devShells = eachSystem (
        system:
        let
          pkgs = import nixpkgs { inherit system; };
        in
        {
          default = pkgs.mkShell {
            packages = [
              (pkgs.python3.withPackages (p: [
                p.websockets
                p.tomli-w
                p.pytest
                p.pytest-asyncio
              ]))
              pkgs.ruff
              pkgs.nixfmt
              pkgs.pipewire
            ];
          };
        }
      );
      checks = eachSystem (
        system:
        let
          pkgs = import nixpkgs { inherit system; };
        in
        {
          unit =
            pkgs.runCommand "voxmasq-tests"
              {
                nativeBuildInputs = [
                  (pkgs.python3.withPackages (p: [
                    p.websockets
                    p.tomli-w
                    p.pytest
                    p.pytest-asyncio
                  ]))
                  pkgs.ruff
                ];
              }
              ''
                cp -r ${clean ./voxmasq} voxmasq
                cp -r ${clean ./tests} tests
                cp ${./pyproject.toml} pyproject.toml
                cp ${./CHANGELOG.md} CHANGELOG.md
                chmod -R u+w voxmasq tests
                ruff check voxmasq tests
                PYTHONPATH=$PWD pytest -q tests
                touch $out
              '';
          # Evaluates the NixOS module without building or fetching the package.
          nixos-module =
            let
              machine = nixpkgs.lib.nixosSystem {
                inherit system;
                modules = [
                  self.nixosModules.default
                  {
                    services.voxmasq.enable = true;
                    boot.loader.grub.enable = false;
                    fileSystems."/".device = "none";
                    system.stateVersion = "26.05";
                  }
                ];
              };
              command = builtins.unsafeDiscardStringContext machine.config.systemd.user.services.voxmasq.serviceConfig.ExecStart;
            in
            pkgs.runCommand "voxmasq-nixos-module" { } ''
              case ${nixpkgs.lib.escapeShellArg command} in
                */bin/voxmasq\ daemon) touch $out ;;
                *) exit 1 ;;
              esac
            '';
        }
      );
    };
}
