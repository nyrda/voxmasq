# nvidia: a rented VM with one NVIDIA card passed through whole (VFIO), the test machine for
# Voxmasq on NVIDIA. Hyprland runs on the card's own KMS device with a headless output, so
# the overlay draws on a real session. The default (Vulkan) package is installed, and the
# CUDA package sits beside it under /etc/voxmasq-lab.
{ config, lib, pkgs, voxmasq, driver, ... }:
let
  packages = voxmasq.packages.x86_64-linux;
  # The SSH keys that may log in, as root and as lab. The install copies them from the
  # developer's machine with nixos-anywhere's --extra-files (README.md), so no key is in
  # the repository.
  keys = "/var/lib/voxmasq-lab/authorized_keys";
  # The card's DRM device under a name without colons: `AQ_DRM_DEVICES` separates paths with
  # them, and the names under /dev/dri/by-path have them.
  card = "/dev/dri/nvidia-card";
  output = "LAB-1";
in
{
  imports = lib.optional (builtins.pathExists ./network.nix) ./network.nix;

  networking.hostName = "nvidia";

  # GRUB for both firmwares: in the BIOS boot partition and at the EFI removable path, which
  # OVMF finds without boot variables that may not outlive the rental.
  boot.loader.grub = {
    enable = true;
    efiSupport = true;
    efiInstallAsRemovable = true;
  };
  services.qemuGuest.enable = true;
  boot.kernelParams = [ "console=ttyS0,115200" "console=tty0" ];

  # The open module is the only one for the RTX 50 series and works from the RTX 20 series on.
  nixpkgs.config.allowUnfreePredicate = pkg: lib.hasPrefix "nvidia" (lib.getName pkg);
  services.xserver.videoDrivers = [ "nvidia" ];
  hardware.graphics.enable = true;
  hardware.nvidia = {
    package = config.boot.kernelPackages.nvidiaPackages.${driver};
    open = true;
    modesetting.enable = true;
    nvidiaSettings = false;
  };
  # The VM also has an emulated display for its console, which is often the first DRM device.
  services.udev.extraRules = ''
    SUBSYSTEM=="drm", ENV{DEVTYPE}=="drm_minor", KERNEL=="card*", DRIVERS=="nvidia", SYMLINK+="dri/nvidia-card"
  '';

  # Both packages under test, at fixed paths for the checks (check.sh).
  environment.etc."voxmasq-lab/vulkan".source = packages.default;
  environment.etc."voxmasq-lab/cuda".source = packages.qwen-cuda;

  users.users.lab = {
    isNormalUser = true;
    extraGroups = [ "wheel" "video" "render" "input" "audio" ];
  };
  # A test machine without data, deleted after each rental.
  security.sudo.wheelNeedsPassword = false;
  services.openssh = {
    enable = true;
    settings.PasswordAuthentication = false;
    authorizedKeysFiles = [ keys ];
  };
  nix.settings = {
    experimental-features = [ "nix-command" "flakes" ];
    trusted-users = [ "root" "lab" ];
    extra-substituters = [
      "https://nyrda.cachix.org"
      "https://nix-community.cachix.org"
    ];
    extra-trusted-public-keys = [
      "nyrda.cachix.org-1:IKefPxDzPCAByUwqWZvj/cjAcH++i/fkImbQexBNQts="
      "nix-community.cachix.org-1:mB9FSh9qf2dCimDSUo8Zy7bkq5CX+/rkCWyvRCYg3Fs="
    ];
  };

  # A desktop session as users have it: Hyprland through uwsm on the card. No monitor is
  # plugged in, so the session gets a headless output.
  programs.hyprland = {
    enable = true;
    withUWSM = true;
  };
  services.getty.autologinUser = "lab";
  environment.loginShellInit = ''
    if [ -e ${card} ]; then
      export AQ_DRM_DEVICES=${card}
    fi
    if [ "$(tty)" = /dev/tty1 ] && [ "$USER" = lab ] && [ ! -e ~/.config/hypr/hyprland.lua ]; then
      mkdir -p ~/.config/hypr
      cat > ~/.config/hypr/hyprland.lua <<'LUA'
    hl.monitor({ output = "${output}", mode = "1920x1080@60", position = "auto", scale = "1" })
    hl.on("hyprland.start", function()
      hl.exec_cmd("hyprctl output create headless ${output}")
    end)
    hl.config({ misc = { disable_watchdog_warning = true } })
    LUA
    fi
    if [ "$(tty)" = /dev/tty1 ] && [ "$USER" = lab ]; then
      exec uwsm start hyprland-uwsm.desktop
    fi
  '';
  services.pipewire = {
    enable = true;
    pulse.enable = true;
    # The VM has no sound card: a null sink is the default sink.
    extraConfig.pipewire."90-lab-null-sink" = {
      "context.objects" = [
        {
          factory = "adapter";
          args = {
            "factory.name" = "support.null-audio-sink";
            "node.name" = "lab-null";
            "node.description" = "No sound card";
            "media.class" = "Audio/Sink";
            "audio.position" = [ "FL" "FR" ];
            "object.linger" = true;
            "priority.session" = 1009;
            "priority.driver" = 1009;
          };
        }
      ];
    };
  };
  environment.sessionVariables.XCURSOR_THEME = "Adwaita";
  security.rtkit.enable = true;
  fonts.packages = [ pkgs.inter ];

  environment.systemPackages = with pkgs; [
    packages.default
    adwaita-icon-theme
    foot
    git
    grim
    htop
    jq
    pciutils
    python3
    sox
    time
    vulkan-tools
  ];

  system.stateVersion = "26.05";
}
