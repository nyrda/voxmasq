# NixOS module: installs Voxmasq and runs its user service for every desktop user.
self:
{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.services.voxmasq;
in
{
  options.services.voxmasq = {
    enable = lib.mkEnableOption "the Voxmasq dictation service";
    package = lib.mkOption {
      type = lib.types.package;
      default = self.packages.${pkgs.stdenv.hostPlatform.system}.default;
      defaultText = lib.literalExpression "voxmasq.packages.\${system}.default";
      description = "Voxmasq package; use the flake's `qwen-cuda` package on NVIDIA (experimental), `voxtral` on other GPUs without ROCm, or `api` for hosted backends only.";
    };
  };
  config = lib.mkIf cfg.enable {
    environment.systemPackages = [ cfg.package ];
    systemd.user.services.voxmasq = {
      description = "Voxmasq dictation";
      after = [ "pipewire.service" ];
      wantedBy = [ "default.target" ];
      serviceConfig = {
        Type = "simple";
        ExecStart = "${lib.getExe cfg.package} daemon";
        Restart = "on-failure";
        RestartSec = 3;
        TimeoutStopSec = 10;
      };
    };
  };
}
