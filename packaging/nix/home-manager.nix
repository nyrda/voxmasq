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
  # The assertion below reports qwenModels on a package without qwen-local.
  package =
    if cfg.qwenModels != null && cfg.package ? withModels then
      cfg.package.withModels cfg.qwenModels
    else
      cfg.package;
in
{
  options.services.voxmasq = {
    enable = lib.mkEnableOption "the Voxmasq dictation service";
    package = lib.mkOption {
      type = lib.types.package;
      default = self.packages.${pkgs.stdenv.hostPlatform.system}.default;
      defaultText = lib.literalExpression "voxmasq.packages.\${system}.default";
      description = "Voxmasq package; use the flake's `qwen-cuda` package to run qwen-local through CUDA on NVIDIA (experimental), `qwen-small` for Qwen3-ASR 0.6B on the CPU, or `api` for hosted backends only.";
    };
    qwenModels = lib.mkOption {
      type = lib.types.nullOr (
        lib.types.nonEmptyListOf (
          lib.types.enum [
            "1.7b"
            "0.6b"
          ]
        )
      );
      default = null;
      example = [
        "1.7b"
        "0.6b"
      ];
      description = "Qwen3-ASR models installed for qwen-local, which its `model` setting chooses from; null keeps the package's own, 1.7B in the default package. 0.6B runs on the CPU without a GPU.";
    };
  };
  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = cfg.qwenModels == null || cfg.package ? withModels;
        message = "services.voxmasq.qwenModels needs a package with qwen-local, not the api package.";
      }
    ];
    home.packages = [ package ];
    systemd.user.services.voxmasq = {
      Unit = {
        Description = "Voxmasq dictation";
        After = [ "pipewire.service" ];
      };
      Service = {
        Type = "simple";
        ExecStart = "${lib.getExe package} daemon";
        Restart = "on-failure";
        RestartSec = 3;
        TimeoutStopSec = 10;
      };
      Install.WantedBy = [ "default.target" ];
    };
  };
}
