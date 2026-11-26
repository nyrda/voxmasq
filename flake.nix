{
  description = "Voxmasq: local and hosted streaming dictation for Linux";
  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
  # The prebuilt Vulkan worker from CI, and NVIDIA's CUDA libraries for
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
      homeManagerModules.default = import ./packaging/nix/home-manager.nix self;
      nixosModules.default = import ./packaging/nix/nixos.nix self;
      packages = eachSystem (
        system:
        let
          pkgs = import nixpkgs { inherit system; };
          # The Python package, built from pyproject.toml like every other install.
          app = pkgs.python3Packages.buildPythonApplication {
            pname = "voxmasq";
            inherit version;
            pyproject = true;
            src = nixpkgs.lib.fileset.toSource {
              root = ./.;
              fileset = nixpkgs.lib.fileset.unions [
                ./pyproject.toml
                ./README.md
                ./LICENSE
                (nixpkgs.lib.fileset.fileFilter (file: !(nixpkgs.lib.hasSuffix ".pyc" file.name)) ./voxmasq)
              ];
            };
            build-system = [ pkgs.python3Packages.setuptools ];
            dependencies = [
              pkgs.python3Packages.websockets
              pkgs.python3Packages.tomlkit
            ];
            # `nix flake check` runs the tests.
            doCheck = false;
            pythonImportsCheck = [ "voxmasq" ];
          };
          # The recording overlay runs as its own GTK process.
          overlayPython = pkgs.python3.withPackages (p: [
            p.pygobject3
            p.pycairo
          ]);
          # qwen-local, the default: the llama.cpp worker on Vulkan and the
          # Qwen3-ASR GGUF weights, 1.7B by default and 0.6B for the CPU.
          qwenRuntime = pkgs.callPackage ./packaging/nix/qwen.nix { };
          qwenModels = pkgs.callPackage ./packaging/nix/qwen-model.nix { };
          # VOXMASQ_QWEN_MODELS: one folder per installed model, named as the
          # qwen-local `model` setting.
          qwenModelFolder =
            names:
            assert pkgs.lib.assertMsg (
              names != [ ] && pkgs.lib.all (name: qwenModels ? ${name}) names
            ) "Qwen models must be a non-empty list of ${toString (builtins.attrNames qwenModels)}";
            pkgs.linkFarm "qwen3-asr-models" (
              map (name: {
                inherit name;
                path = qwenModels.${name};
              }) names
            );
          # The same worker on CUDA for NVIDIA. The CUDA toolkit and cuBLAS are
          # unfree, so only this runtime uses a nixpkgs that allows them.
          qwenCudaRuntime = pkgs.callPackage ./packaging/nix/qwen.nix {
            pkgs = import nixpkgs {
              inherit system;
              config.allowUnfree = true;
            };
            backend = "cuda";
          };
          package =
            {
              withQwen ? true,
              qwen ? qwenRuntime,
              models ? [ "1.7b" ],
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
                mkdir -p $out/bin $out/share/doc/voxmasq $out/share/systemd/user
                cp ${./README.md} $out/share/doc/voxmasq/README.md
                cp ${./LICENSE} $out/share/doc/voxmasq/LICENSE
                cp ${./THIRD_PARTY.md} $out/share/doc/voxmasq/THIRD_PARTY.md
                mkdir -p $out/share/doc/voxmasq/native
                cp ${./native/LICENSE.model} $out/share/doc/voxmasq/native/LICENSE.model
                ${pkgs.lib.optionalString withQwen ''
                  cp ${./native/LICENSE.llama.cpp} $out/share/doc/voxmasq/native/LICENSE.llama.cpp
                  cp ${./native/LICENSE.qwen-asr} $out/share/doc/voxmasq/native/LICENSE.qwen-asr
                ''}
                cp -r ${./docs} $out/share/doc/voxmasq/docs
                cp -r ${./examples} $out/share/doc/voxmasq/examples
                # The worker and models live in their own store paths, outside the
                # layout Voxmasq searches, so the wrapper names them, as defaults
                # that the environment can override. The API package stays on
                # voxtral-api even where another install's worker is found.
                makeWrapper ${app}/bin/voxmasq $out/bin/voxmasq \
                  --set-default VOXMASQ_OVERLAY $out/bin/voxmasq-overlay \
                  ${
                    if withQwen then
                      "--set-default VOXMASQ_QWEN_WORKER ${qwen}/${qwen.worker} --set VOXMASQ_QWEN_MODELS ${qwenModelFolder models}"
                    else
                      "--set-default VOXMASQ_DEFAULT_BACKEND voxtral-api"
                  } \
                  ${
                    pkgs.lib.optionalString (
                      withQwen && qwen ? driverFiles
                    ) "--suffix VK_ADD_DRIVER_FILES : ${qwen.driverFiles}"
                  } \
                  --prefix PATH : ${
                    pkgs.lib.makeBinPath [
                      pkgs.pipewire
                      pkgs.libnotify
                      pkgs.wl-clipboard
                    ]
                  }
                # gtk4-layer-shell must load before libwayland-client. The overlay
                # loads it by name, which a Nix store library is not found by, so
                # the wrapper preloads it.
                makeWrapper ${overlayPython}/bin/python $out/bin/voxmasq-overlay \
                  --add-flags '-m voxmasq.overlay' \
                  --prefix PYTHONPATH : ${app}/${pkgs.python3.sitePackages} \
                  --prefix LD_PRELOAD : ${pkgs.gtk4-layer-shell}/lib/libgtk4-layer-shell.so
                substitute ${./packaging/systemd/voxmasq.service} $out/share/systemd/user/voxmasq.service \
                  --replace-fail '@executable@' '%h/.nix-profile/bin/voxmasq'
              '';
              postFixup = ''
                wrapProgram $out/bin/voxmasq-overlay "''${gappsWrapperArgs[@]}"
              '';
              # The same package with other Qwen models, such as [ "1.7b" "0.6b" ].
              passthru = pkgs.lib.optionalAttrs withQwen {
                withModels = models: package { inherit withQwen qwen models; };
              };
              meta = {
                description = "Streaming dictation with local Qwen3-ASR or hosted realtime APIs";
                mainProgram = "voxmasq";
                license = pkgs.lib.licenses.mit;
                platforms = systems;
              };
            };
        in
        {
          default = package { };
          voxmasq = package { };
          qwen-cuda = package { qwen = qwenCudaRuntime; };
          # Qwen3-ASR 0.6B instead of 1.7B, for machines without a fitting GPU:
          # qwen-local runs it on the CPU.
          qwen-small = package { models = [ "0.6b" ]; };
          api = package { withQwen = false; };
          qwen-runtime = qwenRuntime;
          qwen-cuda-runtime = qwenCudaRuntime;
          qwen-model = qwenModels."1.7b";
          qwen-model-small = qwenModels."0.6b";
          sample = pkgs.callPackage ./packaging/nix/sample.nix { };
          # Test speech for agents and validation, not part of the app.
          tts = pkgs.callPackage ./packaging/nix/tts.nix {
            inherit (qwenRuntime) llama driverFiles;
          };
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
                p.tomlkit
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
                    p.tomlkit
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
                mkdir -p packaging
                cp -r ${./packaging/systemd} packaging/systemd
                chmod -R u+w voxmasq tests packaging
                ruff check voxmasq tests
                PYTHONPATH=$PWD pytest -q tests
                touch $out
              '';
          # Evaluates the NixOS module without building or fetching the package,
          # with the package's own models and with qwenModels.
          nixos-module =
            let
              command =
                settings:
                let
                  machine = nixpkgs.lib.nixosSystem {
                    inherit system;
                    modules = [
                      self.nixosModules.default
                      {
                        services.voxmasq = {
                          enable = true;
                        }
                        // settings;
                        boot.loader.grub.enable = false;
                        fileSystems."/".device = "none";
                        system.stateVersion = "26.05";
                      }
                    ];
                  };
                in
                builtins.unsafeDiscardStringContext machine.config.systemd.user.services.voxmasq.serviceConfig.ExecStart;
              default = command { };
              both = command {
                qwenModels = [
                  "1.7b"
                  "0.6b"
                ];
              };
            in
            pkgs.runCommand "voxmasq-nixos-module" { } ''
              for command in ${nixpkgs.lib.escapeShellArg default} ${nixpkgs.lib.escapeShellArg both}; do
                case $command in
                  */bin/voxmasq\ daemon) ;;
                  *) exit 1 ;;
                esac
              done
              [ ${nixpkgs.lib.escapeShellArg default} != ${nixpkgs.lib.escapeShellArg both} ]
              touch $out
            '';
        }
      );
    };
}
