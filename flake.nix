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
                ./packaging/desktop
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
          # The settings app runs as its own GTK process, with the package's
          # dependencies.
          guiPython = pkgs.python3.withPackages (p: [
            p.pygobject3
            p.websockets
            p.tomlkit
          ]);
          # The recording overlay, started by the daemon for each recording.
          overlay = pkgs.callPackage ./packaging/nix/overlay.nix { inherit version; };
          # qwen-local, the default: the llama.cpp worker on Vulkan. Voxmasq
          # downloads the Qwen3-ASR models itself, with `voxmasq model download`.
          qwenRuntime = pkgs.callPackage ./packaging/nix/qwen.nix { };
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
                pkgs.libadwaita
              ];
              # Only the settings app needs the GTK environment.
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
                # The worker lives in its own store path, outside the layout
                # Voxmasq searches, so the wrapper names it, as a default that the
                # environment can override. The API package stays on voxtral-api
                # even where another install's worker is found.
                makeWrapper ${app}/bin/voxmasq $out/bin/voxmasq \
                  --set-default VOXMASQ_OVERLAY ${overlay}/${overlay.program} \
                  --set-default VOXMASQ_GUI $out/bin/voxmasq-gui \
                  ${
                    if withQwen then
                      "--set-default VOXMASQ_QWEN_WORKER ${qwen}/${qwen.worker}"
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
                # `voxmasq gui` runs the settings app with Python's GTK bindings,
                # from the environment the voxmasq wrapper set.
                makeWrapper ${guiPython}/bin/python $out/bin/voxmasq-gui \
                  --add-flags '-m voxmasq.gui' \
                  --prefix PYTHONPATH : ${app}/${pkgs.python3.sitePackages}
                # Its desktop entry, icons, and AppStream data come with the wheel.
                mkdir -p $out/share/applications
                cp -r ${app}/share/icons ${app}/share/metainfo $out/share/
                substitute ${app}/share/applications/tools.keymasq.Voxmasq.desktop \
                  $out/share/applications/tools.keymasq.Voxmasq.desktop \
                  --replace-fail 'Exec=voxmasq gui' "Exec=$out/bin/voxmasq gui"
                substitute ${./packaging/systemd/voxmasq.service} $out/share/systemd/user/voxmasq.service \
                  --replace-fail '@executable@' '%h/.nix-profile/bin/voxmasq'
              '';
              postFixup = ''
                wrapProgram $out/bin/voxmasq-gui "''${gappsWrapperArgs[@]}"
              '';
              meta = {
                description =
                  if withQwen then
                    "Push-to-talk dictation for Linux with local or hosted transcription and custom voice commands"
                  else
                    "Push-to-talk dictation for Linux with hosted transcription and custom voice commands";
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
          api = package { withQwen = false; };
          inherit overlay;
          qwen-runtime = qwenRuntime;
          qwen-cuda-runtime = qwenCudaRuntime;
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
                p.pygobject3
              ]))
              pkgs.ruff
              pkgs.nixfmt
              pkgs.pipewire
              # The overlay in native/overlay.
              pkgs.cargo
              pkgs.rustc
              pkgs.clippy
              pkgs.rustfmt
            ];
            # The settings app finds GTK 4 and libadwaita through their
            # introspection data.
            nativeBuildInputs = [ pkgs.gobject-introspection ];
            buildInputs = [
              pkgs.gtk4
              pkgs.libadwaita
            ];
            # A cargo build has no font beside it, and NixOS has no fontconfig
            # on the loader's path.
            VOXMASQ_OVERLAY_FONT = "${pkgs.inter}/share/fonts/truetype/InterVariable.ttf";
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
                    p.pygobject3
                  ]))
                  pkgs.gobject-introspection
                  pkgs.xvfb-run
                  pkgs.ruff
                ];
                buildInputs = [
                  pkgs.gtk4
                  pkgs.libadwaita
                ];
              }
              ''
                cp -r ${clean ./voxmasq} voxmasq
                cp -r ${clean ./tests} tests
                cp ${./pyproject.toml} pyproject.toml
                cp ${./CHANGELOG.md} CHANGELOG.md
                # The settings app's links into the docs are checked against them.
                cp -r ${./docs} docs
                mkdir -p packaging native/llama.cpp native/overlay
                cp -r ${./packaging/systemd} packaging/systemd
                cp -r ${./packaging/aur} packaging/aur
                cp -r ${./packaging/desktop} packaging/desktop
                cp ${./native/llama.cpp/source.json} native/llama.cpp/source.json
                cp ${./native/overlay/Cargo.toml} native/overlay/Cargo.toml
                # The report reads the timing lines the daemon writes.
                mkdir scripts
                cp ${./scripts/latency.py} scripts/latency.py
                chmod -R u+w voxmasq tests packaging native
                ruff check voxmasq tests scripts
                # Exercise the GTK pages in the sandbox, without a desktop session.
                export GDK_BACKEND=x11 GTK_A11Y=none GSETTINGS_BACKEND=memory VOXMASQ_TEST_GTK=1
                PYTHONPATH=$PWD xvfb-run -a pytest -q tests
                touch $out
              '';
          # The overlay's Rust tests run in its build. This adds rustfmt and clippy.
          overlay = self.packages.${system}.overlay.overrideAttrs (old: {
            pname = "voxmasq-overlay-lint";
            nativeBuildInputs = old.nativeBuildInputs ++ [
              pkgs.clippy
              pkgs.rustfmt
            ];
            postCheck = ''
              cargo fmt --check
              cargo clippy --offline --locked --all-targets -- -D warnings
            '';
          });
          # Evaluates the NixOS and Home Manager modules without building the
          # package: each runs the default package's voxmasq as the user service.
          modules =
            let
              module = {
                enable = true;
              };
              expected = "${nixpkgs.lib.getExe self.packages.${system}.default} daemon";
              nixos =
                (nixpkgs.lib.nixosSystem {
                  inherit system;
                  modules = [
                    self.nixosModules.default
                    {
                      services.voxmasq = module;
                      boot.loader.grub.enable = false;
                      fileSystems."/".device = "none";
                      system.stateVersion = "26.05";
                    }
                  ];
                }).config.systemd.user.services.voxmasq.serviceConfig.ExecStart;
              # Only the options and config the module reads, without Home Manager.
              home =
                (nixpkgs.lib.evalModules {
                  specialArgs = { inherit pkgs; };
                  modules = [
                    self.homeManagerModules.default
                    {
                      options = {
                        home.packages = nixpkgs.lib.mkOption { default = [ ]; };
                        systemd.user.services = nixpkgs.lib.mkOption { default = { }; };
                      };
                      config.services.voxmasq = module;
                    }
                  ];
                }).config.systemd.user.services.voxmasq.Service.ExecStart;
            in
            assert nixos == expected;
            assert home == expected;
            pkgs.runCommand "voxmasq-modules" { } "touch $out";
        }
      );
    };
}
