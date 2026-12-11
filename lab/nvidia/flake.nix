{
  description = "nvidia: a rented NVIDIA test VM for Voxmasq (lab/nvidia/README.md)";

  inputs = {
    voxmasq.url = "path:../..";
    # Voxmasq's nixpkgs, so the system's graphics stack matches the packages under test.
    nixpkgs.follows = "voxmasq/nixpkgs";
    disko.url = "github:nix-community/disko";
    disko.inputs.nixpkgs.follows = "nixpkgs";
  };

  outputs =
    { nixpkgs, voxmasq, disko, ... }:
    let
      # One system per driver branch of nixpkgs' `nvidiaPackages`.
      machine =
        driver:
        nixpkgs.lib.nixosSystem {
          system = "x86_64-linux";
          specialArgs = { inherit voxmasq driver; };
          modules = [
            disko.nixosModules.disko
            ./disk.nix
            ./hardware-configuration.nix
            ./configuration.nix
          ];
        };
    in
    {
      nixosConfigurations = {
        nvidia = machine "stable";
        nvidia-latest = machine "latest";
        nvidia-beta = machine "beta";
      };
    };
}
