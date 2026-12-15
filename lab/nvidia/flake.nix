{
  description = "nvidia: a rented NVIDIA test VM for Voxmasq (lab/nvidia/README.md)";

  inputs = {
    voxmasq.url = "path:../..";
    # The build `nvidia-ab` compares against, `main` by default. Lock another commit with
    # --override-input (README.md, Before and after). It follows this nixpkgs, so both
    # builds share the driver and libraries and only Voxmasq differs.
    voxmasq-base.url = "github:nyrda/voxmasq";
    voxmasq-base.inputs.nixpkgs.follows = "nixpkgs";
    # Voxmasq's nixpkgs, so the system's graphics stack matches the packages under test.
    nixpkgs.follows = "voxmasq/nixpkgs";
    disko.url = "github:nix-community/disko";
    disko.inputs.nixpkgs.follows = "nixpkgs";
  };

  outputs =
    { nixpkgs, voxmasq, voxmasq-base, disko, ... }:
    let
      # One system per driver branch of nixpkgs' `nvidiaPackages`.
      machine =
        driver: extra:
        nixpkgs.lib.nixosSystem {
          system = "x86_64-linux";
          specialArgs = { inherit voxmasq voxmasq-base driver; };
          modules = [
            disko.nixosModules.disko
            ./disk.nix
            ./hardware-configuration.nix
            ./configuration.nix
          ] ++ extra;
        };
    in
    {
      nixosConfigurations = {
        nvidia = machine "stable" [ ];
        nvidia-latest = machine "latest" [ ];
        nvidia-beta = machine "beta" [ ];
        # Both packages of this checkout and of `voxmasq-base`, for check-ab.sh.
        nvidia-ab = machine "stable" [ ./ab.nix ];
      };
    };
}
