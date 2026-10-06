# Home Manager module: installs Voxmasq and runs its user service declaratively.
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
    home.packages = [ cfg.package ];
    systemd.user.services.voxmasq = {
      Unit = {
        Description = "Voxmasq dictation";
        After = [ "pipewire.service" ];
      };
      Service = {
        Type = "simple";
        ExecStart = "${lib.getExe cfg.package} daemon";
        Restart = "on-failure";
        RestartSec = 3;
        TimeoutStopSec = 10;
      };
      Install.WantedBy = [ "default.target" ];
    };
  };
}
